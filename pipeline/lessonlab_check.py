"""Checks for the lesson tests (lessonlab.py): who gets which lessons, the result, the order of the runs, two machines on one
branch, and a whole first round with made-up games. No Forge, no Claude, no network."""
import contextlib
import io
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

os.environ["SHIFT_PAUSE"] = "0"
sys.path.insert(0, str(Path(__file__).resolve().parent))
import lessonlab as ll  # noqa: E402
import lessontest  # noqa: E402
import openbuild  # noqa: E402

fails = 0


def check(what: str, ok: bool):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {what}", file=sys.stderr)


def stops(fn, *args) -> str:
    """What a refusal says, or "" if it went through."""
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            fn(*args)
    except SystemExit as e:
        return str(e) or "stopped"
    return ""


# The lesson file of the first round, against the live lessons.
# From its start on, the live lessons may change: the first round has its own copy.
first = json.loads(ll.FIRST.read_text())
live = json.loads((ll.ROOT / ll.SHARED).read_text())["lessons"]
check("every live lesson is in one group, or on in every deck", ll.utc() >= "2027-01-01" or sorted([*first["always"], *(x for g in first["groups"].values() for x in g)]) == sorted(live))
check("the single lessons can be tested as they are", ll.utc() >= "2027-01-01" or ll.problems(first["lessons"], live, []) == [])
check("the owner's own notes are never tested one by one", any("the owner's own" in p for p in ll.problems(
    [{"id": "x", "fit": "every", "for": "all", "live": True, "text": first["groups"]["notes"][0]}], live, [])))
new = {"id": "x", "fit": "every", "for": "Every deck", "text": "Play good cards."}
check("a round takes one lesson or many", ll.problems([new], live, []) == [] and ll.problems([], live, []) != []
      and ll.problems([{**new, "id": f"x{i}", "text": f"Lesson {i}."} for i in range(ll.MOST + 1)], live, []) != [])
check("a lesson needs to say who it is for, and a fit we know", ll.problems([{**new, "fit": "some"}], live, []) != [] and ll.problems([{**new, "for": ""}], live, []) != [])

# Nothing the lab runs knows of these tests. Its own share of the budget is read by budget.py alone (stylelab_check.py checks the clock).
code = {p.name: p.read_text() for p in [*(ll.ROOT / "pipeline").glob("*.py"), ll.ROOT / "scripts" / "daily-sim.sh"]}
check("no script of the lab uses this one", not [n for n, t in code.items() if not n.startswith("lessonlab") and "lessonlab" in t])
check("and only budget.py opens the budget", not [n for n, t in code.items() if not n.startswith("lessonlab") and n != "budget.py" and 'game-budget.json"' in t])
check("the one-by-one test stays on hold", lessontest.ALLOWED == 0)

# Who gets which lessons.
run = {"base": ["a", "b", "c"], "factors": [{"id": "b", "live": True, "adds": ["b"]}, {"id": "n", "live": False, "adds": ["n"]}]}
both = [ll.lessons_for(run, {"flips": {"b": 1, "n": -1}}, s) for s in "ab"]
check("the two decks get opposite halves", both == [["a", "b", "c"], ["a", "c", "n"]])
check("a lesson that doesn't fit stays as today in both", [ll.lessons_for(run, {"flips": {}}, s) for s in "ab"] == [["a", "b", "c"]] * 2)
swap = {"base": ["a", "b", "c"], "factors": [{"id": "new-list", "live": False, "adds": ["n"], "cuts": ["b"]}]}
check("the new list puts in what helped and takes out what hurt", [ll.lessons_for(swap, {"flips": {"new-list": -1}}, s) for s in "ab"] == [["a", "b", "c"], ["a", "c", "n"]])
pool = [{"name": f"C{i}", "facts": {"colours": 1 + i % 5}} for i in range(100)]
fs = [{"id": "x", "fit": "every"}, {"id": "y", "fit": "three-colours", "not": ["C2"]}]
drawn = ll.draw("t", pool, 40, fs)
check("the run's name alone draws the commanders and the coins", drawn == ll.draw("t", pool[::-1], 40, fs) and drawn != ll.draw("u", pool, 40, fs) and len({c["name"] for c in drawn}) == 40)
check("a coin only where the lesson fits", all(("y" in c["flips"]) == (int(c["name"][1:]) % 5 >= 2 and c["name"] != "C2") for c in drawn))
check("one lesson's fit doesn't move another's coins", [c["flips"]["x"] for c in drawn] == [c["flips"]["x"] for c in ll.draw("t", pool, 40, [fs[0], {**fs[1], "fit": "every"}])])
card = lambda t, c, *r: {"type": t, "cmc": c, "roles": list(r)}  # noqa: E731
f = ll.facts({"commander": {"name": "Kolo, the Loud", "ci": "BRG"}, "theme": "tokens", "plan": {"line": "Kolo hits hard.", "steps": [{"label": "Drain the table"}]},
              "cards": [card("Creature — Elf", 1, "ramp"), card("Sorcery // Land", 6), card("Land", 0), {**card("Basic Land", 0), "qty": 9}]})
check("what a commander's lab deck says", f == {"colours": 3, "theme": "tokens", "small": 1, "top": 1, "ramp": 1, "mv": 3.5, "drain": True, "leans": True})

# The numbers. x is the coin, y the first deck's win share less the second's.
rng = random.Random(4)
x = [[rng.choice((1.0, -1.0)) for _ in range(3)] for _ in range(300)]
b, se, df = ll.solve(x, [4 * r[0] - 2 * r[1] + rng.gauss(0, 10) for r in x])
check("each lesson's own effect comes out", abs(b[0] - 4) < 2 and abs(b[1] + 2) < 2 and abs(b[2]) < 2 and df == 297 and all(0.4 < s < 0.8 for s in se))
check("the bar is Student's t", abs(ll.bar(10) - 1.812) < 0.005 and abs(ll.bar(225) - 1.652) < 0.002)
check("two lessons that always go together are refused", "can't be told apart" in stops(ll.solve, [[1.0, 1.0], [-1.0, -1.0], [1.0, 1.0]], [1.0, 2.0, 3.0]))
one = {"name": "r2-single", "stage": "single", "commanders": [{"name": str(i), "flips": {"x": rng.choice((1, -1))}} for i in range(100)], "factors": [{"id": "x"}]}
won = {c["name"]: {"n": 30, "a": 9 + c["flips"]["x"] + rng.choice((-1, 0, 1)), "b": 9 + rng.choice((-1, 0, 1))} for c in one["commanders"]}
got = ll.judge(one, won, {}, {})
check("a lesson that helps", got["factors"]["x"]["verdict"] == "helps" and abs(got["factors"]["x"]["gap"] - 100 / 30) < 0.8 and got["games"] == 6000)
second = ll.judge(one, won, {}, {"x": {"gap": -9.0, "se": 0.3}})["factors"]["x"]
check("a second look pools both rounds", second["verdict"] == "hurts" and second["both"]["gap"] < 0 < second["gap"])
gone = ll.judge(one, dict(list(won.items())[:85]), {}, {})
check("many commanders lost: it needs a look", "15% of the commanders" in gone["look"])
none = ll.judge(one, dict(list(won.items())[:5]), {}, {})
check("a run that lost nearly everyone still ends, and asks for a look", "only 5 of 100" in none["look"] and none["factors"]["x"]["verdict"] == "can't tell"
      and "needs a look" in ll.ask(one, none) and abs(ll.judge(one, won, {}, none["factors"])["factors"]["x"]["both"]["gap"] - got["factors"]["x"]["gap"]) < 0.01)
lab = [{"at": ll.utc("%Y-%m-%dT%H:%M:%S", time.time() - 60 * i)} for i in range(600)]
check("the lab's pace", abs(ll.pace(lab, time.time()) - 60) < 1)
check("the lesson file changes by the round's lessons only", ll.new_file(json.dumps({"lessons": ["a", "b"]}, indent=1), ["n"], ["a"]) == json.dumps({"lessons": ["b", "n"]}, indent=1)
      and "changed since" in stops(ll.new_file, json.dumps({"lessons": ["a"]}), [], ["z"]))


# A whole first round in repositories of its own, with made-up decks and games: 3 lessons help, one hurts, the rest do nothing.
def sh(*args, cwd):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


EFFECT = {"each-opponent": 14, "three-colours": 14, "support-cards": 14, "few-big-cards": -14}  # points
texts = {x["text"]: EFFECT.get(x["id"], 0) for x in first["lessons"]}


def fake_build(run, batch, jobs, until):
    out = ll.folder(run, batch)
    for c, side in ll.left_to_build(run, batch):
        dck = ll.path_of(run, batch, c["name"], side)
        dck.parent.mkdir(parents=True, exist_ok=True)
        dck.write_text("x")
        ll.dump(dck.with_suffix(".json"), ll.lessons_for(run, c, side))
        with open(out / "builds.jsonl", "a") as fh:
            fh.write(json.dumps({"at": "2027-01-02T00:00:00", "commander": c["name"], "side": side, "shape": dict.fromkeys(("removal", "ramp", "early", "top", "wipe", "draw", "protection", "mv"), 5), "aside": []}) + "\n")


def fake_play(run, batch, until):
    out, cs = ll.folder(run, batch), ll.of(run, batch)
    r = random.Random(batch)
    (out / "logs").mkdir(parents=True, exist_ok=True)
    (out / "logs" / f"{batch}-0000-a.log.gz").write_text("log")
    chance = {(k, s): 0.30 + sum(texts.get(t, 0) for t in json.loads(ll.path_of(run, batch, c["name"], s).with_suffix(".json").read_text())) / 100
              for k, c in enumerate(cs) for s in "ab"}
    with open(out / "games.jsonl", "w") as fh:
        for i in range(ll.GAMES * len(cs)):
            for s in "ab":
                fh.write(json.dumps({"id": f"{batch}-{i:04d}-{s}", "block": i, "pair": i % len(cs), "side": s, "seat": 1, "winner": int(r.random() < chance[i % len(cs), s])}) + "\n")
    ll.dump(out / "done.json", {"commanders": [c["name"] for c in cs], "rules": "same", "at": ""})
    return True


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    origin = tmp / "origin.git"
    sh("git", "init", "-q", "--bare", "-b", "main", str(origin), cwd=tmp)

    def clone(name):
        sh("git", "clone", "-q", str(origin), name, cwd=tmp)
        for k, v in (("user.name", "t"), ("user.email", "t@t"), ("commit.gpgsign", "false")):
            sh("git", "config", k, v, cwd=tmp / name)
        return tmp / name

    seed = clone("seed")
    (seed / "data/lessons").mkdir(parents=True)
    (seed / "sim").mkdir()
    (seed / "pipeline").mkdir()
    base = [*first["always"], *(t for g in first["groups"].values() for t in g)]
    (seed / ll.SHARED).write_text(json.dumps({"lessons": base}, indent=1, ensure_ascii=False))
    (seed / ll.BUDGET).write_text('{"starts": "2027-01-01T05:00:00+00:00", "games_a_day": 3000, "share": {"lessons": 0.5}, '
                                    '"pauses": [["2027-01-02T00:00:00+00:00", "2027-01-02T15:30:00+00:00"]]}')
    for p in ("pipeline/x.py", *ll.OWN):
        (seed / p).write_text("1\n")
    sh("git", "add", "-A", cwd=seed)
    sh("git", "commit", "-q", "-m", "main", cwd=seed)
    sh("git", "push", "-q", "origin", "HEAD:main", cwd=seed)
    decks = seed / "data/sims/explore/decks"
    decks.mkdir(parents=True)
    h = {}
    for i in range(400):
        d = {"commander": {"name": f"Boss {i}", "ci": "WUBRG"[:1 + i % 5]}, "theme": "tokens" if i % 3 else None, "plan": {"line": "Boss drains" if i % 2 else "wins", "steps": []},
             "cards": [card("Creature", 2, "ramp")] * (20 if i % 2 else 12) + [card("Creature", 6)] * 6}
        (decks / f"boss-{i}.json").write_text(json.dumps(d))
        h[f"boss-{i}"] = {"slug": f"boss-{i}", "kind": "ours", "rule": openbuild.RULE, "stage": "field", "combos": ["x"] if i == 7 else []}
    (seed / "data/sims/explore/history.json").write_text(json.dumps({"decks": h}))
    (seed / "data/sims/games.jsonl").write_text("".join(json.dumps(g) + "\n" for g in lab))
    sh("git", "add", "-A", cwd=seed)
    sh("git", "commit", "-q", "-m", "lab", cwd=seed)
    sh("git", "push", "-q", "origin", "HEAD:sims/daily", cwd=seed)

    def at(repo):
        """Work as the machine that has this clone."""
        ll.ROOT, ll.LAB, ll.LOCAL = repo, repo / "data/sims/lessons", repo / "local.json"

    one_, two_ = clone("one"), clone("two")
    keep = ll.build, ll.play, ll.utc, ll.usage_today, lessontest.spellbook_down, ll.SIZE, ll.BATCH, ll.clock
    ll.SIZE, ll.BATCH = {"groups": 30, "single": 120, "list": 50}, 10  # smaller than the real thing, so that this stays quick
    ll.build, ll.play, ll.usage_today, lessontest.spellbook_down = fake_build, fake_play, lambda: (3.0, 1.0), lambda: None
    quiet = io.StringIO()
    try:
        at(one_)
        ll.utc = lambda fmt="%Y-%m-%d", at=None: time.strftime(fmt, time.gmtime(at)) if at else "2027-01-02"
        midnight = 1798779600  # Jan 1, 2027, 05:00 UTC
        start_ = lambda: json.loads((seed / ll.BUDGET).read_text())["starts"]  # noqa: E731
        check("the start is 05:00 UTC", ll.datetime.fromisoformat(start_()).timestamp() == midnight)

        def said(fn) -> str:
            with contextlib.redirect_stdout(io.StringIO()) as out_:
                fn()
            return out_.getvalue()

        ll.fetch()
        ll.clock = lambda: midnight - 1
        check("before the start: nothing is written", said(ll.check) == f"NONE: the lesson tests start at {start_()}\n" and not ll.LAB.exists() and not ll.fetch())
        check("before the start: the lab's note stays as it is", said(ll.note) == "Nothing to add.\n" and ll.news(midnight - 1) == {})
        ll.clock = lambda: midnight + 60
        check("after it, nothing played for a day: the note says so", ll.news(midnight + 3600).keys() == {ll.BRANCH} and ll.news(midnight + 3 * 86400).keys() == {ll.BRANCH, ll.TASK})
        check("the groups come first", "first-groups comes first" in stops(ll.write, "first", "single", None))
        check("later rounds wait for the first", "without gaps" in stops(ll.write, "r3", None, None))
        was = sh("git", "rev-parse", "HEAD", cwd=one_)
        real = ll.budget
        ll.budget = lambda: {**real(), "share": {"lessons": 0}}
        check("turned off: no first run", "is 0" in said(ll.check) and not ll.LAB.exists() and sh("git", "rev-parse", "HEAD", cwd=one_) == was)
        ll.budget = real
        first_check = said(ll.check)  # writes the first run by itself, with no predictions recorded
        g = ll.runs()["first-groups"]
        check("at the start the first run is written and wants a machine", first_check.endswith("FREE: first-groups, 3 batches wait\n") and ll.sealed())
        hour = lambda day, h: midnight + ((day - 1) * 24 + h) * 3600  # noqa: E731
        for now, left, says in ((hour(1, 12), 6, "FREE"), (hour(1, 17), 1.5, "FREE"), (hour(1, 18.9), 0, "NONE: the lesson tests pause soon"), (hour(1, 19), 6, "NONE: the lesson tests are paused"),
                                (hour(2, 10.4), 6, "NONE: the lesson tests are paused"), (hour(2, 10.5), 6, "FREE")):
            ll.clock = lambda now=now: now
            check(f"the pause, {(now - midnight) / 3600:.1f} hours in", abs(ll.time_left(6) - left) < 0.01 and ll.state().startswith(says))
        ll.clock = lambda: hour(1, 18.9)
        check("no session starts just before the pause", "pause soon" in stops(ll.start, 6))
        ll.clock = lambda: midnight + 60
        check("three groups, and no commander with a combo", len(g["commanders"]) == 30 and [f["id"] for f in g["factors"]] == ["notes", "lab", "new"]
              and "Boss 7" not in {c["name"] for c in g["commanders"]} and len(ll.batches(g)) == 3)
        check("the rule of the game is in every deck", all(first["always"][0] in ll.lessons_for(g, c, s) for c in g["commanders"] for s in "ab"))
        check("a run isn't judged before its end", "stays closed" in stops(ll.score, g))

        # Two machines want a batch at once: git lets one push through, and the other takes the next batch, or waits its turn.
        with contextlib.redirect_stdout(quiet):
            for r in (one_, two_):
                at(r)
                ll.on_branch()
                ll.dump(ll.LOCAL, {"id": r.name, "until": 0})
            at(one_)
            a = ll.claim(g, "any")
            at(two_)  # it hasn't heard of the first one
            z = ll.claim(g, "any")
        check("one machine at first", a == ll.batches(g)[0] and z is None)
        ll.dump(ll.folder(g, ll.batches(g)[2]) / "done.json", {})  # as if one batch were done
        with contextlib.redirect_stdout(quiet):
            z = ll.claim(g, "any")
        check("the second joins once a batch is done and the lab keeps its pace", z == ll.batches(g)[1] and set(ll.places()) == {"one", "two"} and ll.state().startswith("BUSY: enough"))
        with contextlib.redirect_stdout(quiet):
            more = ll.claim(g, "any")
        check("the next batch is another one, not the one it plays", more == ll.batches(g)[2 - 1 + 1] or more is None)
        slow, ll.PACE = ll.PACE, 1000
        check("a slower lab keeps the second away", ll.machines(g) == 1)
        ll.PACE = slow
        (ll.folder(g, ll.batches(g)[2]) / "done.json").unlink()
        with contextlib.redirect_stdout(quiet):
            ll.end()  # the second leaves
            at(one_)
            words_ = said(lambda: ll.work(6))  # and the first plays on by itself, as far as it may without predictions
        sealed_ = list(ll.runs())
        check("results closed: the single lessons follow the groups, and then it waits", sealed_ == ["first-groups", "first-single"] and ll.state().startswith("NONE") and ll.following(ll.runs()) is None)
        sh("git", "checkout", "-q", "main", cwd=one_)
        told = words_ + said(ll.check)
        check("a check that finds nothing to do leaves the checkout as it was", sh("git", "rev-parse", "--abbrev-ref", "HEAD", cwd=one_) == "main" and sh("git", "status", "--porcelain", cwd=one_) == "?? local.json")
        ll.on_branch()
        told += said(ll.status) + " ".join(ll.news(midnight + 3600).values())
        check("results closed: no result exists anywhere, and nothing but counts is told", not [*ll.LAB.rglob("result.json"), *ll.LAB.rglob("report.md")]
              and "9,000 games played" in told and "stays closed" in told and not any(x in told for x in ("RESULT", "elps", "urts", "points", "Can't tell", "passed")))
        check("results closed: nobody can work them out by hand, or go on to the list", "stays closed" in stops(ll.score, ll.runs()["first-single"])
              and "no result before the owner's predictions" in stops(ll.write, "first", "list", None) and stops(ll.write, "r2", None, None) and ll.measured("2026-12-31") == {})
        check("everything played: the note doesn't call that idle", ll.news(midnight + 5 * 86400).keys() == {ll.BRANCH})
        check("predictions need the owner's words", "the owner said" in stops(ll.decide, "predictions", " "))
        gb = ll.batches(ll.runs()["first-groups"])[0]
        ll.dump(ll.folder(ll.runs()["first-groups"], gb) / "dropped.json", {f"B{i}": "no" for i in range(4)})
        (ll.LAB / "first-single").rename(tmp / "aside")
        check("results closed, but too many commanders lost: it stops for a look, which gives nothing away", "4 of its 30 commanders" in (ll.may("first", "single") or "")
              and ll.may("first", "single", "go on") is None and ll.following(ll.runs()) is None)
        (tmp / "aside").rename(ll.LAB / "first-single")
        (ll.folder(ll.runs()["first-groups"], gb) / "dropped.json").unlink()
        sh("git", "checkout", "-q", "main", cwd=one_)
        with contextlib.redirect_stdout(quiet):
            ll.decide("predictions", "My predictions are in")
        check("recording them leaves the checkout as it was", sh("git", "rev-parse", "--abbrev-ref", "HEAD", cwd=one_) == "main")
        ll.on_branch()
        check("status says what comes next", "next check works out" in said(ll.status))
        opened = said(ll.check)
        check("then both results come out, and the new list is written", [x.split(":")[0] for x in opened.splitlines()][:4] == [
            "Written down", "RESULT first-groups", "RESULT first-single", "NEXT"] and list(ll.runs())[-1] == "first-list")
        with contextlib.redirect_stdout(quiet):
            ll.dump(ll.LOCAL, {"id": "one", "until": 0})
            ll.work(6)
        runs = ll.runs()
        check("the round ends with the new list", list(runs) == ["first-groups", "first-single", "first-list"] and all(ll.result(n) for n in runs))
        check("back before the start, it would all stand still", (setattr(ll, "clock", lambda: midnight - 1), ll.state(), ll.may("r2", "single"), ll.news(midnight - 1))[2:] == (f"the lesson tests start at {start_()}", {}))
        ll.clock = lambda: midnight + 60
        r = ll.result("first-single")
        v = {k: x["verdict"] for k, x in r["factors"].items()}
        check("the three that help and the one that hurts are found", all(v[k] == "helps" for k in ("each-opponent", "three-colours", "support-cards")) and v["few-big-cards"] == "hurts")
        check("their size comes out", abs(r["factors"]["support-cards"]["gap"] - 14) < 5 and abs(r["factors"]["few-big-cards"]["gap"] + 14) < 5)
        lst = runs["first-list"]["factors"][0]
        check("the new list holds what helped, without what hurt", {t for t in texts if texts[t] > 0} <= set(lst["adds"]) and [t for t in texts if texts[t] < 0][0] in lst["cuts"])
        check("and it wins", ll.result("first-list")["passed"] and "beats today's" in ll.result("first-list")["says"])
        names = [{c["name"] for c in x["commanders"]} for x in runs.values()]
        check("no commander is used twice in a round", sum(map(len, names)) == len(set.union(*names)) == 200)
        check("one builder for the whole round", len({x["commit"] for x in runs.values()}) == 1)
        there = sh("git", "ls-tree", "-r", "--name-only", "origin/sims/lessons", cwd=one_)
        check("a kept log is pushed, the lab's branch is untouched", "first-groups-b001-0000-a.log.gz" in there and sh("git", "rev-list", "--count", "origin/sims/daily", cwd=one_) == "2")
        m = ll.measured("2026-12-31")
        check("what the predictions are scored with", set(m) == {"each-opponent", "three-colours", "one-sided-removal", "support-cards"} and len(m["three-colours"]["asked"]) == 64)
        with contextlib.redirect_stdout(quiet):
            tree = ll.pr("first")
        changed = sh("git", "status", "--porcelain", "-uall", cwd=tree).splitlines()
        check("a passed round's change: the lesson file and one note", len(changed) == 2 and set(json.loads((tree / ll.SHARED).read_text())["lessons"]) == (set(base) - set(lst["cuts"])) | set(lst["adds"]))

        # From a checkout of main, where the runs aren't: the commands that read them go and look.
        ll.LOCAL.unlink()
        sh("git", "checkout", "-q", "main", cwd=one_)
        check("results are found from any checkout, which stays as it was", ll.from_branch(lambda: ll.judged("first-list")).startswith("The new list beats")
              and ll.from_branch(lambda: ll.measured("2026-12-31")) == m and "first-list: finished" in said(lambda: ll.from_branch(ll.status))
              and not ll.runs() and "No run x" in stops(ll.from_branch, lambda: ll.judged("x")) and sh("git", "rev-parse", "--abbrev-ref", "HEAD", cwd=one_) == "main")
        ll.on_branch()

        # A run that waits for the owner goes on with their own words, and a run left unwritten is picked up.
        (ll.LAB / "first-list").rename(tmp / "aside")
        check("a session that ended between two runs: the next one writes it", ll.following(ll.runs()) == ("first", "list"))
        flat = {"factors": {k: {"verdict": "can't tell"} for k in ("notes", "lab", "new")}}
        check("no group moved: the owner decides", "the owner's decision" in ll.ask(runs["first-groups"], flat) and "the owner's own notes" in ll.ask(
            runs["first-groups"], {"factors": {**flat["factors"], "notes": {"verdict": "hurts"}}}))
        good = ll.result("first-single")
        ll.dump(ll.LAB / "first-single" / "result.json", {**good, "look": "half of the commanders dropped out"})
        check("their own words let it go on", "needs a look" in ll.may("first", "list") and ll.may("first", "list", "go on") is None and ll.following(ll.runs()) is None)
        ll.dump(ll.LAB / "first-single" / "result.json", good)
        (tmp / "aside").rename(ll.LAB / "first-list")

        # A session that ended between the last game and the result: the next check works it out.
        (ll.LAB / "first-list" / "result.json").unlink()
        ll.save("no result")
        real = ll.budget
        ll.budget = lambda: {**real(), "share": {"lessons": 0}}  # turned off meanwhile: a result that is due still comes out
        again_ = said(ll.check)
        ll.budget = real
        check("a run with all its games always gets its result", "RESULT first-list" in again_ and ll.result("first-list")["passed"])
        # Games that couldn't be pushed are kept, and pushed later.
        ll.dump(ll.LAB / "only-here.json", {"games": 1})
        sh("git", "remote", "set-url", "--push", "origin", str(tmp / "nowhere"), cwd=one_)
        with contextlib.redirect_stdout(quiet):
            lost_push = ll.save("games")
        refused = stops(ll.check)
        sh("git", "remote", "set-url", "--push", "origin", str(origin), cwd=one_)
        with contextlib.redirect_stdout(quiet):
            ll.on_branch()
        check("a failed push never costs games", not lost_push and "only in this container" in refused and "only-here.json" in sh("git", "ls-tree", "-r", "--name-only", "origin/sims/lessons", cwd=one_))
        (ll.LAB / "only-here.json").unlink()
        ll.save("tidy")
        # The daily limit: a batch with every deck built goes before one that is half built.
        half = {**runs["first-list"], "name": "zz-list", "commanders": runs["first-list"]["commanders"][:30]}
        b1, b2, b3 = ll.batches(half)
        for b_, n in ((b1, 1), (b3, 10)):
            for c in ll.of(half, b_)[:n]:
                for side in "ab":
                    p_ = ll.path_of(half, b_, c["name"], side)
                    p_.parent.mkdir(parents=True, exist_ok=True)
                    p_.write_text("x")
        check("a fully built batch is played first", ll.free(half) == [b3, b1, b2])
        shutil.rmtree(ll.LAB / "zz-list")
        # Taken for dead after a long cut: the other machine's claim counts.
        old = time.time() - 2 * ll.QUIET
        for who, when in (("one", old), ("two", time.time())):
            ll.dump(ll.LAB / "claims" / f"{who}.json", {"id": who, "started": old, "beat": when, "done": None, "batches": ["r9-single-b001"]})
        ll.save("claims")
        nine = {**runs["first-single"], "name": "r9-single"}
        check("a machine that was overtaken knows it, the other one doesn't stop", ll.overtaken(nine, "one") == ["r9-single-b001"] and ll.overtaken(nine, "two") == [])
        for who in ("one", "two"):
            (ll.LAB / "claims" / f"{who}.json").unlink()
        ll.save("no claims")

        # This script changes on main twice while a round is on: the branch takes both, and the next round still starts.
        for n in "23":
            sh("git", "checkout", "-q", "-B", "main", "origin/main", cwd=seed)
            (seed / ll.OWN[0]).write_text(n + "\n")
            sh("git", "commit", "-q", "-am", n, cwd=seed)
            sh("git", "push", "-q", "origin", "HEAD:main", cwd=seed)
            sh("git", "fetch", "-q", cwd=seed)
            ll.on_branch()
            ll.save("own")

        # Always on: any number of lessons, its share of the games, and less of it when rounds find nothing.
        later = tmp / "later.json"
        ask = {"id": "x", "fit": "every", "for": "Every deck", "text": "Play good cards."}
        later.write_text(json.dumps({"lessons": [ask]}))
        ll.SIZE = {**ll.SIZE, "single": 20}
        with contextlib.redirect_stdout(quiet):
            ll.write("r2", None, str(later))
        two = ll.runs()["r2-single"]
        check("the script on the branch is main's", (one_ / ll.OWN[0]).read_text() == "3\n")
        check("a round isn't started over one that waits for the owner", "isn't over" in (ll.may("r3", "single") or "") or "isn't finished" in ll.may("r3", "single"))
        check("a later round starts with single lessons, and takes one", two["number"] == 2 and len(two["factors"]) == 1)
        real = ll.budget
        ll.budget = lambda: {**real(), "share": {"lessons": 0}}
        check("one setting turns them off", "share of the games is 0" in ll.may("r3", "single") and ll.state().startswith("NONE") and ll.decks_a_day(runs["first-single"]) == 0)
        ll.budget = real
        check("results reach the lab's note, and so the recap email", ll.news(midnight + 3600)["first-list"].startswith("**The new list beats today's"))
        check("its new decks a day are its share of the games", ll.decks_a_day(two) == 50 and ll.decks_a_day(runs["first-single"]) == 120 and ll.machines(two) == 1)
        with contextlib.redirect_stdout(quiet):
            ll.save("x")
            ll.dump(ll.LOCAL, {"id": "one", "until": 0})
            ll.work(6)
            for i in (3, 4):
                later.write_text(json.dumps({"lessons": [{**ask, "id": f"y{i}", "text": f"Lesson {i}."}]}))
                ll.write(f"r{i}", None, str(later))
                ll.dump(ll.LAB / f"r{i}-single" / "result.json", {"factors": {f"y{i}": {"gap": 0.1, "se": 1.0, "verdict": "can't tell"}}, "says": ""})
                ll.save("a round that found nothing")
        nothing = [ll.result(f"r{i}-single")["factors"] for i in (2, 3, 4)]
        dry = sum(1 for _ in nothing if all(x["verdict"] == "can't tell" for x in _.values()))
        check("three rounds that change nothing get half the share, and it goes on", dry < 3 or (ll.quiet(ll.runs()) == 3 and ll.decks_a_day(two) == 25 and ll.may("r5", "single") is None))
        check("a lesson that couldn't be told gets one more look, not two", dry < 3 or ll.problems([ask], base, [x for x in ll.runs().values()]) == []
              and any("waits for the owner" in p for p in ll.problems([ask], base, [*ll.runs().values(), {**two, "name": "r9-single"}])))
    finally:
        ll.build, ll.play, ll.utc, ll.usage_today, lessontest.spellbook_down, ll.SIZE, ll.BATCH, ll.clock = keep


# One batch through the real build and play steps, with stand-ins for Claude and Forge.
with tempfile.TemporaryDirectory() as tmp:
    import ab
    import cardbase
    import sim
    import usage
    root = Path(tmp)
    ll.ROOT, ll.LAB = root, root / "data/sims/lessons"
    sim.ROOT, sim.CACHE = root, root / "cache"
    sim.check_forge_build, sim.compile_harness, sim.patch_ai = lambda: None, lambda: root, lambda: []
    sim.forge_names, sim.forge_name, sim.forge_build_id = lambda: {"boss 1", "boss 2", "boss 3", "forest", "island"}, lambda n: n, lambda: "f"
    ab.rules_id = lambda: "Forge 1"
    ab.field_decks = lambda: [{"id": f"pre@{i}", "source": f"dck:pre{i}", "commanders": [f"Pre {i}"], "main": [(99, "Forest")], "missing": []} for i in range(9)]
    cardbase.load = lambda: type("Cards", (), {"find": lambda self, n: None, "cards": {}})()
    run = {"name": "r2-single", "round": "r2", "number": 2, "stage": "single", "commit": "x", "way": None, "games": 30, "base": ["a"],
           "factors": [{"id": "n", "live": False, "adds": ["n"], "fit": "every", "for": "all"}],
           "commanders": [{"name": f"Boss {i}", "flips": {"n": 1}} for i in (1, 2, 3)]}
    ll.dump(ll.LAB / "r2-single" / "run.json", run)
    batch, seen, broken = "r2-single-b001", {}, [SystemExit("No Forge checkout: run setup"), RuntimeError("Claude rated too few of the cards")]

    def build_side(cb, commander, lessons, out, stem, log=None, dry=False):
        if commander == "Boss 2":
            raise SystemExit("STUCK: Boss 2 didn't make a valid deck (99 cards). No game was played: write the test down again")
        if commander == "Boss 3" and broken:
            raise broken.pop()
        out.mkdir(parents=True, exist_ok=True)
        seen[stem] = lessons
        (out / f"{stem}.json").write_text(json.dumps({"cards": [], "plan": {"line": "x", "steps": ["long"], "set_aside": [{"lesson": "n", "why": "no"}]}}))
        (out / f"{stem}.dck").write_text(f"[Commander]\n1 {commander}\n[Main]\n99 {'Forest' if 'n' in lessons else 'Island'}\n")

    lessontest.build_side = build_side
    keep = usage.LOG
    with contextlib.redirect_stdout(io.StringIO()):
        codes = [stops(ll.build_one, "r2-single", batch, f"Boss {i}") for i in (1, 2, 3, 3, 3)]
        ll.gather(run, batch)
    usage.LOG = keep
    check("a build that fails, or a machine without Forge, is tried again; one that can't be valid is out, both decks", codes == ["", "", "3", "3", ""] and list(ll.dropped(run, batch)) == ["Boss 2"]
          and ll.left_to_build(run, batch) == [])
    check("the two decks were built with opposite lessons", seen == {f"boss-{i}-{s}": ["a", "n"] if s == "a" else ["a"] for i in (1, 3) for s in "ab"})
    check("what was built is counted, and which lessons its plan set aside", [(x["side"], x["aside"]) for x in ll.rows(ll.folder(run, batch) / "builds.jsonl")] == [("a", ["n"]), ("b", ["n"])] * 2
          and "steps" not in json.loads(ll.path_of(run, batch, "Boss 1", "a").with_suffix(".json").read_text())["plan"])
    turn = []

    def forge(queues, meta, work, classes, timeout, mc, hours, games_file, errors_file, cards_file):
        """Stands in for Forge: deck a always wins, one game fails twice, and the first call stops after 50 games."""
        turn.append(sum(map(len, queues)))
        for i, l in enumerate(l for q in queues for l in q):
            gid, _, log = l.split("|")[:3]
            m = meta[gid]
            if len(turn) == 1 and i >= 50:
                break
            Path(log).write_text("log")
            bad = gid.endswith("0007-b")
            with open(errors_file if bad else games_file, "a") as fh:
                fh.write(json.dumps({**m, **({"error": "x"} if bad else {"winner": m["seat"] if m["side"] == "a" else (m["seat"] + 1) % 4, "seconds": 60})}) + "\n")

    sim.play = forge
    with contextlib.redirect_stdout(io.StringIO()):
        first_go = ll.play(run, batch, time.time() + 3600)
        early = (ll.folder(run, batch) / "report.md").exists()
        second_go = ll.play(run, batch, time.time() + 3600)
    out = ll.folder(run, batch)
    check("a batch goes on where it stopped, and a game that fails twice is left out", (first_go, second_go) == (False, True) and turn[0] == 120 and turn[-1] == 1 and ll.done(run, batch))
    got = ll.pairs(run)
    check("a batch cut off in the middle leaves no wins written up", not early)
    check("each deck's wins, in finished pairs", {k: v["b"] for k, v in got.items()} == {"Boss 1": 0, "Boss 3": 0} and sum(v["a"] for v in got.values()) == sum(v["n"] for v in got.values()) == 59)
    check("only the first pairs' logs stay, and no wins are written up before the end", len(list((out / "logs").iterdir())) == 8 and not (out / "report.md").exists() and not (out / "decks").exists())
    ll.dump(ll.folder(run, batch) / "dropped.json", {f"Boss {i}": "no" for i in (1, 2, 3)})
    for x in ("done.json", "games.jsonl"):
        (ll.folder(run, batch) / x).unlink()
    check("a batch with nobody left gets one more try", "could be built" in stops(ll.play, run, batch, time.time() + 3600) and not ll.dropped(run, batch))
    ll.dump(ll.folder(run, batch) / "dropped.json", {f"Boss {i}": "no" for i in (1, 2, 3)})
    check("and then ends without them, instead of blocking the run", ll.play(run, batch, time.time() + 3600) and ll.done(run, batch) and ll.pairs(run) == {})
    ll.dump(ll.folder(run, batch) / "dropped.json", {})
    check("out of time before it starts: not done", ll.play({**run, "commanders": run["commanders"][:1]}, batch, time.time()) is False)

if fails:
    sys.exit(1)
print("lessonlab: all checks passed")
