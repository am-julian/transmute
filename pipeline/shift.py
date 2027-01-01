#!/usr/bin/env python3
"""One shift of the sim lab, for the hourly scheduled session (sim/LAB.md): who plays, taking over, and stopping cleanly.

  python3 pipeline/shift.py check [--wait]   BUSY, HANDOVER or FREE; --wait looks for up to 9 minutes until it isn't HANDOVER
  python3 pipeline/shift.py take             claim sims/daily for the next 6 hours, with main merged in (LOST: someone else did)
  python3 pipeline/shift.py play             start scripts/daily-sim.sh in the background for the hours left (safe to repeat)
  python3 pipeline/shift.py status           games, minutes left, whether the shift is still ours, and whether PUBLISH is due
  python3 pipeline/shift.py end              stop playing, push what is left, and free the branch
  python3 pipeline/shift.py feeds DIR        write what the rankings page and the iPhone widget get: DIR/page.json and DIR/widget.json

The claim is data/sims/shift.json on sims/daily. Git takes only one push, so only one session can win it. A shift that has
pushed nothing for QUIET is taken for dead: it pushes about every 25 minutes.
"""
from __future__ import annotations

import json
import math
import os
import re
import secrets
import signal
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BRANCH, SHIFT = "sims/daily", "data/sims/shift.json"
LOCAL, LOG = ROOT / "data" / "cache" / "sim" / "shift.json", Path("/tmp/sim.log")  # this container's shift: its id and process
HOURS = 6 + 10 / 60    # a little over 6, so the shift after it is ready before it ends
QUIET = 75 * 60        # no push for this long: the shift is dead (a slow chunk is 35 minutes, so this allows one missed push)
WINDOW = 60 * 60       # the next shift gets ready this long before the end, so an hourly check always falls inside it
GRACE = 20 * 60        # the last games may run this long past the end
RANKINGS = ROOT / "data" / "sims" / "rankings.json"
STYLES = ROOT / "data" / "sims" / "playstyles"
PUBLISHED = LOCAL.parent / "published.json"  # the games in the feeds this container last wrote
PAUSE = float(os.environ.get("SHIFT_PAUSE", "1"))  # scales the waits between pushes (the checks set it to 0)
SETTLE = 5 * 60        # pushes this soon after "done" are the ended shift's own
# How the files two shifts may both change are merged (.gitattributes names these).
DRIVERS = {"ours": "true", "theirs": "cp %B %A", "simhistory": "python3 pipeline/merge_history.py %O %A %B",
           "simstyles": "python3 pipeline/merge_history.py %O %A %B styles"}
DRIVER_ARGS = [x for k, v in DRIVERS.items() for x in ("-c", f"merge.{k}.driver={v}")]


def state(shift: dict | None, last_push: float, now: float) -> str:
    """Whether to play: from the claim, the last push of sim results, and the time."""
    fresh = now - last_push < QUIET
    if shift and not shift.get("done"):
        left = shift["until"] - now
        end = time.strftime("%H:%M UTC", time.gmtime(shift["until"]))
        if left > WINDOW and fresh:
            return f"BUSY: a shift is playing until {end}"
        if fresh and -GRACE <= left <= WINDOW:
            return f"HANDOVER: the running shift ends at {end}"
    if fresh and last_push > ((shift["done"] + SETTLE if shift.get("done") else shift["until"] + GRACE) if shift else 0):
        return "BUSY: a batch without a claim is pushing games"
    return "FREE"


def git(*args: str, ok: bool = False, wait: float | None = None) -> str:
    """Git's output; a failure stops the script, unless ok. wait: seconds after which a stalled network counts as a failure."""
    try:
        r = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=wait)
    except subprocess.TimeoutExpired:
        raise SystemExit(f"git {' '.join(args)} got no answer in {wait:.0f} seconds") from None
    if r.returncode and not ok:
        raise SystemExit(f"git {' '.join(args)} failed:\n{r.stderr.strip() or r.stdout.strip()}")
    return r.stdout.strip() if not r.returncode else ""


def fetch():
    """Both branches by name: some cloud clones track only main. With full history: a shallow clone can't merge."""
    shallow = git("rev-parse", "--is-shallow-repository") == "true"
    git("fetch", "-q", *(["--unshallow"] if shallow else []), "origin",
        *(f"+refs/heads/{b}:refs/remotes/origin/{b}" for b in ("main", BRANCH)))


def merge(ref: str):
    """Merge ref into the shift's branch, settling whatever the merge drivers don't (settle)."""
    args = list(DRIVER_ARGS)
    if ref == "origin/main":  # main may hold an old copy of what the lab writes: the branch's own is right
        args += ["-c", "merge.theirs.driver=true"]
    r = subprocess.run(["git", *args, "merge", "-q", "--no-edit", ref], cwd=ROOT, capture_output=True, text=True)
    if r.returncode and not settle():
        raise SystemExit(f"Merging {ref} failed:\n{r.stderr.strip() or r.stdout.strip()}")


def settle() -> bool:
    """Finish a merge that stopped on a conflict or was cut off (a container restart): code comes from main (the lab never
    edits it), results stay ours. False if no merge is open."""
    if not git("rev-parse", "-q", "--verify", "MERGE_HEAD", ok=True):
        return False
    for f in git("diff", "--name-only", "--diff-filter=U").splitlines():
        side = "HEAD" if f.startswith("data/sims/") else "origin/main"
        if git("ls-tree", side, "--", f):
            git("checkout", side, "--", f)
        else:
            git("rm", "-q", "--cached", "--ignore-unmatch", f)
            (ROOT / f).unlink(missing_ok=True)
        git("add", "-A", "--", f, ok=True)
        print(f"Merge: settled {f}")
    git("commit", "-q", "--no-edit")
    return True


def claim() -> dict | None:
    raw = git("show", f"origin/{BRANCH}:{SHIFT}", ok=True)
    return json.loads(raw) if raw else None


def now_state() -> str:
    fetch()
    last = git("log", "-1", "--first-parent", "--format=%ct", f"origin/{BRANCH}", "--", "data/sims")
    return state(claim(), float(last), time.time())


def local() -> dict:
    return json.loads(LOCAL.read_text()) if LOCAL.exists() else {}


def mine() -> bool:
    return bool(local()) and (claim() or {}).get("id") == local()["id"]


def push() -> bool:
    """Push, taking in what others pushed first. Keeps trying for about 2.5 minutes, so a network blip costs nothing."""
    for wait in (5, 15, 45, 90, 0):
        if subprocess.run(["git", "push", "-q", "origin", f"HEAD:{BRANCH}"], cwd=ROOT, capture_output=True).returncode == 0:
            return True
        try:
            fetch()
        except SystemExit:  # no network just now
            time.sleep(wait * PAUSE)
            continue
        if git("rev-list", "-n1", f"HEAD..origin/{BRANCH}"):
            merge(f"origin/{BRANCH}")
        else:
            time.sleep(wait * PAUSE)
    return False


def save(message: str) -> bool:
    """Commit the results in data/sims and push them."""
    settle()
    git("add", "-A", "data/sims")
    if git("status", "--porcelain", "--", "data/sims"):
        git("commit", "-q", "-m", message, "--", "data/sims")
    return push()


def lost():
    """Another shift has the branch: stop playing, hand over our results, and leave its claim alone."""
    stop()
    if local() and not save("Sims: results of a shift that was taken over"):
        raise SystemExit("LOST, and couldn't push: this shift's last games are only in this container. Run end again in a few minutes.")
    raise SystemExit("LOST: another shift has taken over. This one stopped, and its games are pushed. End your turn.")


def write_claim(c: dict, message: str):
    (ROOT / SHIFT).write_text(json.dumps(c) + "\n")
    git("add", SHIFT)
    git("commit", "-q", "-m", message, "--", SHIFT)


def take():
    if not (s := now_state()).startswith("FREE"):
        raise SystemExit(f"LOST: {s}")
    settle()
    git("checkout", "-q", "-B", BRANCH, f"origin/{BRANCH}")
    merge("origin/main")
    ids = [json.loads(x)["id"] for x in (ROOT / "data" / "sims" / "games.jsonl").read_text().splitlines() if x.strip()]
    if len(ids) != len(set(ids)):
        raise SystemExit(f"{len(ids) - len(set(ids))} games are in games.jsonl twice after merging main: not playing on that")
    c = {"id": secrets.token_hex(4), "started": round(time.time()), "until": round(time.time() + HOURS * 3600), "done": None}
    write_claim(c, "Sims: shift started")
    if subprocess.run(["git", "push", "-q", "origin", f"HEAD:{BRANCH}"], cwd=ROOT, capture_output=True).returncode:
        raise SystemExit("LOST: someone else pushed first. Run check again.")
    LOCAL.parent.mkdir(parents=True, exist_ok=True)
    LOCAL.write_text(json.dumps(c))
    print(f"TAKEN: this shift plays until {time.strftime('%H:%M UTC', time.gmtime(c['until']))}")


def running(pid: int | None) -> bool:
    """Whether any process of the batch's group is alive (the script, sim.py or a game)."""
    if not pid:
        return False
    try:
        os.killpg(pid, 0)
        return True
    except (ProcessLookupError, PermissionError):
        return False


def play():
    fetch()
    if not mine():
        lost()
    me = local()
    hours = (me["until"] - time.time()) / 3600
    if running(me.get("pid")) or hours < 0.1:
        print("Already playing" if running(me.get("pid")) else "The shift is over: run end")
        return
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    env.update(TRANSMUTE_NO_API="1", SIM_HOURS=f"{hours:.2f}", SIM_PUSH_BRANCH=BRANCH)
    env.setdefault("SIM_EXPLORE", "40")  # new commanders a day, whichever shift runs
    with open(LOG, "a") as log:
        p = subprocess.Popen(["bash", "scripts/daily-sim.sh"], cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                             start_new_session=True)
    LOCAL.write_text(json.dumps({**me, "pid": p.pid}))
    print(f"Playing for {hours:.1f} hours; log: {LOG}")


def stop():
    pid = local().get("pid")
    if running(pid):
        os.killpg(pid, signal.SIGTERM)
        for _ in range(30):
            if not running(pid):
                return
            time.sleep(1)
        os.killpg(pid, signal.SIGKILL)


def status():
    fetch()
    me = local()
    if not mine():
        lost()
    text = LOG.read_text(errors="replace") if LOG.exists() else ""
    left = (me["until"] - time.time()) / 60
    alive = running(me.get("pid"))
    if feeds_due():
        print("PUBLISH: the rankings page and the widget are behind")
    print(f"{'playing' if alive else 'NOT PLAYING: run ' + ('play' if left > 6 else 'end')}, {left:.0f} min left, "
          f"failed pushes {text.count(f'push to {BRANCH} failed')}")
    print("\n".join([x for x in text.splitlines() if x.startswith(("[", "daily-sim:"))][-2:]))


def end():
    stop()
    pushed = save("Sims: end of shift")
    if pushed and mine():
        write_claim({**claim(), "done": round(time.time())}, "Sims: shift done")
        pushed = push()
    if not pushed:
        raise SystemExit(f"Couldn't push to {BRANCH}: this shift's last games are only in this container. Run end again in a few minutes.")
    LOCAL.unlink(missing_ok=True)
    print("Shift ended; everything is pushed.")


def sync(message: str):
    """For scripts/daily-sim.sh: commit and push the results so far. Forge is set up again if a merge changed our AI rules."""
    before = git("rev-parse", "HEAD:sim")
    if not save(message):
        raise SystemExit(1)
    if git("rev-parse", "HEAD:sim") != before:
        subprocess.run([sys.executable, "pipeline/sim.py", "setup"], cwd=ROOT, check=True)


WIDGET_ROWS = 40  # commanders the widget can page through in one of its lists: passed, in testing or given up
KIND_MIN = 10  # decided decks before the widget names a kind of playstyle as the best or the weakest so far
LESSONS, LESSON_BRANCH = "data/sims/lessons", "sims/lessons"  # the lesson tests (sim/LESSON-TESTS.md) play on a branch of their own
LESSON_BATCH, STALL = 4, 90  # commanders in a batch of theirs; seconds GitHub gets to answer
WIDGET_STATUS = {"counted": "c", "provisional": "v", "playing": "p", "waiting": "w", "given up": "g"}


def widget_name(full: str, most: int = 30) -> str:
    n = full.split(" // ")[0].split(" + ")[0]
    return (n.split(",")[0] if len(n) > 18 else n)[:most]


def sure(chance: float, status: str) -> int:
    """The chance in whole percent: never certain, and 89.6% that hasn't passed doesn't read as 90%."""
    import strength  # here, so the rest of this script needs nothing else

    p = min(round(100 * chance), 99)
    return p if status in "cv" else min(p, math.ceil(100 * strength.PROVEN) - 1)


def confidence(d: dict) -> dict:
    """For the widget: how sure we are that each commander we test is at or above the median precon (strength.north_star), and
    how many there are of each status (they stay right when a list is cut to WIDGET_ROWS). Empty for rankings without it."""
    import strength

    rows = [r for r in (d.get("north_star") or {}).get("rows", []) if r.get("status") in WIDGET_STATUS]
    if not rows:
        return {}
    score = {x["id"]: x["rating"] for x in d["decks"]}
    short = [widget_name(r["commander"]) for r in rows]
    out, totals = [], {}
    # In each list, those with games come first, the likeliest on top.
    for r, n in sorted(zip(rows, short), key=lambda x: (x[0]["status"] == "waiting", -x[0]["chance"])):
        s = WIDGET_STATUS[r["status"]]
        totals[s] = totals.get(s, 0) + 1
        group = [x for x in out if (x["s"] in "vpw") == (s in "vpw") and (s in "vpw" or x["s"] == s)]
        if len(group) >= WIDGET_ROWS:
            continue
        row = {"n": n if short.count(n) == 1 else r["commander"][:30], "s": s, "p": sure(r["chance"], s), "g": r["games"]}
        if r["id"] in score:
            row["r"] = score[r["id"]]
        if s == "p" and 0 < (r["more_games"] or 0) < strength.FAR:
            row["m"] = r["more_games"]
        out.append(row)
    return {"totals": totals, "commanders": out}


def playstyles() -> dict:
    """For the widget: the playstyle decks (stylelab.py) in a summary that stays the same size however many there are. t: how many of each
    status. commanders: [with a playstyle that works, tried]. claude, drawn: [work, decided] of the playstyles that Claude picked and of those
    drawn at random. best, least: [kind, work, decided] for the kinds of playstyle that work most and least often so far, of those with
    KIND_MIN decided decks, once one is above the rate of all playstyles and one below it. newest: the deck built last of those that work.
    A deck is decided when it works or is given up."""
    def read(f):
        try:
            return json.loads((STYLES / f).read_text())
        except FileNotFoundError:  # none has played yet
            return {}

    decks = [(i, WIDGET_STATUS[v["status"]], v) for i, v in read("results.json").get("decks", {}).items() if v["status"] in WIDGET_STATUS]
    works = [(i, v) for i, s, v in decks if s in "cv"]
    done = [(s in "cv", v) for _, s, v in decks if s in "cvg"]
    tally = lambda keep: [sum(w for w, v in done if keep(v)), sum(1 for _, v in done if keep(v))]  # noqa: E731
    out = {"t": dict(sorted(Counter(s for _, s, _ in decks).items())), "commanders": [len({v["commander"] for _, v in works}), len({v["commander"] for _, _, v in decks})],
           "claude": tally(lambda v: v["slot"] != "drawn"), "drawn": tally(lambda v: v["slot"] == "drawn")}
    kinds = [[k[:30], *tally(lambda v: v["label"] == k)] for k in sorted({v["label"] for _, v in done})]
    kinds = [k for k in kinds if k[2] >= KIND_MIN]
    usual = len(works) / max(1, len(done))
    if kinds:
        # Few decks of a kind can all work by luck, so each rate is pulled towards that of all playstyles, as if by KIND_MIN more decks.
        kinds.sort(key=lambda k: -(k[1] + KIND_MIN * usual) / (k[2] + KIND_MIN))
        if kinds[0][1] / kinds[0][2] > usual > kinds[-1][1] / kinds[-1][2]:
            out |= {"best": kinds[0], "least": kinds[-1]}
    if works:
        built = {x["id"]: x["built"] for t in read("tests.json").values() for x in t["slots"].values() if x.get("built")}
        i, v = max(works, key=lambda x: (built.get(x[0], ""), x[1]["slot"] == "drawn", x[1]["chance"]))
        out["newest"] = [widget_name(v["commander"]), v["label"][:30]]
    return out


def lesson_games(day: str) -> tuple[dict, int] | None:
    """How far the lesson tests are, and their games on this day. Counts only: git counts the lines, and nothing here reads who won. The run
    is the newest one written down; "of" leaves out commanders that dropped out, and once all batches are done it is what was played (a game
    that Forge couldn't finish is never made up for). None when GitHub can't be reached."""
    ref = f"origin/{LESSON_BRANCH}"
    try:
        if not git("ls-remote", "--heads", "origin", f"refs/heads/{LESSON_BRANCH}", wait=STALL):
            return {"g": 0, "of": 0}, 0  # no run is written down yet
        git("fetch", "-q", "origin", f"+refs/heads/{LESSON_BRANCH}:refs/remotes/{ref}", wait=STALL)
    except SystemExit:
        return None

    def count(folder: str, text: str) -> int:
        out = git("grep", "--no-color", "-cF", "-e", text, ref, "--", f":(glob){folder}/games.jsonl", ok=True)
        return sum(int(x.rsplit(":", 1)[1]) for x in out.splitlines())

    names = git("ls-tree", "-r", "--name-only", ref, "--", f"{LESSONS}/").splitlines()
    get = lambda f: json.loads(git("show", f"{ref}:{f}"))  # noqa: E731
    runs = [get(f) for f in names if f.endswith("/run.json")]
    if not runs:
        return {"g": 0, "of": 0}, 0
    run = max(runs, key=lambda r: (r["number"], ("groups", "single", "list").index(r["stage"])))
    here = f"{LESSONS}/{run['name']}/"
    gone = sum(len(get(f)) for f in names if f.startswith(here) and f.endswith("/dropped.json"))
    g, done = count(f"{here}*", '"id"'), sum(f.startswith(here) and f.endswith("/done.json") for f in names)
    of = g if done >= math.ceil(len(run["commanders"]) / LESSON_BATCH) else 2 * run["games"] * (len(run["commanders"]) - gone)
    return {"run": run["stage"], "g": g, "of": of}, count(f"{LESSONS}/*/*", f'"at": "{day}')


def january(d: dict) -> dict:
    """For the widget, once the 2027 setup has started (budget.py): the playstyles, how far the lesson tests are, and the day's games: on
    commanders, on playstyles, on lessons (null when they can't be counted). A part that fails is left out: it never costs the widget the rest."""
    import budget

    def part(f, *args):
        try:
            return f(*args)
        except (Exception, SystemExit) as e:  # noqa: BLE001  (git() stops with SystemExit)
            print(f"widget: without {f.__name__} ({type(e).__name__}: {e})", file=sys.stderr)
            return None

    if not part(budget.started):
        return {}
    day, played = time.strftime("%Y-%m-%d"), STYLES / "games.jsonl"  # the day as sim.py and days.py count it
    styles, lessons = part(playstyles), part(lesson_games, day)
    own = next((x["games"] for x in d.get("days") or [] if x["day"] == day), 0)
    mine = played.read_text().count(f'"at": "{day}') if played.exists() else 0
    return {**({"styles": styles} if styles else {}), **({"lessons": lessons[0]} if lessons else {}), "today": [day, own, mine, lessons[1] if lessons else None]}


def ranked() -> dict | None:
    """The rankings as the last chunk left them. None while a report is writing them, or before the first."""
    try:
        return json.loads(RANKINGS.read_text())
    except (OSError, ValueError):
        return None


def feeds_due() -> bool:
    """Whether a chunk has ended since this container last wrote the feeds. A new container's first check says yes."""
    d = ranked()
    try:
        last = json.loads(PUBLISHED.read_text())["games"]
    except (OSError, ValueError, KeyError):
        last = None
    return bool(d) and d["games"] != last


def feeds(folder: str):
    """The page's and the widget's data, from one reading of the rankings: a chunk that ends meanwhile can't leave half a file."""
    d = ranked()
    if not d:
        raise SystemExit("rankings.json is missing or being written: leave the page and the widget until the next check")
    Path(folder).mkdir(parents=True, exist_ok=True)
    (Path(folder) / "page.json").write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")) + "\n")
    PUBLISHED.parent.mkdir(parents=True, exist_ok=True)
    PUBLISHED.write_text(json.dumps({"games": d["games"]}))
    (Path(folder) / "widget.json").unlink(missing_ok=True)  # so that one too big can't leave the last one to be published
    (Path(folder) / "widget.json").write_text(widget(d))
    print(f"Wrote page.json and widget.json in {folder}: {d['games']} games")


def widget(d: dict) -> str:
    """The iPhone widget's data in short keys (it must stay under 16 KB): the count of each status, the last days
    (day, passed, given up, games that day), the confidence in each commander, the top of the rankings, and since 2027 what january()
    adds. A widget from before Dec 28 shows the top of the rankings."""
    kinds = {"ours": "o", "previous": "p", "precon": "c", "explore": "e", "people": "f"}

    def name(x: dict) -> str:
        budget = re.search(r"\$\d+", x["name"]) if x["kind"] in ("ours", "previous") else None
        n = widget_name(x["commander"], 99)
        return (f"{n} {budget.group(0)}" if budget else n)[:25]

    rows = [{"n": name(x), "k": kinds.get(x["kind"], "c"), "r": round(x["rating"]), "u": round(x["rd"]), "d": round(x.get("delta") or 0),
             "w": x["winpct"], "g": x["games"]} for x in d["decks"][:60]]
    text = json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "games": d["games"], **confidence(d), **january(d),
                       "days": [[x["day"], x["star"], x["given_up"], x["games"]] for x in (d.get("days") or [])[-7:]], "decks": rows},
                      separators=(",", ":"), ensure_ascii=False)
    if len(text.encode()) >= 16000:
        raise SystemExit("The widget's data is too big: leave the widget as it is")
    return text


def check(wait: bool):
    until = time.time() + 9 * 60
    while (s := now_state()).startswith("HANDOVER") and wait and time.time() < until:
        time.sleep(30)
    print(s)


if __name__ == "__main__":
    cmds = {"take": take, "play": play, "status": status, "end": end}
    if len(sys.argv) > 1 and sys.argv[1] == "check":
        check("--wait" in sys.argv)
    elif len(sys.argv) == 3 and sys.argv[1] in ("feeds", "sync"):
        {"feeds": feeds, "sync": sync}[sys.argv[1]](sys.argv[2])
    elif len(sys.argv) == 2 and sys.argv[1] in cmds:
        cmds[sys.argv[1]]()
    else:
        raise SystemExit(__doc__)
