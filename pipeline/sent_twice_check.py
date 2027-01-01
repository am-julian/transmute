"""The same request sent twice counts once. The answer to a save can get lost (a phone that drops off the network), and the page
then says to try again, often while the first try is still running: that must not leave a second deck, a second rating row, or a
second answer from Claude to one note.
Offline: a stand-in builder and a stand-in Claude, on a scratch folder."""
import json
import multiprocessing
import os
import shutil
import signal
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

# The pipeline keeps its data in the folder beside it. This runs a copy of it in a scratch folder, so nothing here can read or
# write the real data/, whatever the pipeline comes to save there. No key to the second copy on GitHub either.
keep = tempfile.TemporaryDirectory()
tmp = Path(keep.name) / "data"
(tmp / "decks").mkdir(parents=True)
sys.path.insert(0, str(shutil.copytree(Path(__file__).resolve().parent, Path(keep.name) / "pipeline")))
for k in [k for k in os.environ if k.startswith("FEEDBACK_GITHUB_")]:
    del os.environ[k]
import api  # noqa: E402
import cardbase  # noqa: E402
import feedback  # noqa: E402
import plan  # noqa: E402
import ratings  # noqa: E402
import readiness  # noqa: E402
import shells  # noqa: E402
import swap  # noqa: E402

fails = []
K, KRENKO = "krenko-mob-boss", "Krenko, Mob Boss"


def check(what, got, want):
    if got != want:
        fails.append(f"{what}: got {got!r}, want {want!r}")


def at_once(n, run):
    """n processes run it at the same moment."""
    ctx = multiprocessing.get_context("fork")
    ready = ctx.Barrier(n)
    procs = [ctx.Process(target=lambda: (ready.wait(), run())) for _ in range(n)]
    for p in procs:
        p.start()
    for p in procs:
        p.join(60)
    check("they all finish", [p.exitcode for p in procs], [0] * n)


def rows(log):
    return [json.loads(x) for x in log.read_text().split("\n") if x]


# A rating.
rate = lambda score, **kw: api._run({"op": "rate", "kind": "deck", "commander": KRENKO, "slug": K, "score": score, **kw})  # noqa: E731
rate(4)
rate(4)
check("the same stars twice", [r["score"] for r in rows(ratings.LOG)], [4])
rate(5), rate(4)
check("stars changed, and changed back", [r["score"] for r in rows(ratings.LOG)], [4, 5, 4])
rate(4, slug="krenko-mob-boss--v2")
check("the same stars for another deck", len(rows(ratings.LOG)), 4)
old = rows(ratings.LOG)
ratings.LOG.write_text("".join(json.dumps({**r, "ts": r["ts"] - 3600}) + "\n" for r in old))
rate(4)
check("the same stars an hour later", len(rows(ratings.LOG)), 5)
at_once(8, lambda: rate(2))
check("the same stars at the very same moment", [r["score"] for r in rows(ratings.LOG)][5:], [2])

# A new deck.
cmd = SimpleNamespace(name=KRENKO, can_command=True, partners=(), oid="k", type_line="", text="", mana_cost="")
cards = {n: SimpleNamespace(name=n, oid=n, type_line="", text="", mana_cost="", basic=False) for n in ("Old Card", "New Card")}
cardbase.load = lambda *a, **k: SimpleNamespace(find=lambda n: {KRENKO: cmd, **cards}.get(n))
plan.get, readiness.readout = lambda *a, **k: {"steps": []}, lambda *a, **k: {}
LIST = ["1 Krenko\n1 New Card\n"]
shells.build_with = lambda *a, **k: {"commander": {"name": KRENKO}, "cards": [{"name": "New Card"}], "buy_list": [], "valid": True, "moxfield": LIST[0]}
saved = lambda: sorted(p.stem for p in (tmp / "decks").glob("*.json"))  # noqa: E731
brew = lambda **kw: api._run({"op": "brew", "commander": KRENKO, "new": True, **kw})["slug"]  # noqa: E731
brew()
check("the same build twice: both answers", brew(), K)
check("the same build twice: the decks", saved(), [K])
LIST[0] = "1 Krenko\n1 Other Card\n"
check("another list for the same commander is a deck of its own", (brew(), saved()), (f"{K}--v2", [K, f"{K}--v2"]))
check("a rater's build never hands back the owner's", (brew(rater="r1"), saved()), (f"{K}--v3", [K, f"{K}--v2", f"{K}--v3"]))
os.utime(tmp / "decks" / f"{K}--v2.json", (0, 0))
check("the same list on another day is a new deck, as before", brew(), f"{K}--v4")

# Sent again while the first try still runs: the other try starts and is saved in the middle of this one.
NAME, SAVE = ("before it picks a name", shells, "next_free_slug"), ("just before its save", readiness, "readout")
for who, whose, (step, module, at) in ((api.OWNER, None, NAME), (api.OWNER, None, SAVE), ("r2", "r2", NAME), ("r3", "r3", SAVE)):
    LIST[0] = f"1 Krenko\n1 {who} {step}\n"
    before, real = saved(), getattr(module, at)

    def meanwhile(*a, **k):
        setattr(module, at, real)  # noqa: B023
        brew(rater=who)  # noqa: B023
        return real(*a, **k)  # noqa: B023

    setattr(module, at, meanwhile)
    got = brew(rater=who)
    new = [s for s in saved() if s not in before]
    check(f"{who}'s build sent again while the first runs, {step}: one deck, theirs",
          (new, [json.loads((tmp / "decks" / f"{s}.json").read_text()).get("creator") for s in new]), ([got], [whose]))

# A note on a card.
asked = []
feedback.run_claude = lambda *a, **k: asked.append(1) or {"pick": None, "ban_everywhere": False, "reply": f"Answer {len(asked)}", "lesson": None}
swap.cards_for, swap.saved = lambda *a, **k: cardbase.load(), lambda s: {"slug": s, "build": "free"}
swap.context = lambda *a: ({"slug": K}, cmd, {"steps": []}, {}, None, [cards["New Card"]], 0, set())
swap.shortlist = lambda *a, **k: []
feedback.named_cards = lambda *a: []
feedback._log({"commander": KRENKO, "card": "Old Card", "note": None, "action": "replace", "reply": None, "added": ["New Card"], "slug": K})
note = lambda text: api._run({"op": "card_note", "commander": KRENKO, "slug": K, "card": "Old Card", "into": "New Card", "note": text})["reply"]  # noqa: E731
check("the same note twice: the answers", (note("too slow"), note("too slow")), ("Answer 1", "Answer 1"))
check("the same note twice: Claude is asked once", len(asked), 1)
check("the same note twice: the history", [r["note"] for r in rows(feedback.LOG)], [None, "too slow"])
check("another note is asked", note("wrong colors"), "Answer 2")

calls = tmp / "calls"


def slow(*a, **k):
    with calls.open("a") as f:
        f.write("x")
    time.sleep(0.5)
    return {"pick": None, "ban_everywhere": False, "reply": "Slow answer", "lesson": None}


def down(*a, **k):
    slow()
    raise RuntimeError("no Claude")


for what, claude, asks in (("while Claude is still answering", slow, 1), ("while Claude can't be reached", down, 3)):
    before = len(rows(feedback.LOG))
    calls.write_text("")
    feedback.run_claude = claude
    at_once(3, lambda: note(what))  # noqa: B023
    check(f"the same note {what}: one row", [r["note"] for r in rows(feedback.LOG)][before:], [what])
    check(f"the same note {what}: Claude's calls", len(calls.read_text()), asks)

calls.write_text("")
feedback.run_claude = lambda *a, **k: slow() and time.sleep(60)
p = multiprocessing.get_context("fork").Process(target=lambda: note("cut off"))
p.start()
while not calls.read_text():
    time.sleep(0.01)
os.kill(p.pid, signal.SIGKILL)
p.join()
feedback.run_claude, t = slow, time.time()
check("a try that died holds nothing up", (note("cut off"), time.time() - t < 10), ("Slow answer", True))

if fails:
    sys.exit("sent_twice_check: " + "\n  ".join(["", *fails]))
print("sent_twice_check: ok")
