"""Offline checks for the sim lab (scripts/daily-sim.sh): it never spends API credits, two sessions take turns
and keep each other's results, and a changed AI rule changes the version each game logs. Makes no Claude call."""
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import budget  # noqa: E402
import feedback  # noqa: E402
import shift  # noqa: E402
import sim  # noqa: E402

fails = []


def check(what, got, want):
    if got != want:
        fails.append(f"{what}: got {got!r}, want {want!r}")


tmp = Path(tempfile.mkdtemp())

# A fake claude CLI that reports whether it was handed the API key.
cli = tmp / "claude"
cli.write_text("""#!/usr/bin/env python3
import json, os
print(json.dumps({"result": json.dumps({"by": "cli", "key": "ANTHROPIC_API_KEY" in os.environ})}))
""")
cli.chmod(0o755)
feedback._claude_bin, feedback._ask_api = lambda: str(cli), lambda *_: '{"by": "api"}'
os.environ["ANTHROPIC_API_KEY"] = "test"
os.environ.pop("TRANSMUTE_NO_API", None)
check("the site uses its API key", feedback.run_claude("x"), {"by": "api"})
os.environ["TRANSMUTE_NO_API"] = "1"
check("the lab uses the CLI, without the key", feedback.run_claude("x"), {"by": "cli", "key": False})
script = (sim.ROOT / "scripts" / "daily-sim.sh").read_text()
check("the daily batch turns the API off", "unset ANTHROPIC_API_KEY" in script and "export TRANSMUTE_NO_API=1" in script, True)

# The version each game logs follows what the AI rules say, not only their names.
rules = tmp / "sim"
shutil.copytree(sim.ROOT / "sim", rules)
sim.ROOT, sim.AI_CLASSES, sim.HARNESS = tmp, rules / "forge", rules / "TransmuteSim.java"
sim.AI_PATCHES, sim.AI_EDITS = rules / "ai-patches.json", rules / "ai-code-edits.json"
before = sim.ai_version()
check("the AI version is stable", sim.ai_version(), before)
rule = next(sim.AI_CLASSES.rglob("*.java"))
rule.write_text(rule.read_text() + "// changed")
check("a changed rule changes it", sim.ai_version() != before, True)
sim.FORGE_COMMIT, old = tmp / "commit.txt", sim.forge_build_id()
sim.FORGE_COMMIT.write_text("another-commit\n")
check("another Forge commit changes the build id", sim.forge_build_id() != old, True)

# The iPhone widget's data: the confidence in each commander.
star = lambda c, s, chance, games=20, more=None: {"commander": c, "id": c, "games": games, "chance": chance, "more_games": more, "status": s}  # noqa: E731
ranks = {"games": 9, "decks": [{"id": "Krenko, Mob Boss of the Goblins", "rating": 1510}], "north_star": {"rows": [
    star("Krenko, Mob Boss of the Goblins", "counted", 0.998, more=0), star("Krenko, Tin Street Kingpin", "playing", 0.899, more=12),
    star("New One", "waiting", 0.326, 0), star("Ghalta", "provisional", 0.93), star("Far, the Off", "playing", 0.55, more=5000),
    star("Close", "given up", 0.898, 400), *(star(f"Weak {i}", "given up", 0.05) for i in range(49))]}}
got = shift.confidence(ranks)
# What January 2027 adds: the playstyles, how far the lesson tests are, and the day's games. Their branch is tested below.
real = shift.RANKINGS, shift.PUBLISHED
real_lessons, real_styles, started = shift.lesson_games, shift.STYLES, budget.started
shift.STYLES, today = tmp / "styles", time.strftime("%Y-%m-%d")
budget.started = lambda: False
check("nothing of January before it starts", shift.january({}), {})
budget.started, shift.lesson_games = lambda: True, lambda day: ({"run": "groups", "g": 7, "of": 3600}, 5)
none = {"t": {}, "commanders": [0, 0], "claude": [0, 0], "drawn": [0, 0]}
check("zeros on the first day", shift.january({}), {"styles": none, "lessons": {"run": "groups", "g": 7, "of": 3600}, "today": [today, 0, 0, 5]})
shift.STYLES.mkdir()


def styled(*rows, built=None):
    """The playstyle results with these decks: commander, kind, status, slot."""
    decks = {f"d{i}": {"commander": c, "label": k, "status": s, "slot": slot, "chance": 0.95, "games": 20} for i, (c, k, s, slot) in enumerate(rows)}
    (shift.STYLES / "results.json").write_text(json.dumps({"decks": decks}))
    (shift.STYLES / "tests.json").write_text(json.dumps({"t": {"slots": {i: {"id": i, "built": day} for i, day in (built or {}).items()} | {"second": {"tried": []}}}}))
    return shift.playstyles()


few = [("Sure", "Voltron", "counted", "first"), ("Brago, King Eternal", "Theft", "counted", "drawn"), ("Brago, King Eternal", "Goad", "counted", "second"), ("Out", "Blink", "given up", "drawn"),
       ("Close", "Goad", "playing", "first"), ("New", "Mill", "waiting", "drawn"), ("Stuck", "Wheels", "broken", "first")]
check("a few playstyles: a commander with two that work counts once, a broken deck not at all, no kind is named yet", styled(*few, built={"d0": "2027-01-01", "d1": "2027-01-02"}), {
    "t": {"c": 3, "g": 1, "p": 1, "w": 1}, "commanders": [2, 5], "claude": [2, 2], "drawn": [1, 2], "newest": ["Brago", "Theft"]})
many = lambda kind, works, out: [(f"{kind} {i}", kind, "counted" if i < works else "given up", "first") for i in range(works + out)]  # noqa: E731
kinds = lambda *rows: {k: v for k, v in styled(*(r for x in rows for r in x)).items() if k in ("best", "least")}  # noqa: E731
check("one kind with enough decks is neither the best nor the least", kinds(many("Tokens", 10, 5), many("Mill", 1, 8)), {})
check("the kinds that work most and least often, and 9 decks are too few", kinds(many("Tokens", 10, 5), many("Poison", 2, 9), many("Blink", 6, 6), many("Mill", 9, 0)),
      {"best": ["Tokens", 10, 15], "least": ["Poison", 2, 11]})
check("10 of 10 by luck doesn't beat 76 of 80", kinds(many("Lucky", 10, 0), many("Tokens", 76, 4), many("Poison", 10, 60))["best"], ["Tokens", 76, 80])
check("kinds that do equally well are neither", kinds(many("Lucky", 10, 0), many("Tokens", 10, 0)), {})
check("nor is a kind the best when it is below the usual rate", kinds(many("Mill", 1, 9), many("Poison", 20, 80), *(many(f"Kind {i}", 9, 0) for i in range(9))), {})
size = lambda n: len(json.dumps(styled(*((f"Commander {i}", f"Kind {i % 21}", ("counted", "given up", "playing")[i % 3], "first") for i in range(n)))))  # noqa: E731
check("600 decks still fit in a few lines", size(600) < 300, True)
styled(*few)
(shift.STYLES / "games.jsonl").write_text(f'{{"id": "1", "at": "{today}T01:00:00"}}\n{{"id": "2", "at": "2000-01-01T01:00:00"}}\n')
fresh = shift.january({"days": [{"day": "2000-01-01", "games": 9}, {"day": today, "games": 3}]})
check("the day's games, by kind", fresh["today"], [today, 3, 1, 5])
shift.lesson_games = lambda day: None
without = shift.january({})
check("without GitHub the playstyles and the lab's own games are still there", (list(without), without["today"]), (["styles", "today"], [today, 0, 1, None]))
with contextlib.redirect_stderr(io.StringIO()):
    (shift.STYLES / "results.json").write_text('{"decks": {"x": {"status": "counted"}}}')
    shift.lesson_games = lambda day: ({"run": "groups", "g": 7, "of": 3600}, 5)
    check("results it can't read cost only the playstyles", list(shift.january({})), ["lessons", "today"])
    (shift.STYLES / "results.json").unlink()
    shift.lesson_games = lambda day: sys.exit("git show failed")
    shift.lesson_games.__name__ = "lesson_games"
    check("a git command that fails costs only the lessons", list(shift.january({})), ["styles", "today"])
shift.lesson_games = lambda day: None
shift.RANKINGS, shift.PUBLISHED = tmp / "ranks.json", tmp / "mark" / "published.json"
check("nothing to publish before the first report", shift.feeds_due(), False)
full = {**ranks, "decks": [], "days": [{"day": f"2026-12-{d}", "star": d, "given_up": 2, "games": 3, "usage": {}} for d in range(10, 20)]}
shift.RANKINGS.write_text(json.dumps(full))
check("a new container's first check publishes", shift.feeds_due(), True)
shift.feeds(str(tmp / "feeds"))
check("the page gets the rankings whole", json.loads((tmp / "feeds" / "page.json").read_text()), full)
fed = json.loads((tmp / "feeds" / "widget.json").read_text())
check("the widget gets the counts and the last 7 days", (fed["totals"]["c"], len(fed["days"]), fed["days"][-1]), (1, 7, ["2026-12-19", 19, 2, 3]))
check("then nothing is due until a chunk ends", shift.feeds_due(), False)
shift.RANKINGS.write_text(json.dumps({**full, "games": 29}))
check("a chunk makes it due", shift.feeds_due(), True)
shift.RANKINGS.write_text('{"games": 3')
check("half a file isn't published", shift.feeds_due(), False)
shift.RANKINGS.write_text(json.dumps({**full, "games": 49}))
was = shift.fetch, shift.mine, shift.local
shift.fetch, shift.mine, shift.local = lambda: None, lambda: True, lambda: {"until": 0}
said = []
for _ in range(2):  # before the feeds are written, and after
    with contextlib.redirect_stdout(io.StringIO()) as out:
        shift.status()
    said.append(out.getvalue().startswith("PUBLISH"))
    shift.feeds(str(tmp / "feeds"))
check("status says PUBLISH until the feeds are written", said, [True, False])
shift.fetch, shift.mine, shift.local = was
big = [{"day": "x" * 9000, "star": 1, "given_up": 1, "games": 1}] * 2
shift.RANKINGS.write_text(json.dumps({**full, "days": big}))
try:
    shift.feeds(str(tmp / "feeds"))
    why = ""
except SystemExit as e:
    why = str(e)
check("a widget too big says so, and leaves the page alone to publish", ("too big" in why, sorted(f.name for f in (tmp / "feeds").iterdir())), (True, ["page.json"]))
shift.RANKINGS, shift.PUBLISHED = real
shift.lesson_games, shift.STYLES, budget.started = real_lessons, real_styles, started
check("the widget counts every commander", got["totals"], {"c": 1, "v": 1, "p": 2, "w": 1, "g": 50})
check("and lists them, up to 40 of a kind", (len(got["commanders"]), sum(r["s"] == "g" for r in got["commanders"])), (45, 40))
check("89.9% doesn't read as passed, and the score, the games left and two Krenkos are told apart", got["commanders"][:5], [
    {"n": "Krenko, Mob Boss of the Goblin", "s": "c", "p": 99, "g": 20, "r": 1510}, {"n": "Ghalta", "s": "v", "p": 93, "g": 20},
    {"n": "Krenko, Tin Street Kingpin", "s": "p", "p": 89, "g": 20, "m": 12},
    {"n": "Close", "s": "g", "p": 89, "g": 400}, {"n": "Far, the Off", "s": "p", "p": 55, "g": 20}])
check("one without games comes last", got["commanders"][-1]["s"], "w")
check("older rankings give no confidence, and no error", [shift.confidence(x) for x in ({"decks": []}, {"decks": [], "north_star": {"rows": [{"chance": 1}]}})], [{}, {}])


# Who plays next. Minutes: until the shift ends, since results were last pushed, since "done".
for what, left, quiet, done, want in [
    ("a shift in full swing", 250, 30, None, "BUSY"),
    ("a shift that crashed", 250, 76, None, "FREE"),
    ("a shift about to end", 40, 10, None, "HANDOVER"),
    ("a shift finishing its last games", -5, 10, None, "HANDOVER"),
    ("a shift that crashed near its end", 40, 76, None, "FREE"),
    ("a shift that ended", -5, 4.98, 5, "FREE"),
    ("a shift that stopped early", 170, 4.98, 5, "FREE"),
    ("someone else's batch after a shift", -530, 10, None, "BUSY"),
    ("nothing for a day", -1430, 1400, 1430, "FREE"),
]:
    now = 1e9
    claim = {"until": now + 60 * left, "done": now - 60 * done if done else None}
    check(f"shift: {what}", shift.state(claim, now - 60 * quiet, now).split(":")[0], want)
check("shift: a batch from before there were claims", shift.state(None, 1e9 - 600, 1e9)[:4], "BUSY")
check("shift: nothing ever played", shift.state(None, 0, 1e9), "FREE")


# Real repositories: two sessions on one branch, one of them in the kind of clone a cloud container has.
def run(*cmd, cwd):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


def git(*args, cwd):
    r = run("git", "-c", "protocol.file.allow=always", *args, cwd=cwd)
    if r.returncode:
        raise SystemExit(f"git {args}: {r.stderr}")
    return r.stdout


def sh(cmd, cwd):
    r = run(sys.executable, "pipeline/shift.py", *cmd.split(), cwd=cwd)
    return (r.stdout + r.stderr).strip().splitlines()[-1].split(":")[0] if r.stdout + r.stderr else ""


os.environ.update(SHIFT_PAUSE="0", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
repo = Path(__file__).resolve().parent.parent
git("init", "-q", "--bare", "-b", "main", "o.git", cwd=tmp)
a, b = tmp / "a", tmp / "b"
git("clone", "-q", str(tmp / "o.git"), "a", cwd=tmp)
for d in ("pipeline", "sim", "data/sims/explore", "data/sims/notes"):
    (a / d).mkdir(parents=True)
for f in ("pipeline/shift.py", "pipeline/merge_history.py", ".gitattributes"):
    shutil.copy(repo / f, a / f)
(a / ".gitignore").write_text("data/cache\n__pycache__\n")
(a / "sim" / "rules.txt").write_text("1\n")
history = {"decks": {"x": {"stage": "trial"}}, "attempts": [], "events": [{"date": "1", "slug": "x", "event": "built"}]}
(a / "data/sims/explore/history.json").write_text(json.dumps(history, indent=1))
(a / "data/sims/games.jsonl").write_text('{"id": "0"}\n')
(a / "data/sims/rankings.json").write_text("old\n")
git("add", "-A", cwd=a)
os.environ["GIT_COMMITTER_DATE"] = "@1700000000 +0000"  # long ago: the lab is quiet
git("commit", "-qm", "start", cwd=a)
del os.environ["GIT_COMMITTER_DATE"]
git("push", "-q", "origin", "HEAD:main", "HEAD:sims/daily", cwd=a)
(a / "sim" / "rules.txt").write_text("2\n")  # main moves on, so taking a shift has something to merge
git("commit", "-qam", "main moves on", cwd=a)
git("push", "-q", "origin", "HEAD:main", cwd=a)
git("clone", "-q", "--depth", "1", "--single-branch", f"file://{tmp / 'o.git'}", "b", cwd=tmp)

check("a quiet lab is free, seen from a shallow clone of main", sh("check", b), "FREE")
check("take", sh("take", b), "TAKEN")
check("main is merged in", (b / "sim/rules.txt").read_text(), "2\n")
check("the other session sees it", sh("check", a), "BUSY")
check("and can't take it", sh("take", a), "LOST")


def play(side: Path, name: str, stage: str):
    """What a run leaves: a game, a report, and explore history."""
    with open(side / "data/sims/games.jsonl", "a") as f:
        f.write(json.dumps({"id": name}) + "\n")
    (side / "data/sims/rankings.json").write_text(f"{name}\n")
    h = json.loads((side / "data/sims/explore/history.json").read_text())
    h["decks"] |= {name: {"stage": "trial"}, "x": {"stage": stage, name: 1}}
    h["events"].append({"date": "2", "slug": name, "event": "built"})
    (side / "data/sims/explore/history.json").write_text(json.dumps(h, indent=1))
    git("add", "-A", cwd=side)
    git("commit", "-qm", name, cwd=side)


git("checkout", "-q", "-B", "sims/daily", "origin/sims/daily", cwd=a)
play(a, "a", "field")
play(b, "b", "retired")
sync = lambda x: run(sys.executable, "pipeline/shift.py", "sync", "games", cwd=x).returncode  # noqa: E731
check("two runs push", [sync(x) for x in (a, b)], [0, 0])
git("fetch", "-q", cwd=a)
show = lambda f: git("show", f"origin/sims/daily:data/sims/{f}", cwd=a)  # noqa: E731
check("both runs' games are kept", sorted(json.loads(x)["id"] for x in show("games.jsonl").split("\n") if x), ["0", "a", "b"])
h = json.loads(show("explore/history.json"))
check("both runs' new commanders are kept", (sorted(h["decks"]), [e["slug"] for e in h["events"]]), (["a", "b", "x"], ["x", "b", "a"]))
check("a build both runs moved keeps its furthest stage", h["decks"]["x"], {"stage": "retired", "a": 1, "b": 1})
# Cut off in the middle of a merge, with games logged since: nothing is lost.
play(a, "a2", "field")
play(b, "b2", "retired")
sync(a)
git("fetch", "-q", "origin", "+refs/heads/sims/daily:refs/remotes/origin/sims/daily", cwd=b)
run("git", "merge", "--no-commit", "origin/sims/daily", cwd=b)
with open(b / "data/sims/games.jsonl", "a") as f:
    f.write('{"id": "b3"}\n')
check("a cut-off merge is finished", (b / ".git/MERGE_HEAD").exists() and sync(b), 0)
git("fetch", "-q", cwd=a)
ids = sorted(re.findall(r'"id": "(\w+)"', show("games.jsonl")))
check("with every game", ids, ["0", "a", "a2", "b", "b2", "b3"])
git("remote", "set-url", "origin", str(tmp / "gone.git"), cwd=b)
check("no network: a push fails without an error", sync(b), 1)
git("remote", "set-url", "origin", f"file://{tmp / 'o.git'}", cwd=b)
check("the shift ends", sh("end", b), "Shift ended; everything is pushed.")
check("and the next one can start at once", sh("check", a), "FREE")
check("take after a shift", sh("take", a), "TAKEN")
local = a / "data/cache/sim/shift.json"
local.write_text(json.dumps({**json.loads(local.read_text()), "id": "stale"}))
with open(a / "data/sims/games.jsonl", "a") as f:
    f.write('{"id": "a4"}\n')
check("a shift that lost its claim stops", sh("status", a), "LOST")
git("fetch", "-q", cwd=a)
check("and its games are pushed, with the new claim kept", ("a4" in show("games.jsonl"), json.loads(show("shift.json"))["id"] != "stale"), (True, True))
# How far the lesson tests are, for the widget: counts from their own branch.
root, shift.ROOT = shift.ROOT, a
check("no lesson run is written down yet", shift.lesson_games("2027-01-02"), ({"g": 0, "of": 0}, 0))
git("checkout", "-q", "-B", "sims/lessons", "origin/main", cwd=a)
for name, stage, games in (("first-groups", "groups", ["2027-01-01"] * 3), ("first-single", "single", ["2027-01-01", "2027-01-02", "2027-01-02"])):
    folder = a / "data/sims/lessons" / name
    for i, day in enumerate(games):
        batch = folder / f"b{i % 2}"
        batch.mkdir(parents=True, exist_ok=True)
        with open(batch / "games.jsonl", "a") as f:
            f.write(json.dumps({"id": str(i), "winner": 1, "at": f"{day}T0{i}:00:00"}) + "\n")
    (folder / "run.json").write_text(json.dumps({"name": name, "number": 1, "stage": stage, "games": 30, "commanders": [{}] * 10}))
(folder / "b0" / "dropped.json").write_text('{"Someone": "no deck"}')
git("add", "-A", cwd=a)
git("commit", "-qm", "lessons", cwd=a)
git("push", "-q", "origin", "HEAD:sims/lessons", cwd=a)
check("the newest run's games, without those of a commander that dropped out, and the day's", shift.lesson_games("2027-01-02"), ({"run": "single", "g": 3, "of": 540}, 2))
check("a day counts both runs", shift.lesson_games("2027-01-01")[1], 4)
for i in range(3):
    (folder / f"b{i}").mkdir(exist_ok=True)
    (folder / f"b{i}" / "done.json").write_text("{}")
git("add", "-A", cwd=a)
git("commit", "-qm", "all batches are done", cwd=a)
git("push", "-q", "origin", "HEAD:sims/lessons", cwd=a)
check("a run that is done reads as done, with the games it really played", shift.lesson_games("2027-01-02")[0], {"run": "single", "g": 3, "of": 3})
git("remote", "set-url", "origin", str(tmp / "gone.git"), cwd=a)
check("no network: no count, and no error", shift.lesson_games("2027-01-02"), None)
real_run = shift.subprocess.run
shift.subprocess.run = lambda cmd, **k: real_run(["sleep", "5"], **{**k, "timeout": k["timeout"] and 0.1})
check("GitHub that never answers isn't waited for", shift.lesson_games("2027-01-02"), None)
shift.subprocess.run, shift.ROOT = real_run, root
shutil.rmtree(tmp, ignore_errors=True)

print("\n".join(["lab_check FAILED:"] + fails) if fails else "lab_check: all passed")
sys.exit(bool(fails))
