"""Builds for the north star: a deck from scratch, from any card in print, under the precons' own limits.

The question is "does Transmute understand deckbuilding?" (Dec 24, 2026), so the collection and the budget are left
out of it. Price is recorded and limits nothing. What would answer the question for us is left out too:

- no Game Changers (Wizards' list, as Scryfall marks it on each card: The One Ring, Chrome Mox and the like). No precon in
  the field holds one, and Bracket 2 allows none.
- no other fast mana that precons don't run: a nonland, noncreature card of mana value 0 or 1 that makes more mana than it
  costs (Lotus Petal, Dark Ritual), unless COMMON of Forge's precons hold it. Sol Ring is in nearly all of them.
- no extra turns, no mass land denial, no two-card combos (Bracket 2). Combos come from Commander Spellbook.

plain() is the control: the most played cards in the commander's colours, under the same limits and with the usual number of
lands, ramp, draw and removal, but no plan. If it does as well as our build, beating precons shows good cards, not
understanding. (The most played cards for each commander would be a harder control, but that needs EDHREC's per-commander
data, which we don't have.)
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import replace

RULE = "any-card-b2"   # stored on each deck built this way; change it when the limits change, and the count starts again
COMMON = 5             # precons (of Forge's ~180) that make a fast-mana card an ordinary one
PLAYED = 20000         # cards ranked below this on EDHREC are hardly played: left out, as in the $100 builds
LANDS = 38
RATED = 0.8            # share of the candidate cards Claude must have rated, or the build waits for another day
EXTRA_TURN = re.compile(r"\btakes? (an|two|three|x|that many) extra turns?\b", re.I)
# What the patterns below miss (found by reading every card that touches lands, Dec 24)
DENIES_LANDS = {"Apocalypse", "Armageddon", "Cataclysm", "Contamination", "Death Cloud", "Decree of Annihilation", "Global Ruin", "Harbinger of the Seas",
                "Limited Resources", "Natural Balance", "Stasis", "Upheaval", "Urza's Sylex", "Worldfire", "Worldslayer"}
LAND_DENIAL = re.compile(r"\b(destroy|exile|return) all (nonbasic )?lands\b|\b(destroy|exile|return) all [^.]*\band (all )?lands\b|"
                         r"\beach player sacrifices [^.]*\blands\b|nonbasic lands are mountains|"
                         r"(?<!target )\blands don.t untap during (their|players)|players can.t untap more than", re.I)
SPARES_LANDS = re.compile(r"\bexcept (for )?[^.]*\blands?\b|\bnonland\b", re.I)
ADDS = re.compile(r"\badds? ([^.]*)", re.I)
WORDS = {"two": 2, "three": 3, "four": 4, "five": 5}


def mana_made(text: str) -> int:
    """The most mana one use of this card adds, as printed, less what the use costs: {B}{B}{B} is 3, "one mana of any color"
    is 1, and "{2}, {T}: Add two mana" is 0."""
    best = 0
    for line in text.split("\n"):
        for m in ADDS.finditer(line):
            what = m.group(1)
            if "mana" in what or "{" in what:
                symbols = len(re.findall(r"\{[WUBRGC](?:/[WUBRGP])?\}", what.split(" or ")[0]))
                cost = line[:m.start()].rpartition(":")[0]
                paid = sum(int(x) if x.isdigit() else 1 for x in re.findall(r"\{(\d+|[WUBRGC])\}", cost))
                best = max(best, max(symbols, next((n for w, n in WORDS.items() if f"{w} mana" in what), 0), 1) - paid)
    return best


def limited(c, precon_cards: Counter) -> str | None:
    """Why this card may not be in the deck, or None."""
    text = c.text or ""
    if c.game_changer:
        return "Game Changer"
    if EXTRA_TURN.search(text):
        return "extra turn"
    if c.name.split(" // ")[0] in DENIES_LANDS or any(LAND_DENIAL.search(s) and not SPARES_LANDS.search(s) for s in re.split(r"[.\n]", text)):
        return "mass land denial"
    creature = "creature" in c.type_line.lower().split(" // ")[0]
    if c.cmc <= 1 and not c.is_land and not creature and mana_made(text) > c.cmc and precon_cards[c.name] < COMMON:
        return "fast mana"
    return None


def broken_limits(cb, names: list[str], precon_cards: Counter) -> dict[str, str]:
    """The cards in a list that the limits leave out, and why. Any of our builds without one counts, whenever it was made
    (Dec 24)."""
    out = {}
    for n in names:
        c = cb.find(n)
        if c and (why := limited(c, precon_cards)):
            out[n] = why
    return out


def open_base(cb, forge_names: set[str], precon_cards: Counter):
    """(every allowed card as if owned, none owned, the names the limits leave out)."""
    known = lambda c: c.name.lower() in forge_names or c.name.split(" // ")[0].lower() in forge_names  # noqa: E731
    out, every, none = [], {}, {}
    for k, c in cb.cards.items():
        why = limited(c, precon_cards)
        if why:
            out.append(c.name)
        have = not why and known(c) and (c.basic or (c.rank and c.rank <= PLAYED and c.usd is not None))
        every[k] = replace(c, qty=99 if have else 0, binders=())
        none[k] = replace(c, qty=0, binders=())
    return replace(cb, cards=every), replace(cb, cards=none), sorted(out)


def two_card_combos(names: list[str], commander: str) -> list[list[str]] | None:
    """The two-card combos in a list, or None if Commander Spellbook can't be reached. One that also needs some other card
    (a sacrifice outlet, say) isn't one."""
    import spellbook
    got = spellbook.find(commander.split(" + "), names)
    return None if got is None else [c["cards"] for c in got["included"] if len(set(c["cards"])) == 2 and not c["needs"]]


def finish_up(deck: dict, combos, kind: str) -> dict:
    cards = [deck["commander"], *deck["cards"]]
    return {**deck, "rule": RULE, "kind": kind, "price": round(sum((c.get("usd") or 0) * (c.get("qty") or 1) for c in cards), 2),
            "combos": combos}


def build(cb, name: str, forge_names: set[str], precon_cards: Counter, log=print, avoid: list[list[str]] = (), ps: dict | None = None) -> dict:
    """Our build: Claude's plan, posture and card ratings, then the site's builder with every allowed card in the binder.
    `avoid`: two-card combos found in an earlier build of this commander, left out from the start.
    `ps`: a playstyle to build for (playstyle.resolve), or None for the commander's own best plan."""
    import cardfit
    import plan as plans
    from common import DEFAULT_PREFS
    from shells import build_for, with_fit

    every, none, out = open_base(cb, forge_names, precon_cards)
    cmd = every.find(name)
    gp = plans.get(every, cmd, ps=ps)
    if not gp:
        raise RuntimeError("no game plan (Claude couldn't be reached)")
    gp = plans.ensure_posture(cmd, gp, ps)
    ngp = plans.narrow(every, cmd.ci, gp)
    # Of each combo, the less played half goes. The commander itself stays.
    rank = lambda n: (c.rank or 10**9) if (c := every.find(n)) else 0  # noqa: E731
    halves = lambda pairs: sorted({max((n for n in pair if n != cmd.name), key=rank) for pair in pairs})  # noqa: E731
    prefs = {**DEFAULT_PREFS, "never": [*out, *halves(avoid)]}  # not the owner's own picks and bans: this isn't the owner's deck
    # Rated with nothing owned, so Claude reads the best cards for each step and not the whole card pool.
    wanted = with_fit(none, cmd, ngp, prefs, use_ratings=False)
    rated = cardfit.rate(none, cmd, ngp, wanted, ps["key"] if ps else None, log=lambda *a, **k: None)
    asked = cardfit.candidates(none, cmd, ngp, wanted)
    if sum(c.name in rated for c in asked) < RATED * len(asked):  # it skips what Claude didn't answer: a usage limit, most likely
        raise RuntimeError("Claude rated too few of the cards")
    for tries in range(3):
        deck = build_for(cmd.name, save=False, cb=every, mode="free", prefs=prefs, playstyle=ps)
        names = [c["name"] for c in deck["cards"]]
        if broke := sorted(set(names) & set(out)):
            raise RuntimeError(f"the build holds cards the limits leave out: {', '.join(broke)}")
        combos = two_card_combos(names, cmd.name)
        if not combos or tries == 2:
            break
        log(f"openbuild: {cmd.name}: two-card combos, rebuilding without {', '.join(halves(combos))}")
        prefs = {**prefs, "never": [*prefs["never"], *halves(combos)]}
    return finish_up(deck, combos, "ours")


def plain(cb, name: str, forge_names: set[str], precon_cards: Counter) -> dict:
    """The control: the most played cards in these colours that fill the usual roles, then simply the most played."""
    from common import DEFAULT_PREFS, card_json, fits, slug
    from core import build_core
    from finish import finish
    from taxonomy import DEFAULT_TARGETS, ROLE_ORDER

    every, _, out = open_base(cb, forge_names, precon_cards)
    prefs = {**DEFAULT_PREFS, "never": out}
    cmd = every.find(name)
    core = build_core(None, cmd.ci, 0, "owned", cb=every, prefs=prefs)
    lands = [d for d in core["cards"] if d["role"] == "land"]
    pool = sorted((c for c in every.owned() if not c.is_land and not c.basic and c.oid != cmd.oid and fits(c, cmd.ci)), key=lambda c: c.rank)
    chosen: dict[str, dict] = {}
    for role in ROLE_ORDER:
        for c in pool:
            if sum(d["role"] == role for d in chosen.values()) >= DEFAULT_TARGETS[role][0]:
                break
            if role in c.roles and c.oid not in chosen:
                chosen[c.oid] = card_json(c, role=role, reason="Among the most played")
    for c in pool:
        if len(chosen) >= 99 - LANDS:
            break
        if c.oid not in chosen:
            chosen[c.oid] = card_json(c, role="theme", reason="Among the most played")
    deck = finish({**core, "cards": [*lands, *chosen.values()]}, cmd.name, cb=every, prefs=prefs, plan={})
    return finish_up({**deck, "slug": f"{slug(cmd.name)}--plain", "title": f"{cmd.name.split(',')[0]} (plain)", "build": "free"}, None, "plain")
