"""Undo pressed twice, or pressed again after one that was cut off once the deck was saved: the card is in the deck, and the
reply says so ("added", which the page reads). It used to leave that out, so the page said the card's old slot had changed
and to add it by hand."""
import json

import undo_bench as bench

SLUG, WHO, CARD = "ghalta-primal-hunger--finish", "Ghalta, Primal Hunger", "Beast Whisperer"
cb, decks = bench.start(SLUG)
fails, path = [], decks / f"{SLUG}.json"
was = json.loads(path.read_text())


def check(what, got, want):
    if got != want:
        fails.append(f"{what}: got {got!r}, want {want!r}")


bench.feedback.replace(WHO, CARD, cb=cb, deck_slug=SLUG)
check("the first press says the card is back", bench.feedback.unban(WHO, CARD, SLUG, cb).get("added"), [CARD])
again = bench.feedback.unban(WHO, CARD, SLUG, cb)
check("so does the second", again.get("added"), [CARD])
check("and it changes nothing", bench.names(again) == bench.names(json.loads(path.read_text())) == bench.names(was), True)
check("the reply's own note isn't saved in the deck", "added" in json.loads(path.read_text()), False)

# Cut off between saving the deck and lifting the ban, then pressed again.
bench.feedback.replace(WHO, CARD, cb=cb, deck_slug=SLUG)
real, bench.feedback._save_prefs = bench.feedback._save_prefs, lambda prefs: 1 / 0
try:
    bench.feedback.unban(WHO, CARD, SLUG, cb)
    fails.append("the undo wasn't cut off")
except ZeroDivisionError:
    pass
bench.feedback._save_prefs = real
again = bench.feedback.unban(WHO, CARD, SLUG, cb)
check("after one that was cut off, it says the card is back", (again.get("added"), bench.names(again) == bench.names(was)), ([CARD], True))
check("and lifts the ban", bench.common.load_prefs()["commander_bans"][WHO], [])
bench.done("undo_twice_check", fails)
