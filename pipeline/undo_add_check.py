"""Undo of an added card finds the add it undoes: the last one in this deck. It used to look at the last add of that card in
any of the commander's decks (so with a second deck, it said it was undone and changed nothing), and to trust the cut on the
line that was pressed (so an older line put in a card nobody chose)."""
import json

import undo_bench as bench

A, B, WHO, NEW = "ghalta-primal-hunger--finish", "ghalta-primal-hunger", "Ghalta, Primal Hunger", "Toski, Bearer of Secrets"
cb, decks = bench.start(A, B)
fails = []
deck = lambda slug: bench.names(json.loads((decks / f"{slug}.json").read_text()))  # noqa: E731
bans = lambda: bench.common.load_prefs().get("commander_bans", {}).get(WHO, [])  # noqa: E731


def check(what, got, want):
    if got != want:
        fails.append(f"{what}: got {dict(got - want) if hasattr(got, 'elements') else got!r} too many, "
                     f"{dict(want - got) if hasattr(got, 'elements') else want!r} missing")


def afresh():
    for slug, text in texts.items():
        (decks / f"{slug}.json").write_text(text)
    bench.common.PREFS.unlink(missing_ok=True), bench.feedback.LOG.unlink(missing_ok=True)


texts = {s: (decks / f"{s}.json").read_text() for s in (A, B)}
was = {A: deck(A), B: deck(B)}
bench.adds.add(WHO, NEW, "Beast Whisperer", A, cb)
bench.adds.add(WHO, NEW, "Greater Good", B, cb)
later = deck(B)
bench.adds.undo_add(WHO, NEW, "Beast Whisperer", A, cb)
check("the same card added to two decks, undone in the first", deck(A), was[A])
check("the other deck keeps it", deck(B), later)
bench.adds.undo_add(WHO, NEW, "Greater Good", B, cb)
check("then undone in the other", deck(B), was[B])

afresh()
bench.adds.add(WHO, NEW, "Beast Whisperer", A, cb)
bench.adds.undo_add(WHO, NEW, "Beast Whisperer", A, cb)
bench.adds.add(WHO, NEW, "Craterhoof Behemoth", A, cb)
bench.adds.undo_add(WHO, NEW, "Beast Whisperer", A, cb)  # the older line's Undo, still on the page
check("added again for another card, undone from the older line", deck(A), was[A])
check("and that card isn't banned any more", bans(), [])
bench.adds.undo_add(WHO, NEW, "Beast Whisperer", A, cb)
check("pressed twice, it takes nothing more", deck(A), was[A])
bench.done("undo_add_check", fails)
