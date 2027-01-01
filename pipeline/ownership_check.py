"""Offline checks for changing a deck built from a friend's collection ("collection": "R1"): what's owned, and what's left
to buy, comes from their cards, whoever's binder the site is on. Only the swapped cards move the total.

Needs card data (npm run index). The friend, their card list and their deck are made up here, in a temporary folder: no deck,
collection or preference is touched."""
import contextlib
import hashlib
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

for k in [k for k in os.environ if k.startswith("FEEDBACK_GITHUB_")]:
    del os.environ[k]  # nothing made up here goes to a real issue
os.environ.pop("TRANSMUTE_COLLECTION", None)  # the owner's binder, as when they open a friend's deck
os.environ["TRANSMUTE_NO_CLAUDE"] = os.environ["TRANSMUTE_NO_API"] = "1"
sys.path.insert(0, str(Path(__file__).parent))
from common import DATA  # noqa: E402

if not (DATA / "scryfall" / "oracle-cards.jsonl.gz").exists():
    print("ownership_check skipped: no card data yet (run: npm run index)")
    sys.exit()

import adds  # noqa: E402
import api  # noqa: E402
import cardbase  # noqa: E402
import common  # noqa: E402
import decklist  # noqa: E402
import feedback  # noqa: E402
import finish  # noqa: E402
import friend_collection  # noqa: E402
import naming  # noqa: E402
import shells  # noqa: E402
import swap  # noqa: E402
import unfinished  # noqa: E402

fails = []


def check(what, got, want):
    if got != want:
        fails.append(f"{what}: got {got!r}, want {want!r}")


keep = tempfile.TemporaryDirectory()
tmp = Path(keep.name)
decks = tmp / "decks"
decks.mkdir()
mine = cardbase.load()
cardbase.DATA = friend_collection.DATA = tmp  # where a friend's list and its card cache are looked for
api.DECKS = adds.DECKS = swap.DECKS = finish.DECKS = decklist.DECKS = naming.DECKS = decks
adds.PREFS = feedback.PREFS = common.PREFS = tmp / "prefs.json"
feedback.LOG = tmp / "feedback.jsonl"
swap.BEFORE, unfinished.FILE = tmp / "swap-before.json", tmp / "unfinished.json"
slug, cmd = "liesa-forgotten-archangel--finish", "Liesa, Forgotten Archangel"
# The friend's box: the commander and a third of the well-known cards these colors can play, whoever else owns them. Drawn by name, so it is the same each run.
known = sorted((c for c in mine.cards.values() if set(c.ci) <= {"W", "B"} and c.rank and c.usd and c.set and c.number and not c.basic), key=lambda c: (c.rank, c.name))[:2400]
box = tmp / "collection-sources" / "r1" / "idle" / "Box.txt"
box.parent.mkdir(parents=True)
box.write_text("".join(f"1 {c.name} ({c.set.upper()}) {c.number}\n" for c in known if c.name == cmd or int(hashlib.sha1(c.name.encode()).hexdigest(), 16) % 3 == 0))
with contextlib.redirect_stdout(sys.stderr):
    friend_collection.build("r1")
os.utime(box.parents[3] / "collections" / "r1.csv", (1, 1))  # the same file each run, so the card table below is still good
# Building their card table takes 20 seconds: one is kept from run to run, rebuilt when the card data or their list changes.
table, kept = tmp / "cache" / "cardbase--r1.pkl", DATA / "cache" / "ownership_check.pkl"
table.parent.mkdir()
if kept.exists():
    shutil.copy(kept, table)
theirs = cardbase.for_deck({"collection": "R1"}, mine)
part = kept.with_suffix(f".{os.getpid()}.part")
shutil.copy(table, part)
part.replace(kept)
start = shells.build_for(cmd, save=False, cb=theirs, mode="finish", budget=100) | {"slug": slug, "collection": "R1"}
(box.parents[3] / "collections").rename(tmp / "away")  # for the first checks their list isn't here


def reset():
    (decks / f"{slug}.json").write_text(json.dumps(start))
    adds.PREFS.unlink(missing_ok=True)


def bought(deck):
    return {c["name"]: c["usd"] for c in deck["cards"] if c.get("buy")}


def moved(what, deck, out, into, usd):
    """The deck's buys are the ones it had, less `out`, plus `into` at `usd` (None: owned). So is the total."""
    want = {n: p for n, p in bought(start).items() if n != out} | ({into: usd} if usd is not None else {})
    check(f"{what}: what's to buy", bought(deck), want)
    check(f"{what}: the total", deck["spend"], round(sum(want.values()), 2))
    check(f"{what}: the buy list", sorted(d["name"] for d in deck["buy_list"]), sorted(want))
    check(f"{what}: it's still theirs", json.loads((decks / f"{slug}.json").read_text())["collection"], "R1")


# Their list isn't here: every change, and every offer of one, is refused, and nothing is written.
reset()
owned_out = next(c["name"] for c in start["cards"] if not c.get("buy") and not c.get("qty") and "Creature" in c["type"])
bought_out = next(c["name"] for c in start["cards"] if c.get("buy") and "Land" not in c["type"])
some = next(c.name for c in mine.owned() if c.ci == "W" and not c.is_land and c.name not in {d["name"] for d in start["cards"]})
before = {p.name: p.read_text() for p in decks.glob("*.json")}
for what, run in {
    "offer": lambda: decklist.propose(slug, 50, mine),
    "upgrade": lambda: decklist.apply(slug, [{"in": some, "out": owned_out}], cb=mine),
    "replace": lambda: feedback.replace(cmd, owned_out, cb=mine, deck_slug=slug),
    "note": lambda: feedback.note(cmd, owned_out, "too slow", cb=mine, deck_slug=slug),
    "options": lambda: adds.options(slug, some, mine),
    "other cards": lambda: adds.potential(slug, mine),
    "answer": lambda: feedback.answer(cmd, some, "too slow", owned_out, slug, mine),
    "add": lambda: adds.add(cmd, some, owned_out, slug, mine),
    "undo an add": lambda: adds.undo_add(cmd, owned_out, some, slug, mine),
    "undo a replace": lambda: feedback.unban(cmd, some, slug, mine),
    "search": lambda: api._run({"op": "card_search", "slug": slug, "q": some, "colors": "WB"}),
}.items():
    try:
        run()
        fails.append(f"{what} without their list: went through")
    except ValueError as e:
        check(f"{what} without their list says why", "R1's collection, which isn't available" in str(e), True)
check("nothing is written without their list", ({p.name: p.read_text() for p in decks.glob("*.json")}, adds.PREFS.exists(), feedback.LOG.exists()), (before, False, False))

# Their list is here.
(tmp / "away").rename(tmp / "collections")
theirs = cardbase.for_deck(start, mine)
check("their cards", theirs is mine, False)
if theirs is mine:  # nothing below can be told apart
    print("\n".join(["ownership_check FAILED:"] + fails))
    sys.exit(1)
check("a deck that names no collection keeps the one in use", cardbase.for_deck({}, mine) is mine, True)
free = {d["name"] for d in start["cards"]} | {cmd}


def spell(owner, other):
    """A card one of them owns and the other doesn't, that this deck can take."""
    return next(c for c in owner.owned() if set(c.ci) <= {"W", "B"} and not c.is_land and not c.mdfc_land and not c.basic and c.usd
                and c.name not in free and not other.cards[c.oid].owned)


only_mine, only_them = spell(mine, theirs), spell(theirs, mine)
for what, into, usd in (("a card only the owner has is a buy", only_mine.name, only_mine.usd), ("a card only they own isn't", only_them.name, None)):
    for out in (owned_out, bought_out):
        reset()
        moved(f"upgrade, {what}", decklist.apply(slug, [{"in": into, "out": out}], cb=mine), out, into, usd)
        reset()
        moved(f"add, {what}", adds.add(cmd, into, out, slug, mine), out, into, usd)
        back = adds.undo_add(cmd, into, out, slug, mine)
        moved(f"undo, {what}", back, out, out, theirs.find(out).usd if out == bought_out else None)
    reset()
    check(f"options, {what}", adds.options(slug, into, mine)["card"]["buy"], usd is not None)
    hit = next(h for h in api._run({"op": "card_search", "slug": slug, "q": into, "colors": "WB"})["cards"] if h["name"] == into)
    check(f"search, {what}", hit["owned"], usd is None)
reset()
rows = decklist.propose(slug, 0, mine)["swaps"]
check("a $0 upgrade offers only their cards", [r["in"]["name"] for r in rows if r["buy"] or not theirs.find(r["in"]["name"]).owned], [])
more = adds.potential(slug, mine)
check("other cards to consider are theirs", (len(more["near"]) > 0, [r["name"] for r in more["valuable"] + more["near"] if r["buy"] or not theirs.find(r["name"]).owned]), (True, []))
# A note after a swap: Claude (made up here) picks the card only the owner has, named in the note, so it's a buy.
real, asked = feedback.run_claude, []
feedback.run_claude = lambda prompt, *a, **kw: asked.append(prompt) or {"pick": only_mine.name, "reply": "Done."}
got = feedback.answer(cmd, "Sol Ring", f"use {only_mine.name}", owned_out, slug, mine)
feedback.run_claude = real
moved("a note's card", got.get("deck") or start, owned_out, only_mine.name, only_mine.usd)
# A commander to buy keeps the price it was saved with.
lead = {**start["commander"], "buy": True, "owned": False, "usd": 1.0}
dear = {**start, "commander": lead, "buy_list": [lead, *start["buy_list"]], "spend": round(start["spend"] + 1, 2)}
for what, run in {"upgrade": lambda: decklist.apply(slug, [{"in": only_them.name, "out": owned_out}], cb=mine),
                  "add": lambda: adds.add(cmd, only_them.name, owned_out, slug, mine)}.items():
    reset()
    (decks / f"{slug}.json").write_text(json.dumps(dear))
    check(f"{what}: a commander to buy keeps its price", run()["spend"], dear["spend"])
reset()
deck = feedback.replace(cmd, owned_out, cb=mine, deck_slug=slug)
into = theirs.find(deck["added"][0])
moved("replace", deck, owned_out, into.name, None if into.owned else into.usd)
moved("undo a replace", feedback.unban(cmd, owned_out, slug, mine), owned_out, owned_out, None)
print("\n".join(["ownership_check FAILED:"] + fails) if fails else "ownership_check: all passed")
sys.exit(bool(fails))
