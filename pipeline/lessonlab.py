#!/usr/bin/env python3
"""Testing many deck lessons at once (Dec 28, 2026). sim/LESSON-TESTS.md has the rules, written before any game.

Each commander is built twice from one commit: one deck gets a random half of the lessons under test, the other deck the rest.
Both play the same opponents with the same deals. Over many commanders, each lesson's own effect comes out.

  python3 pipeline/lessonlab.py check                 BUSY, FREE or NONE: whether a machine is wanted now
  python3 pipeline/lessonlab.py start [--hours H]     take a place, then build and play in the background until the time is up
  python3 pipeline/lessonlab.py status                how far it is. Counts only, never who wins
  python3 pipeline/lessonlab.py end                   stop, push what is left and free the place
  python3 pipeline/lessonlab.py decide predictions --words "..."            record that the owner's predictions are in: results open
  python3 pipeline/lessonlab.py note                  the lab's daily note gets the news of these tests (nothing before the start)
  python3 pipeline/lessonlab.py write ROUND [STAGE]   write a run down and push it, before any deck: STAGE groups, single or list
          [--lessons FILE] [--go "..."]               (default for the first round: data/lessons/tests/first.json)
  python3 pipeline/lessonlab.py score RUN             the result, once every deck has played. Before that it refuses
  python3 pipeline/lessonlab.py measured FOLDER       the results in the form lessonround.py scores the predictions with
  python3 pipeline/lessonlab.py pr ROUND              a passed round: the lesson file and its note, in a worktree (pushes nothing)

A round is up to three runs: groups (the first round only), single lessons, and the new list against today's. A run is cut into
batches of 4 commanders, so several machines can share it. Everything is on the branch sims/lessons, in data/sims/lessons/: the lab
and its branch are never touched, and none of these games reach the ratings or the count of commanders.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import math
import os
import random
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tarfile
import threading
import time
from datetime import datetime
from pathlib import Path
from statistics import NormalDist

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sim  # noqa: E402

ROOT = sim.ROOT
BRANCH, LAB_BRANCH = "sims/lessons", "sims/daily"
LAB = sim.SIMS / "lessons"
FIRST = ROOT / "data" / "lessons" / "tests" / "first.json"
SHARED = "data/lessons/_all.json"

# ---------- what the owner decides ----------
# sim/game-budget.json, read from main so that a change counts at once: "starts" (nothing here happens before it), "games_a_day" (all the
# games we play) and "share": {"lessons": the lesson tests' part of them}. A share of 0 turns the lesson tests off. "pauses": [from, to]
# pairs in which nothing here plays; what was going on carries on after.
BUDGET = "sim/game-budget.json"
CAP = 14                     # percent of the weekly Claude limit a day, the lab's games and these together (Dec 24)

# ---------- the design (sim/LESSON-TESTS.md says why) ----------
SIZE = {"groups": 60, "single": 240, "list": 60}   # commanders in a run
GAMES = 30                   # games each deck plays
BATCH = 4                    # commanders in a batch: about 3 hours on one machine
MACHINES = {"first": 2}      # machines at once; any other round: 1
BUILDS = {"first": 120}      # new decks a UTC day. Any other round gets its share of the games (BUDGET)
QUIET_ROUNDS, SHRINK = 3, 0.5  # after this many rounds in a row that change nothing, their share shrinks to this much of it
SURE = 0.05                  # how often a useless lesson may pass. One-sided, the same for "it hurts"
AGAIN = 2.24                 # the bar in standard errors for a second look at a lesson that read "can't tell", both rounds together
MOST = 40                    # single lessons in a round, so that 240 commanders can still tell them apart. No least (Dec 28)
LEAST_FIT = 1 / 6            # a lesson that fits fewer of the drawn commanders than this can't be measured alone
TASK = "Transmute lesson tests"  # the scheduled task whose hourly sessions play them
LOST = 0.1                   # share of commanders that may drop out (a deck that can't be built) before a result needs a look
PACE = 40                    # games an hour the lab must keep, over 6 hours, before a second machine joins. It plays about 60
KEEP_LOGS = 1                # of each commander's 30 pairs, how many keep their full game logs

TRIES = 4                    # times a commander's build may fail before it is left out, both decks
HOURS, QUIET, BEAT = 6.0, 75 * 60, 20 * 60   # a session's length; no push for this long: it is dead; how often it pushes
STAGES = ("groups", "single", "list")
BUILDER = ["pipeline", "sim", SHARED, ":(exclude)pipeline/lessonlab*.py", ":(exclude)sim/*.md", ":(exclude)sim/game-budget.json"]  # must not change during a round
OWN = ["pipeline/lessonlab.py", "pipeline/lessonlab_check.py", "sim/LESSON-TESTS.md"]
LOCAL, LOG = sim.CACHE / "lessonlab.json", Path("/tmp/lessons.log")
gitlock = threading.RLock()


def utc(fmt: str = "%Y-%m-%d", at: float | None = None) -> str:
    return time.strftime(fmt, time.gmtime(at))


def dump(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
    os.replace(tmp, path)


def load(path: Path, empty=None):
    return json.loads(path.read_text()) if path.exists() else empty


def rows(path: Path) -> list[dict]:
    """A .jsonl file's rows. A line cut off by a crash is skipped."""
    out = []
    for x in path.read_text().splitlines() if path.exists() else []:
        try:
            out.append(json.loads(x))
        except ValueError:
            continue
    return out


# ---------- git ----------

def git(*args: str, ok: bool = False) -> str:
    r = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    if r.returncode and not ok:
        raise SystemExit(f"git {' '.join(args)} failed:\n{r.stderr.strip() or r.stdout.strip()}")
    return r.stdout.strip() if not r.returncode else ""


def fetch() -> bool:
    """The branches by name. Whether sims/lessons exists."""
    if git("rev-parse", "--is-shallow-repository") == "true":
        git("fetch", "-q", "--unshallow", "origin")
    git("fetch", "-q", "origin", "+refs/heads/main:refs/remotes/origin/main")
    git("fetch", "-q", "origin", f"+refs/heads/{LAB_BRANCH}:refs/remotes/origin/{LAB_BRANCH}", ok=True)
    if not git("ls-remote", "--heads", "origin", f"refs/heads/{BRANCH}"):
        return False
    git("fetch", "-q", "origin", f"+refs/heads/{BRANCH}:refs/remotes/origin/{BRANCH}")
    return True


def merge():
    """Take in what the other machine pushed. Two machines never write one batch, and the next run comes out the same on both,
    so on a conflict the branch's own version stands."""
    join(f"origin/{BRANCH}")


def join(ref: str):
    """Merge, with the other side right where both changed the same lines. One that still fails is taken back, so nothing is left half merged."""
    r = subprocess.run(["git", "merge", "-q", "--no-edit", "-X", "theirs", ref], cwd=ROOT, capture_output=True, text=True)
    if r.returncode:
        git("merge", "--abort", ok=True)
        raise SystemExit(f"Merging {ref} failed:\n{r.stderr.strip() or r.stdout.strip()}")


def refresh() -> bool:
    """Fetch, for what changes on other branches while we play: the lab's Claude use, the budget. A network blip waits for the next time."""
    with gitlock:
        try:
            return fetch()
        except SystemExit as e:
            print(f"lessons: no news from GitHub ({str(e).splitlines()[0]})", flush=True)
            return False


def files() -> tuple[list[str], list[str]]:
    """What is saved: everything but the opponents' lists, which can be made again, and the logs of games that aren't kept."""
    top = LAB.relative_to(ROOT)
    keep = [str(p.relative_to(ROOT)) for p in LAB.glob("*/*/logs/*.log.gz") if kept(p)]
    return [str(top), f":(exclude,glob){top}/*/*/decks/**", f":(exclude,glob){top}/*/*/logs/**", f":(exclude,glob){top}/*/*/report.md",
            f":(exclude,glob){top}/**/*.tmp"], keep


def kept(log: Path) -> bool:
    """Whether a game's full log stays: those of each commander's first pairs."""
    return int(log.name.split("-")[-2]) < KEEP_LOGS * BATCH


def bring() -> bool:
    """Bring the branch here, as it is on GitHub plus what is only here because a push failed. False when there is none yet."""
    if not fetch():
        return False
    with gitlock:
        if git("rev-parse", "--abbrev-ref", "HEAD") == BRANCH:
            commit("Lesson tests: games")
        if git("rev-list", "-1", f"origin/{BRANCH}..refs/heads/{BRANCH}", ok=True):
            git("checkout", "-q", BRANCH)
            if not push():
                raise SystemExit("The last games are only in this container, and can't be pushed just now")
        else:
            git("checkout", "-q", "-B", BRANCH, f"origin/{BRANCH}")
    return True


@contextlib.contextmanager
def visit():
    """Put the checkout back as it was at the end, unless this session goes on to play: the repo's Stop hook runs all tests when HEAD has moved,
    and a session that only looks has nothing installed to run them with."""
    name = git("rev-parse", "--abbrev-ref", "HEAD")
    was, stay = git("rev-parse", "HEAD"), []
    try:
        yield stay
    finally:
        if not stay and name != BRANCH:
            git(*(["checkout", "-q", "--detach", was] if name == "HEAD" else ["checkout", "-q", name]))


def commit(message: str) -> bool:
    if not LAB.exists():
        return False
    spec, logs = files()
    git("add", "-A", "--", *spec)
    for i in range(0, len(logs), 200):
        git("add", "--", *logs[i:i + 200])
    if not git("diff", "--cached", "--name-only"):
        return False
    git("commit", "-q", "-m", message)
    return True


def push() -> bool:
    for wait in (5, 15, 45, 0):
        if subprocess.run(["git", "push", "-q", "origin", f"HEAD:refs/heads/{BRANCH}"], cwd=ROOT, capture_output=True).returncode == 0:
            return True
        try:
            if fetch():
                merge()
        except SystemExit as e:  # no network just now, most likely
            print(f"lessons: {e}", flush=True)
        time.sleep(wait * float(os.environ.get("SHIFT_PAUSE", "1")))
    return False


def save(message: str) -> bool:
    with gitlock:
        commit(message)
        return push()


# ---------- runs and batches ----------

def runs() -> dict[str, dict]:
    """Every run written down, in order: name -> what it tests."""
    found = [json.loads(p.read_text()) for p in LAB.glob("*/run.json")] if LAB.exists() else []
    return {r["name"]: r for r in sorted(found, key=lambda r: (r["number"], STAGES.index(r["stage"])))}


def result(name: str) -> dict | None:
    return load(LAB / name / "result.json")


def batches(run: dict) -> list[str]:
    return [f"{run['name']}-b{i // BATCH + 1:03d}" for i in range(0, len(run["commanders"]), BATCH)]


def of(run: dict, batch: str) -> list[dict]:
    i = batches(run).index(batch) * BATCH
    return run["commanders"][i:i + BATCH]


def folder(run: dict, batch: str) -> Path:
    return LAB / run["name"] / batch


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def path_of(run: dict, batch: str, commander: str, side: str) -> Path:
    return folder(run, batch) / "builds" / f"{slug(commander)}-{side}.dck"


def dropped(run: dict, batch: str) -> dict[str, str]:
    return load(folder(run, batch) / "dropped.json", {})


def left_to_build(run: dict, batch: str) -> list[tuple[dict, str]]:
    out = dropped(run, batch)
    return [(c, s) for c in of(run, batch) for s in "ab" if c["name"] not in out and not path_of(run, batch, c["name"], s).exists()]


def done(run: dict, batch: str) -> bool:
    return (folder(run, batch) / "done.json").exists()


# ---------- the lessons ----------

def base_lessons(commit_: str, way: str | None) -> list[str]:
    """The live lessons a new deck gets at this commit, a proven way to build included (explore.IMPROVED)."""
    live = json.loads(git("show", f"{commit_}:{SHARED}"))["lessons"]
    if way:
        import split
        w = split.WAYS[way]
        live = [x for x in live if x not in w.get("without", [])] + w.get("lessons", [])
    return live


def lessons_for(run: dict, commander: dict, side: str) -> list[str]:
    """The lessons this deck gets. A factor that is flipped for this commander is on in one deck and off in the other. One that
    doesn't fit the commander stays as it is today in both: a live lesson in, a new one out."""
    out = list(run["base"])
    for f in run["factors"]:
        flip = commander["flips"].get(f["id"])
        on = f["live"] if flip is None else (flip == 1) == (side == "a")
        if on:
            out = [x for x in out if x not in f.get("cuts", [])]
            out += [x for x in f["adds"] if x not in out]
        else:
            out = [x for x in out if x not in f["adds"]]
            out += [x for x in f.get("cuts", []) if x not in out]
    order = {x: i for i, x in enumerate(run["base"])}
    return sorted(out, key=lambda x: order.get(x, len(order)))  # stable: the new ones after today's, in their own order


# Which decks a lesson is for. Read off the lab's own deck of that commander, before any coin is flipped, so what the coins do
# can't change who counts. sim/LESSON-TESTS.md lists them with the share of the lab's 485 commanders each one fits.
FITS = {
    "every": lambda f: True,
    "three-colours": lambda f: f["colours"] >= 3,
    "ramp": lambda f: f["ramp"] >= 12 and f["top"] >= 5,
    "big-spells": lambda f: f["top"] >= 6,
    "not-big-mana": lambda f: f["top"] <= 14 and f["mv"] <= 3.4,
    "small-creatures": lambda f: f["small"] >= 18 and f["top"] <= 9,
    "drain": lambda f: f["drain"],
    "leans-on-commander": lambda f: f["leans"],
    "not-going-wide": lambda f: f["theme"] != "tokens" and f["small"] < 25,
    "not-equipment": lambda f: f["theme"] != "equipment",
}


def facts(deck: dict) -> dict:
    """What we know of a commander from the deck the lab built for it."""
    front = lambda c: c["type"].split(" // ")[0]  # noqa: E731
    cards = [c for c in deck["cards"] if not c.get("qty") and "Land" not in front(c)]
    small = sum("Creature" in front(c) and c["cmc"] <= 3 for c in cards)
    plan = deck.get("plan") or {}
    head = f"{plan.get('line') or ''} {plan.get('summary') or ''}"
    steps = " ".join(f"{s.get('label', '')} {s.get('why') or ''}" for s in plan.get("steps", []))
    first = re.split(r"[, ]", deck["commander"]["name"])[0]
    return {"colours": len(deck["commander"]["ci"]), "theme": deck.get("theme"), "small": small, "top": sum(c["cmc"] >= 5 for c in cards),
            "ramp": sum("ramp" in c.get("roles", []) for c in cards), "mv": round(sum(c["cmc"] for c in cards) / max(1, len(cards)), 2),
            "drain": bool(re.search(r"\b(drains?|bleed|burn|ping|(each|every) opponent|whole table)\b", f"{head} {steps}", re.I)),
            "leans": bool(re.search(rf"\bcommander damage\b|\b{re.escape(first)}\b", head, re.I))}


def problems(lessons: list[dict], base: list[str], earlier: list[dict]) -> list[str]:
    """Why these single lessons can't be tested as they are."""
    from lessontest import LONGEST, words
    out, live, notes = [], {words(x) for x in base}, {words(x) for x in json.loads(FIRST.read_text())["groups"]["notes"]}
    look = {words(f["adds"][0]): (r["name"], (result(r["name"]) or {}).get("factors", {}).get(f["id"], {}).get("verdict"))
            for r in earlier if r["stage"] == "single" for f in r["factors"]}
    looks = {}
    for r in earlier:
        for f in r["factors"] if r["stage"] == "single" else []:
            looks[words(f["adds"][0])] = looks.get(words(f["adds"][0]), 0) + 1
    for x in lessons:
        t = x.get("text", "")
        if not re.fullmatch(r"[a-z0-9-]+", x.get("id", "")) or x.get("fit") not in FITS or not x.get("for"):
            out.append(f"{x.get('id')!r} needs an id, a fit ({', '.join(FITS)}) and who it is for")
        if not t or t != t.strip() or "\n" in t or (len(t) > LONGEST and words(t) not in live):
            out.append(f"{x.get('id')}: a lesson is one line of at most {LONGEST} characters")
        if bool(x.get("live")) != (words(t) in live):
            out.append(f"{x.get('id')}: {'not in' if x.get('live') else 'already in'} {SHARED}")
        if words(t) in notes:
            out.append(f"{x.get('id')}: one of the owner's own notes. Those aren't tested one by one")
        if words(t) in look:
            name, was = look[words(t)]
            if was != "can't tell" or looks[words(t)] > 1:
                out.append(f"{x.get('id')}: {name} said {was or 'nothing yet'}. Another look waits for the owner")
    if len({x.get("id") for x in lessons}) < len(lessons) or len({words(x.get("text", "")) for x in lessons}) < len(lessons):
        out.append("a lesson is in there twice")
    if not 1 <= len(lessons) <= MOST:
        out.append(f"{len(lessons)} lessons: a round takes 1 to {MOST}")
    return out


# ---------- writing a run down ----------

def lab_decks() -> list[dict]:
    """The lab's own decks under today's limits, without a two-card combo, from its branch: who can be drawn, and their facts."""
    import openbuild
    h = json.loads(git("show", f"origin/{LAB_BRANCH}:data/sims/explore/history.json"))["decks"]
    slugs = {v["slug"] for v in h.values() if v.get("kind") == "ours" and v.get("rule") == openbuild.RULE and v.get("stage") != "archived" and not v.get("combos")}
    raw = subprocess.run(["git", "archive", f"origin/{LAB_BRANCH}", "data/sims/explore/decks"], cwd=ROOT, capture_output=True, check=True).stdout
    out = {}
    with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
        for m in tar:
            if m.name.endswith(".json") and Path(m.name).stem in slugs:
                d = json.load(tar.extractfile(m))
                out.setdefault(d["commander"]["name"], {"name": d["commander"]["name"], "facts": facts(d)})
    return [out[k] for k in sorted(out)]


def draw(name: str, pool: list[dict], n: int, factors: list[dict]) -> list[dict]:
    """The run's commanders and every coin, from the run's name alone: nobody chooses either."""
    if len(pool) < n:
        raise SystemExit(f"{name} needs {n} commanders and only {len(pool)} are free")
    rng = random.Random(f"lessons-{name}")
    out = []
    for c in rng.sample(sorted(pool, key=lambda c: c["name"]), n):
        flips = {}
        for f in factors:
            coin = rng.choice((1, -1))  # flipped for all, so that one lesson's fit doesn't move another's coins
            if FITS[f["fit"]](c["facts"]) and c["name"] not in f.get("not", []):
                flips[f["id"]] = coin
        out.append({"name": c["name"], "flips": flips})
    return out


def factor(x: dict) -> dict:
    return {"id": x["id"], "fit": x["fit"], "for": x["for"], "live": bool(x.get("live")), "adds": [x["text"]],
            **{k: x[k] for k in ("not", "moves", "source", "asked", "hard") if x.get(k)}}


def number(round_: str) -> int:
    return 1 if round_ == "first" else int(round_[1:])


def budget() -> dict:
    return json.loads(git("show", f"origin/main:{BUDGET}"))


def clock() -> float:
    return time.time()


def instant(text: str) -> float:
    return datetime.fromisoformat(text).timestamp()


def shut() -> str | None:
    """Why nothing may happen at this time, or None: before the start, or in a pause."""
    b, now = budget(), clock()
    if now < instant(b["starts"]):
        return f"the lesson tests start at {b['starts']}"
    if end_ := next((to for from_, to in b.get("pauses", []) if instant(from_) <= now < instant(to)), None):
        return f"the lesson tests are paused until {end_}"
    return None


def waits() -> str | None:
    """Why nothing new may start, or None."""
    return shut() or (None if budget()["share"].get("lessons") else f"the lesson tests are off, their share of the games is 0 ({BUDGET})")


def time_left(hours: float) -> float:
    """The hours a session may play: up to half an hour before a pause, so that its last games end and are pushed."""
    ahead = [(instant(from_) - clock()) / 3600 - 0.5 for from_, _ in budget().get("pauses", []) if instant(from_) > clock()]
    return max(0.0, min([hours, *ahead]))


def sealed() -> bool:
    """Whether the results are closed: until it is recorded that the owner's predictions are in, no run is judged, so there is no result to
    see by accident. Only counts are told (Dec 28)."""
    return "predictions" not in load(LAB / "decisions.json", {})


def decide(what: str, words_: str):
    """Record that the owner's predictions are in, in their words. Nothing works this out by itself. From then on runs are judged."""
    if len(words_.strip()) < 2:
        raise SystemExit("--words: what the owner said")
    with visit():
        if not bring():
            git("checkout", "-q", "-B", BRANCH, "origin/main")
        dump(LAB / "decisions.json", {**load(LAB / "decisions.json", {}), what: {"words": words_.strip(), "at": utc("%Y-%m-%dT%H:%M:%SZ")}})
        if not save(f"Lesson tests: recorded {what}"):
            raise SystemExit("Not pushed: run it again")
    print(f"Recorded: {what}. The next check works out the results of the runs that have ended.")


def may(round_: str, stage: str, go: str | None = None) -> str | None:
    """Why this run may not be written down now, or None. go: the owner's own words, for a run that waits for their decision."""
    have = runs()
    if f"{round_}-{stage}" in have:
        return f"{round_}-{stage} is written down already"
    if why := waits():
        return why
    if open_ := [n for n, r in have.items() if not closed(r)]:
        return f"{open_[0]} isn't finished"
    if stage != opening(round_):
        before = f"{round_}-{STAGES[STAGES.index(stage) - 1]}"
        if before not in have:
            return f"{before} comes first"
        if not result(before):
            if stage != "single":
                return f"{before} has no result before the owner's predictions are recorded"
            return None if go else thin(have[before])
        return None if go else ask(have[before], result(before))
    if round_ != "first":
        last = next(reversed(have.values()), None)
        if last and not go and last["stage"] != "list":
            why = "its next run comes first" if following(have) else ask(last, result(last["name"])) if result(last["name"]) else "it has no result yet"
            if why and "the round is over" not in why:
                return f"{last['round']} isn't over: {why}"
        if f"r{number(round_)}" != round_ or number(round_) != max([1, *(r["number"] for r in have.values())]) + 1:
            return "rounds are named first, r2, r3 and so on, without gaps"
    return None


def thin(run: dict) -> str | None:
    """Whether too many commanders dropped out, or None. Not a result: it says nothing about the lessons."""
    n = sum(len(dropped(run, b)) for b in batches(run))
    return f"{run['name']} needs a look first: {n} of its {len(run['commanders'])} commanders couldn't be built" if n > LOST * len(run["commanders"]) else None


def opening(round_: str) -> str:
    return "groups" if round_ == "first" else "single"


def ask(run: dict, r: dict) -> str | None:
    """After a run: why the next one waits for the owner, or None. The last run of a round has no next."""
    v = {k: x["verdict"] for k, x in r["factors"].items()}
    if r.get("look"):
        return f"{run['name']} needs a look first: {r['look']}"
    if run["stage"] == "groups":
        if v.get("notes") == "hurts":
            return "the owner's own notes seem to cost games as a group: what to test next is their decision"
        if set(v.values()) <= {"can't tell"}:
            return "no group of lessons moved the wins: whether to test them one by one is the owner's decision"
    if run["stage"] == "single" and not winners(run, r)["adds"] and not winners(run, r)["cuts"]:
        return "nothing passed, so there is no new list to play: the round is over"
    return None


def quiet(have: dict[str, dict]) -> int:
    """How many rounds in a row, up to the last finished one, changed nothing in the lessons."""
    n = 0
    for run in reversed([r for r in have.values() if r["stage"] == "single" and result(r["name"])]):
        last = result(f"{run['round']}-list")
        if any(winners(run, result(run["name"])).values()) and (last is None or last["passed"]):
            break
        n += 1
    return n


def decks_a_day(run: dict) -> int:
    """New decks these tests may build in a UTC day. The first round's number is its plan's, unless they are off. After it, their share of all the games we
    play: every deck plays GAMES. Rounds that keep finding nothing get less, and never stop by themselves (Dec 28)."""
    b = budget()
    if run["round"] in BUILDS and b["share"].get("lessons"):
        return BUILDS[run["round"]]
    share = b["share"].get("lessons", 0) * (SHRINK if quiet(runs()) >= QUIET_ROUNDS else 1)
    return max(0, round(b["games_a_day"] * share / GAMES))


def winners(run: dict, r: dict) -> dict[str, list[str]]:
    """What a single-lesson run changes in the list: new lessons that help go in, the lab's own live ones that hurt come out.
    The owner's notes aren't among them: those are never proposed for removal."""
    by = {f["id"]: f for f in run["factors"]}
    return {"adds": [by[k]["adds"][0] for k, x in r["factors"].items() if x["verdict"] == "helps" and not by[k]["live"]],
            "cuts": [by[k]["adds"][0] for k, x in r["factors"].items() if x["verdict"] == "hurts" and by[k]["live"]]}


def plan_run(round_: str, stage: str, commit_: str, way: str | None, pool: list[dict], source: dict) -> dict:
    """Everything about a run, decided before its first deck."""
    base, name = base_lessons(commit_, way), f"{round_}-{stage}"
    source = {**source, "lessons": [x for x in source["lessons"] if (x["text"] in base) == bool(x.get("live"))]}  # a proven way may have settled some
    mine = {n: r for n, r in runs().items() if r["round"] == round_}
    if stage == "groups":
        live = {x for g in source["groups"].values() for x in g} | set(source["always"])
        if odd := [x for x in base_lessons(commit_, None) if x not in live]:
            raise SystemExit(f"These live lessons are in no group of the lesson file: {'; '.join(x[:60] for x in odd)}")
        factors = [{"id": k, "fit": "every", "for": "Every deck", "live": True, "adds": [x for x in g if x in base]} for k, g in source["groups"].items()]
        new = [x["text"] for x in source["lessons"] if not x.get("live")]
        factors.append({"id": "new", "fit": "every", "for": "Every deck", "live": False, "adds": new})
    elif stage == "single":
        lessons, earlier = source["lessons"], [r for r in runs().values() if r["round"] != round_]
        if bad := problems(lessons, base, earlier):
            raise SystemExit("Can't write this run down:\n- " + "\n- ".join(bad))
        factors = [factor(x) for x in lessons]
    else:
        before = mine[f"{round_}-single"]
        w = winners(before, result(before["name"]))
        factors = [{"id": "new-list", "fit": "every", "for": "Every deck", "live": False, **w}]
    used = {c["name"] for r in mine.values() for c in r["commanders"]}
    commanders = draw(name, [c for c in pool if c["name"] not in used], SIZE[stage], factors)
    for f in factors:
        n = sum(f["id"] in c["flips"] for c in commanders)
        if n < LEAST_FIT * len(commanders):
            raise SystemExit(f"{f['id']} fits only {n} of {len(commanders)} commanders: too few to measure it alone. Leave it out.")
    return {"name": name, "round": round_, "number": number(round_), "stage": stage, "commit": commit_, "way": way, "games": GAMES,
            "base": base, "factors": factors, "commanders": commanders}


def builder_changed(commit_: str) -> list[str]:
    return git("diff", "--name-only", commit_, "HEAD", "--", *BUILDER).splitlines()


def write(round_: str, stage: str | None, lessons: str | None, go: str | None = None) -> dict:
    """Write a run down, on the branch, before any deck of it is built."""
    there = bring()
    stage = stage or opening(round_)
    if why := may(round_, stage, go):
        raise SystemExit(f"Not written: {why}.")
    if stage == opening(round_):  # a round starts from main as it is now, and keeps that builder to its end
        if there:
            join("origin/main")
        else:
            git("checkout", "-q", "-B", BRANCH, "origin/main")
        commit_ = git("rev-parse", "origin/main")
        import explore
        way = (explore.improved() or {}).get("now")
        source = json.loads(Path(lessons or FIRST).read_text())
        if round_ != "first" and not lessons:
            raise SystemExit("A later round needs --lessons FILE")
        dump(LAB / f"{round_}-lessons.json", source)
    else:
        prev = next(r for r in runs().values() if r["round"] == round_)
        commit_, way, source = prev["commit"], prev["way"], load(LAB / f"{round_}-lessons.json")
    if changed := builder_changed(commit_):
        raise SystemExit(f"The builder here isn't the round's ({', '.join(changed[:5])})")
    run = plan_run(round_, stage, commit_, way, lab_decks(), source) | ({"owner": go} if go else {})
    dump(LAB / run["name"] / "run.json", run)
    if not save(f"Lesson tests: {run['name']} written down"):
        raise SystemExit("Written here, but not pushed. Nothing plays before it is on the branch.")
    print(f"Written down: {run['name']}, {len(run['factors'])} {'groups' if stage == 'groups' else 'lessons' if stage == 'single' else 'list'} on "
          f"{len(run['commanders'])} commanders, {2 * GAMES * len(run['commanders']):,} games.", flush=True)
    return run


# ---------- who plays ----------

def places() -> dict[str, dict]:
    """The machines at work: claims that haven't ended and have pushed lately."""
    now = time.time()
    found = [load(p) for p in (LAB / "claims").glob("*.json")] if LAB.exists() else []
    return {c["id"]: c for c in found if not c.get("done") and now - c["beat"] < QUIET}


def pace(lab_games: list[dict], now: float) -> float:
    """The lab's games an hour over the last 6 hours."""
    since = utc("%Y-%m-%dT%H:%M:%S", now - 6 * 3600)
    return sum(g.get("at", "") >= since for g in lab_games) / 6


def machines(run: dict) -> int:
    """How many may play. The second joins once the first has finished a batch and the lab still keeps its pace."""
    most = MACHINES.get(run["round"], 1)
    if most > 1:
        if not list(LAB.glob("*/*/done.json")):
            return 1
        text = git("show", f"origin/{LAB_BRANCH}:data/sims/games.jsonl", ok=True)
        if pace([json.loads(x) for x in text.splitlines()[-1500:] if x.strip()], time.time()) < PACE:
            return 1
    return most


def played(run: dict) -> bool:
    return all(done(run, b) for b in batches(run))


def closed(run: dict) -> bool:
    """Whether a run is behind us: judged, or, while results are closed, all its games played."""
    return bool(result(run["name"])) or (sealed() and played(run))


def open_run() -> dict | None:
    """The run that still needs a machine."""
    return next((r for r in runs().values() if not played(r)), None)


def free(run: dict, me: str | None = None) -> list[str]:
    """Batches nobody else has: ones with games first, then those with the fewest decks left to build."""
    held = {b for i, c in places().items() if i != me for b in c["batches"]}
    todo = [b for b in batches(run) if b not in held and not done(run, b)]
    return sorted(todo, key=lambda b: (not (folder(run, b) / "games.jsonl").exists(), len(left_to_build(run, b))))


def state() -> str:
    """BUSY, FREE or NONE, from the branch as it is checked out here."""
    if why := waits():
        return f"NONE: {why}"
    run = open_run()
    if not run:
        return "NONE: no lesson run is open"
    if time_left(1) < 0.5:
        return "NONE: the lesson tests pause soon"
    if len(places()) >= machines(run):
        return "BUSY: enough machines are playing"
    if not free(run):
        return "BUSY: every batch left is being played"
    if builds_today() + 2 > decks_a_day(run) and not any(not left_to_build(run, b) for b in free(run)):
        return "BUSY: today's new decks are built, and the rest wait for tomorrow (UTC)"
    return f"FREE: {run['name']}, {len(free(run))} batches wait"


def claim(run: dict, batch: str | None) -> str | None:
    """Take a batch for this machine (None: only show we are alive). Git takes one push, so two machines can't get the same one."""
    with gitlock:
        me = load(LOCAL)
        mine = LAB / "claims" / f"{me['id']}.json"
        for _ in range(4):
            old = load(mine) or {"id": me["id"], "started": round(time.time()), "batches": [], "done": None}
            held = [b for b in old["batches"] if not done(run, b)]
            if not old.get("beat") and len([i for i in places() if i != me["id"]]) >= machines(run):
                return None  # another machine took the last place meanwhile
            if batch is None or batch in held:
                got = batch
            else:
                rest = [b for b in free(run, me["id"]) if b not in held]
                got = batch if batch in rest else rest[0] if rest else None
                if not got:
                    return None
                held.append(got)
            commit("Lesson tests: games")  # so that only the claim is taken back if the push loses
            before = git("rev-parse", "HEAD")
            dump(mine, {**old, "batches": held, "beat": round(time.time())})
            commit(f"Lesson tests: {got or 'at work'}")
            if subprocess.run(["git", "push", "-q", "origin", f"HEAD:refs/heads/{BRANCH}"], cwd=ROOT, capture_output=True).returncode == 0:
                return got
            git("reset", "-q", before)
            if old.get("beat"):
                dump(mine, old)
            else:
                mine.unlink(missing_ok=True)
            if refresh():
                merge()
            time.sleep(5 * float(os.environ.get("SHIFT_PAUSE", "1")))
        return None


def overtaken(run: dict, me: str) -> list[str]:
    """Batches of ours that another machine plays now: after QUIET without a push we were taken for dead."""
    old = load(LAB / "claims" / f"{me}.json", {})
    if time.time() - old.get("beat", time.time()) < QUIET or not refresh():
        return []
    names = git("ls-tree", "--name-only", f"origin/{BRANCH}", f"{LAB.relative_to(ROOT)}/claims/").splitlines()
    others = [json.loads(git("show", f"origin/{BRANCH}:{n}")) for n in names if Path(n).stem != me]
    return [b for c in others if not c.get("done") and c["beat"] > old["beat"] for b in c["batches"] if b in old["batches"] and not done(run, b)]


# ---------- building ----------

def builds_today() -> int:
    return sum(x["at"][:10] == utc() for p in LAB.glob("*/*/builds.jsonl") for x in rows(p))


def usage_today() -> tuple[float | None, float]:
    """(percent of the week the lab's games and these tests used today, estimated; list-price dollars of these tests today)."""
    import usage
    keep, all_, cost = usage.LOG, [], 0.0
    lab = sim.CACHE / "lab-usage.jsonl"
    lab.parent.mkdir(parents=True, exist_ok=True)
    lab.write_text(git("show", f"origin/{LAB_BRANCH}:data/sims/usage.jsonl", ok=True) + "\n")
    try:
        for p in [lab, *sorted((LAB / "usage").glob("*.jsonl"))]:
            usage.LOG = p
            got = usage.rows()
            all_ += got
            cost += sum(r.get("cost") or 0 for r in got if p != lab and r["at"][:10] == usage.now()[:10])
    finally:
        usage.LOG = keep
    d = usage.days(sorted(all_, key=lambda r: r["at"])).get(usage.now()[:10])
    return (d or {}).get("games"), cost


def no_builds(run: dict) -> str | None:
    """Why no new deck may be built now, or None."""
    from lessontest import spellbook_down
    if builds_today() + 2 > decks_a_day(run):
        return "today's new decks are built"
    share, _ = usage_today()
    if share is not None and share >= CAP:
        return f"the games have used about {share:.0f}% of the weekly Claude limit today (limit {CAP}%)"
    return spellbook_down()


def shape(cb, names: list[str]) -> dict:
    """What a list is made of, to see whether a lesson changed the decks at all."""
    import plan as plans
    import split
    cards = [c for n in names if (c := cb.find(n)) and not c.is_land]
    creature = lambda c: "Creature" in c.type_line.split(" // ")[0]  # noqa: E731
    out = split.shape(cb, {"cards": [{"oid": c.oid} for c in cards]})
    return {**out, "early": sum(creature(c) and plans.cast_cost(c) <= 3 for c in cards),
            **{r: sum(r in c.roles for c in cards) for r in ("removal", "wipe", "protection")}}


def build_one(name: str, batch: str, commander: str):
    """Both decks of one commander, in a process of its own (its lessons are set for the whole process). Exit 3: try again later."""
    import cardbase
    import lessontest
    import plan as plans
    import split
    import usage
    run = runs()[name]
    out = folder(run, batch)
    c = next(x for x in of(run, batch) if x["name"] == commander)
    usage.LOG = LAB / "usage" / f"{os.environ.get('LESSON_PLACE', 'none')}.jsonl"
    cb = cardbase.load()
    plans.WAY = split.WAYS[run["way"]] if run["way"] else None
    for side in "ab":
        dck = path_of(run, batch, commander, side)
        if dck.exists():
            continue
        t0 = time.time()
        try:
            lessontest.build_side(cb, commander, lessons_for(run, c, side), dck.parent, dck.stem, log=lambda *a, **k: print(*a, flush=True))
        except (Exception, SystemExit) as e:  # noqa: BLE001
            why = str(e).removeprefix("STUCK: ").split(" No game was played")[0][:200]
            tries = dck.parent / f"{slug(commander)}-tries.json"
            # No valid deck, a combo that stays or a card Forge lacks is final. The rest is tried again: Claude out of reach, or a machine
            # without its Forge, says nothing about the commander and hardly counts
            final = isinstance(e, SystemExit) and ("STUCK:" in str(e) or "can't play" in str(e))
            n = load(tries, 0) + (TRIES if final else 0.05 if isinstance(e, SystemExit) or "Claude couldn't be reached" in why else 1)
            dump(tries, round(n, 2))
            if n < TRIES:
                print(f"lessons: {commander} ({side}) couldn't be built now: {why}", flush=True)
                raise SystemExit(3) from None
            dump(out / "builds" / f"{slug(commander)}-out.json", {"commander": commander, "why": why})  # both decks are out
            print(f"lessons: {commander} is out: {why}", flush=True)
            return
        info = json.loads(dck.with_suffix(".json").read_text())
        gp = info.get("plan") or {}
        dump(dck.with_suffix(".json"), {**info, "plan": {k: gp.get(k) for k in ("line", "summary", "set_aside")}})  # the whole plan is long
        row = {"at": utc("%Y-%m-%dT%H:%M:%S"), "commander": commander, "side": side, "minutes": round((time.time() - t0) / 60, 1),
               "shape": shape(cb, [x["name"] for x in info["cards"]]), "aside": [x["lesson"] for x in gp.get("set_aside") or []]}
        with open(out / "builds.jsonl", "a") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def build(run: dict, batch: str, jobs: int, until: float) -> str | None:
    """Build what this batch lacks, `jobs` commanders at once. None when every list is there; else why it waits."""
    tries: dict[str, int] = {}
    while True:
        gather(run, batch)
        todo = list(dict.fromkeys(c["name"] for c, _ in left_to_build(run, batch)))
        if not todo:
            return None
        refresh()
        if why := no_builds(run):
            return why
        if time.time() > until:
            return "out of time"
        if worst := next((n for n in todo if tries.get(n, 0) >= 3), None):
            return f"{worst} couldn't be built in three tries"
        go = todo[:min(jobs, max(1, (decks_a_day(run) - builds_today()) // 2))]
        ps = [subprocess.Popen(["nice", "-n", "5", sys.executable, str(Path(__file__).resolve()), "_build", run["name"], batch, n], cwd=ROOT) for n in go]
        for n, p in zip(go, ps):
            tries[n] = tries.get(n, 0) + (p.wait() != 0)


def gather(run: dict, batch: str):
    """Commanders that can't be built, put in one file by the one process that owns the batch."""
    found = {x["commander"]: x["why"] for p in (folder(run, batch) / "builds").glob("*-out.json") if (x := load(p))}
    if found and found != dropped(run, batch):
        dump(folder(run, batch) / "dropped.json", found)


# ---------- playing ----------

def play(run: dict, batch: str, until: float) -> bool:
    """Play a batch to its end: 30 pairs of games for each commander. False when time ran out."""
    import ab
    out = folder(run, batch)
    cs = [c["name"] for c in of(run, batch) if c["name"] not in dropped(run, batch)]
    if not cs and not (out / "again.json").exists():  # all four can't be built: more likely the builder or this machine than the commanders
        why = "; ".join(sorted(set(dropped(run, batch).values())))
        dump(out / "again.json", {"why": why})
        for p in [out / "dropped.json", *(out / "builds").glob("*-out.json"), *(out / "builds").glob("*-tries.json")]:
            p.unlink(missing_ok=True)
        raise SystemExit(f"no commander of {batch} could be built: {why}. They get one more try, then the batch ends without them")
    if cs:
        n, keep = GAMES * len(cs), (ab.AB, ab.report)
        ab.AB, ab.report = out.parent, lambda name: ""  # nobody reads wins before the run is complete
        try:
            for again in range(2):  # games Forge failed on get one more try, then their pair is left out
                hours = (until - time.time()) / 3600
                if hours < 0.25:  # too short for a game to end
                    return False
                ab.run(batch, [str(path_of(run, batch, c, "a")) for c in cs], [str(path_of(run, batch, c, "b")) for c in cs], n, True,
                       sim.default_parallel(), hours, 900)
                have = {g["id"] for g in ab.games(batch)}
                missing = [f"{batch}-{i:04d}-{s}" for i in range(n) for s in "ab" if f"{batch}-{i:04d}-{s}" not in have]
                if not missing:
                    break
                failed = {g["id"] for g in ab.games(batch, "errors.jsonl")}
                if any(x not in failed for x in missing):  # not tried yet: the time was up, or Forge died
                    return False
            rules = json.loads((out / "test.json").read_text())["rules"]
        finally:
            ab.AB, ab.report = keep
    with gitlock:
        for p in list((out / "logs").glob("*.log.gz")):
            if not kept(p):
                p.unlink()
        shutil.rmtree(out / "decks", ignore_errors=True)
        dump(out / "done.json", {"commanders": cs, "rules": rules if cs else None, "at": utc("%Y-%m-%dT%H:%M:%SZ")})
    return True


def work(hours: float):
    """The machine's job: build a batch, play it while the next one is built, until the time is up or nothing is left."""
    until, me = time.time() + hours * 3600, load(LOCAL)["id"]
    os.environ.pop("ANTHROPIC_API_KEY", None)  # never API credits
    os.environ.update(TRANSMUTE_NO_API="1", TRANSMUTE_USAGE="lab", LESSON_PLACE=me)
    stop_beat = threading.Event()

    def beat():
        while not stop_beat.wait(BEAT):
            try:
                if run := open_run():
                    if gone := overtaken(run, me):
                        dump(LOCAL, {**load(LOCAL), "gone": [str(folder(run, b).relative_to(ROOT)) for b in gone]})  # end puts them back
                        print(f"lessons: STOPPED: another machine has taken over {', '.join(gone)}", flush=True)
                        os.killpg(os.getpgid(0), signal.SIGTERM)
                    claim(run, None)
                    refresh()
            except (Exception, SystemExit) as e:  # noqa: BLE001  (a missed push is made up by the next)
                print(f"lessons: {e}", flush=True)

    threading.Thread(target=beat, daemon=True).start()
    try:
        while True:
            for x in settle():
                print(f"lessons: {x}", flush=True)
            run = open_run()
            if not run:
                return print("lessons: NOTHING LEFT to play", flush=True)
            if time.time() > until - 0.3 * 3600:
                return print("lessons: OUT OF TIME", flush=True)
            if changed := builder_changed(run["commit"]):
                return print(f"lessons: STUCK: the builder isn't the round's any more ({', '.join(changed[:5])})", flush=True)
            batch = claim(run, next(iter(free(run, me)), "any"))
            if not batch:
                return print("lessons: every batch left is on another machine", flush=True)
            if why := build(run, batch, sim.default_parallel(), until):
                return print(f"lessons: WAIT: {why}", flush=True)
            ahead = None
            if until - time.time() > 2 * 3600 and (nxt := claim(run, "any")) and nxt != batch:
                ahead = threading.Thread(target=lambda b=nxt: print(f"lessons: {b}: {build(run, b, 1, until - 1800) or 'built'}", flush=True))
                ahead.start()
            before = len(rows(folder(run, batch) / "games.jsonl"))
            ended = play(run, batch, until)
            if ahead:
                ahead.join()
            save(f"Lesson tests: {batch} {'played' if ended else 'goes on later'}")
            if sealed() and played(run):
                print(f"lessons: PLAYED: {run['name']} has all its games. {CLOSED}" + (f" {w}." if (w := thin(run)) else ""), flush=True)
            if not ended and time.time() < until - 0.3 * 3600 and len(rows(folder(run, batch) / "games.jsonl")) == before:
                return print(f"lessons: STUCK: Forge finished no game of {batch}", flush=True)
    except SystemExit as e:
        print(f"lessons: STUCK: {e}", flush=True)
    finally:
        stop_beat.set()


CLOSED = "Its result stays closed until the owner's predictions are recorded."


def settle() -> list[str]:
    """What follows from the games that are in: results, unless they are closed, and the next run if the rules let it start by itself."""
    out = []
    if not sealed():
        for run in [r for r in runs().values() if played(r) and not result(r["name"])]:
            r = score(run)
            if not save(f"Lesson tests: {run['name']} is judged"):
                raise SystemExit(f"{run['name']} has a result that couldn't be pushed")
            have, x = runs(), f"RESULT {run['name']}: {r['says']}"
            if run["name"] == list(have)[-1]:
                if quiet(have) == QUIET_ROUNDS and run["stage"] != "groups" and not following(have):
                    x += f" That is {QUIET_ROUNDS} rounds in a row that changed nothing, so these tests now get half their share of the games."
                if why := ask(run, r):
                    x += f" Next: {why}."
            out.append(x)
    if (nxt := following(runs())) and not waits():
        out.append(f"NEXT: {write(*nxt, None)['name']} is written down")
    return out


def following(have: dict[str, dict]) -> tuple[str, str] | None:
    """(round, stage) of the run that the last one leads to by itself, or None: the round is over, or it waits for the owner."""
    last = next(reversed(have.values()), None)
    if not last or not closed(last) or last["stage"] == STAGES[-1]:
        return None
    r = result(last["name"])
    # While results are closed the single lessons follow the groups whatever those showed, and the list run waits: whether there is one would say something
    if (r and ask(last, r)) or (not r and (last["stage"] != "groups" or thin(last))):
        return None
    return last["round"], STAGES[STAGES.index(last["stage"]) + 1]


# ---------- the result ----------

def solve(x: list[list[float]], y: list[float]) -> tuple[list[float], list[float], int]:
    """Least squares without a constant: the estimates, their standard errors and the degrees of freedom."""
    k, n = len(x[0]), len(x)
    a = [[sum(r[i] * r[j] for r in x) for j in range(k)] + [float(i == j) for j in range(k)] for i in range(k)]
    for i in range(k):
        p = max(range(i, k), key=lambda r: abs(a[r][i]))
        if abs(a[p][i]) < 1e-9:
            raise SystemExit("Two lessons were always flipped together: they can't be told apart")
        a[i], a[p] = a[p], a[i]
        a[i] = [v / a[i][i] for v in a[i]]
        for r in range(k):
            if r != i and a[r][i]:
                a[r] = [v - a[r][i] * w for v, w in zip(a[r], a[i])]
    inv, xy = [r[k:] for r in a], [sum(r[i] * v for r, v in zip(x, y)) for i in range(k)]
    b = [sum(inv[i][j] * xy[j] for j in range(k)) for i in range(k)]
    s2 = sum((v - sum(p * q for p, q in zip(r, b))) ** 2 for r, v in zip(x, y)) / (n - k)
    return b, [math.sqrt(s2 * inv[i][i]) for i in range(k)], n - k


def bar(df: int, p: float = SURE) -> float:
    """Student's t, one-sided: how many standard errors ahead is enough (its usual expansion around the normal)."""
    z = NormalDist().inv_cdf(1 - p)
    return z + (z**3 + z) / (4 * df) + (5 * z**5 + 16 * z**3 + 3 * z) / (96 * df**2)


def pairs(run: dict) -> dict[str, dict]:
    """Commander -> its finished pairs of games and the wins of each deck."""
    out = {}
    for b in batches(run):
        cs = load(folder(run, b) / "done.json")["commanders"]
        by: dict[int, dict] = {}
        for g in rows(folder(run, b) / "games.jsonl"):
            by.setdefault(g["block"], {})[g["side"]] = g
        for two in by.values():
            if len(two) == 2:
                v = out.setdefault(cs[two["a"]["pair"]], {"n": 0, "a": 0, "b": 0})
                v["n"] += 1
                for s in "ab":
                    v[s] += two[s]["winner"] == two[s]["seat"]
    return out


def judge(run: dict, got: dict[str, dict], shapes: dict[str, dict], earlier: dict[str, dict]) -> dict:
    """The run's result: for every factor how many points of win rate it adds, in the decks it's for.
    earlier: for a lesson with a second look, its first result."""
    cs = [c for c in run["commanders"] if got.get(c["name"], {}).get("n", 0) >= GAMES * 2 // 3]
    ids = [f["id"] for f in run["factors"]]
    x = [[float(c["flips"].get(i, 0)) for i in ids] for c in cs]
    if len(cs) < len(ids) + 10:
        nothing = {"gap": 0.0, "se": 99.0, "commanders": 0, "bar": 99.0, "verdict": "can't tell"}  # so wide that a second look leans on itself alone
        return {"factors": {i: dict(nothing) for i in ids}, "commanders": len(cs), "games": 2 * sum(got[c["name"]]["n"] for c in cs),
                "look": f"only {len(cs)} of {len(run['commanders'])} commanders have games enough", **({"passed": False} if run["stage"] == "list" else {})}
    est, se, df = solve(x, [100 * (got[c["name"]]["a"] - got[c["name"]]["b"]) / got[c["name"]]["n"] for c in cs])
    out = {}
    for j, f in enumerate(run["factors"]):
        gap, err, need = est[j], se[j], bar(df)
        r = {"gap": round(gap, 2), "se": round(err, 2), "commanders": sum(bool(r[j]) for r in x)}
        if f["id"] in earlier:
            one = earlier[f["id"]]
            w = [1 / max(one["se"], 0.01) ** 2, 1 / err ** 2]
            gap, err, need = (w[0] * one["gap"] + w[1] * gap) / sum(w), sum(w) ** -0.5, AGAIN
            r |= {"both": {"gap": round(gap, 2), "se": round(err, 2)}}
        r["bar"] = round(need * err, 2)
        r["verdict"] = "helps" if gap >= need * err else "hurts" if gap <= -need * err else "can't tell"
        if (m := f.get("moves")) and len(both := [(c, shapes[c["name"]]) for c in cs if len(shapes.get(c["name"], {})) == 2]) > len(ids) + 10:
            e, s, d = solve([[float(c["flips"].get(i, 0)) for i in ids] for c, _ in both], [v["a"][m[0]] - v["b"][m[0]] for _, v in both])
            r["decks"] = {"what": m[0], "change": round(e[j], 2), "moved": e[j] * m[1] >= bar(d) * s[j]}
        out[f["id"]] = r
    lost = 1 - len(cs) / len(run["commanders"])
    return {"factors": out, "commanders": len(cs), "games": 2 * sum(got[c["name"]]["n"] for c in cs),
            **({"look": f"{lost:.0%} of the commanders dropped out"} if lost > LOST else {}),
            **({"passed": out["new-list"]["verdict"] == "helps"} if run["stage"] == "list" else {})}


def score(run: dict) -> dict:
    """Judge a run, once: when every batch is finished, never before."""
    if r := result(run["name"]):
        return r
    if sealed():
        raise SystemExit(f"{run['name']} isn't judged yet. {CLOSED}")
    if waiting := [b for b in batches(run) if not done(run, b)]:
        raise SystemExit(f"{run['name']} isn't finished: {len(waiting)} of {len(batches(run))} batches to go. Nobody looks at it before then.")
    if len(rules := {load(folder(run, b) / "done.json")["rules"] for b in batches(run)} - {None}) > 1:
        raise SystemExit(f"STUCK: {run['name']} was played under {len(rules)} versions of Forge or our AI rules: {'; '.join(sorted(rules))}")
    shapes: dict[str, dict] = {}
    aside: dict[str, int] = {}
    for b in batches(run):
        for v in rows(folder(run, b) / "builds.jsonl"):
            shapes.setdefault(v["commander"], {})[v["side"]] = v["shape"]
            for t in v.get("aside", []):
                aside[t] = aside.get(t, 0) + 1
    from lessontest import words
    earlier = {}
    for f in run["factors"] if run["stage"] == "single" else []:
        for old in (r for r in runs().values() if r["stage"] == "single" and r["number"] < run["number"]):
            if x := next((g for g in old["factors"] if words(g["adds"][0]) == words(f["adds"][0])), None):
                earlier[f["id"]] = result(old["name"])["factors"][x["id"]]
    r = judge(run, pairs(run), shapes, earlier)
    for f in run["factors"] if run["stage"] == "single" else []:
        if n := aside.get(f["adds"][0]):
            r["factors"][f["id"]]["set_aside"] = n
    r |= {"says": says(run, r), "finished": utc("%Y-%m-%dT%H:%M:%SZ")}
    dump(LAB / run["name"] / "result.json", r)
    (LAB / run["name"] / "report.md").write_text(report(run, r))
    return r


def says(run: dict, r: dict) -> str:
    """The result in a sentence or two."""
    names = lambda v: ", ".join(k for k, x in r["factors"].items() if x["verdict"] == v) or "none"  # noqa: E731
    if run["stage"] == "list":
        x = r["factors"]["new-list"]
        return f"The new list {'beats' if r['passed'] else 'does not clearly beat'} today's: {x['gap']:+.1f} points, the bar was +{x['bar']:.1f}."
    n = sum(x["verdict"] == "can't tell" for x in r["factors"].values())
    return f"Helps: {names('helps')}. Hurts: {names('hurts')}. Can't tell: {n} of {len(r['factors'])}."


def report(run: dict, r: dict) -> str:
    by = {f["id"]: f for f in run["factors"]}
    lines = [f"# Lesson tests: {run['name']}", "", r["says"], "",
             f"{r['commanders']} commanders, {r['games']:,} games. Points of win rate, in the decks each one is for. Built from {run['commit'][:7]}.", ""]
    if r.get("look"):
        lines += [f"**Needs a look first:** {r['look']}.", ""]
    lines += ["| What | Commanders | Points | Give or take (95%) | Bar | Result | Did it change the decks? |", "|---|---|---|---|---|---|---|"]
    for k, x in sorted(r["factors"].items(), key=lambda kv: -kv[1]["gap"]):
        d = x.get("decks")
        moved = "not checked" if not d else f"{'yes' if d['moved'] else 'not clearly'} ({d['what']} {d['change']:+.1f})"
        two = f" (both rounds {x['both']['gap']:+.1f})" if x.get("both") else ""
        verdict = x["verdict"] + (" (Forge's AI plays these cards badly)" if by[k].get("hard") and x["verdict"] != "helps" else "")
        lines.append(f"| {k} | {x['commanders']} | {x['gap']:+.1f}{two} | {1.96 * x['se']:.1f} | {x['bar']:.1f} | {verdict} | {moved} |")
    lines += ["", "## Word for word", ""]
    for f in run["factors"]:
        lines += [f"**{f['id']}** ({'live' if f['live'] else 'new'}; {f['for']})", *[f"- {t}" for t in f["adds"]], *[f"- taken out: {t}" for t in f.get("cuts", [])], ""]
    return "\n".join(lines)


def measured(folder_: str) -> dict:
    """What lessonround.py scores the predictions with: the lessons of one round of predictions (`asked` in the lesson file)."""
    import hashlib
    out = {}
    for run in runs().values():
        r = result(run["name"])
        for f in run["factors"] if run["stage"] == "single" and r else []:
            if f.get("asked") == folder_:
                x = r["factors"][f["id"]]
                out[f["id"]] = {"gap": x["gap"], "se": x["se"], "asked": hashlib.sha256(f"{f['adds'][0]}\nFor: {f['for']}".encode()).hexdigest()}
    return out


# ---------- after a passed round ----------

def new_file(old: str, adds: list[str], cuts: list[str]) -> str:
    """data/lessons/_all.json with the round's change and nothing else."""
    live = json.loads(old)["lessons"]
    if gone := [x for x in cuts if x not in live] + [x for x in adds if x in live]:
        raise SystemExit(f"The lesson file has changed since the round: {gone[0][:60]!r}")
    return json.dumps({"lessons": [x for x in live if x not in cuts] + adds}, indent=1, ensure_ascii=False) + ("\n" if old.endswith("\n") else "")


def pr(round_: str, go: str | None = None) -> Path:
    fetch()
    run, r = runs().get(f"{round_}-list"), result(f"{round_}-list")
    if not r or not r["passed"]:
        raise SystemExit(f"{round_} hasn't passed" + (f": {r['says']}" if r else ": its last run has no result"))
    if r.get("look") and not go:
        raise SystemExit(f"{r['look']}: whether the result counts is the owner's decision (--go with their words)")
    f, tree, branch = run["factors"][0], ROOT.parent / f"{ROOT.name}-lessons-{round_}", f"lessons/{round_}"
    git("worktree", "add", "-q", "-B", branch, str(tree), "origin/main")
    path = tree / SHARED
    path.write_text(new_file(path.read_text(), f["adds"], f["cuts"]))
    x, one = r["factors"]["new-list"], result(f"{round_}-single")
    note = [f"# Lessons from the lesson tests, round {round_}", "",
            f"Decks built with the new list win {x['gap']:+.1f} points more than with today's (the bar was +{x['bar']:.1f}), over {r['games']:,} games "
            f"and {r['commanders']} commanders none of the single tests used. The games are on `{BRANCH}`, in `data/sims/lessons/`.", ""]
    single = runs()[f"{round_}-single"]
    for what, texts in (("Added", f["adds"]), ("Taken out", f["cuts"])):
        for t in texts:
            k = next(g["id"] for g in single["factors"] if g["adds"][0] == t)
            note += [f"- **{what}** ({one['factors'][k]['gap']:+.1f} points alone): {t}"]
    (tree / "data" / "lessons" / f"{utc()}-lesson-tests-{round_}.md").write_text("\n".join(note) + "\n")
    print(f"Ready in {tree} on {branch}. Look at the diff, run npm test there, then push it and open the PR. The owner merges it.")
    return tree


# ---------- what the lab's daily email says about it ----------

def news(now: float) -> dict[str, str]:
    """Name -> a line for the day's note, from the branch as it is on GitHub: new results, how many games while results are closed, or that
    nothing has played for a day. Nothing at all before the start."""
    git("fetch", "-q", "origin", "+refs/heads/main:refs/remotes/origin/main")
    b, top = budget(), "data/sims/lessons"
    if now < instant(b["starts"]) or not b["share"].get("lessons"):
        return {}
    git("fetch", "-q", "origin", f"+refs/heads/{BRANCH}:refs/remotes/origin/{BRANCH}", ok=True)
    names = git("ls-tree", "-r", "--name-only", f"origin/{BRANCH}", "--", f"{top}/", ok=True).splitlines()
    get = lambda f: json.loads(git("show", f"origin/{BRANCH}:{f}"))  # noqa: E731
    closed_ = f"{top}/decisions.json" not in names
    out, ended = {}, 0
    for f in (x for x in names if x.endswith("/result.json")):
        r, name = get(f), f.split("/")[-2]
        if r["finished"] >= utc("%Y-%m-%dT%H:%M:%SZ", now - 36 * 3600):
            out[name] = f"**{r['says']}** Lesson tests `{name}`, {r['games']:,} games. Report: `{top}/{name}/report.md` on `{BRANCH}`."
    if closed_:  # counts only
        n = sum(len(git("show", f"origin/{BRANCH}:{x}").splitlines()) for x in names if x.endswith("/games.jsonl"))
        out = {BRANCH: f"**Lesson tests: {n:,} games played**, on `{BRANCH}`. Results stay closed until your predictions are in."}
    todo = 0
    for f in (x for x in names if x.endswith("/run.json")):
        run = get(f)
        ended += all(f"{top}/{run['name']}/{x}/done.json" in names for x in batches(run))
        todo += 1
        gone = sum(len(get(x)) for x in names if x.startswith(f"{top}/{run['name']}/") and x.endswith("/dropped.json"))
        later = any(f"{top}/{run['round']}-{x}/run.json" in names for x in STAGES[STAGES.index(run["stage"]) + 1:])  # the owner let it go on
        if closed_ and not later and gone > LOST * len(run["commanders"]):
            out[run["name"]] = f"**{gone} of the {len(run['commanders'])} commanders of `{run['name']}` couldn't be built.** That needs a look."
    quiet_since = max([instant(b["starts"]), *(get(x)["beat"] for x in names if "/claims/" in x),
                       *(instant(to) for _, to in b.get("pauses", []) if instant(to) <= now)])
    if (not todo or ended < todo) and now - quiet_since > 24 * 3600:
        out[TASK] = f"**No machine has played lesson tests for a day.** The scheduled task `{TASK}` may be off."
    return out


def note():
    """Put the news under "## Lesson tests" in today's note of the lab: the recap email shows it. Reads the branch, changes nothing on it."""
    from lessontest import add_line
    got = news(clock())
    if not got:
        return print("Nothing to add.")
    path = sim.SIMS / "notes" / f"{utc()}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = path.read_text() if path.exists() else f"# Simulated games: {utc()}\n"
    for name, item in got.items():
        text = add_line(text, name, item)
        print(item)
    path.write_text(text)


# ---------- one session ----------

def running(pid: int | None) -> bool:
    try:
        os.killpg(pid or 0, 0) if pid else None
        return bool(pid)
    except (ProcessLookupError, PermissionError):
        return False


def on_branch() -> bool:
    """Bring the branch here. False when there is none, so no run is written yet."""
    if not bring():
        return False
    if git("diff", "--name-only", "HEAD", "origin/main", "--", *OWN):  # a fix to this script counts at once: it builds no deck differently
        git("checkout", "-q", "origin/main", "--", *OWN)
        git("commit", "-q", "-m", "Lesson tests: this script as on main", "--", *OWN)
    return True


def check():
    if running((load(LOCAL) or {}).get("pid")):
        return print("BUSY: playing here")
    fetch()
    if why := shut():
        return print(f"NONE: {why}")
    with visit() as stay:
        if not on_branch() or not runs():
            if why := waits():
                return print(f"NONE: {why}")
            write("first", None, None)
        for x in settle():  # also what a session left open that ended between the last game and the result, or between two runs
            print(x)
        print(now := state())
        if now.startswith("FREE"):
            stay.append(now)


def start(hours: float):
    if running((load(LOCAL) or {}).get("pid")):
        return print("Already playing here")
    if not on_branch():
        raise SystemExit("NONE: no lesson run is written down yet")
    if not (s := state()).startswith("FREE"):
        raise SystemExit(s)
    sim.check_forge_build()  # before anything is claimed: a machine without Forge or card data can build nothing
    if not (sim.DATA / "scryfall" / "oracle-cards.jsonl.gz").exists():
        raise SystemExit("No card data here: run python3 pipeline/fetch.py first")
    run, hours = open_run(), time_left(hours)
    dump(LOCAL, {"id": secrets.token_hex(4), "until": time.time() + hours * 3600, "log": LOG.stat().st_size if LOG.exists() else 0})
    if not claim(run, "any"):
        LOCAL.unlink(missing_ok=True)
        raise SystemExit("BUSY: another machine was faster")
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"} | {"TRANSMUTE_NO_API": "1"}
    with open(LOG, "a") as log:
        p = subprocess.Popen([sys.executable, "-u", str(Path(__file__).resolve()), "_work", f"{hours:.2f}"], cwd=ROOT, env=env,
                             stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    dump(LOCAL, {**load(LOCAL), "pid": p.pid})
    print(f"PLAYING {run['name']} for up to {hours:.1f} hours")


def status():
    me = load(LOCAL) or {}
    for n, run in runs().items():
        if result(n) or played(run):
            print(f"{n}: finished. {result(n)['says'] if result(n) else CLOSED if sealed() else 'The next check works out its result.'}")
            continue
        g = sum(len(rows(folder(run, b) / "games.jsonl")) for b in batches(run))
        print(f"{n}: {sum(done(run, b) for b in batches(run))} of {len(batches(run))} batches, {g:,} of {2 * GAMES * len(run['commanders']):,} games, "
              f"{sum(len(dropped(run, b)) for b in batches(run))} commanders dropped out")
    share, cost = usage_today()
    print(f"New decks today: {builds_today()}. Claude today, the lab's games and these: "
          + (f"about {share:.0f}% of the week (limit {CAP}%)" if share is not None else "not known") + f"; these ${cost:.0f} at list prices, nothing is paid")
    if me:
        print("PLAYING" if running(me.get("pid")) else "NOT PLAYING: run end", f"{max(0, (me['until'] - time.time()) / 60):.0f} min left" if me.get("until") else "")
        tell(me)


def tell(me: dict):
    """What this session has to pass on: every result and every stop, then the last line."""
    text = LOG.read_bytes()[me.get("log", 0):].decode(errors="replace").splitlines() if LOG.exists() else []
    text = [x for x in text if x.startswith("lessons:")]
    for x in [x for x in text[:-1] if x.startswith(("lessons: RESULT", "lessons: STUCK", "lessons: PLAYED"))] + text[-1:]:
        print(x)


def end():
    me = load(LOCAL)
    if not me:
        return print("Nothing is playing here.")
    if running(me.get("pid")):
        os.killpg(me["pid"], signal.SIGTERM)
        for _ in range(30):
            if not running(me["pid"]):
                break
            time.sleep(1)
        else:
            os.killpg(me["pid"], signal.SIGKILL)
    for d in me.get("gone", []):  # the other machine's version is the one that counts
        shutil.rmtree(ROOT / d, ignore_errors=True)
        if refresh():
            git("checkout", "-q", f"origin/{BRANCH}", "--", d, ok=True)
    mine_ = LAB / "claims" / f"{me['id']}.json"
    if mine_.exists():
        dump(mine_, {**load(mine_), "batches": [], "done": round(time.time())})
    if not save("Lesson tests: a machine has stopped"):
        raise SystemExit(f"Couldn't push to {BRANCH}: the last games are only in this container. Run end again in a few minutes.")
    tell(me)
    LOCAL.unlink(missing_ok=True)
    print("Stopped; everything is pushed.")


def from_branch(fn):
    """For a command that only reads the runs: with the branch checked out while it reads, except in a session that plays, which is on it already."""
    if load(LOCAL):
        return fn()
    with visit():
        if not on_branch():
            raise SystemExit("No lesson run is written down yet")
        return fn()


def judged(name: str) -> str:
    if name not in runs():
        raise SystemExit(f"No run {name}: there are {', '.join(runs()) or 'none'}")
    r = score(runs()[name])
    if not save(f"Lesson tests: {name} is judged"):
        raise SystemExit("Not pushed: run it again")
    return r["says"]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for c in ("check", "status", "end", "note"):
        sub.add_parser(c)
    d = sub.add_parser("decide")
    d.add_argument("what", choices=("predictions",))
    d.add_argument("--words", required=True, help="what the owner said")
    sub.add_parser("start").add_argument("--hours", type=float, default=HOURS)
    w = sub.add_parser("write")
    w.add_argument("round")
    w.add_argument("stage", nargs="?", choices=STAGES)
    w.add_argument("--lessons")
    w.add_argument("--go", help="the owner's own words, when a run waits for their decision")
    sub.add_parser("score").add_argument("run")
    sub.add_parser("measured").add_argument("folder")
    x = sub.add_parser("pr")
    x.add_argument("round")
    x.add_argument("--go", help="the owner's own words, when the result needs a look")
    b = sub.add_parser("_build")
    for x in ("run", "batch", "commander"):
        b.add_argument(x)
    sub.add_parser("_work").add_argument("hours", type=float)
    a = ap.parse_args()
    if a.cmd == "start":
        start(a.hours)
    elif a.cmd == "write":
        if running((load(LOCAL) or {}).get("pid")):
            raise SystemExit("A run is playing here")
        write(a.round, a.stage, a.lessons, a.go)
    elif a.cmd == "decide":
        decide(a.what, a.words)
    elif a.cmd == "score":
        print(from_branch(lambda: judged(a.run)))
    elif a.cmd == "measured":
        if not (got := from_branch(lambda: measured(a.folder))):
            raise SystemExit(f"No results yet for the lessons of {a.folder}")
        print(json.dumps(got, indent=1))
    elif a.cmd == "pr":
        from_branch(lambda: pr(a.round, a.go))
    elif a.cmd == "_build":
        build_one(a.run, a.batch, a.commander)
    elif a.cmd == "_work":
        work(a.hours)
    elif a.cmd == "status":
        from_branch(status)
    else:
        {"check": check, "end": end, "note": note}[a.cmd]()


if __name__ == "__main__":
    main()
