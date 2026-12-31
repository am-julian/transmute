"""Offline check that a note whose answer puts another card in is saved whole or not at all: the deck, its list, the note's row
and the lesson. swap.py puts a cut-off card change back and unfinished.py finishes a cut-off note; side by side, the history
said the new card was in while the deck still held the old one. The answer runs for real in a process of its own, which is ended
after each step of the save in turn; only Claude and the scoring are faked."""
import json
import os
import signal
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent))
import evals  # noqa: E402
import feedback  # noqa: E402
import finish  # noqa: E402
import plan  # noqa: E402
import readiness  # noqa: E402
import shells  # noqa: E402
import swap  # noqa: E402
import unfinished  # noqa: E402

keep = tempfile.TemporaryDirectory()
tmp = Path(keep.name)
swap.DATA, swap.DECKS, finish.DECKS = tmp, tmp, tmp
swap.BEFORE, unfinished.FILE, plan.SHARED = tmp / "swap-before.json", tmp / "unfinished.json", tmp / "_all.json"
feedback.PREFS, feedback.LOG = tmp / "prefs.json", tmp / "feedback.jsonl"
feedback.load_prefs = lambda: json.loads(feedback.PREFS.read_text())
feedback.offsite.nudge = unfinished.offsite.nudge = lambda: None

card = lambda n: SimpleNamespace(oid=n, name=n, text="", is_land=False, mdfc_land=False, basic=False, roles=(), ci="G", type_line="Creature", mana_cost="",  # noqa: E731
                                 cmc=1, rank=1, usd=1, own_image=None, image=None, owned=True, binders=(), own_set=None, set="TST", own_number=None,
                                 number="1", trading_only=False)
cmd = SimpleNamespace(**{**vars(card("Test Commander")), "partners": ()})
cb = SimpleNamespace(find=lambda n: cmd if n == cmd.name else card(n))
names = ["First Pick", *(f"C{i}" for i in range(98))]
deck = {"slug": "test", "build": "free", "commander": {"name": cmd.name}, "cards": [{"oid": n, "name": n} for n in names], "moxfield": "the old list"}


def context(cb, slug):
    d = json.loads((tmp / f"{slug}.json").read_text())
    return d, cmd, None, {}, SimpleNamespace(score=lambda *a: {}), [card(c["name"]) for c in d["cards"]], 0, set()


swap.cards_for, swap.context, swap.shortlist = lambda s, c=None: cb, context, lambda *a: [card("Better Card")]
finish.build_output = lambda cb, cmd, core, p, *a: {"cards": list(p.chosen.values()), "buy_list": [], "valid": True, "moxfield": "the new list"}
finish.decorate, shells._add_whys = lambda cb, cmd, d, gp: d, lambda d, *a: d
readiness._resolve = readiness.generic_plan = readiness.readout = lambda *a, **k: None
swap.plans.role_targets, feedback.named_cards, evals.frozen = lambda gp: {}, lambda *a: [], set
feedback.run_claude = lambda *a, **k: {"pick": "Better Card", "reply": "Fair.", "lesson": "The lesson", "lesson_scope": "all"}
fails = []


def ended_after(step: int) -> bool:
    """Answer the note in a process that is ended after this step of the save. Whether it got that far."""
    pid = os.fork()
    if pid:
        return os.WIFSIGNALED(os.waitpid(pid, 0)[1])
    done = [0]

    def counted(real):
        def go(*a, **k):
            out = real(*a, **k)
            done[0] += 1
            if done[0] == step:
                os.kill(os.getpid(), signal.SIGKILL)
            return out
        return go

    os.replace, os.unlink = counted(os.replace), counted(os.unlink)
    row = unfinished._add
    unfinished._add = lambda log, line: (counted(lambda: log.open("a").write(line[:40]))(), os.truncate(log, log.stat().st_size - 40), row(log, line))
    plan.add_shared_lesson, unfinished._add = counted(plan.add_shared_lesson), counted(unfinished._add)
    try:
        feedback.answer(cmd.name, "Old Card", "too slow", "First Pick", "test", cb=cb)
    finally:
        os._exit(0)


def saved() -> dict:
    return {"the card": "Better Card" in [c["name"] for c in json.loads((tmp / "test.json").read_text())["cards"]],
            "the list": (tmp / "test.txt").read_text() == "the new list",
            "the note": feedback.LOG.read_text().count('"too slow"'),
            "the lesson": json.loads(plan.SHARED.read_text())["lessons"].count("The lesson")}


step, whole = 0, set()
while True:
    step += 1
    (tmp / "test.json").write_text(json.dumps(deck))
    (tmp / "test.txt").write_text(deck["moxfield"])
    feedback.PREFS.write_text(json.dumps({"never": []}))
    feedback.LOG.write_text('{"commander": "Test Commander", "card": "an earlier row", "ts": 1}\n')
    plan.SHARED.write_text(json.dumps({"lessons": ["An earlier lesson"]}))
    stopped = ended_after(step)
    for _ in range(2):  # the next request, and one more: nothing is put back or finished twice
        unfinished.finish()
        swap.finish_cut_off()
    got = saved()
    if len(set(map(int, got.values()))) > 1:
        fails.append(f"stopped after step {step}: " + ", ".join(f"{k} {'in' if v else 'not in'}" for k, v in got.items()))
    whole.add(all(got.values()))
    try:
        feedback.history(cmd.name)
    except ValueError:
        fails.append(f"stopped after step {step}: the history can't be read any more")
    if swap.BEFORE.exists() or unfinished.FILE.exists():
        fails.append(f"stopped after step {step}: a record of the cut-off save is still there")
    if not stopped:
        if not all(got.values()):
            fails.append(f"a note that isn't stopped isn't saved: {got}")
        break
if step < 8 or whole != {True, False}:
    fails.append(f"only {step - 1} steps stopped, with {whole}: this doesn't prove much")
# A record that couldn't be cleared yet belongs to one change: it doesn't keep another one that was cut off later.
unfinished.FILE.write_text(json.dumps({"log": "no/such/folder", "line": "{}", "lesson": None, "swap": "another change"}))
swap.BEFORE.write_text(json.dumps({"id": "this change", "files": {"test.json": json.dumps(deck)}, "log": "feedback.jsonl", "log_size": 10**6}))
with swap.lock():
    pass
if saved()["the card"]:
    fails.append("a cut-off change was kept because of another change's note")
# Cut off by the version before changes had an id: the note says only that a card came with it, and that card is kept.
now = json.dumps({**deck, "moxfield": "the new list"})
(tmp / "test.json").write_text(now)
unfinished.FILE.write_text(json.dumps({"log": "feedback.jsonl", "line": '{"old": "note"}', "lesson": None, "swap": True}))
swap.BEFORE.write_text(json.dumps({"files": {"test.json": json.dumps(deck)}, "log": "feedback.jsonl", "log_size": 10**6}))
with swap.lock():
    pass
if (tmp / "test.json").read_text() != now or unfinished.FILE.exists() or swap.BEFORE.exists():
    fails.append("a note cut off by the version before this one lost the card it put in")
# A record that can't be cleared right now: the note waits too, or the next request would put the old card back without it.
unfinished.FILE.write_text(json.dumps({"log": "feedback.jsonl", "line": '{"a": "note"}', "lesson": None, "swap": "one change"}))
swap.BEFORE.write_text(json.dumps({"id": "one change", "files": {"test.json": json.dumps(deck)}, "log": "feedback.jsonl", "log_size": 0}))
unlink = Path.unlink
def refuse(self, *a, **k):
    if self == swap.BEFORE:
        raise OSError(5, "can't be cleared")
    unlink(self, *a, **k)
Path.unlink = refuse
with swap.lock():
    pass
Path.unlink = unlink
with swap.lock():
    pass
if (tmp / "test.json").read_text() != now or '{"a": "note"}' not in feedback.LOG.read_text() or unfinished.FILE.exists():
    fails.append("a note whose card's record couldn't be cleared at once lost the card or the note")
# Half an emoji in a note, which can't be saved as it is: the note is kept without it, not dropped.
unfinished.FILE.write_text(json.dumps({"log": "feedback.jsonl", "line": '{"half": "\ud83d"}', "lesson": None, "swap": None}))
with swap.lock():
    pass
if '{"half": "?"}' not in feedback.LOG.read_text():
    fails.append("a note with half an emoji in it was dropped")
# A record that can't be read is dropped: it would keep every later note from being saved.
for damaged in ("", "null", "{}", '{"log": "feedback.jsonl", "line": 1}'):
    unfinished.FILE.write_text(damaged)
    with swap.lock():
        pass
    if unfinished.FILE.exists():
        fails.append(f"a damaged record of a note ({damaged!r}) stays, and blocks every later one")
        unfinished.FILE.unlink()
print("\n".join(["note_and_swap_check FAILED:"] + fails) if fails else f"note_and_swap_check: all passed ({step - 1} stops)")
sys.exit(bool(fails))
