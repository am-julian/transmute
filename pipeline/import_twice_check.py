"""Offline check: the same list sent twice is one deck. When the answer to an import is lost (a dropped connection, a
restart), the player sends it again; before, that saved a second copy of the deck. Made-up cards, no Claude."""
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent))
import decklist  # noqa: E402
import finish  # noqa: E402
import naming  # noqa: E402
import plan  # noqa: E402
import swap  # noqa: E402

tmp = Path(tempfile.mkdtemp())
decklist.DECKS = naming.DECKS = finish.DECKS = tmp / "decks"
swap.DATA, plan.PLANS = tmp, tmp / "plans"
decklist.load_prefs = dict
CMD = SimpleNamespace(name="Test Commander", ci="G", partners=())


def check_list(cb, text):
    """Made-up cards: one a line."""
    return CMD, [SimpleNamespace(name=n, oid=n) for n in text.split("\n")], {"Forest": 40}, []


def assemble(cb, cmd, cards, basics, gp, prefs, reasons=None):
    rows = [{"name": c.name} for c in cards] + [{"name": n, "qty": q} for n, q in basics.items()]
    return {"commander": {"name": cmd.name}, "cards": rows, "basics": basics, "valid": True, "errors": [], "moxfield": "made up"}


decklist.check_list, decklist.assemble = check_list, assemble
decklist.plans.narrow = lambda cb, ci, gp: gp
asked, claude = [], {"up": True}


def for_list(cb, cmd, cards, key):
    """The list's own plan, or None while Claude is down or another request is writing it."""
    asked.append(key)
    return {"plan": "the list's own"} if claude["up"] else None


plan.for_list = for_list
plan.get = lambda *a, **k: None  # the commander's general plan
fails = []


def check(what, got, want):
    if got != want:
        fails.append(f"{what}: got {got!r}, want {want!r}")


def saved():
    return sorted(p.name for p in decklist.DECKS.glob("*"))


ONE = ["test-commander--imported.json", "test-commander--imported.txt"]
first = decklist.import_deck("Bear\nElk", cb=object())
check("the list is saved", saved(), ONE)
again = decklist.import_deck("Elk\nBear", cb=object())
check("sent again, in any order, it opens the same deck", (again["slug"], saved()), (first["slug"], ONE))
check("and Claude isn't asked again", len(asked), 1)
(decklist.DECKS / ONE[1]).unlink()  # stopped between the deck and its text copy
decklist.import_deck("Bear\nElk", cb=object())
check("a first try stopped before the text copy is completed", saved(), ONE)


def deck(slug):
    return json.loads((decklist.DECKS / f"{slug}.json").read_text())


def own_plan(slug):
    return bool(deck(slug)["plan_key"])


def overlap(first_up, second_up):
    """The second try starts while the first waits for Claude, and is saved before it."""
    def first(*a):
        plan.for_list, claude["up"] = for_list, second_up
        decklist.import_deck("Bear\nWolf", cb=object())
        claude["up"] = first_up
        return for_list(*a)

    for p in decklist.DECKS.glob("test-commander--imported-2.*"):
        p.unlink()
    plan.for_list = first
    decklist.import_deck("Bear\nWolf", cb=object())
    claude["up"] = True
    return len(saved()), own_plan("test-commander--imported-2")


# The second of two tries can't have the list's plan while the first is still getting it: the first one's must stay.
check("two tries at once are one deck, with the list's own plan", overlap(True, False), (4, True))
check("whichever of them has it", overlap(False, True), (4, True))

claude["up"] = False
down = decklist.import_deck("Elk\nWolf", cb=object())["slug"]
check("with Claude down the list is saved without a plan of its own", (down, own_plan(down)), ("test-commander--imported-3", False))
decklist.import_deck("Elk\nWolf", cb=object())
check("and sent again while it's down, it is still one deck", (len(saved()), own_plan(down)), (6, False))
naming.rename(down, "My wolves")
claude["up"] = True
got = decklist.import_deck("Elk\nWolf", cb=object())
check("sent again later, that deck gets the list's plan and keeps its name", (len(saved()), got["slug"], own_plan(down), deck(down)["title"]),
      (6, down, True, "My wolves"))
changed = {**deck(down), "plan_key": None, "optimized": {"applied": []}, "note": "as they left it"}
(decklist.DECKS / f"{down}.json").write_text(json.dumps(changed))
decklist.import_deck("Elk\nWolf", cb=object())
check("a deck its owner has changed and changed back is left as it is", (len(saved()), deck(down)), (6, changed))


def upgraded_meanwhile(*a):
    """The owner upgrades the saved deck while Claude writes the plan for the list sent again."""
    d = deck(down)
    (decklist.DECKS / f"{down}.json").write_text(json.dumps({**d, "cards": [{"name": "Lynx"}, *d["cards"][1:]], "optimized": {"applied": [1]}}))
    return for_list(*a)


(decklist.DECKS / f"{down}.json").write_text(json.dumps({**changed, "optimized": None}))
plan.for_list = upgraded_meanwhile
got = decklist.import_deck("Elk\nWolf", cb=object())
plan.for_list = for_list
check("a deck changed while the plan is written is kept, and the list is saved beside it",
      (len(saved()), deck(down)["cards"][0]["name"], got["slug"] != down, got["cards"][0]["name"]), (8, "Lynx", True, "Elk"))
p = decklist.DECKS / ONE[0]
p.write_text(json.dumps({**json.loads(p.read_text()), "cards": [{"name": "Bear"}, {"name": "Otter"}, {"name": "Forest", "qty": 40}]}))
decklist.import_deck("Bear\nElk", cb=object())
check("a deck with other cards by now is kept, and the list is saved beside it", (len(saved()), json.loads(p.read_text())["cards"][1]["name"]), (10, "Otter"))
print("\n".join(["import_twice_check FAILED:"] + fails) if fails else "import_twice_check: all passed")
sys.exit(bool(fails))
