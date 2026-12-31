"""Offline checks for Upgrade (decklist.propose and decklist.apply): what is offered, and which deck it's saved to.

Needs card data (npm run index). It builds its own deck in a temporary folder: no deck is touched, and none has to be there."""
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ["TRANSMUTE_NO_CLAUDE"] = "1"
sys.path.insert(0, str(Path(__file__).parent))
from common import DATA  # noqa: E402

if not (DATA / "scryfall" / "oracle-cards.jsonl.gz").exists():
    print("upgrade_check skipped: no card data yet (run: npm run index)")
    sys.exit()

import api  # noqa: E402
import adds  # noqa: E402
import cardbase  # noqa: E402
import decklist  # noqa: E402
import finish  # noqa: E402
import naming  # noqa: E402
import plan  # noqa: E402
import shells  # noqa: E402
import swap  # noqa: E402

fails = []


def check(what, got, want):
    if got != want:
        fails.append(f"{what}: got {got!r}, want {want!r}")


cb = cardbase.load()
keep = tempfile.TemporaryDirectory()
tmp = Path(keep.name)
adds.DECKS = swap.DECKS = finish.DECKS = decklist.DECKS = naming.DECKS = tmp
free = "ghalta-primal-hunger"


def load(slug):
    return json.loads((tmp / f"{slug}.json").read_text())


def pairs(rows):
    return [{"in": r["in"]["name"], "out": r["out"]["name"]} for r in rows]


# Upgrade: a free deck stays as it was when there's a card to buy, and changes in place when there isn't.

def refused(what, *a, says="", **kw):
    before = {p.name: p.read_text() for p in tmp.glob("*.json")}
    try:
        decklist.apply(*a, cb=cb, **kw)
        fails.append(f"{what}: went through")
    except ValueError as e:
        check(what, says in str(e), True)
    check(f"{what}: nothing is saved", {p.name: p.read_text() for p in tmp.glob("*.json")}, before)

(tmp / f"{free}.json").write_text(json.dumps(shells.build_for("Ghalta, Primal Hunger", save=False, cb=cb)))
start = load(free)
offer = decklist.propose(free, 50, cb)["swaps"]
buy = [r for r in offer if r["buy"]]
ins, outs = [r["in"]["name"] for r in offer], [r["out"]["name"] for r in offer if "Basic" not in r["out"]["type"]]
check("no row needs another", (set(ins) & set(outs), len(set(ins)), len(set(outs))), (set(), len(ins), len(outs)))
# The same deck on basics alone, with a plan that names lands from the card list.
wants = plan.load("Ghalta, Primal Hunger")
real_plans, plan.PLANS = plan.PLANS, tmp / "plans"
named = [c.name.lower() for c in cb.owned() if c.is_land and not c.basic and c.ci in ("", "G")][:4]
wants = {**wants, "steps": [*wants["steps"][:2], {"label": "These lands", "kind": "enabler", "target": 4, "weight": 1.5, "match": {"cards": named}}]}
plan.save("Ghalta, Primal Hunger", wants)
plain = [c for c in start["cards"] if c.get("qty") or "Land" not in c["type"]]
spare = len(start["cards"]) - len(plain)
(tmp / f"{free}.json").write_text(json.dumps({**start, "plan": wants, "basics": {"Forest": start["basics"]["Forest"] + spare},
                                              "cards": [{**c, "qty": c["qty"] + spare} if c.get("qty") else c for c in plain]}))
lands = [r for r in decklist.propose(free, 50, cb)["swaps"] if r["land"]]
check("a land's row cuts a land the deck has", (len(lands) > 0, all(r["out"]["name"] == "Forest" for r in lands)), (True, True))
plan.PLANS = real_plans
(tmp / f"{free}.json").write_text(json.dumps(start))
check("$50 offers cards to buy, within it", (len(buy) > 2, sum(r["usd"] for r in buy) <= 50), (True, True))
refused("no new deck during a round", free, pairs(buy), budget=50, new_ok=False, says="eval round")
refused("a card is cut once", free, [{**r, "out": pairs(buy)[0]["out"]} for r in pairs(buy)[:2]], budget=50, says="only be cut once")
refused("the budget holds", free, pairs(buy), budget=1, says="more than $1")
refused("a copy needs a budget", free, pairs(buy), says="budget")
got = decklist.apply(free, pairs(buy) + [{"in": "Sol Ring", "out": "Nothing"}, {"in": "Counterspell", "out": "Forest"}], budget=50, cb=cb)
copy = load(got["slug"])
check("a card to buy saves a copy", (got["copy"], got["slug"], load(free) == start), (True, f"{free}--finish", True))
check("which is an upgrade of it", {k: copy.get(k) for k in ("build", "deck_type", "parent", "budget", "title", "total", "valid")},
      {"build": "finish", "deck_type": "upgrade", "parent": free, "budget": 50.0, "title": "Ghalta $50 Upgrade", "total": 100, "valid": True})
check("each card says what it replaced", {c["name"]: c["replaces"] for c in copy["cards"] if c.get("replaces")}, {p["in"]: p["out"] for p in pairs(buy)})
check("swaps that couldn't be made are told, not saved", ([s["in"] for s in got["skipped"]], "skipped" in copy), (["Sol Ring", "Counterspell"], False))
before = load(got["slug"])
check("an upgrade at that budget is opened, not overwritten", (decklist.apply(free, pairs(buy)[:1], budget=50, cb=cb), load(got["slug"]) == before),
      ({"exists": f"{free}--finish", "title": "Ghalta $50 Upgrade"}, True))
# On the upgraded deck: in place, its name and budget kept, what came earlier kept, a land for a basic.
has = {c["name"] for c in copy["cards"]}
land = next(c for c in cb.owned() if c.is_land and not c.basic and c.ci in ("", "G") and c.name not in has)
forests = copy["basics"]["Forest"]
got = decklist.apply(f"{free}--finish", [{"in": land.name, "out": "Forest"}], budget=0, cb=cb)
after = load(f"{free}--finish")
check("an upgraded deck changes in place", (got["copy"], after["title"], after["budget"], after["total"]), (False, "Ghalta $50 Upgrade", 50.0, 100))
check("a land takes a basic's place", (after["basics"]["Forest"], next(c["replaces"] for c in after["cards"] if c["name"] == land.name)), (forests - 1, "Forest"))
check("earlier swaps are still told", all(any(c["name"] == p["in"] and c.get("replaces") == p["out"] for c in after["cards"]) for p in pairs(buy)), True)
check("the version before is in history", any(json.loads(p.read_text()) == copy for p in (tmp / "history").glob(f"{free}--finish--*.json")), True)
# Owned cards only: the free deck itself changes, whatever budget was picked, and stays a free deck.
owned = next(c for c in cb.owned() if c.ci == "G" and not c.is_land and not c.mdfc_land and c.name not in {d["name"] for d in start["cards"]} | {start["commander"]["name"]})
cut = pairs(buy)[0]["out"]
got = decklist.apply(free, [{"in": owned.name, "out": cut}], budget=50, cb=cb)
check("owned cards change the free deck in place", (got["copy"], got["slug"], load(free)["build"], load(free).get("title")), (False, free, "free", start.get("title")))
# A deck from before cards kept what they replaced: its lists go onto the cards, so the next upgrade still tells them.
d = load(free)
told = [c for c in d["cards"] if not c.get("qty") and not c.get("replaces") and "Land" not in c["type"]][:3]
(tmp / f"{free}.json").write_text(json.dumps({**d, "reviewer_swaps": [{"in": told[0]["name"], "out": "Old Card"}], "optimized": {"applied": [{"in": told[1]["name"], "out": "Older Card"}]}}))
decklist.apply(free, [{"in": cut, "out": told[2]["name"]}], budget=0, cb=cb)
after = load(free)
check("swaps from an older deck's lists are kept", [next(c.get("replaces") for c in after["cards"] if c["name"] == t["name"]) for t in told[:2]], ["Old Card", "Older Card"])
decklist.apply(free, [{"in": told[2]["name"], "out": cut}], budget=0, cb=cb)
back = next(c for c in load(free)["cards"] if c["name"] == told[2]["name"])
check("a card put back replaced nothing", (back.get("replaces"), load(free)["optimized"]["on_cards"]), (None, True))
# A list imported short (it could be, once) takes a swap: it breaks nothing that wasn't broken.
d = load(free)
gone = next(c["name"] for c in d["cards"] if c["name"] not in {cut, told[2]["name"]} and not c.get("qty") and "Land" not in c["type"])
(tmp / f"{free}.json").write_text(json.dumps({**d, "build": "imported", "cards": [c for c in d["cards"] if c["name"] != gone], "total": 99, "valid": False, "errors": ["Deck has 99 cards, not 100"]}))
check("a short imported list can be upgraded", decklist.apply(free, [{"in": cut, "out": told[2]["name"]}], budget=0, cb=cb)["total"], 99)
(tmp / f"{free}.json").write_text(json.dumps(d))
dear = next(c["in"]["name"] for c in decklist.propose(free, 100, cb)["swaps"] if not c["land"])
three = [c["card"]["name"] for c in adds.options(free, dear, cb)["cuts"]]
more = [c["card"]["name"] for c in adds.options(free, dear, cb, taken=three[:2])["cuts"]]
check("cuts other rows use aren't offered, and three still are", (len(more), set(more) & set(three[:2])), (3, set()))
# The owner's copy of a rater's deck is the owner's: with the rater's name on it, their next build would be saved over it.
for p in tmp.glob("*--finish.*"):
    p.unlink()
(tmp / f"{free}.json").write_text(json.dumps({**start, "creator": "r1"}))
mine = decklist.apply(free, pairs(buy)[:1], budget=50, cb=cb)
check("an upgraded copy isn't its source's builder's", (mine["copy"], "creator" in load(mine["slug"]), load(free)["creator"]), (True, False, "r1"))
# An upgrade that was building meanwhile goes beside it, or opens it when the budget is the same.
api.DECKS = tmp
late = {**load(mine["slug"]), "budget": 100.0, "creator": "r1"}
kept = (tmp / f"{mine['slug']}.json").read_text()
got = api._save_upgrade(dict(late), free, 100.0)
check("a slower upgrade goes beside it", (got["built"], got["slug"] != mine["slug"], load(got["slug"])["slug"]), (True, True, got["slug"]))
check("and the first is untouched", (tmp / f"{mine['slug']}.json").read_text(), kept)
check("the same budget opens the one there", api._save_upgrade(dict(late), free, 50.0), {"slug": mine["slug"], "built": False})
print("\n".join(["upgrade_check FAILED:"] + fails) if fails else "upgrade_check: all passed")
sys.exit(bool(fails))
