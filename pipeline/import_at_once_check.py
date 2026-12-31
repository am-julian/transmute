"""Offline check: two lists with one commander, imported at the same time, are two decks, each with its own plan. Before,
both took the free name before Claude wrote the plan, and the one saved last replaced the other. Made-up cards, no Claude."""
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
import spellbook  # noqa: E402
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
spellbook.find = lambda *a, **k: None
state = {"second": False}


def draft(cb, cmd, lessons, deck_cards=None, known_combos=None):
    """Claude's plan for this list. While it writes the first one, the second list is imported from start to end."""
    if not state["second"]:
        state["second"] = True
        decklist.import_deck("Wolf\nOtter", cb=object())
    return {"commander": cmd.name, "steps": [{"label": f"plan for {deck_cards[0].name}", "match": {"tags": []}}]}


plan.draft = draft
fails = []
said = decklist.import_deck("Bear\nElk", cb=object())
decks = {p.stem: json.loads(p.read_text()) for p in decklist.DECKS.glob("*.json")}
held = {d["cards"][0]["name"]: d for d in decks.values()}
if sorted(held) != ["Bear", "Wolf"]:
    fails.append(f"two lists went in, and these came out: {sorted(held)}")
if said["slug"] not in decks or decks[said["slug"]]["cards"][0]["name"] != "Bear":
    fails.append("the page is sent to another deck than the one it imported")
if len({d["title"] for d in decks.values()}) != len(decks):
    fails.append("two decks have one title")
for card, d in held.items():
    got = plan.load("Test Commander", d["plan_key"])["steps"][0]["label"]
    if got != f"plan for {card}":
        fails.append(f"the {card} deck is judged by the {got}")
print("\n".join(["import_at_once_check FAILED:"] + fails) if fails else "import_at_once_check: all passed")
sys.exit(bool(fails))
