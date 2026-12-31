"""Offline check that a rebuild doesn't write over a card change made while it ran (shells.build_for). A re-plan takes minutes
when Claude rewrites the plan: a swap or an added card saved meanwhile was lost with no word, though its ban was kept. The
builder is faked: it leaves out what the preferences ban, as the real one does."""
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent))
import common  # noqa: E402
import finish  # noqa: E402
import naming  # noqa: E402
import plan  # noqa: E402
import readiness  # noqa: E402
import shells  # noqa: E402
import swap  # noqa: E402

keep = tempfile.TemporaryDirectory()
common.DECKS = finish.DECKS = naming.DECKS = tmp = Path(keep.name)
swap.DATA = tmp
cmd = SimpleNamespace(name="Test Commander", can_command=True, partners=())
cb = SimpleNamespace(find=lambda n: cmd)
p = tmp / "test-commander.json"
fails, asked, prefs = [], [], {}


def save(cards):
    p.write_text(json.dumps({"slug": p.stem, "title": "My name for it", "commander": {"name": cmd.name}, "cards": [{"name": n} for n in cards]}))


def built(cb, cmd, gp, prefs, mode, budget):
    out = {"commander": {"name": cmd.name}, "cards": [{"name": n} for n in ("Old Card", "New Card", "Third Card") if n not in prefs["banned"]][:2],
           "buy_list": [], "valid": True, "moxfield": "a list"}
    meanwhile()  # what the player does before this build is saved
    return out


def swapped():
    global meanwhile
    meanwhile = lambda: None  # noqa: E731
    prefs["banned"] = ["Old Card"]
    save(["New Card", "Third Card"])


shells.load_prefs, shells.deck_prefs, shells.build_with = lambda: dict(prefs), lambda p, cmd: p, built
plan.get = lambda cb, cmd, redraft=False, **kw: asked.append(redraft) or {"steps": []}
readiness._resolve = readiness.generic_plan = readiness.readout = lambda *a, **k: None

(tmp / "plan").touch()
plan.path_for = lambda name, ps=None: tmp / "plan"
for what, does, want in (("nothing", lambda: None, ["Old Card", "New Card"]), ("a swap", swapped, ["New Card", "Third Card"])):
    prefs["banned"], meanwhile = [], does
    asked.clear()
    save(["Old Card", "New Card"])
    shells.rebuild_like(p.stem, cmd.name, redraft=True, cb=cb)
    got = json.loads(p.read_text())
    if [c["name"] for c in got["cards"]] != want or got["title"] != "My name for it":
        fails.append(f"a re-plan with {what} meanwhile left {[c['name'] for c in got['cards']]}, not {want}")
    if asked.count(True) != 1:
        fails.append(f"a re-plan with {what} meanwhile asked Claude for {asked.count(True)} plans, not 1")

prefs["banned"], meanwhile = [], swapped  # and with no plan on file, the second build doesn't have one written
plan.path_for = lambda name, ps=None: tmp / "no-such-plan"
asked.clear()
save(["Old Card", "New Card"])
shells.rebuild_like(p.stem, cmd.name, redraft=True, cb=cb)
if len(asked) != 1:
    fails.append(f"with no plan on file, a re-plan asked for {len(asked)} plans, the last while other changes wait")

prefs["banned"], meanwhile = [], p.unlink
save(["Old Card", "New Card"])
try:
    shells.rebuild_like(p.stem, cmd.name, redraft=True, cb=cb)
except ValueError:
    pass
if p.exists():
    fails.append("a re-plan brought back a deck that was deleted meanwhile")
print("\n".join(["replan_over_swap_check FAILED:"] + fails) if fails else "replan_over_swap_check: all passed")
sys.exit(bool(fails))
