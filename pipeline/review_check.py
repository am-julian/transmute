"""Six gaps the code review of the crash fixes found, once they were together. Offline, on undo_bench's scratch copy of the
pipeline, so nothing here can reach the real data/."""
import json
from types import SimpleNamespace

import undo_bench as bench  # first: it puts the pipeline's copy in front
import swap

SLUG, WHO, CARD = "ghalta-primal-hunger--finish", "Ghalta, Primal Hunger", "Beast Whisperer"
KRENKO, GOBLINS = "krenko-mob-boss", "Krenko, Mob Boss"
cb, decks = bench.start(SLUG, KRENKO)
adds, common, feedback = bench.adds, bench.common, bench.feedback
feedback.offsite.nudge = lambda: None
saved = decks / f"{SLUG}.json"
text, fails = saved.read_text(), []


def check(what, got, want):
    if got != want:
        fails.append(f"{what}: got {got!r}, want {want!r}")


def fresh():
    saved.write_text(text)
    common.PREFS.unlink(missing_ok=True)
    feedback.LOG.unlink(missing_ok=True)


# 1. Banned everywhere, added back, that add undone: Undo on the ban still lifts it.
fresh()
never = common.load_prefs()["never"]
feedback.replace(WHO, CARD, "everywhere", cb=cb, deck_slug=SLUG)
cut = json.loads(saved.read_text())["cards"][5]["name"]
adds.add(WHO, CARD, cut, SLUG, cb)
adds.undo_add(WHO, CARD, cut, SLUG, cb)
feedback.unban(WHO, CARD, SLUG, cb)
check("the never list after the ban is undone", common.load_prefs()["never"], never)

# 2. Undo pressed on an older line of the same added card: the card that returns is scored as allowed again.
was = json.loads((decks / f"{KRENKO}.json").read_text())
red = next(c.name for c in cb.cards.values() if c.ci == "R" and not c.is_land and c.name not in bench.names(was) and c.name != GOBLINS)
first, *others = [c["name"] for c in was["cards"] if not c.get("qty") and "Land" not in c["type"]][:25]
for other in others:
    fresh()
    (decks / f"{KRENKO}.json").write_text(json.dumps(was))
    adds.add(GOBLINS, red, first, KRENKO, cb)
    adds.undo_add(GOBLINS, red, first, KRENKO, cb)
    adds.add(GOBLINS, red, other, KRENKO, cb)
    adds.undo_add(GOBLINS, red, first, KRENKO, cb)
    check(f"the score after undoing an add over {other} from an older line", json.loads((decks / f"{KRENKO}.json").read_text())["score"]["score"], was["score"]["score"])

# 3. A damaged record of a cut-off change doesn't stop everything for good.
fresh()
for damaged in ("", "null", "{}", '{"files": 1}'):
    swap.BEFORE.write_text(damaged)
    try:
        swap.finish_cut_off()
    except Exception as e:  # noqa: BLE001
        fails.append(f"a damaged record ({damaged!r}) stops every request: {e}")
    check(f"the damaged record ({damaged!r}) is gone", swap.BEFORE.exists(), False)
    swap.BEFORE.unlink(missing_ok=True)

# 4. A note whose answer never came is written in its turn: a swap that's cut off then can't take it along.
fresh()
gone = feedback.replace(WHO, CARD, cb=cb, deck_slug=SLUG)
turns, log = [], feedback._log
feedback._log = lambda row: (turns.append(swap._inside), log(row))
feedback.run_claude = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("away"))
feedback.answer(WHO, CARD, "too slow", gone["added"][0], SLUG, cb)
check("a note without Claude's answer is written in its turn", turns, [True])
turns.clear()
feedback.ask_claude = lambda *a, **k: {"action": "keep", "reply": "Fine.", "lesson": "Cheap creatures", "lesson_scope": "all"}
import plan  # noqa: E402

teach = plan.add_shared_lesson
plan.add_shared_lesson = lambda x: (turns.append(swap._inside), teach(x))
feedback.note(WHO, json.loads(saved.read_text())["cards"][5]["name"], "good", cb=cb, deck_slug=SLUG)
check("a note from the command line, and its lesson, are written in their turn", turns, [True, True])
plan.add_shared_lesson, feedback._log = teach, log

# 5. A lesson that lands just as a re-plan is saved is on the new plan.
plan.save("Goblin", {"steps": [], "lessons": ["Old"]})
plan.draft = lambda cb, cmd, lessons, ps: {"steps": [], "lessons": lessons}
save, held = plan.save, []
plan.save = lambda *a, **k: (held.append(swap._inside), save(*a, **k))
plan.get(None, SimpleNamespace(name="Goblin"), redraft=True)
with swap.lock():
    plan.get(None, SimpleNamespace(name="Goblin"), redraft=True)  # a rebuild calls it inside a change: no waiting for itself
check("a new plan is saved in its turn", held, [True, True])

# 6. Two raters building one commander at once while an eval round is on: two decks.
import api  # noqa: E402
import cardbase  # noqa: E402
import evals  # noqa: E402
import readiness  # noqa: E402
import shells  # noqa: E402

for p in decks.glob("*.json"):
    p.unlink()
(decks / "other.json").write_text(json.dumps({"slug": "other", "commander": {"name": "Other"}, "cards": []}))
evals.STATE.parent.mkdir(exist_ok=True)
evals.STATE.write_text(json.dumps({"active": True, "order": ["other"]}))
cardbase.load = lambda *a, **k: SimpleNamespace(find=lambda n: SimpleNamespace(name="Krenko", can_command=True, partners=(), oid="k"))
api._need_stored_plan = lambda *a: None  # that is for the public demo
plan.get, who = lambda *a, **k: {"steps": []}, ["r1"]
shells.build_with = lambda *a, **k: {"commander": {"name": "Krenko"}, "cards": [], "buy_list": [], "valid": True, "moxfield": f"list {who[0]}"}


def readout(*a, **k):
    if who == ["r1"]:  # r2's whole build runs while r1's is under way
        who[0] = "r2"
        api._run({"op": "brew", "rater": "r2", "commander": "Krenko"})
    return {}


readiness.readout = readout
api._run({"op": "brew", "rater": "r1", "commander": "Krenko"})
check("both raters' decks", sorted(json.loads(p.read_text()).get("creator") or "-" for p in decks.glob("krenko*.json")), ["r1", "r2"])
mine = next(decks.glob("krenko*.json"))
evals.STATE.write_text(json.dumps({"active": True, "order": [mine.stem]}))
rated, by = mine.read_text(), json.loads(mine.read_text())["creator"]
who[0] = "a later build"
api._run({"op": "brew", "rater": by, "commander": "Krenko"})
check("a deck being rated stays as it is when its owner builds again", mine.read_text(), rated)
bench.done("review_check", fails)
