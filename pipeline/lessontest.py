#!/usr/bin/env python3
"""Lesson tests for the sim lab: from proposed lessons to a tested lesson PR, by the conditions in sim/LESSONS.md.

  python3 pipeline/lessontest.py next                    what to do now: nothing, write one down, run it, or report it
  python3 pipeline/lessontest.py write --lesson "..." [--lesson "..."] --source "notes/2026-12-24.md #1, #2"
                                                         write a test down (data/sims/ab/NAME/lesson.json); play nothing
  python3 pipeline/lessontest.py run NAME [--hours H]    build both sides, then play: 150 pairs, stop if not ahead, then 300
  python3 pipeline/lessontest.py stop                    end a running test and its games (before a shift ends)
  python3 pipeline/lessontest.py note NAME [--merged URL | --stuck WHY]   put the result under "## Lesson tests" in today's note
  python3 pipeline/lessontest.py pr NAME                 prepare the lesson PR's branch in a worktree (pushes nothing)
  python3 pipeline/lessontest.py check NAME [--pr N]     the conditions for a lesson PR to merge itself, one by one

A test rebuilds each of its commanders twice with the builder at one commit (openbuild.py, like the lab's new commanders):
once with the shared lessons as they are (side A) and once with the tested lessons added (side B). Nothing else differs, and
neither build reads or writes data/plans, data/decks or the card-rating cache. ab.py plays them; the games stay out of the ratings.

One test, then the owner looks: no more than ALLOWED tests may ever be written down. Nor may one be written down before the check
on identical decks has ended fair, or while Commander Spellbook can't be reached (every build needs its combo check).

Sharing the machine: a test plays on half the cores (cores()) while the ordinary games play on the other half, one test at a
time. Its 12 builds ask Claude through the CLI like every lab build (never the API), are logged
by usage.py, and wait for the next day when the 14% guardrail has paused new builds.

A name that starts with "dry-" is a dry run: any number of decks and games, and never a verdict, a note line or a PR.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import ab
import sim

ROOT = sim.ROOT
SPEC, RESULT, GATE, STUCK = "lesson.json", "result.json", "gate.json", "stuck.txt"
FIRST, GAMES, DECKS, PASS = ab.GAMES // 2, ab.GAMES, ab.DECKS, ab.PASS
SAME_SEED, TIMEOUT = True, 900   # as the check on identical decks (twins-1) was played: its noise is the bar's
EXTRA = 0.1                      # share of pairs that may be replaced because Forge failed, before the test stops for a look
LONGEST = 300                    # characters in a shared lesson (plan.add_shared_lesson)
ALLOWED = 0                      # lesson tests that may ever be written down. The owner, Dec 24: one, then a look at its result. On hold at 0
                                 # until the big study of the Dec 25 losses is in, so the one test gets its lessons: then back to 1.
                                 # Raising it is a person's decision, in a PR to main: `write` refuses a builder that isn't main's
TRIES = 4                        # times one build may fail before the test stops for a look: each asks Claude for a whole deck
TWINS, TWINS_BRANCH = "twins-1", "sims/ab-twins"
BRANCH = "sims/daily"
SHARED = "data/lessons/_all.json"
PID = sim.CACHE / "lessontest" / "run.pid"
BUILDER = ["pipeline", SHARED]   # what a build is made by: both must be as they were at the test's commit


def cores() -> int:
    return max(1, sim.default_parallel() // 2)


def utc(fmt: str = "%Y-%m-%d") -> str:
    return time.strftime(fmt, time.gmtime())


def git(*args: str, cwd: Path | None = None) -> tuple[int, str]:
    r = subprocess.run(["git", *args], cwd=cwd or ROOT, capture_output=True, text=True)
    return r.returncode, r.stdout.strip()


def folder(name: str) -> Path:
    return ab.AB / name


def read(name: str, file: str) -> dict | None:
    p = folder(name) / file
    return json.loads(p.read_text()) if p.exists() else None


def write_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
    os.replace(tmp, path)


def tests() -> list[dict]:
    """Every lesson test written down, oldest first. Dry runs are left out."""
    found = [json.loads(p.read_text()) for p in ab.AB.glob(f"*/{SPEC}")] if ab.AB.exists() else []
    return sorted((t for t in found if not t.get("dry")), key=lambda t: t["written"])


def words(s: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s.lower()).split())


# ---------- writing a test down ----------

def problems(lessons: list[str], shared: list[str], earlier: list[dict]) -> list[str]:
    """Why these lessons can't be tested as they are. `earlier`: the tests so far, each with its result if it has one."""
    out = []
    if not lessons:
        out.append("no lessons given")
    for x in lessons:
        if x != x.strip() or not x or len(x) > LONGEST or "\n" in x:
            out.append(f"a lesson is one line of at most {LONGEST} characters: {x[:60]!r}")
        if words(x) in {words(s) for s in shared}:
            out.append(f"already a shared lesson: {x[:60]!r}")
        for t in earlier:
            if words(x) in {words(s) for s in t["lessons"]}:
                out.append(f"already tested in {t['name']} ({(t.get('result') or {}).get('verdict', 'still playing')}): {x[:60]!r}. "
                           "Testing a lesson again waits for the owner (sim/LESSONS.md)")
    if len({words(x) for x in lessons}) < len(lessons):
        out.append("a lesson is given twice")
    return out


def spellbook_down() -> str | None:
    """Why no build can get its combo check now, or None. Asked before Claude is, and before the ordinary games give up cores."""
    import spellbook
    return "Commander Spellbook can't be reached for the combo check" if spellbook.find(["Krenko, Mob Boss"], ["Sol Ring"]) is None else None


def on_branch() -> list[str]:
    """Every lesson test ever written down on sims/daily, oldest first, also one whose folder is gone. Raises if it can't be read."""
    code, _ = git("fetch", "-q", "origin", f"+refs/heads/{BRANCH}:refs/remotes/origin/{BRANCH}")
    wrong, out = git("log", "--reverse", "--format=", "--name-only", "--no-renames", "--diff-filter=A", f"origin/{BRANCH}", "--", f"data/sims/ab/*/{SPEC}")
    if code or wrong:
        raise OSError(f"{BRANCH} couldn't be read")
    return [n for n in dict.fromkeys(Path(x).parent.name for x in out.splitlines() if x) if not n.startswith("dry-")]


def allowed(name: str) -> bool:
    """Whether this test is one of the first ALLOWED: if two shifts ever write one each, only the first plays."""
    first_ones = on_branch()[:ALLOWED]
    return name in first_ones or len(first_ones) < ALLOWED


def not_yet(name: str | None = None) -> str | None:
    """Why no test may be written down now, or None. name: the test being written, which doesn't count against itself."""
    try:
        done = [n for n in dict.fromkeys([*on_branch(), *(t["name"] for t in tests())]) if n != name]
    except OSError as e:
        return str(e)
    if not ALLOWED:
        return "lesson tests are on hold (ALLOWED in pipeline/lessontest.py says until when)"
    if len(done) >= ALLOWED:
        return (f"the owner allowed {ALLOWED} lesson test{'s' if ALLOWED > 1 else ''}, and {done[-1]} is written down already. The next one waits "
                "until they have seen the result and raised ALLOWED in pipeline/lessontest.py, by a PR to main")
    fair, why = twins()
    return f"no test before the check on identical decks has ended fair ({why})" if not fair else spellbook_down()


def pick(name: str, built: list[str], n: int = DECKS) -> list[str]:
    """The test's commanders when none are named: drawn from those the lab has already built under the current limits, by
    the test's name alone, so nobody chooses decks the lessons suit."""
    built = sorted(set(built))
    if len(built) < n:
        raise SystemExit(f"Only {len(built)} commanders built under the current limits: a test needs {n}. Name them with --commanders.")
    return sorted(random.Random(f"lesson-{name}").sample(built, n))


def built_commanders() -> list[str]:
    import openbuild
    h = json.loads(sim.EXPLORE_HISTORY.read_text()) if sim.EXPLORE_HISTORY.exists() else {"decks": {}}
    return [v["commander"] for v in h["decks"].values()
            if v.get("rule") == openbuild.RULE and v.get("kind") == "ours" and v.get("stage") != "archived" and not v.get("combos")]


def main_commit() -> str:
    """The commit of main this checkout's builder is from. A test is built from one commit of main, so the builder here
    must be exactly main's."""
    git("fetch", "-q", "origin", "+refs/heads/main:refs/remotes/origin/main")
    code, sha = git("rev-parse", "origin/main")
    if code:
        raise SystemExit("Can't read origin/main")
    if changed := builder_changed(sha):
        raise SystemExit(f"The builder here isn't main's ({', '.join(changed[:5])}): a test is built from a commit of main. "
                         "Run it in a shift's checkout (sims/daily with main merged in); if main has just moved, the next shift can.")
    return sha


def builder_changed(commit: str) -> list[str]:
    """The builder's files that differ here from that commit."""
    return [x for x in git("diff", "--name-only", commit, "--", *BUILDER)[1].splitlines() if x]


def write(lessons: list[str], source: str, commanders: list[str], name: str | None, again: bool, games: int | None):
    if again and not name:  # the open test, whatever day it was first written down
        name = next((t["name"] for t in tests() if not read(t["name"], RESULT)), None)
    name = name or f"lessons-{utc()}"
    dry = name.startswith("dry-")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name):
        raise SystemExit("A test's name is lowercase letters, digits and dashes")
    out = folder(name)
    if (out / "games.jsonl").exists() or (out / "test.json").exists():
        raise SystemExit(f"{name} has started playing: what it tests can't change any more")
    if (out / SPEC).exists() and not again:
        raise SystemExit(f"{name} is already written down. --again writes it anew (only before its first game).")
    earlier = [{**t, "result": read(t["name"], RESULT)} for t in tests() if t["name"] != name]
    shared = json.loads((ROOT / SHARED).read_text())["lessons"]
    if bad := problems(lessons, shared, [] if dry else earlier):
        raise SystemExit("Can't write this test down:\n- " + "\n- ".join(bad))
    if not dry:
        if open_ := [t["name"] for t in earlier if not t["result"]]:
            raise SystemExit(f"One test at a time: {open_[0]} isn't finished")
        if games:
            raise SystemExit("--games is for dry runs: a real test is 150 pairs, then 300")
        if why := not_yet(name):
            raise SystemExit(f"No test may be written down now: {why}")
    commanders = [c.strip() for c in commanders if c.strip()]
    picked = "named" if commanders else "drawn by the test's name from the commanders the lab has built"
    commanders = commanders or pick(name, built_commanders())
    if len(set(commanders)) != len(commanders) or (len(commanders) < DECKS and not dry):
        raise SystemExit(f"A test needs at least {DECKS} different commanders")
    commit = main_commit()  # may refuse, so before anything is cleared
    if again:
        shutil.rmtree(out / "builds", ignore_errors=True)
        (out / STUCK).unlink(missing_ok=True)
    spec = {"name": name, "written": utc("%Y-%m-%dT%H:%M:%SZ"), "commit": commit, "lessons": lessons, "source": source,
            "commanders": commanders, "picked": picked, "first": (games or GAMES) // 2 if dry else FIRST, "games": games or GAMES,
            "pass": PASS, "same_seed": SAME_SEED, "timeout": TIMEOUT, **({"dry": True} if dry else {})}
    write_json(out / SPEC, spec)
    print(f"Written down: {out.relative_to(ROOT) / SPEC}\n- " + "\n- ".join(lessons) + f"\nOn: {', '.join(commanders)} ({picked}).")
    if not dry:
        print(f'Now push it, before any game: python3 pipeline/shift.py sync "Lesson test {name}: written down"\n'
              f"Then: python3 pipeline/lessontest.py run {name}")


def written_down(name: str) -> str | None:
    """None when the test's file is on sims/daily exactly as it is here; else what is wrong."""
    path = f"data/sims/ab/{name}/{SPEC}"
    git("fetch", "-q", "origin", f"+refs/heads/{BRANCH}:refs/remotes/origin/{BRANCH}")
    code, text = git("show", f"origin/{BRANCH}:{path}")
    if code:
        return f"{path} isn't on {BRANCH} yet"
    return None if text == (ROOT / path).read_text().strip() else f"{path} here differs from the one on {BRANCH}"


# ---------- building both sides ----------

def slug(commander: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", commander.lower()).strip("-")


def build_side(cb, commander: str, lessons: list[str], out: Path, stem: str, log=print, dry: bool = False) -> Path:
    """One build of this commander with exactly these shared lessons, written as a list Forge plays. The plan and the card
    ratings are made anew in a folder of their own, so the saved ones are neither used nor changed."""
    import cardfit
    import openbuild
    import plan as plans

    own = sim.CACHE / "lessontest" / out.parent.name / stem
    shutil.rmtree(own, ignore_errors=True)
    (own / "plans").mkdir(parents=True)
    (own / "lessons.json").write_text(json.dumps({"lessons": lessons}, ensure_ascii=False))
    keep = plans.PLANS, plans.SHARED, cardfit.DIR
    plans.PLANS, plans.SHARED, cardfit.DIR = own / "plans", own / "lessons.json", own / "cardfit"
    try:
        deck = openbuild.build(cb, commander, sim.forge_names(), sim.precon_cards(), log)
        gp = plans.load(deck["commander"]["name"])
    finally:
        plans.PLANS, plans.SHARED, cardfit.DIR = keep
    if not deck.get("valid"):
        raise SystemExit(f"STUCK: {commander} didn't make a valid deck ({'; '.join(deck.get('errors') or [])}). No game was played: "
                         "write the test down again with other commanders (write --again --commanders ...).")
    if deck.get("combos") is None and not dry:  # unchecked, one side could hold a combo the other lacks
        raise RuntimeError("Commander Spellbook couldn't be reached for the combo check")
    if deck.get("combos"):  # outside the precons' limits (openbuild.py), and the other side may hold none
        raise SystemExit(f"STUCK: the build of {commander} still holds a two-card combo. No game was played: write the test down "
                         "again with other commanders (write --again --commanders ...).")
    if (gp or {}).get("lessons"):
        raise SystemExit(f"STUCK: the plan for {commander} holds lessons of its own: the sides must differ by the shared ones only")
    cmds = deck["commander"]["name"].split(" + ")
    main = [(int(c.get("qty") or 1), c["name"]) for c in deck["cards"] if c.get("role") != "commander" and c["name"] not in cmds]
    d = ab.check_deck({"source": f"dck:{stem}", "commanders": cmds, "main": main})
    lines = ["[metadata]", f"Name={stem}", "[Commander]", *[f"1 {sim.forge_name(c)}" for c in cmds], "[Main]",
             *[f"{q} {sim.forge_name(n)}" for q, n in main]]
    write_json(out / f"{stem}.json", {"commander": deck["commander"]["name"], "id": d["id"], "lessons": len(lessons),
                                      "combos": deck.get("combos"), "price": deck.get("price"), "plan": gp,
                                      "cards": [{"name": n, "qty": q} for q, n in main]})
    tmp = out / f"{stem}.dck.tmp"
    tmp.write_text("\n".join(lines) + "\n")
    os.replace(tmp, out / f"{stem}.dck")  # the list last: a build that has one is whole
    return out / f"{stem}.dck"


def sides(spec: dict) -> list[tuple[str, str, Path]]:
    """(commander, side, list) for every build of the test: side a without the lessons, b with them."""
    out = folder(spec["name"]) / "builds"
    return [(c, s, out / f"{slug(c)}-{'base' if s == 'a' else 'lessons'}.dck") for c in spec["commanders"] for s in "ab"]


def build(spec: dict, log=print) -> str | None:
    """Build what is missing. None when every list is there; else why the builds wait."""
    todo = [x for x in sides(spec) if not x[2].exists()]
    if not todo:
        return None
    if changed := builder_changed(spec["commit"]):
        raise SystemExit(f"STUCK: the builder has changed since {spec['name']} was written down ({', '.join(changed[:5])}), and both "
                         "sides must be built from one commit. No game was played: write it down again (write --again, with the same lessons), push, and run.")
    if not spec.get("dry") and (why := spellbook_down()):
        return f"{why}: run again later"
    import cardbase
    import usage
    base = json.loads(subprocess.run(["git", "show", f"{spec['commit']}:{SHARED}"], cwd=ROOT, capture_output=True, text=True, check=True).stdout)["lessons"]
    cb = None
    for commander, side, path in todo:
        if why := usage.paused():
            return f"new builds are paused until tomorrow: {why}"
        cb = cb or cardbase.load()
        log(f"lessontest: building {commander}, {'with' if side == 'b' else 'without'} the lessons", flush=True)
        try:
            build_side(cb, commander, [*base, *spec["lessons"]] if side == "b" else base, path.parent, path.stem,
                       log=lambda *a, **k: log(*a, flush=True), dry=bool(spec.get("dry")))
        except RuntimeError as e:  # Claude couldn't be reached or answered too little: a usage limit, most likely
            tries = read(spec["name"], "builds/tries.json") or {}
            # No plan at all is mostly an outage or a usage limit, and sometimes a plan that didn't work: it counts a third
            tries[path.stem] = round(tries.get(path.stem, 0) + (1 / 3 if "Claude couldn't be reached" in str(e) else 1), 2)
            write_json(path.parent / "tries.json", tries)
            if tries[path.stem] >= TRIES - 0.1:
                raise SystemExit(f"STUCK: {commander} still couldn't be built after several tries ({e}), and each asks Claude "
                                 "again. No game was played. It waits for the owner.") from None
            return f"{commander} couldn't be built now ({e}): run again later"
        except Exception as e:  # noqa: BLE001  (a name no card has, most likely)
            raise SystemExit(f"STUCK: {commander} can't be built ({type(e).__name__}: {e}). No game was played: write the test down "
                             f"again with other commanders (write --again --name {spec['name']} --commanders ...).") from None
    return None


# ---------- playing and judging ----------

def pairs_done(gs: list[dict]) -> list[int]:
    """The blocks whose two games both finished, in order."""
    seen: dict[int, set] = {}
    for g in gs:
        seen.setdefault(g["block"], set()).add(g["side"])
    return sorted(b for b, s in seen.items() if s == {"a", "b"})


def first(gs: list[dict], n: int) -> dict | None:
    """The result at the first n finished pairs, or None before there are n. Games after them change nothing."""
    blocks = pairs_done(gs)
    if len(blocks) < n:
        return None
    keep = set(blocks[:n])
    return ab.tally([g for g in gs if g["block"] in keep])


def short(t: dict) -> dict:
    return {k: round(v, 2) if isinstance(v, float) else v for k, v in t.items() if k in ("n", "a", "b", "gap", "se")}


def judge(spec: dict, gs: list[dict], decks: int, gate: dict | None = None) -> dict | None:
    """The test's result, or None while it still plays. Not ahead at half: failed there. Else the gap at the full count.
    gate: the result at half as it was written down then. A game Forge failed on can finish in a later run, and that must
    not move the half-way result afterwards."""
    half = gate or first(gs, spec["first"])
    if not half:
        return None
    if half["gap"] <= 0:
        return {"verdict": "failed", "why": f"not ahead at {spec['first']} pairs", "at_half": short(half), **short(half)}
    full = first(gs, spec["games"])
    if not full:
        return None
    ok = full["gap"] >= spec["pass"] and decks >= DECKS
    return {"verdict": "passed" if ok else "failed", "at_half": short(half), **short(full),
            "why": f"{full['gap']:+.1f} points, the bar is +{spec['pass']:g}" + ("" if decks >= DECKS else f", on fewer than {DECKS} decks")}


def play_to(spec: dict, n: int, parallel: int, deadline: float | None) -> bool:
    """Play until n pairs have finished. Pairs Forge failed on are replaced by the next ones, up to EXTRA. False: out of time."""
    name, target = spec["name"], n
    a = ",".join(str(p) for _, s, p in sides(spec) if s == "a")
    b = ",".join(str(p) for _, s, p in sides(spec) if s == "b")
    while True:
        done = len(pairs_done(ab.games(name)))
        if done >= n:
            return True
        hours = (deadline - time.time()) / 3600 if deadline else None
        if hours is not None and hours < 0.1:
            return False
        if target > n * (1 + EXTRA):
            raise SystemExit(f"STUCK: Forge failed on more than {EXTRA:.0%} of {name}'s pairs (data/sims/ab/{name}/errors.jsonl). "
                             "Say so in the note; it waits for the owner.")
        try:
            ab.run(name, a.split(","), b.split(","), target, spec["same_seed"], parallel, hours, spec["timeout"])
        except SystemExit as e:  # Forge or our AI rules changed under it, most likely: a test never mixes two
            if "already being played" in str(e):
                raise
            raise SystemExit(f"STUCK: {e}\nThe test stays as it is and waits for the owner.") from None
        tried = {g["id"] for g in ab.games(name)} | {g["id"] for g in ab.games(name, "errors.jsonl")}
        if all(f"{name}-{i:04d}-{s}" in tried for i in range(target) for s in "ab"):  # all played or failed: add what is missing
            target += n - len(pairs_done(ab.games(name)))


def run(name: str, parallel: int | None, hours: float | None):
    spec = read(name, SPEC)
    if not spec:
        raise SystemExit(f"No test {name}: write it down first")
    if done := read(name, RESULT):
        print(says(spec, done))
        return
    if not spec.get("dry") and (why := written_down(name)):
        raise SystemExit(f"Not playing: {why}. A test is written down and pushed before its first game:\n"
                         f'python3 pipeline/shift.py sync "Lesson test {name}: written down"')
    try:
        late = not spec.get("dry") and not allowed(name)
    except OSError as e:
        raise SystemExit(f"Not playing: {e}. Run it again later.") from None
    if late:
        raise SystemExit(f"Not playing: the owner allowed {ALLOWED}, and {name} came after. It waits for them.")
    PID.parent.mkdir(parents=True, exist_ok=True)
    lock = open(PID.with_suffix(".lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)  # held until this process ends
    except OSError:
        raise SystemExit("A lesson test is already running here: leave it") from None
    try:
        os.setsid()  # a group of its own, so `stop` ends the games with it
    except OSError:
        pass
    PID.write_text(str(os.getpid()))
    try:
        (folder(name) / STUCK).unlink(missing_ok=True)
        _run(name, spec, parallel, hours, lock)
    except SystemExit as e:
        if str(e).startswith("STUCK:"):
            (folder(name) / STUCK).write_text(str(e) + "\n")
        raise


def _run(name: str, spec: dict, parallel: int | None, hours: float | None, lock):
    os.environ.pop("ANTHROPIC_API_KEY", None)  # the lab never spends API credits
    os.environ.update(TRANSMUTE_NO_API="1", TRANSMUTE_USAGE="lab")
    deadline = time.time() + hours * 3600 if hours else None
    if why := build(spec):
        print(f"WAIT: {why}")
        return
    out, parallel = folder(name), parallel or cores()
    for n in (spec["first"], spec["games"]):
        if not play_to(spec, n, parallel, deadline):
            print(f"PLAYING: out of time at {len(pairs_done(ab.games(name)))} of {spec['games']} pairs. Run it again next shift.")
            return
        gs, decks = ab.games(name), len({tuple(x) for x in read(name, "test.json")["decks"]})
        if not (out / GATE).exists():  # only ever at the first stage: the second starts after this is written
            write_json(out / GATE, {**short(first(gs, n)), "at": utc("%Y-%m-%dT%H:%M:%SZ")})
            shutil.copy(out / "report.md", out / f"report-{n}.md")
        if result := judge(spec, gs, decks, {k: v for k, v in read(name, GATE).items() if k != "at"}):
            result = {**result, "decks": decks, "finished": utc("%Y-%m-%dT%H:%M:%SZ"), "rules": read(name, "test.json")["rules"],
                      "pairs_played": len(pairs_done(gs)), "forge_failed": len({g["id"] for g in ab.games(name, "errors.jsonl")})}
            write_json(out / RESULT, result)
            print(says(spec, result))
            return


def stop():
    """End a running test and its games, before a shift ends. Finished games are kept; the next run goes on."""
    try:
        pid = int(PID.read_text())
        if os.getpgid(pid) != pid or "lessontest" not in Path(f"/proc/{pid}/cmdline").read_text():
            raise ProcessLookupError
        os.killpg(pid, signal.SIGTERM)
    except (OSError, ValueError):
        print("No lesson test is playing here.")
        return
    for _ in range(30):
        time.sleep(1)
        try:
            os.killpg(pid, 0)
        except OSError:
            break
    else:
        os.killpg(pid, signal.SIGKILL)
    print("The lesson test has stopped. Its finished games are kept.")


def titles(spec: dict) -> str:
    """The lessons in a few words each: their first sentence."""
    return "; ".join(re.split(r"(?<=[.:!?])\s", x)[0].rstrip(".:") for x in spec["lessons"])


def line(spec: dict, r: dict, merged: str | None = None, waits: str = "") -> str:
    """The test's line for the day's note, in the form sim/LESSONS.md gives."""
    games = f"{r['gap']:+.0f} points over {2 * r['n']} games"
    if r["verdict"] != "passed":
        head = f"Failed: {titles(spec)}, {games}"
    elif merged:
        head = f"Merged: {titles(spec)}, {games}"
    else:
        head = f"Passed, waits for the owner's merge: {titles(spec)}, {games}"
    pct = lambda w: f"{w} of {r['n']} ({100 * w / r['n']:.0f}%)"  # noqa: E731
    return (f"**{head}.** Test `{spec['name']}` on {r.get('decks', len(spec['commanders']))} commanders: with the lessons {pct(r['b'])}, "
            f"without {pct(r['a'])}; {r['why']}."
            + (f" {merged}" if merged else f" {waits.rstrip('.')}." if waits and r["verdict"] == "passed" else "")
            + f" Report: `data/sims/ab/{spec['name']}/report.md`.")


def says(spec: dict, r: dict) -> str:
    if spec.get("dry"):
        return f"DRY RUN {spec['name']}: {r['verdict']} ({r['why']}). A dry run proves nothing and is never noted or merged."
    return (f"{r['verdict'].upper()}: {line(spec, r)}\nNow: python3 pipeline/lessontest.py note {spec['name']}"
            + (", then pr and check (sim/LAB.md)" if r["verdict"] == "passed" else ""))


def add_line(text: str, name: str, item: str) -> str:
    """The note with this test's line under "## Lesson tests", in place of its earlier line if it has one."""
    m = re.search(r"^## Lesson tests\n(.*?)(?=^## |\Z)", text, flags=re.M | re.S)
    items = [x.split(". ", 1)[1] for x in re.findall(r"^\d+\. .+$", m.group(1), flags=re.M)] if m else []
    items = [x for x in items if f"`{name}`" not in x] + [item]
    sec = "## Lesson tests\n\n" + "\n".join(f"{i}. {x}" for i, x in enumerate(items, 1)) + "\n"
    if m:
        return text[:m.start()] + sec + ("\n" if m.end() < len(text) else "") + text[m.end():]
    return text.rstrip("\n") + "\n\n" + sec


def noted(name: str) -> bool:
    """Whether a day's note gives this test's result (line() starts it), not only its name."""
    notes = "\n".join(p.read_text() for p in (sim.SIMS / "notes").glob("????-??-??.md"))
    return bool(re.search(rf"^## Lesson tests\n(?:(?!^## ).*\n)*?\d+\. \*\*(?:Merged|Passed|Failed)\b[^\n]*`{re.escape(name)}`", notes, flags=re.M))


def note(name: str, merged: str | None, waits: str, stuck: str = ""):
    spec, r = read(name, SPEC), read(name, RESULT)
    if stuck and spec and not r and not spec.get("dry"):  # in the form the recap email reads
        item = f"**Stuck: {stuck.strip().rstrip('.')}.** Test `{name}` of: {titles(spec)}. It has no result yet."
    elif not spec or not r or spec.get("dry"):
        raise SystemExit(f"{name} has no result to note" + (" (a dry run never has)" if spec and spec.get("dry") else ""))
    else:
        item = line(spec, r, merged, waits)
    path = sim.SIMS / "notes" / f"{utc()}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = path.read_text() if path.exists() else f"# Simulated games: {utc()}\n"
    path.write_text(add_line(text, name, item))
    print(f"{path.relative_to(ROOT)}: {item}")


# ---------- the conditions, and the PR ----------

def twins() -> tuple[bool, str]:
    """Condition 1: the check on identical decks ended under the bar. A pair Forge failed on isn't played again: it counts as going
    the worst way, one more win between the sides, so the check only passes when no outcome of that pair could have failed it."""
    gs, lost = ab.games(TWINS), ab.games(TWINS, "errors.jsonl")
    test = read(TWINS, "test.json")
    if not gs:
        git("fetch", "-q", "origin", f"+refs/heads/{TWINS_BRANCH}:refs/remotes/origin/{TWINS_BRANCH}")
        code, text = git("show", f"origin/{TWINS_BRANCH}:data/sims/ab/{TWINS}/games.jsonl")
        gs = [json.loads(x) for x in text.splitlines() if x.strip()] if not code else []
        code, text = git("show", f"origin/{TWINS_BRANCH}:data/sims/ab/{TWINS}/errors.jsonl")
        lost = [json.loads(x) for x in text.splitlines() if x.strip()] if not code else []
        code, text = git("show", f"origin/{TWINS_BRANCH}:data/sims/ab/{TWINS}/test.json")
        test = json.loads(text) if not code else None
    done = pairs_done(gs)[:GAMES]
    failed = {g["block"] for g in lost} - set(done)
    missing = GAMES - len(done)
    if not test or not done or missing > len(failed):
        return False, f"{TWINS} hasn't finished: {len(done)} of {GAMES} pairs"
    t = first(gs, len(done))
    same = all(x == y for x, y in test["decks"]) and len(test["decks"]) >= DECKS and test.get("same_seed") == SAME_SEED and test.get("timeout") == TIMEOUT
    if not same:
        return False, f"{TWINS} wasn't played as lesson tests are ({DECKS}+ identical decks, same seed, {TIMEOUT} s)"
    gap = 100 * (abs(t["a"] - t["b"]) + missing) / GAMES
    return gap < PASS, (f"{TWINS}: identical decks ended {gap:.1f} points apart at {GAMES} pairs (must be under {PASS:g})"
                        + (f", with the {missing} Forge failed on counted the worst way" if missing else ""))


def new_shared(old: str, lessons: list[str]) -> str:
    """data/lessons/_all.json with the lessons added at the end, word for word, and nothing else changed."""
    cur = json.loads(old)["lessons"]
    if clash := [x for x in lessons if x in cur]:
        raise SystemExit(f"Already in {SHARED}: {clash[0][:60]!r}")
    return json.dumps({**json.loads(old), "lessons": [*cur, *lessons]}, indent=1, ensure_ascii=False) + ("\n" if old.endswith("\n") else "")


def repo_url() -> str:
    m = re.search(r"[:/]([^/:]+/[^/]+?)(\.git)?$", git("remote", "get-url", "origin")[1])
    return f"https://github.com/{m.group(1)}" if m else ""


def pr_note(spec: dict, r: dict, games_commit: str, url: str) -> str:
    at = f"{url}/blob/{games_commit}/data/sims/ab"
    pct = lambda w, n: f"{w} of {n} ({100 * w / n:.0f}%)"  # noqa: E731
    return "\n".join([
        f"# Lessons tested in the sim lab: `{spec['name']}`", "",
        f"Added to `_all.json` by the rule in `sim/LESSONS.md`. Written down {spec['written'][:10]}, finished {r['finished'][:10]}.", "",
        *[f"{i}. {x}" for i, x in enumerate(spec["lessons"], 1)], "",
        f"From: {spec['source']}", "",
        f"- With the lessons: won {pct(r['b'], r['n'])}. Without: {pct(r['a'], r['n'])}. That is {r['gap']:+.1f} points over {2 * r['n']} "
        f"games (the bar is +{spec['pass']:g}), on {r['decks']} commanders, each built twice from {spec['commit'][:7]}: "
        f"{', '.join(spec['commanders'])}.",
        f"- At {r['at_half']['n']} pairs it was {r['at_half']['gap']:+.1f} points ahead, so it played on.",
        f"- Games: [{games_commit[:7]}]({url}/commit/{games_commit}) on `{BRANCH}`, in `data/sims/ab/{spec['name']}/`.",
        f"- Reports: [at {r['n']} pairs]({at}/{spec['name']}/report.md), [at {r['at_half']['n']} pairs]({at}/{spec['name']}/report-{r['at_half']['n']}.md).",
        f"- The check on identical decks: `data/sims/ab/{TWINS}/report.md` on `{TWINS_BRANCH}`.", ""])


def pushed_result(name: str) -> str:
    """The commit on sims/daily that holds this test's result as it is here."""
    git("fetch", "-q", "origin", f"+refs/heads/{BRANCH}:refs/remotes/origin/{BRANCH}")
    path = f"data/sims/ab/{name}/{RESULT}"
    code, text = git("show", f"origin/{BRANCH}:{path}")
    if code or text != (ROOT / path).read_text().strip():
        raise SystemExit(f'The result isn\'t on {BRANCH} yet: python3 pipeline/shift.py sync "Lesson test {name}: result"')
    return git("rev-parse", f"origin/{BRANCH}")[1]


def pr(name: str):
    spec, r = read(name, SPEC), read(name, RESULT)
    if not spec or spec.get("dry") or not r or r["verdict"] != "passed":
        raise SystemExit(f"{name} didn't pass a full test: no PR")
    commit = pushed_result(name)
    git("fetch", "-q", "origin", "+refs/heads/main:refs/remotes/origin/main")
    tree = sim.CACHE / "lessontest" / f"pr-{name}"
    git("worktree", "remove", "--force", str(tree))
    code, _ = git("worktree", "add", "-q", "-B", f"lessons/{name}", str(tree), "origin/main")
    if code:
        raise SystemExit("Couldn't make a worktree for the PR")
    (tree / SHARED).write_text(new_shared((tree / SHARED).read_text(), spec["lessons"]))
    dated = f"data/lessons/{utc()}-{name}.md"
    (tree / dated).write_text(pr_note(spec, r, commit, repo_url()))
    git("add", SHARED, dated, cwd=tree)
    code, _ = git("commit", "-q", "-m", f"Lessons: {len(spec['lessons'])} tested in the sim lab ({name}, {r['gap']:+.0f} points)", cwd=tree)
    if code:
        raise SystemExit("Couldn't commit the PR's branch")
    print(f"The PR's branch lessons/{name} is ready in {tree}: {SHARED} and {dated}, nothing else.\n"
          f"If your prompt lets you open a lesson PR: push it from there, open the PR, then run check {name} --pr <number>.")


def gh(path: str):
    r = subprocess.run(["gh", "api", path], cwd=ROOT, capture_output=True, text=True)
    return json.loads(r.stdout) if r.returncode == 0 else None


def pr_checks(spec: dict, number: int) -> list[tuple[bool, str]]:
    """Conditions 6 and 7, as far as they can be read off the PR."""
    m = re.search(r"github\.com/([^/]+/[^/]+)$", repo_url())
    info = gh(f"repos/{m.group(1)}/pulls/{number}") if m else None
    for _ in range(6):  # GitHub answers null while it works out whether the PR merges cleanly
        if not info or info.get("mergeable") is not None:
            break
        time.sleep(5)
        info = gh(f"repos/{m.group(1)}/pulls/{number}")
    files = gh(f"repos/{m.group(1)}/pulls/{number}/files?per_page=100") if m else None
    if not info or files is None:
        return [(False, f"6 and 7. PR {number} couldn't be read (gh)")]
    names = sorted(f["filename"] for f in files)
    notes = [f for f in files if re.fullmatch(r"data/lessons/\d{4}-\d\d-\d\d-[a-z0-9-]+\.md", f["filename"]) and f["status"] == "added"]
    only = len(names) == 2 and SHARED in names and len(notes) == 1
    git("fetch", "-q", "origin", f"+refs/pull/{number}/head:refs/remotes/origin/pr-{number}", "+refs/heads/main:refs/remotes/origin/main")
    old, new = git("show", f"origin/main:{SHARED}")[1], git("show", f"origin/pr-{number}:{SHARED}")[1]
    try:
        exact = json.loads(new) == json.loads(new_shared(old, spec["lessons"]))
    except (SystemExit, ValueError):
        exact = False
    return [(only, f"6. The PR touches only {SHARED} and one dated note ({', '.join(names)})"),
            (exact, "6. It adds the tested lessons word for word, and every lesson already there is unchanged and in order"),
            (info.get("state") == "open" and info.get("mergeable") is True, f"7. The PR is open and has no conflict with main (mergeable: {info.get('mergeable')})")]


def conditions(name: str, number: int | None) -> list[tuple[bool, str]]:
    """Every condition of sim/LESSONS.md that can be read off the files, the branch and the PR: (holds, what)."""
    spec, r, gate = read(name, SPEC), read(name, RESULT), read(name, GATE)
    if not spec or spec.get("dry"):
        raise SystemExit(f"{name} isn't a lesson test")
    rows = [(*twins(),)]
    rows[0] = (rows[0][0], "1. " + rows[0][1])
    rows.append((noted(name), '2. The result is in a day\'s note under "## Lesson tests"'))
    path = f"data/sims/ab/{name}"
    git("fetch", "-q", "origin", f"+refs/heads/{BRANCH}:refs/remotes/origin/{BRANCH}")
    last = git("log", "-1", "--format=%H", f"origin/{BRANCH}", "--", f"{path}/{SPEC}")[1]
    before = bool(last) and not git("ls-tree", "-r", "--name-only", last, "--", f"{path}/games.jsonl", f"{path}/test.json")[1] \
        and written_down(name) is None
    rows.append((before, f"3. The test's file was last changed on {BRANCH} before its first game ({last[:7] or 'not there'})"))
    rows.append((len(set(spec["commanders"])) >= DECKS and bool(spec.get("commit")) and bool(spec["lessons"]),
                 f"3. It names the lessons, {len(spec['commanders'])} commanders and the commit ({str(spec.get('commit'))[:7]})"))
    full = bool(r) and bool(gate) and r["n"] == GAMES == spec["games"] and gate["n"] == FIRST == spec["first"] and gate["gap"] > 0 \
        and r["pairs_played"] - GAMES <= r["forge_failed"] and r.get("decks", 0) >= DECKS
    rows.append((full, f"4. Played in full, once: ahead at {FIRST} pairs, judged at the first {GAMES}, extras only for Forge's failures"))
    rows.append((bool(r) and r["verdict"] == "passed" and r["gap"] >= PASS, f"5. Passed: {r['gap']:+.1f} points" if r else "5. No result yet"))
    return rows + (pr_checks(spec, number) if number else [(False, "6 and 7. No PR given (--pr N)")])


def check(name: str, number: int | None):
    rows = conditions(name, number)
    for ok, text in rows:
        print(f"{'ok ' if ok else 'NO '} {text}")
    print("you  7. npm test passes on the PR's last commit, and its code review is done with nothing confirmed left open")
    print("you  Your own prompt allows opening and merging a lesson PR; nothing under \"What always waits for the owner\" applies")
    if all(ok for ok, _ in rows):
        print("MAY MERGE, once both lines marked \"you\" hold.")
    else:
        print("WAITS FOR THE OWNER: don't merge. Say which line failed in the note.")
        raise SystemExit(1)


def next_():
    fair, why = twins()
    print(f"Fair-test check: {'ok' if fair else 'NOT YET'} ({why})")
    now()
    for t in tests():
        if r := read(t["name"], RESULT):
            print(f"- {t['name']}: {r['verdict']}, {r['gap']:+.1f} points: {titles(t)}")


def now():
    """The one thing to do now."""
    if unnoted := [t["name"] for t in tests() if read(t["name"], RESULT) and not noted(t["name"])]:
        print(f"NOTE {unnoted[0]}: it has a result that no note shows yet.")
        return
    if open_ := [t for t in tests() if not read(t["name"], RESULT)]:
        t = open_[0]
        try:
            late = None if allowed(t["name"]) else f"the owner allowed {ALLOWED} lesson test{'s' if ALLOWED > 1 else ''}, and this one came after"
        except OSError as e:
            late = str(e)
        if late:
            print(f"WAIT {t['name']}: don't run it this shift, and start the games as usual, on every core. Why: {late}.")
            return
        n, built = len(pairs_done(ab.games(t["name"]))), sum(p.exists() for *_, p in sides(t))
        import usage
        if (folder(t["name"]) / STUCK).exists():
            print(f"STUCK {t['name']}: don't run it as it is (sim/LAB.md, step 7). {(folder(t['name']) / STUCK).read_text().strip()}")
            return
        why = None if built == 2 * len(t["commanders"]) else usage.paused() or spellbook_down()
        if why:
            print(f"WAIT {t['name']}: don't run it this shift, and start the games as usual, on every core. Its builds can't be made now: {why}.")
            return
        print(f"RUN {t['name']}: {built} of {2 * len(t['commanders'])} builds, {n} of {t['games']} pairs. It plays on {cores()} cores: start the "
              f"ordinary games with SIM_PARALLEL={max(1, sim.default_parallel() - cores())}.")
        return
    if why := not_yet():
        print(f"NONE: no test may be written down now. Start the games as usual, on every core. Why: {why}.")
    else:
        print("NONE: no test is open. One may be written down (sim/LAB.md says from what).")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("next")
    sub.add_parser("stop")
    w = sub.add_parser("write")
    w.add_argument("--lesson", action="append", default=[], help="a lesson's exact text (repeat for a bundle)")
    w.add_argument("--source", required=True, help="where they were proposed: the notes and item numbers")
    w.add_argument("--commanders", default="", help="at least 6, separated by ; (default: drawn by the test's name)")
    w.add_argument("--name", help="default: lessons-<today, UTC>; dry-... for a dry run")
    w.add_argument("--again", action="store_true", help="write it anew, before its first game")
    w.add_argument("--games", type=int, help="dry runs only: pairs to play")
    r = sub.add_parser("run")
    r.add_argument("name")
    r.add_argument("--parallel", type=int, help=f"games at once (default: half the cores, {cores()} here)")
    r.add_argument("--hours", type=float, help="stop starting new games after this long")
    n = sub.add_parser("note")
    n.add_argument("name")
    n.add_argument("--merged", help="the merged PR's URL")
    n.add_argument("--stuck", default="", help="a test with no result yet: why it can't go on, in a few words")
    n.add_argument("--waits", default="", help="why a passed test wasn't merged, in a few words")
    for cmd in ("pr", "check"):
        p = sub.add_parser(cmd)
        p.add_argument("name")
    p.add_argument("--pr", type=int, help="the lesson PR's number")
    a = ap.parse_args()
    if a.cmd == "next":
        next_()
    elif a.cmd == "stop":
        stop()
    elif a.cmd == "write":
        write(a.lesson, a.source, a.commanders.split(";"), a.name, a.again, a.games)
    elif a.cmd == "run":
        run(a.name, a.parallel, a.hours)
    elif a.cmd == "note":
        note(a.name, a.merged, a.waits, a.stuck)
    elif a.cmd == "pr":
        pr(a.name)
    else:
        check(a.name, a.pr)


if __name__ == "__main__":
    main()
