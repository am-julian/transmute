"""Undo brings the deck's score back with the card. It used to be worked out while the card was still banned, so the card
counted for nothing: replacing a card and undoing it could cost the deck points."""
import json

import undo_bench as bench

SLUG, WHO = "krenko-mob-boss", "Krenko, Mob Boss"
cb, decks = bench.start(SLUG)
fails, path = [], decks / f"{SLUG}.json"
text = path.read_text()
was = json.loads(text)
spells = [c["name"] for c in was["cards"] if not c.get("qty") and "Land" not in c["type"]]


def back(what, card, deck):
    if bench.names(deck) != bench.names(was) or deck["score"]["score"] != was["score"]["score"]:
        fails.append(f"{what} {card}: score {was['score']['score']} came back as {deck['score']['score']}, "
                     f"cards the same: {bench.names(deck) == bench.names(was)}")


for card in spells:
    path.write_text(text)
    bench.common.PREFS.unlink(missing_ok=True)
    bench.feedback.replace(WHO, card, cb=cb, deck_slug=SLUG)
    back("undo a replace of", card, bench.feedback.unban(WHO, card, SLUG, cb))
new = next(c.name for c in cb.cards.values() if c.ci == "R" and not c.is_land and not c.mdfc_land and c.name not in bench.names(was) and c.name != WHO)
for card in spells[::4]:
    path.write_text(text)
    bench.common.PREFS.unlink(missing_ok=True)
    bench.adds.add(WHO, new, card, SLUG, cb)
    back(f"undo adding {new} over", card, bench.adds.undo_add(WHO, new, card, SLUG, cb))
bench.done("undo_score_check", fails)
