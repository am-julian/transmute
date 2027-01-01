"""Offline checks for the lesson round (lessonround.py): the lessons can be asked and tested, answers stay sealed until the owner's
are in, and the score, on made-up answers. No Claude calls, no games."""
import json
import os
import random
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import feedback  # noqa: E402
import lessonround as lr  # noqa: E402
import lessontest  # noqa: E402

fails = []


def check(what, got, want=True):
    if got != want:
        fails.append(f"{what}: got {got!r}, want {want!r}")


def stops(f, *a) -> str:
    """What it says when it refuses, or "" when it doesn't."""
    try:
        f(*a)
    except SystemExit as e:
        return str(e)
    return ""


# The real rounds: every lesson could go into a lesson test as it is written, and no two share an id.
rounds = sorted(p.parent for p in lr.ROUNDS.glob("*/lessons.json"))
real = {}
for lr.ROUND in rounds:
    check(f"{lr.ROUND.name}: no id from an earlier round", [k for k in lr.lessons() if k in real], [])
    real |= lr.lessons()
    check(f"{lr.ROUND.name}: the sealed answers are untouched", all(lr.unseal(r)["id"] == k for k, r in lr.read("sealed.json", {}).items()))
    if (lr.ROUND / "opened.json").exists():
        check(f"{lr.ROUND.name}: nothing changed since it was opened", lr.read("opened.json", {})["files"], lr.files())
shared = json.loads((Path(lr.__file__).resolve().parent.parent / "data" / "lessons" / "_all.json").read_text())["lessons"]
waiting = [x["text"] for r in rounds if not (r / "opened.json").exists() for x in json.loads((r / "lessons.json").read_text())["lessons"]]
check("every lesson can be tested word for word", lessontest.problems([x["text"] for x in real.values()], [], []) if real else [], [])
# Only until its round is opened: after that a lesson may pass its games and go live.
check("and none that waits for answers is live already", lessontest.problems(waiting, shared, []) if waiting else [], [])
check("every lesson says who it's for, how many decks that is and where it's from",
      [k for k, x in real.items() if not x["for"] or x["reach"] not in ("every", "half", "few") or not x["source"] or "seen" not in x], [])

# A made-up round.
lr.ROUND = Path(tempfile.mkdtemp())
L = lambda k, seen="": {"id": k, "text": f"Play {k}.", "for": "Every deck", "reach": "every", "source": ["x"], "seen": seen}  # noqa: E731
lr.write("lessons.json", {"lessons": [L("a"), L("b"), L("c", "HEARD")]})
q = lr.ask()
check("the question has each lesson and who it's for", all(f"id: {k}\nFor: Every deck\n\"Play {k}.\"" in q for k in "abc"))
check("one question a lesson", ("fits" in q, "win our decks more games" in " ".join(q.split())), (False, True))
check("but not whether the owner has seen results", "HEARD" in q, False)
asked = {}


def claude(answers: list[dict], told: bool = False) -> str:
    """One prediction, with this in place of the call."""
    feedback.run_claude = lambda prompt, **kw: asked.update(prompt=prompt, api=os.environ.get("TRANSMUTE_NO_API"), **kw) or {"told": told, "answers": answers}
    return stops(lr.predict)


A = lambda k, chance=70: {"id": k, "chance": chance, "why": "SECRET"}  # noqa: E731
check("a missing answer seals nothing", bool(claude([A("a")])) and lr.read("sealed.json", {}) == {})
said = claude([A("a", 73), A("b"), A("c")])
check("nor does a chance off the scale, and the refusal doesn't say it", bool(said) and "73" not in said and lr.read("sealed.json", {}) == {})
feedback.run_claude = lambda *_, **__: (_ for _ in ()).throw(RuntimeError('{"chance": 30} SECRET'))
said = stops(lr.predict)
check("a failed call doesn't print what it got", ("The call failed" in said, "30" in said, "SECRET" in said), (True, False, False))
check("one that had been told seals nothing", bool(claude([A("a"), A("b"), A("c")], told=True)) and lr.read("sealed.json", {}) == {})
check("answers are sealed", (claude([A("a"), A("b", 10), A("c", 90)]), len(lr.read("sealed.json", {}))), ("", 3))
check("it is asked exactly the question, never through the API", (asked["prompt"] == q, asked["api"]), (True, "1"))
check("and can't be read in the file", "SECRET" in (lr.ROUND / "sealed.json").read_text(), False)
check("nor from the status", (lr.status().count("SECRET"), "answered 3, sealed; the owner 0" in lr.status()), (0, True))
check("nobody is asked twice", bool(stops(lr.ask)))
check("closed before the owner answers", "Still sealed" in stops(lr.both))
J = lambda **kw: json.dumps({k: {**a, "v": lr.sha(lr.asked(lr.lessons()[k]))[:12]} for k, a in kw.items()})  # noqa: E731
check("the answers go in a file named after the owner", lr.mine(), f"{os.environ.get('OWNER_ID') or 'owner'}.json")
first = J(a={"chance": 30}, b={"chance": 10, "note": "no"})
lr.answer(first)
check("and while one is missing", "the owner hasn't answered 1 of 3" in stops(lr.both))
check("nobody answers off the scale", bool(stops(lr.answer, J(c={"chance": 45}))))
lr.answer(J(c={"chance": 50}))
check("open once all are in", {k: (j["chance"], c["chance"]) for k, (j, c) in lr.both().items()}, {"a": (30, 70), "b": (10, 10), "c": (50, 90)})

# A lesson that joins late, and one whose wording changes: both must be answered (again) by both.
lr.write("lessons.json", {"lessons": [L("a"), L("b") | {"text": "Play more b."}, L("c", "HEARD"), L("d")]})
check("only new and reworded lessons are asked", list(lr.due()), ["b", "d"])
check("and it closes again", "Still sealed" in stops(lr.both))
check("answers to the old wording aren't taken for the new one", "another wording" in stops(lr.answer, first))
kept = lr.read("sealed.json", {})["a"]
claude([A("b", 30), A("d", 50)])
check("earlier answers stay as they were", lr.read("sealed.json", {})["a"], kept)
rows = lr.read("sealed.json", {})
rows["a"]["seal"] = "0" * 64
check("a changed answer shows", "changed" in stops(lr.unseal, rows["a"]))

# The score.
check("about 1 lesson in 4 helps before any game", round(lr.START, 2), 0.25)
check("a big gap says it helps, none says it doesn't, a noisy one says little",
      (lr.odds(6, 1.5) > 20, lr.odds(0, 1.5) < 0.5, 0.5 < lr.odds(3, 9) < 2), (True, True, True))
check("a sure answer gains when right and loses when wrong", (lr.fits(90, 20) > lr.fits(50, 20), lr.fits(90, 0.05) < lr.fits(50, 0.05)), (True, True))
rng = random.Random(0)
truth = [rng.gauss(0, lr.SPREAD) for _ in range(40)]
games = [lr.odds(t + rng.gauss(0, 1.6), 1.6) for t in truth]
good = [90 if t > lr.HELPS else 10 for t in truth]
lead, luck = lr.ahead([(g, 100 - g, o) for g, o in zip(good, games)])
check("the one who knows wins, and not by luck", (lead > 0, luck < 0.01), (True, True))
check("two who say the same are level", lr.ahead([(30, 30, 5.0)] * 8), (0, 1))
lr.answer(J(b={"chance": 30}, d={"chance": 30}))
M = lambda k, gap: {"gap": gap, "se": 1.6, "asked": lr.sha(lr.asked(lr.lessons()[k]))}  # noqa: E731
lr.write("measured.json", {"a": M("a", 5), "b": M("b", -1), "c": M("c", 0)})
check("no score before the round is opened", "hasn't been opened" in stops(lr.score))
lr.show()
out = lr.score()
check("the two groups are scored apart, and few lessons get no verdict", ("2 of 3 measured" in out, "1 of 1 measured\n" in out, out.count("too few lessons"), "judged them better" in out), (True, True, 3, False))
lr.write("measured.json", {"a": M("a", 5) | {"se": 99.0}, "b": M("b", -1)})
check("a test that couldn't run isn't a measured lesson", "a:" in lr.score() or "2 of 3 measured" in lr.score(), False)
lr.write("measured.json", {"a": M("a", 5), "b": M("b", -1), "c": M("c", 0)})
check("nothing changes once it's open", ("round is open" in stops(lr.answer, J(a={"chance": 90})), "round is open" in stops(lr.predict)), (True, True))
lr.write("measured.json", {"a": M("a", 5) | {"asked": "other"}})
check("games with another wording don't score it", "another wording" in stops(lr.score))
lr.write("measured.json", {})
lr.write(lr.mine(), {k: v | {"chance": 90} for k, v in lr.read(lr.mine(), {}).items()})
check("an answer changed by hand after opening shows", "changed after" in stops(lr.score))

# Two rounds together: neither has lessons enough to name a judge, both have.
was = lr.ROUND / lr.mine()
was.rename(was.with_name("someone.json"))
check("and are found under any name", lr.mine(), "someone.json")
two = []
for r in "xy":
    lr.ROUND = Path(tempfile.mkdtemp())
    ids = [f"{r}{i}" for i in range(4)]
    lr.write("lessons.json", {"lessons": [L(k) for k in ids]})
    claude([A(k, 10) for k in ids])
    lr.answer(J(**{k: {"chance": 90} for k in ids}))
    lr.write("measured.json", {k: M(k, 8) for k in ids})
    lr.show()
    two.append(lr.ROUND)
check("a round alone is too few", ("too few" in lr.score(), "x0" in lr.score()), (True, False))
out = lr.score(two)
check("two rounds are scored together, and each lesson is listed", ("8 of 8 measured" in out, "The owner judged them better" in out, out.count(" to 1 that it helps"), lr.ROUND == two[1]),
      (True, True, 8, True))

if fails:
    print("lessonround_check FAILED:\n  " + "\n  ".join(fails))
    sys.exit(1)
print("lessonround_check: the questions, the seal, late lessons and the score behave.")
