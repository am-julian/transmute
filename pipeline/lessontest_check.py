"""Checks for lesson tests (lessontest.py): what may be tested, the result at the first pairs, the note's line, and the PR's
two files. No Forge, no Claude, no network."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ab  # noqa: E402
import cardbase  # noqa: E402
import lessontest as lt  # noqa: E402
import recap  # noqa: E402
import sim  # noqa: E402
import spellbook  # noqa: E402
import usage  # noqa: E402

fails = 0


def check(what: str, ok: bool):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {what}", file=sys.stderr)


def stops(fn, *args) -> str:
    """What a refusal says, or "" if it went through."""
    try:
        fn(*args)
    except SystemExit as e:
        return str(e) or "stopped"
    return ""


# What may be tested.
shared = ["Lands are cards.", "Name how the deck wins."]
failed = [{"name": "lessons-2026-12-25", "lessons": ["A value engine needs a finisher."], "result": {"verdict": "failed"}}]
check("a new lesson can be tested", lt.problems(["Slow builds need steady card draw."], shared, failed) == [])
check("a shared lesson can't", any("already a shared" in p for p in lt.problems(["lands are cards"], shared, [])))
check("a tested lesson isn't tested again", any("waits for the owner" in p for p in lt.problems(["A value engine needs a finisher"], shared, failed)))
check("a lesson is one line of 300", len(lt.problems(["x" * 301], [], [])) == 1 and len(lt.problems(["a\nb"], [], [])) == 1)
check("no lessons, no test", lt.problems([], shared, []) != [] and lt.problems(["A b.", "a b"], shared, []) != [])

# Which commanders.
built = [f"Commander {i}" for i in range(20)]
check("the name alone draws the commanders", lt.pick("lessons-x", built) == lt.pick("lessons-x", list(reversed(built)) + built[:3]))
check("six of them, and another test gets others", len(set(lt.pick("lessons-x", built))) == 6 and lt.pick("lessons-y", built) != lt.pick("lessons-x", built))
check("too few built: the test isn't written", "needs 6" in stops(lt.pick, "lessons-x", built[:5]))


# The result: at the first pairs, once.
def g(block, side, won, pair=0):
    return {"id": f"t-{block:04d}-{side}", "block": block, "side": side, "pair": pair, "seat": 1, "winner": 1 if won else 0, "seconds": 60}


def games(n, a_wins, b_wins, skip=()):
    """n blocks; A wins the first a_wins, B the first b_wins. `skip`: blocks where Forge failed on B's game."""
    return [g(i, s, i < (a_wins if s == "a" else b_wins), i % 6) for i in range(n) for s in "ab" if not (s == "b" and i in skip)]


spec = {"name": "t", "first": 150, "games": 300, "pass": 7.0, "lessons": ["A go-wide deck wants draw. It grows.", "Keep blockers back: two or more."],
        "commanders": ["A", "B", "C", "D", "E", "F"]}
check("no result before 150 pairs", lt.judge(spec, games(149, 30, 60), 6) is None)
r = lt.judge(spec, games(150, 40, 40), 6)
check("level at 150: failed there", r["verdict"] == "failed" and r["n"] == 150 and "not ahead" in r["why"])
check("ahead at 150: plays on", lt.judge(spec, games(299, 30, 60), 6) is None)
r = lt.judge(spec, games(300, 60, 81), 6)
check("+7 at 300 passes", r["verdict"] == "passed" and (r["n"], r["a"], r["b"], r["gap"]) == (300, 60, 81, 7.0) and r["at_half"]["n"] == 150)
check("+6.7 doesn't", lt.judge(spec, games(300, 60, 80), 6)["verdict"] == "failed")
check("nor does +7 on five decks", lt.judge(spec, games(300, 60, 81), 5)["verdict"] == "failed")
late = games(300, 60, 81) + [g(i, s, s == "b") for i in range(300, 340) for s in "ab"]
check("games after the first 300 pairs change nothing", lt.judge(spec, late, 6) == r)
moved = games(300, 60, 81, skip=(10,))[:-2] + [g(10, "b", False), g(299, "a", False), g(299, "b", False)]  # block 10 finished late
check("the half-way result stays as it was written down, whatever finishes later", lt.judge(spec, moved, 6, {"n": 150, "a": 60, "b": 61, "gap": 0.67})[
    "at_half"]["gap"] == 0.67 and lt.judge(spec, moved, 6, {"n": 150, "a": 60, "b": 60, "gap": 0.0})["verdict"] == "failed")
holes = games(303, 60, 81, skip=(10, 20, 200))  # three pairs lost to Forge, three played in their place
check("a pair Forge failed on is replaced by the next", lt.first(holes, 300)["n"] == 300 and lt.pairs_done(holes)[-1] == 302
      and lt.first(games(300, 60, 81, skip=(10,)), 300) is None)

# The note's line, as sim/LESSONS.md gives it and the recap email reads it.
r = {**r, "decks": 6}
passed = lt.line(spec, r)
check("a passed test's line", passed.startswith("**Passed, waits for the owner's merge: A go-wide deck wants draw; Keep blockers back, +7 points over 600 games.**")
      and "`t`" in passed and "81 of 300 (27%)" in passed)
check("a merged one's", lt.line(spec, r, "https://x/pull/9").startswith("**Merged: A go-wide deck wants draw; Keep blockers back, +7 points over 600 games.**"))
check("a failed one's", lt.line(spec, lt.judge(spec, games(150, 40, 38), 6)).startswith("**Failed: A go-wide deck wants draw; Keep blockers back, -1 points over 300 games.**"))
text = "# Simulated games: 2026-12-25\n\n## Batch\n\nwords\n\n## Proposed lessons\n\n1. **One.** x\n"
once = lt.add_line(text, "t", passed)
twice = lt.add_line(lt.add_line(once, "u", "**Failed: other.** Test `u`."), "t", lt.line(spec, r, "https://x/pull/9"))
check("the line goes under its own heading, and the rest of the note stays", once.startswith(text) and "\n## Lesson tests\n\n1. **Passed" in once)
check("a test has one line, the latest", twice.count("`t`") == 1 and "1. **Failed: other.**" in twice and "2. **Merged:" in twice)
mid = lt.add_line(once.replace("## Proposed lessons", "## Explore"), "t", passed) + "\n## Explore\n\nrows\n"
check("a later section stays after it", lt.add_line(mid, "u", "**Failed: other.** Test `u`.").endswith("2. **Failed: other.** Test `u`.\n\n## Explore\n\nrows\n"))
with tempfile.TemporaryDirectory() as tmp:
    (Path(tmp) / "notes").mkdir()
    (Path(tmp) / "notes" / "2026-12-25.md").write_text(twice)
    check("the recap email finds every test's line", recap.lessons(Path(tmp), "2026-12-25", "Lesson tests") == [
        "Failed: other.", "Merged: A go-wide deck wants draw; Keep blockers back, +7 points over 600 games."])

# The PR: the lessons at the end, word for word, and nothing else.
old = json.dumps({"lessons": shared}, indent=1, ensure_ascii=False)
new = lt.new_shared(old, spec["lessons"])
check("the tested lessons are added at the end", json.loads(new)["lessons"] == [*shared, *spec["lessons"]] and new.startswith(old[:-5]))
check("the file ends as it did", not new.endswith("\n") and lt.new_shared(old + "\n", ["x"]).endswith("\n"))
check("a lesson already there stops the PR", "Already in" in stops(lt.new_shared, old, [shared[0]]))
result = {**r, "finished": "2026-12-26T01:00:00Z"}
body = lt.pr_note({**spec, "written": "2026-12-25T10:00:00Z", "commit": "c" * 40, "source": "notes"}, result, "d" * 40, "https://github.com/o/r")
check("the dated note gives both win rates and links the games and both reports", all(x in body for x in (
    "81 of 300 (27%)", "60 of 300 (20%)", "https://github.com/o/r/commit/" + "d" * 40, "/t/report.md", "/t/report-150.md")))


# Writing down, in a repo of its own: the builder's commit, one test at a time, nothing after the first game, dry runs apart.
def sh(*args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


with tempfile.TemporaryDirectory() as tmp:
    origin, repo = Path(tmp) / "origin.git", Path(tmp) / "repo"
    sh("git", "init", "-q", "--bare", "-b", "main", str(origin), cwd=tmp)
    sh("git", "clone", "-q", str(origin), str(repo), cwd=tmp)
    for k, v in (("user.name", "t"), ("user.email", "t@t"), ("commit.gpgsign", "false")):
        sh("git", "config", k, v, cwd=repo)
    (repo / "pipeline").mkdir()
    (repo / "pipeline" / "x.py").write_text("1\n")
    (repo / "data" / "lessons").mkdir(parents=True)
    (repo / lt.SHARED).write_text(old)
    sh("git", "add", "-A", cwd=repo)
    sh("git", "commit", "-q", "-m", "main", cwd=repo)
    sh("git", "push", "-q", "origin", "HEAD:main", "HEAD:sims/daily", cwd=repo)
    keep = lt.ROOT, ab.AB, sim.SIMS, sim.EXPLORE_HISTORY, sim.CACHE, lt.utc, lt.twins, lt.spellbook_down, lt.ALLOWED, usage.paused
    usage.paused = lambda *a: None  # not this checkout's own usage log
    lt.ALLOWED = 1
    lt.ROOT, ab.AB, sim.SIMS, sim.EXPLORE_HISTORY, sim.CACHE = repo, repo / "data/sims/ab", repo / "data/sims", repo / "none.json", Path(tmp) / "cache"
    quiet, sys.stdout = sys.stdout, open(os.devnull, "w")
    try:
        six = [f"C{i}" for i in range(6)]
        up, down = lambda: None, lambda: "Commander Spellbook can't be reached"
        fair, unfair = lambda: (True, "0.7 points apart"), lambda: (False, "284 of 300 pairs")

        def says_next() -> str:
            """What `next` says to do, without its first line (the check on identical decks)."""
            with contextlib.redirect_stdout(io.StringIO()) as out:
                lt.next_()
            return out.getvalue().split("\n", 1)[1]

        lt.ALLOWED, lt.twins, lt.spellbook_down = 0, fair, up
        check("on hold: no test is written down, and next says why", "on hold" in stops(lt.write, ["New one."], "notes", six, "lessons-a", False, None)
              and says_next().startswith("NONE: no test may be written down now") and "on hold" in says_next())
        lt.ALLOWED = 1
        # Nothing is written down, and the games keep every core, until the check on identical decks is fair and builds can be checked.
        for what, lt.twins, lt.spellbook_down, why in (("the check on identical decks hasn't ended fair", unfair, up, "284 of 300"),
                                                       ("Commander Spellbook is out of reach", fair, down, "Spellbook")):
            check(f"{what}: no test is written down", why in stops(lt.write, ["New one."], "notes", six, "lessons-a", False, None) and not lt.tests())
            check(f"{what}: next says none, and every core", says_next().startswith("NONE: no test may be written down now") and why in says_next()
                  and "every core" in says_next())
        lt.twins, lt.spellbook_down = fair, up
        check("else next says one may be written down", "One may be written down" in says_next())
        check("fewer than six commanders: not written", "at least 6" in stops(lt.write, ["New one."], "notes", six[:5], "lessons-a", False, None))
        check("a real test can't choose its length", "dry runs" in stops(lt.write, ["New one."], "notes", six, "lessons-a", False, 10))
        check("a test is written down", stops(lt.write, ["New one."], "notes", six, "lessons-a", False, None) == "")
        s = lt.read("lessons-a", lt.SPEC)
        check("with the lessons, the commanders and main's commit", (s["lessons"], s["commanders"], s["commit"], s["first"], s["games"]) == (
            ["New one."], six, sh("git", "rev-parse", "origin/main", cwd=repo), 150, 300))
        check("it isn't on sims/daily until it is pushed", "isn't on" in (lt.written_down("lessons-a") or ""))
        sh("git", "add", "-A", cwd=repo)
        sh("git", "commit", "-q", "-m", "written down", cwd=repo)
        sh("git", "push", "-q", "origin", "HEAD:sims/daily", cwd=repo)
        check("then it is", lt.written_down("lessons-a") is None)
        check("one test at a time", "One test at a time" in stops(lt.write, ["Another."], "notes", six, "lessons-b", False, None))
        check("next says to run it, on fewer cores", says_next().startswith("RUN lessons-a") and "SIM_PARALLEL" in says_next())
        lt.spellbook_down = down
        check("Commander Spellbook goes down before the builds: the test waits, on no cores", says_next().startswith("WAIT lessons-a") and "every core" in says_next())
        check("and Claude isn't asked for a build that couldn't be checked", "Spellbook" in (lt.build(s) or ""))
        lt.spellbook_down = up
        usage.paused = lambda *a: "14% used"
        check("builds paused by the guardrail: it waits too", says_next().startswith("WAIT lessons-a") and "14% used" in says_next())
        usage.paused = lambda *a: None
        (ab.AB / "lessons-a" / lt.STUCK).write_text("STUCK: write it again")
        check("a stuck test isn't run", says_next().startswith("STUCK lessons-a") and "RUN" not in says_next())
        (repo / "pipeline" / "x.py").write_text("3\n")
        check("writing it again on a builder that isn't main's is refused, and clears nothing", "isn't main's" in stops(
            lt.write, ["New one."], "notes", six, None, True, None) and (ab.AB / "lessons-a" / lt.STUCK).exists())
        sh("git", "checkout", "-q", "--", "pipeline", cwd=repo)
        (ab.AB / "lessons-a" / lt.STUCK).unlink()

        def fails_to_build(*a, **k):
            raise RuntimeError("no answer")

        keep_build, keep_base, lt.build_side, cardbase.load = lt.build_side, cardbase.load, fails_to_build, lambda: None
        tries = [stops(lt.build, s, lambda *a, **k: None) for _ in range(lt.TRIES)]
        lt.build_side = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no game plan (Claude couldn't be reached)"))
        (ab.AB / "lessons-a" / "builds" / "tries.json").unlink()
        again = [stops(lt.build, s, lambda *a, **k: None) for _ in range(3 * lt.TRIES)]
        lt.build_side, cardbase.load = keep_build, keep_base
        check("no answer from Claude gets three times as many tries, not endless ones", again[:-1] == [""] * (3 * lt.TRIES - 1) and again[-1].startswith("STUCK"))
        check("a build that keeps failing stops the test, and doesn't ask Claude for ever", tries[:-1] == [""] * (lt.TRIES - 1) and tries[-1].startswith("STUCK")
              and "write" not in tries[-1])
        (ab.AB / "lessons-a" / "builds" / "tries.json").unlink()
        check("a dry run is apart from that, and short", stops(lt.write, ["Another."], "notes", six[:2], "dry-b", False, 4) == ""
              and lt.read("dry-b", lt.SPEC)["dry"] and [t["name"] for t in lt.tests()] == ["lessons-a"])
        check("a dry run is never noted or made a PR", "dry run" in stops(lt.note, "dry-b", None, "") and "no PR" in stops(lt.pr, "dry-b"))
        (repo / "pipeline" / "x.py").write_text("2\n")
        check("a changed builder stops the builds, before any game", "builder has changed" in stops(lt.build, s))
        check("and a test isn't written on a builder that isn't main's", "isn't main's" in stops(lt.write, ["Another."], "notes", six[:2], "dry-c", False, 4))
        sh("git", "checkout", "-q", "--", "pipeline", cwd=repo)
        check("before its first game a test can be written anew", stops(lt.write, ["New one, reworded."], "notes", six, None, True, None) == ""
              and "differs" in lt.written_down("lessons-a"))
        check("written anew but not pushed, it doesn't play", "Not playing" in stops(lt.run, "lessons-a", None, None))
        (ab.AB / "lessons-a" / "games.jsonl").write_text("")
        check("written anew, it is still the one open test", [t["name"] for t in lt.tests()] == ["lessons-a"] and lt.read("lessons-a", lt.SPEC)["lessons"] == ["New one, reworded."])
        check("after it, never", "can't change" in stops(lt.write, ["Third."], "notes", six, "lessons-a", True, None))
        lt.write_json(ab.AB / "lessons-a" / lt.RESULT, {**result, "verdict": "failed"})
        check("a failed lesson isn't written down again", "waits for the owner" in stops(lt.write, ["New one, reworded"], "notes", six, "lessons-c", False, None))
        check("one test, then the owner looks: a second isn't written down, on any day", "the owner allowed 1" in stops(
            lt.write, ["Another."], "notes", six, "lessons-2027-01-01", False, None) and [t["name"] for t in lt.tests()] == ["lessons-a"])
        (sim.SIMS / "notes").mkdir(exist_ok=True)
        (ab.AB / "lessons-a" / lt.RESULT).rename(ab.AB / "aside.json")
        lt.note("lessons-a", None, "", "Forge failed too often.")
        (ab.AB / "aside.json").rename(ab.AB / "lessons-a" / lt.RESULT)
        check("the recap email shows a stuck test", recap.lessons(sim.SIMS, lt.utc(), "Lesson tests") == ["Stuck: Forge failed too often."])
        check("a result no note gives yet is asked for, whatever else a note says of the test", says_next().startswith("NOTE lessons-a"))
        lt.note("lessons-a", None, "")
        check("and next says so", says_next().startswith("NONE: no test may be written down now") and "raised ALLOWED" in says_next() and "- lessons-a: failed" in says_next())
        lt.ALLOWED = 2
        check("once it is raised, one more may be", "One may be written down" in says_next())
        lt.ALLOWED = 1
        for f in ab.AB.glob("*"):
            sh("rm", "-rf", str(f), cwd=repo)
        check("a test whose folder is gone still counts", "the owner allowed 1" in stops(lt.write, ["Another."], "notes", six, "lessons-b", False, None))
        lt.ALLOWED = 2
        lt.write(["Another."], "notes", six, "lessons-b", False, None)
        lt.ALLOWED = 1
        check("a second one that got written anyway doesn't play", says_next().startswith("WAIT lessons-b") and not lt.allowed("lessons-b") and lt.allowed("lessons-a"))
        # A whole test, as the conditions for a merge read it. Day and names are fixed, so this never meets the test above.
        lt.utc = lambda fmt="%Y-%m-%d": "2027-01-02" if fmt == "%Y-%m-%d" else "2027-01-02T00:00:00Z"
        for f in ab.AB.glob("*"):
            sh("rm", "-rf", str(f), cwd=repo)
        lt.ALLOWED = 2
        check("the test that will pass is written down", stops(lt.write, spec["lessons"], "notes/2027-01-01.md #1, #2", six, None, False, None) == "")
        name, out = "lessons-2027-01-02", ab.AB / "lessons-2027-01-02"

        def push(message):
            sh("git", "add", "-A", cwd=repo)
            sh("git", "commit", "-q", "-m", message, cwd=repo)
            sh("git", "push", "-q", "origin", "HEAD:sims/daily", cwd=repo)

        def holds() -> list[str]:
            """Which conditions hold, by number, as `check` would print them."""
            return sorted({text[0] for ok, text in lt.conditions(name, None) if ok} - {text[0] for ok, text in lt.conditions(name, None) if not ok})

        push("written down")
        lt.twins = keep[-4]
        s = lt.read(name, lt.SPEC)
        played = games(300, 60, 81)
        (out / "games.jsonl").write_text("\n".join(map(json.dumps, played)) + "\n")
        lt.write_json(out / "test.json", {"rules": "r", "same_seed": True, "decks": [[f"{c}-base@1", f"{c}-lessons@2"] for c in six]})
        lt.write_json(out / lt.GATE, lt.short(lt.first(played, 150)))
        lt.write_json(out / lt.RESULT, {**lt.judge(s, played, 6), "decks": 6, "finished": "2027-01-02T00:00:00Z", "pairs_played": 300, "forge_failed": 0})
        check("no PR before the result is on sims/daily", "isn't on sims/daily" in stops(lt.pr, name))
        check("before the check on identical decks has finished, only the test's own conditions hold", holds() == ["3", "4", "5"])

        def twin_games(extra):
            return "\n".join(json.dumps(g(i, x, i < 60 + (extra if x == "b" else 0), i % 6)) for i in range(300) for x in "ab")

        (ab.AB / lt.TWINS).mkdir()
        (ab.AB / lt.TWINS / "games.jsonl").write_text(twin_games(20))
        lt.write_json(ab.AB / lt.TWINS / "test.json", {"same_seed": True, "timeout": 900, "decks": [[c, c] for c in six]})
        lt.note(name, None, "")
        check("identical decks 6.7 points apart, and the result noted: all but the PR hold", holds() == ["1", "2", "3", "4", "5"])
        check("but without a PR nothing may merge", stops(lt.check, name, None) != "")
        (ab.AB / lt.TWINS / "games.jsonl").write_text(twin_games(21))
        check("identical decks 7 points apart: the test isn't proven fair", "1" not in holds())
        short_by = lambda extra: "\n".join(twin_games(extra).splitlines()[:-1]) + "\n"  # noqa: E731  (the last pair lost its second game)
        (ab.AB / lt.TWINS / "games.jsonl").write_text(short_by(19))
        check("a pair short, and Forge didn't fail on it: not finished", "1" not in holds())
        (ab.AB / lt.TWINS / "errors.jsonl").write_text(json.dumps(g(299, "b", False)) + "\n")
        check("a pair Forge failed on counts the worst way: 19 wins apart still holds", "1" in holds() and "6.7 points" in lt.twins()[1])
        (ab.AB / lt.TWINS / "games.jsonl").write_text(short_by(20))
        check("and 20 doesn't", "1" not in holds())
        (ab.AB / lt.TWINS / "errors.jsonl").unlink()
        (ab.AB / lt.TWINS / "games.jsonl").write_text(twin_games(20))
        lt.write_json(ab.AB / lt.TWINS / "test.json", {"same_seed": True, "timeout": 600, "decks": [[c, c] for c in six]})
        check("identical decks played another way prove nothing", "1" not in holds())
        push("result")
        check("the PR's branch is made from main", stops(lt.pr, name) == "")
        tree = sim.CACHE / "lessontest" / f"pr-{name}"
        check("it holds the lessons and one dated note, nothing else", sh("git", "diff", "--name-only", "origin/main", "HEAD", cwd=tree).split() == [
            "data/lessons/2027-01-02-lessons-2027-01-02.md", lt.SHARED] and json.loads((tree / lt.SHARED).read_text())["lessons"] == [*shared, *spec["lessons"]])
        sh("git", "worktree", "remove", "--force", str(tree), cwd=repo)
        lt.write_json(out / lt.SPEC, {**s, "lessons": ["Another lesson."]})
        push("the test's file changed after its games")
        check("a test whose file changed after its first game may not merge", "3" not in holds())
    finally:
        sys.stdout.close()
        sys.stdout = quiet
        lt.ROOT, ab.AB, sim.SIMS, sim.EXPLORE_HISTORY, sim.CACHE, lt.utc, lt.twins, lt.spellbook_down, lt.ALLOWED, usage.paused = keep

# The lab never spends API credits, and a test plays as the check on identical decks did.
src = (Path(__file__).resolve().parent / "lessontest.py").read_text()
check("a test's builds never use the API", 'os.environ.pop("ANTHROPIC_API_KEY", None)' in src and 'TRANSMUTE_NO_API="1"' in src)
keep_find, spellbook.find = spellbook.find, lambda *a: None
check("Commander Spellbook out of reach is noticed", "can't be reached" in (lt.spellbook_down() or ""))
spellbook.find = lambda *a: {"included": [], "near": []}
check("and within reach, too", lt.spellbook_down() is None)
spellbook.find = keep_find
check("on hold until the study of the Dec 25 losses is in, then one test until the owner raises it", lt.ALLOWED == 0)
check("the bar is ab.py's", (lt.FIRST, lt.GAMES, lt.DECKS, lt.PASS) == (150, 300, 6, 7.0))

if fails:
    sys.exit(1)
print("lessontest_check: all passed")
