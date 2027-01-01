"""Offline checks of what a guest of the public demo gets when opening one of the owner's decks, on a scratch data folder."""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import api  # noqa: E402
import bracket  # noqa: E402
import evals  # noqa: E402
import naming  # noqa: E402
import ratings  # noqa: E402

fails = []


def check(what, got, want):
    if got != want:
        fails.append(f"{what}: got {got!r}, want {want!r}")


data = Path(tempfile.mkdtemp())
decks = data / "decks"
decks.mkdir()
api.DATA = evals.DATA = data
api.DECKS = naming.DECKS = decks
api.COLLECTION_ID = ""
evals.DIR, evals.STATE = data / "evals", data / "evals" / "state.json"
evals.DIR.mkdir()
ratings.LOG = data / "ratings.jsonl"
bracket.COMBOS = data / "combos"

LIST, FREE, UP = "tatyova-benthic-druid--imported", "tatyova-benthic-druid", "tatyova-benthic-druid--finish"
for slug, build in ((LIST, "imported"), (FREE, "free"), (UP, "finish")):
    cards = [{"oid": "1", "name": "Sol Ring", "type": "Artifact", "why": "Ramps. Your pick."},
             {"oid": "2", "name": "Mulldrifter", "type": "Creature", "why": "Draws cards."}]
    (decks / f"{slug}.json").write_text(json.dumps(
        {"slug": slug, "commander": {"name": "Tatyova, Benthic Druid"}, "build": build, "colors": "GU", "spend": 0, "valid": True,
         "errors": [], "cards": cards, "buy_list": [], "upgrades": [], "plan": {"steps": []}}))


def ask(who, slug):
    return api.run({"op": "deck", "slug": slug, "rater": who})


def refusal(who, slug):
    try:
        ask(who, slug)
    except ValueError as e:
        return str(e)
    return None


for slug in (FREE, UP):
    d = ask(api.GUEST, slug)
    check(f"guest, {slug}: every linked version opens", {s: refusal(api.GUEST, s) for s in d["variants"].values()}, {FREE: None, UP: None})
    check(f"guest, {slug}: nothing about the owner's list", "from_list" in d, False)
    check(f"guest, {slug}: no 'Your pick'", [c["why"] for c in d["cards"]], ["Ramps.", "Draws cards."])
    d = ask(api.OWNER, slug)
    check(f"owner, {slug}: their list is linked", d["variants"], {"list": LIST, "scratch": FREE, "scratch_up": UP})
    check(f"owner, {slug}: their pick is named", d["cards"][0]["why"], "Ramps. Your pick.")
# The page links a guest straight to the deck's saved pair (its free build, or its upgrade), so that has to open too.
check("guest: an upgrade's base is linked when it opens", ask(api.GUEST, UP)["family"]["base"], FREE)
check("guest: a base's upgrade is linked", [u["slug"] for u in ask(api.GUEST, FREE)["family"]["upgrades"]], [UP])
api.HIDDEN_DECKS = {FREE}
check("guest: a hidden base isn't", ask(api.GUEST, UP)["family"]["base"], None)
check("owner: a hidden base still is", ask(api.OWNER, UP)["family"]["base"], FREE)
api.HIDDEN_DECKS = set()
check("a rater isn't told the owner's pick is theirs", ask("r1", FREE)["cards"][0]["why"], "Ramps.")

for slug in (LIST, "no-such-deck"):
    said = refusal(api.GUEST, slug) or ""
    check(f"guest, {slug}: refused, without pointing at a switch they don't have", (bool(said), "header" in said), (True, False))
# A guest's stars: only for a deck they can open, and nothing about who gave them.
import public_ratings  # noqa: E402

public_ratings.LOG = data / "public-ratings.jsonl"
public_ratings.offsite.nudge = lambda: None


def star(who, slug, score=4):
    try:
        return api.run({"op": "rate_public", "slug": slug, "score": score, "rater": who})
    except ValueError as e:
        return str(e)


check("guest: stars for a showcase deck are saved", star(api.GUEST, FREE), {"ok": True})
row = json.loads(public_ratings.LOG.read_text())
check("with the deck and nothing else", (sorted(row), row["source"], row["slug"], row["score"]), (["score", "slug", "source", "ts"], "showcase", FREE, 4))
api._eval_order = lambda: {UP}
check("no stars for a pasted list, a round's deck, one that isn't there, or half a star", [isinstance(star(api.GUEST, s, n), str) for s, n in
      ((LIST, 4), (UP, 4), ("no-such-deck", 4), (FREE, 6), (FREE, 0), (FREE, 2.5), (FREE, True))], [True] * 7)
check("a rater and the owner are refused", [isinstance(star(w, FREE), str) for w in ("r1", api.OWNER)], [True, True])
api._eval_order = lambda: set()
public_ratings.LOG.write_text("{}\n" * public_ratings.MAX_ROWS)
check("a full file takes no more", star(api.GUEST, FREE), "Ratings are closed for now.")
public_ratings.LOG.write_text('{"cut')
star(api.GUEST, FREE)
check("a line cut off by a crash loses nothing", public_ratings.LOG.read_text().startswith('{"cut\n{"ts"'), True)

check("owner: a missing deck still points at the collection switch", "header" in (refusal(api.OWNER, "no-such-deck") or ""), True)

# The plan's words never promise a card the deck doesn't have (a plan is written before the deck is).
import plan as plans  # noqa: E402

CARDS = {"gonti", "gonti, lord of luxury", "craterhoof behemoth", "blood artist", "zulaport cutthroat"}
IN = ["Blood Artist", "Tatyova, Benthic Druid"]
for said, want in {
    "Add enter-trigger thieves like Gonti to take over their deck.": "Add enter-trigger thieves to take over their deck.",
    "Thieves like Gonti, Lord of Luxury take over.": "Thieves take over.",
    "Sacrifice them to drains, like Blood Artist and Zulaport Cutthroat, so they lose.": "Sacrifice them to drains, like Blood Artist, so they lose.",
    "A finisher such as Craterhoof Behemoth ends it.": "A finisher ends it.",
    "With thieves like Gonti, Blood Artist drains the table.": "With thieves, Blood Artist drains the table.",
    "Use drains like Blood Artist, Gonti, or Craterhoof Behemoth.": "Use drains like Blood Artist.",
    "Pick bombs like Gonti and Tatyova returns them.": None,  # the last name starts the next clause
    "Play like Gonti.": None,                        # a comparison
    "Win with drains like Blood Artist.": None,      # it's in the deck
    "Blink value lands like Tatyova does.": None,    # the commander, by their short name
    "Big tribes like Goblins or Elves swarm.": None,  # not cards
    "It looks like Craterhoof Behemoth.": None,      # not an aside
}.items():
    check(f"the plan's words: {said}", plans.only_cards_in(said, IN, lambda n: n.lower() in CARDS), want or said)
d = json.loads((decks / f"{FREE}.json").read_text())
d["plan"]["summary"] = "Thieves like Gonti take over."
(decks / f"{FREE}.json").write_text(json.dumps(d))
plans.is_card, api.cardbase.on_hand = lambda cb, n: n.lower() in CARDS, lambda: None
check("without card data a deck still opens, its words as written", ask(api.GUEST, FREE)["plan"]["summary"], "Thieves like Gonti take over.")
api.cardbase.on_hand = lambda: "the card data"
check("a saved deck's plan too", ask(api.GUEST, FREE)["plan"]["summary"], "Thieves take over.")

if fails:
    print("\n".join(f"FAIL {f}" for f in fails))
    sys.exit(1)
print("showcase_check: ok")
