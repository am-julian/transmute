#!/usr/bin/env python3
"""Adding cards to a built deck.

options:  you name any card; the three deck cards it could replace, with the score after each swap and what the deck
          gains and loses by it.
          Cuts are the cards the deck misses least (lands, fantasy cards and always-includes stay).
potential: two short lists the deck page shows as one, "Other cards to consider":
          valuable: your most valuable owned cards that serve this plan but aren't in the deck,
          near:     owned cards that come closest to raising the score.
add:      put the card in for this commander (prefs "commander_adds", so its later builds keep it and the
          swap pass never cuts it), ban the chosen cut for this commander, and swap the two in this deck.
undo:     take the add back out and lift the ban.
"""
from __future__ import annotations

import json
import sys
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cardbase  # noqa: E402
import optimize  # noqa: E402
import plan as plans  # noqa: E402
from common import DECKS, PREFS, card_json, fits, load_prefs, owned_ok, write_whole  # noqa: E402
from deckscore import Scorer  # noqa: E402

N_CUTS = 3
N_LIST = 5


def _context(cb, deck_slug: str, back: str | None = None):
    """Scorer, cards and guards for a saved deck, scored exactly as the build scored it. back: a card an undo is about to
    bring back, scored as it was before it was taken out: its ban goes with the undo."""
    import readiness
    from shells import ratings_for, with_bans, with_fit

    deck = json.loads((DECKS / f"{Path(deck_slug).name}.json").read_text())
    cmd = cb.find(deck["commander"]["name"])
    if deck.get("collection"):  # a friend's deck: its commander stays owned, or to buy at that price, as saved
        was = deck["commander"]
        cmd = replace(cmd, usd=was.get("usd"), qty=0 if was.get("buy") else 1, binders=tuple(was.get("binders") or ("",)))
    ps = readiness._resolve(deck.get("playstyle"), cb)
    prefs = with_bans(without_ban(load_prefs(), cmd.name, back), cmd.name)
    if cmd.partners:  # the second commander sits in the 99 and is never a cut
        prefs = {**prefs, "always": [*prefs.get("always", []), *cmd.partners[1:]]}
    # The plan it was built with, not one the commander got later; a pasted deck has its own.
    own = plans.load(cmd.name, deck["plan_key"]) if deck.get("plan_key") else plans.built_with(cmd.name, deck, ps)
    gp = plans.narrow(cb, cmd.ci, own or plans.load(cmd.name, ps) or readiness.generic_plan(cb, cmd, ps))
    prefs = with_fit(cb, cmd, gp, prefs)
    sc = Scorer(cb, cmd, gp, exclude={n.lower() for n in prefs.get("never", [])}, ratings=ratings_for(cmd, gp))
    cards = [cb.cards[d["oid"]] for d in deck["cards"] if not d.get("qty") and d["oid"] in cb.cards]
    basics = sum(d.get("qty") or 0 for d in deck["cards"])
    # The deck keeps the scale it was saved with: its saved score, plus or minus what a change adds. Scoring rules and
    # card ratings move on after a build, and scoring an unchanged deck again put Krenko at 43 instead of 72.
    was = deck.get("score") or {}
    if was.get("ceiling") and was.get("raw") is not None:
        sc.ceiling = was["ceiling"]
        if not was.get("past_target"):  # its ceiling is from when nothing past a target counted; a rebuild moves it over
            sc.stop_at_targets()
        sc.offset = was["raw"] - sc.raw(cards, basics)
    else:
        sc.ceiling = optimize.ceiling(sc, cmd, gp, cards, basics, prefs)
    return deck, cmd, gp, prefs, sc, cards, basics, optimize.protected(gp, prefs)


def without_ban(prefs: dict, commander: str, card: str | None) -> dict:
    """These preferences without this card's ban, for this commander or everywhere (what an undo lifts)."""
    bans = prefs.get("commander_bans") or {}
    return {**prefs, "never": [n for n in prefs.get("never", []) if n != card],
            "commander_bans": {**bans, commander: [n for n in bans.get(commander, []) if n != card]}} if card else prefs


def _cuts(sc, cards, basics, card, keep, n=N_CUTS) -> list[tuple]:
    """(cut, new raw score) for the n best cuts when `card` comes in, best first."""
    movable = [d for d in cards if not d.is_land and not d.mdfc_land and d.name.lower() not in keep and d.oid != card.oid]
    out = [(d, sc.raw([x for x in cards if x.oid != d.oid] + [card], basics)) for d in movable]
    return sorted(out, key=lambda t: -t[1])[:n]


def _card(c, gp, prefs, commander, **extra) -> dict:
    """card_json plus the plan steps it serves and the one-line why, as deck cards carry them."""
    from shells import why

    d = card_json(c, steps=plans.card_steps(gp, c) if gp else [], buy=not owned_ok(c, prefs), **extra)
    d["why"] = why(d, gp, prefs, commander)
    return d


ROLE_WORD = {"ramp": "ramp", "draw": "card draw", "removal": "removal", "wipe": "a board wipe", "protection": "protection"}


def trade(gp, c, x) -> dict:
    """What a deck gains and loses with card c in x's place: the plan steps and staple jobs one does and the other doesn't.
    `both`: with nothing gained or lost, a job they share, so the page can call c the stronger card for it."""
    steps = [s["label"] for s in (gp or {}).get("steps") or []]

    def jobs(card):
        on = [steps[i] for i in plans.card_steps(gp, card)] if gp else []
        return on + [w for r, w in ROLE_WORD.items() if r in card.roles]

    a, b = jobs(c), jobs(x)
    gained, lost = [j for j in a if j not in b], [j for j in b if j not in a]
    return {"adds": gained[:2], "loses": lost[:2], "both": a[:1] if not gained and not lost else []}


def options(deck_slug: str, card: str, cb=None, taken=()) -> dict:
    """taken: cards other swaps already take out, so they aren't offered again (the Upgrade panel)."""
    import swap

    cb = swap.cards_for(deck_slug, cb)
    deck, cmd, gp, prefs, sc, cards, basics, keep = _context(cb, deck_slug)
    c = cb.find(card)
    if not c:
        raise ValueError(f"Couldn't find \"{card}\".")
    if not fits(c, cmd.ci):
        raise ValueError(f"{c.name} is outside {cmd.name}'s colors.")
    if c.is_land:
        raise ValueError("Lands are set by the mana base; add a spell instead.")
    if any(d.oid == c.oid for d in cards):
        raise ValueError(f"{c.name} is already in the deck.")
    base = sc.raw(cards, basics)
    return {"card": _card(c, gp, prefs, cmd.name), "score": sc.shown(base),
            "cuts": [{"card": _card(d, gp, prefs, cmd.name), **trade(gp, c, d), "score": sc.shown(r), "delta": round(100 * (r - base) / sc.ceiling, 1)}
                     for d, r in _cuts(sc, cards, basics, c, keep | {str(n).lower() for n in taken})]}


def potential(deck_slug: str, cb=None) -> dict:
    import swap

    cb = swap.cards_for(deck_slug, cb)
    deck, cmd, gp, prefs, sc, cards, basics, keep = _context(cb, deck_slug)
    in_deck = {d.oid for d in cards}
    base = sc.raw(cards, basics)
    plan_idx = set(sc._plan_idx)
    owned = [c for c in optimize.owned_candidates(cb, cmd, prefs) if c.oid not in in_deck and sc.member(c)]

    # The cuts worth trying, as the swap pass picks them: the cards the deck misses least, and the weakest in each job
    # the new card does. Trying all 60 for all 1,000 cards took 10 seconds after every change to the deck.
    movable = [d for d in cards if not d.is_land and not d.mdfc_land and d.name.lower() not in keep]
    least = sorted(movable, key=lambda d: -sc.raw([x for x in cards if x.oid != d.oid], basics))[:optimize.CUTS]
    weakest = {i: min(ds, key=lambda d: sc.feat(d)[0]) for i in range(len(sc.buckets)) if (ds := [d for d in movable if i in sc.member(d)])}

    def row(c):
        tries = {d.oid: d for d in [*least, *(weakest[i] for i in sc.member(c) if i in weakest)]}.values()
        cut, r = max(((d, sc.raw([x for x in cards if x.oid != d.oid] + [c], basics)) for d in tries), key=lambda t: t[1])
        return _card(c, gp, prefs, cmd.name, replaces=cut.name, delta=round(100 * (r - base) / sc.ceiling, 1))

    on_plan = [c for c in owned if plan_idx & set(sc.member(c))]
    valuable = sorted(on_plan, key=lambda c: -(c.usd or 0))[:N_LIST]
    shown = {c.oid for c in valuable}
    near = sorted((row(c) for c in owned if c.oid not in shown), key=lambda r: -r["delta"])[:N_LIST]
    return {"valuable": [row(c) for c in valuable], "near": near}


def _save(prefs: dict):
    write_whole(PREFS, json.dumps(prefs, indent=1))


def add(commander: str, card: str, cut: str, deck_slug: str, cb=None) -> dict:
    """The card you named in for the card you chose; the rest of the deck stays (swap.py)."""
    import swap
    from feedback import _log

    cb = swap.cards_for(deck_slug, cb)
    cmd, c, x = cb.find(commander), cb.find(card), cb.find(cut)
    if not (cmd and c and x):
        raise ValueError("Couldn't find one of those cards.")
    with swap.lock():
        ctx = _context(cb, deck_slug)
        if not swap.saved(deck_slug) or not swap.in_deck(ctx, x.name) or swap.in_deck(ctx, c.name) or not fits(c, cmd.ci):
            raise ValueError(f"{c.name} can't go in for {x.name} in this deck.")
        prefs = load_prefs()
        adds = prefs.setdefault("commander_adds", {}).setdefault(cmd.name, [])
        if c.name not in adds:
            adds.append(c.name)
        bans = prefs.setdefault("commander_bans", {}).setdefault(cmd.name, [])
        if x.name not in bans:
            bans.append(x.name)
        prefs["commander_bans"][cmd.name] = [n for n in bans if n != c.name]
        ctx = (*ctx[:3], {**ctx[3], "commander_adds": prefs["commander_adds"]}, *ctx[4:])  # so its reason says you picked it
        deck = swap.change(cb, ctx, x, c, reason="You added it")
        _save(prefs)
        deck["added"] = [c.name]
        _log({"commander": cmd.name, "card": c.name, "note": None, "action": "add", "cut": x.name, "reply": None,
              "added": deck["added"], "buy": not owned_ok(c, prefs), "slug": deck_slug})
    return deck


def undo_add(commander: str, card: str, cut: str | None, deck_slug: str, cb=None) -> dict:
    """Take an added card back out: the card it replaced returns, or the best other card if that one can't."""
    import swap
    from feedback import _log, history

    cb = swap.cards_for(deck_slug, cb)
    with swap.lock():
        deck = swap.saved(deck_slug)
        if not deck:
            raise ValueError("That deck isn't here any more.")
        ctx = _context(cb, deck_slug, back=cut)
        # A deck can hold the card on its own account: only the deck it was added to gives it back.
        adds = [r for r in history(commander) if r.get("card") == card and r.get("action") == "add"]
        mine = next((r for r in adds if r.get("slug") in (None, deck_slug)), None)  # its last add here, whatever other decks got since
        here = bool(mine) or not adds
        if mine and swap.in_deck(ctx, card):  # it took that add's cut's place, whichever line of the history was pressed
            cut = mine.get("cut") or cut
            ctx = _context(cb, deck_slug, back=cut)  # scored as the deck is once that card is allowed again
        out, back = swap.in_deck(ctx, card) if here else None, cb.find(cut) if cut else None
        if out:
            if not back or swap.in_deck(ctx, back.name):
                back = swap.best(cb, ctx, out)
            deck = swap.change(cb, ctx, out, back, reason="You brought it back" if back.name == cut else None)
            deck["added"] = [back.name]
        prefs = load_prefs()
        prefs.setdefault("commander_adds", {})[commander] = [n for n in prefs.get("commander_adds", {}).get(commander, []) if n != card]
        if cut:
            prefs.setdefault("commander_bans", {})[commander] = [n for n in prefs.get("commander_bans", {}).get(commander, []) if n != cut]
        _save(prefs)
        _log({"commander": commander, "card": card, "note": None, "action": "undo", "of": "add", "reply": None, "slug": deck_slug})
    return deck


def search(q: str, colors: str, cb=None, limit: int = 8) -> list[dict]:
    """Any legal nonland card in these colors, owned first, then by popularity."""
    cb = cb or cardbase.load()
    q = q.strip().lower()
    if len(q) < 2:
        return []
    hits = [c for c in cb.cards.values() if q in c.name.lower() and not c.is_land and not c.basic and fits(c, colors)]
    hits.sort(key=lambda c: (not c.name.lower().startswith(q), not c.owned, c.rank or 10**9))
    return [{"name": c.name, "image": c.own_image or c.image, "owned": c.owned, "usd": c.usd} for c in hits[:limit]]
