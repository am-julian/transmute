#!/usr/bin/env python3
"""The guarded swap pass: improve a built deck by swapping cards to raise its score (deckscore.py).

The greedy builder (finish.py) gives the deck its shape fast. This pass then tries, round after round,
every candidate card against the deck cards that would cost least to lose (the weakest card in each
bucket the candidate fills, and the cards whose removal hurts the score least), and makes the best swap.
It stops when no swap adds MIN_GAIN, or after MAX_SWAPS.

Guards, so it improves the deck without gaming the score:
  - lands never move (non-land for non-land only), so land count and the 100 stay put
  - fantasy cards (the plan's named cards) and your always-include list are never cut
  - a payoff step never drops below its minimum: the deck stays about what it's about

The same pass, with different candidates, makes three decks:
  free     your owned cards                          (shells.build_with, mode "free")
  upgrade  cards you'd buy, best gain per dollar    (shells.build_with, mode "finish")
  ceiling  every playable card in print, free        (ceiling(): the deck that defines 100)
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DATA, fits, owned_ok, write_whole  # noqa: E402
from deckscore import PAST_TARGET, Scorer, past_credit, q  # noqa: E402

MIN_GAIN = 0.2  # raw score points a swap must add
MAX_SWAPS = 40
SHORTLIST = 60  # candidates tried in full each round, picked by a cheap estimate
LAND_SHORTLIST = 12  # lands tried in full each round
CUTS = 5  # least-missed deck cards tried as cuts, besides each bucket's weakest
CEILING_DIR = DATA / "cache" / "ceiling"


def protected(plan: dict | None, prefs: dict) -> set[str]:
    names = {n.lower() for n in prefs.get("always", [])}
    for n in (plan or {}).get("fantasy_cards") or []:
        names.add((n["name"] if isinstance(n, dict) else n).lower())
    for combo in (plan or {}).get("combos") or []:  # a pasted deck's combo pieces are never cut
        names.update(n.lower() for n in combo["cards"])
    return names


def improve(sc: Scorer, cards: list, basics: int, cands: list, keep: set[str], *,
            price=None, budget: float | None = None, max_swaps: int = MAX_SWAPS) -> tuple[list, list, float]:
    """Returns (cards, swaps [(card in, card out, raw gain)], spent).
    price/budget: buying mode, the best gain per dollar (price floored at $1) within the budget."""
    payoff_idx = [i for i in sc._plan_idx if sc.buckets[i]["kind"] == "payoff"]
    cards = list(cards)
    in_deck = {c.oid for c in cards}
    # Lands are cards (Dec 21): a land that does a job (a plan step or a staple role) competes like a spell,
    # taking a basic's slot or a weaker nonbasic's, so the budget can go to Talon Gates as well as to a spell.
    lands = [c for c in cands if c.oid not in in_deck and c.is_land and not c.basic and sc.member(c)]
    cands = [c for c in cands if c.oid not in in_deck and not c.is_land and sc.member(c)]
    basic = next((b for b in sc.cb.cards.values() if b.basic and b.is_land and b.ci and b.ci in (sc.cmd.ci or "")), None)
    cur = sc.raw(cards, basics)
    swaps, spent = [], 0.0

    def count(deck, i):
        return sum(1 for d in deck if i in sc.member(d))

    for _ in range(max_swaps):
        movable = [d for d in cards if not d.is_land and not d.mdfc_land and d.name.lower() not in keep]
        if not movable:
            break
        # A cut may not take a payoff step under its minimum (unless the incoming card refills it).
        floor_hit = {i for i in payoff_idx if count(cards, i) <= sc.buckets[i]["n"]}
        loss = {d.oid: cur - sc.raw([x for x in cards if x.oid != d.oid], basics) for d in movable}
        least = sorted(movable, key=lambda d: loss[d.oid])[:CUTS]

        # Shortlist: how far above each bucket's n-th best deck card a candidate would sit.
        nth, past = {}, {}  # past: what one more card counts for in a bucket that has its target
        for i, b in enumerate(sc.buckets):
            qs = sorted((sc.feat(d)[0] * sc.scale(b, d) for d in cards if i in sc.member(d)), reverse=True)
            nth[i] = qs[b["n"] - 1] if len(qs) >= b["n"] else 0.0
            past[i] = PAST_TARGET ** (len(qs) - b["n"] + 1) if len(qs) >= b["n"] else 0.0

        def step_gain(i, v):
            b = sc.buckets[i]
            return b["w"] * max(v - nth[i], past_credit(b, v) * past[i], 0.0) / b["ideal"]

        def guess(c):
            total = 0.0
            for i in sc.member(c):
                b = sc.buckets[i]
                v = sc.value(c) * sc.scale(b, c)
                total += step_gain(i, v)
            if sc.scope(c):  # a tutor also joins the step where a copy of the best card it can fetch helps most
                total += max(step_gain(i, sc.tutor_copy(c, i, cards, past[i] > 0)) for i in range(len(sc.buckets)))
            return total

        live = [c for c in cands if c.oid not in in_deck and (budget is None or price(c) <= budget - spent)]
        live = sorted(live, key=guess, reverse=True)[:SHORTLIST]

        best = None
        for c in live:
            tries = {d.oid: d for d in least}
            for i in sc.member(c):
                members = [d for d in movable if i in sc.member(d)]
                if members:
                    w = min(members, key=lambda d: sc.feat(d)[0])
                    tries[w.oid] = w
            for cut in tries.values():
                if any(i in floor_hit and i not in sc.member(c) for i in sc.member(cut)):
                    continue
                g = sc.raw([x for x in cards if x.oid != cut.oid] + [c], basics) - cur
                if g < MIN_GAIN:
                    continue
                key = g / max(1.0, price(c)) if price else g
                if best is None or key > best[3]:
                    best = (c, cut, g, key)
        # Land for land: a basic (one fewer basic) or the weakest-scoring movable nonbasic land.
        live_lands = sorted((c for c in lands if c.oid not in in_deck and (budget is None or price(c) <= budget - spent)),
                            key=guess, reverse=True)[:LAND_SHORTLIST]
        land_cuts = [d for d in cards if d.is_land and not d.basic and d.name.lower() not in keep and not sc.member(d)]
        for c in live_lands:
            outs = ([None] if basics > 0 and basic else []) + land_cuts[:CUTS]
            for cut in outs:
                rest = [x for x in cards if cut is None or x.oid != cut.oid] + [c]
                g = sc.raw(rest, basics - (cut is None)) - cur
                if g < MIN_GAIN:
                    continue
                key = g / max(1.0, price(c)) if price else g
                if best is None or key > best[3]:
                    best = (c, cut, g, key)
        if not best:
            break
        c, cut, g, _ = best
        if cut is None:  # took a basic's slot
            basics -= 1
            cards.append(c)
            in_deck.add(c.oid)
            cur += g
            if price:
                spent += price(c)
            swaps.append((c, basic, g))
            continue
        cards = [x for x in cards if x.oid != cut.oid] + [c]
        in_deck.discard(cut.oid)
        in_deck.add(c.oid)
        cur += g
        if price:
            spent += price(c)
        swaps.append((c, cut, g))
    return cards, swaps, spent


def basics_after(basics: int, before: list, after: list) -> int:
    """Basics left once improve() has swapped lands in for some of them."""
    n = lambda cs: sum(1 for c in cs if c.is_land)  # noqa: E731
    return basics - (n(after) - n(before))


def owned_candidates(cb, cmd, prefs: dict) -> list:
    never = {n.lower() for n in prefs.get("never", [])}
    return [c for c in cb.owned() if owned_ok(c, prefs) and fits(c, cmd.ci) and not c.basic
            and c.oid != cmd.oid and c.name.lower() not in never]


def ceiling(sc: Scorer, cmd, plan: dict | None, cards: list, basics: int, prefs: dict) -> float:
    """Raw score of the best deck the optimizer can build with every playable card in print, starting
    from this deck (your lands stay: the ceiling is about spells, not a $2,000 mana base). Cached per
    commander, plan and bans; the first one takes a few seconds."""
    never = sorted(n.lower() for n in prefs.get("never", []))
    rated = sorted((n, f) for n, (f, _) in sc.ratings.items())  # card-fit ratings change what 100 means
    key = hashlib.sha1(json.dumps([cmd.name, plan, never, rated, "lands-are-cards", "fit-first", "past-target-6", *([(sc.way["want"]["key"])] if sc.way.get("want") else [])], sort_keys=True, default=str).encode()).hexdigest()[:16]
    path = CEILING_DIR / f"{key}.json"
    if path.exists():
        return json.loads(path.read_text())["raw"]
    keep = protected(plan, prefs)
    cands = [c for c in sc.playable if c.name.lower() not in never]  # lands with a job compete too
    best, _, _ = improve(sc, cards, basics, cands, keep, max_swaps=99)
    raw = max(sc.raw(best, basics_after(basics, cards, best)), sc.raw(cards, basics))
    CEILING_DIR.mkdir(parents=True, exist_ok=True)
    write_whole(path, json.dumps({"commander": cmd.name, "raw": raw, "cards": sorted(c.name for c in best)}, indent=1))
    return raw
