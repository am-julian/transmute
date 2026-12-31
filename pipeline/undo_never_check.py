"""Undo takes back what the change did to the never list, and nothing else. It used to take the card off the list whatever put
it there: a card banned everywhere from another commander's deck came back into every deck once a plain Replace of it was
undone here."""
import json

import undo_bench as bench

SLUG, WHO, CARD = "ghalta-primal-hunger--finish", "Ghalta, Primal Hunger", "Beast Whisperer"
cb, decks = bench.start(SLUG)
fails, text = [], (decks / f"{SLUG}.json").read_text()


def after_undo(what, never, scope, want):
    (decks / f"{SLUG}.json").write_text(text)
    bench.common.PREFS.write_text(json.dumps({"never": never}))
    bench.feedback.LOG.unlink(missing_ok=True)
    bench.feedback.replace(WHO, CARD, scope, cb=cb, deck_slug=SLUG)
    for press in ("undone", "pressed twice"):
        bench.feedback.unban(WHO, CARD, SLUG, cb)
        got = bench.common.load_prefs()["never"]
        if got != want:
            fails.append(f"{what}, {press}: the never list is {got}, want {want}")


after_undo("a replace of a card another deck had banned everywhere", ["Skullclamp", CARD], "commander", ["Skullclamp", CARD])
after_undo("a replace of any other card", ["Skullclamp"], "commander", ["Skullclamp"])
after_undo("banned everywhere", ["Skullclamp"], "everywhere", ["Skullclamp"])
bench.done("undo_never_check", fails)
