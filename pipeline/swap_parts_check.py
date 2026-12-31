"""Offline check that a swap is saved whole or not at all (swap.lock). It saves the deck, its list, the bans and a row of
feedback one after the other: stopped in between, a rebuild brought the old card back, nothing could be undone, and trying
again was refused. The swap runs for real in a process of its own, which is ended after each save; only the scoring is faked."""
import json
import os
import signal
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent))
import feedback  # noqa: E402
import finish  # noqa: E402
import readiness  # noqa: E402
import shells  # noqa: E402
import swap  # noqa: E402

keep = tempfile.TemporaryDirectory()
tmp = Path(keep.name)
swap.DATA, swap.DECKS, finish.DECKS = tmp, tmp, tmp
swap.BEFORE = tmp / "swap-before.json"
feedback.PREFS, feedback.LOG = tmp / "prefs.json", tmp / "feedback.jsonl"
feedback.load_prefs = lambda: json.loads(feedback.PREFS.read_text())
feedback.offsite.nudge = lambda: None

card = lambda n: SimpleNamespace(oid=n, name=n, is_land=False, mdfc_land=False, roles=(), ci="G", type_line="Creature", mana_cost="", cmc=1, rank=1,  # noqa: E731
                                 usd=1, own_image=None, image=None, owned=True, binders=(), own_set=None, set="TST", own_number=None, number="1", trading_only=False)
cmd = SimpleNamespace(**{**vars(card("Test Commander")), "partners": ()})
cb = SimpleNamespace(find=lambda n: cmd if n == cmd.name else card(n))
old = {"slug": "test", "build": "free", "commander": {"name": cmd.name}, "cards": [{"oid": f"C{i}", "name": f"C{i}"} for i in range(99)], "moxfield": "the old list"}


def context(cb, slug):
    deck = json.loads((tmp / f"{slug}.json").read_text())
    return deck, cmd, None, {}, SimpleNamespace(score=lambda *a: {}), [card(c["name"]) for c in deck["cards"]], 0, set()


swap.cards_for, swap.context, swap.best = lambda s, c=None: cb, context, lambda *a: card("New Card")
finish.build_output = lambda cb, cmd, core, p, *a: {"cards": list(p.chosen.values()), "buy_list": [], "valid": True, "moxfield": "the new list"}
finish.decorate, shells._add_whys = lambda cb, cmd, d, gp: d, lambda d, *a: d
readiness._resolve, readiness.generic_plan, readiness.readout = (lambda *a, **k: None,) * 3
swap.plans.role_targets = lambda gp: {}
fails = []


def on_disk() -> tuple:
    log = feedback.LOG.read_text()
    return ("C5" in [c["name"] for c in json.loads((tmp / "test.json").read_text())["cards"]], (tmp / "test.txt").read_text(),
            feedback.load_prefs().get("commander_bans", {}).get(cmd.name, []), log.count("\n"), log.endswith("\n"))


def ended_after(save: str):
    """Replace C5 in a process that is ended right after this save."""
    pid = os.fork()
    if not pid:
        end = lambda *a: os.kill(os.getpid(), signal.SIGKILL)  # noqa: E731
        if save == "the deck":
            whole, os.replace = os.replace, lambda a, b: (whole(a, b), Path(b).name == "test.json" and end())
        elif save == "its list":
            whole, os.replace = os.replace, lambda a, b: (whole(a, b), Path(b).name == "test.txt" and end())
        elif save == "the bans":
            feedback._log = end
        else:
            feedback._log = lambda row: (feedback.LOG.open("a").write('{"half": "a ro'), end())
        feedback.replace(cmd.name, "C5", cb=cb, deck_slug="test")
        os._exit(0)
    status = os.waitpid(pid, 0)[1]
    if not os.WIFSIGNALED(status):
        fails.append(f"after {save}: the swap wasn't stopped, so this proves nothing")


for save in ("the deck", "its list", "the bans", "half its row of feedback"):
    (tmp / "test.json").write_text(json.dumps(old))
    (tmp / "test.txt").write_text(old["moxfield"])
    feedback.PREFS.write_text(json.dumps({"never": []}))
    feedback.LOG.write_text('{"an": "earlier row"}\n')
    was = on_disk()
    ended_after(save)
    with swap.lock():  # the next change to any deck
        pass
    if (got := on_disk()) != was:
        fails.append(f"stopped after {save}: left {got}, not {was}")
    try:
        feedback.replace(cmd.name, "C5", cb=cb, deck_slug="test")
    except ValueError as e:
        fails.append(f"stopped after {save}: trying again says {e}")
    if (got := on_disk()) != (False, "the new list", ["C5"], 2, True):
        fails.append(f"stopped after {save}, then tried again: left {got}")
# The disk is full while it is put back: reading goes on, no other swap starts, and it's put back once there is room.
whole = getattr(swap, "_whole", None)
for name, text in (("test.json", json.dumps(old)), ("test.txt", old["moxfield"]), ("prefs.json", '{"never": []}'), ("feedback.jsonl", "")):
    (tmp / name).write_text(text)
was = on_disk()
ended_after("the deck")
swap._whole = lambda p, text: (_ for _ in ()).throw(OSError(28, "No space left on device"))
try:
    swap.finish_cut_off()
    feedback.replace(cmd.name, "C6", cb=cb, deck_slug="test")
    fails.append("another swap started over one that isn't put back")
except RuntimeError:
    pass
except (OSError, AttributeError) as e:
    fails.append(f"a full disk stops everything: {e}")
swap._whole = whole
with swap.lock():
    pass
if on_disk() != was:
    fails.append("a swap that couldn't be put back at first never was")
if swap.BEFORE.exists():
    fails.append("a finished swap leaves its note of what was there before")
print("\n".join(["swap_parts_check FAILED:"] + fails) if fails else "swap_parts_check: all passed")
sys.exit(bool(fails))
