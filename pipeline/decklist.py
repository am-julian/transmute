#!/usr/bin/env python3
"""Your own decks.

import_deck: a pasted decklist (Moxfield, ManaBox, Archidekt or plain "1 Card Name" lines) checked, then saved as a deck
             exactly as listed, scored against the commander's game plan (drafted with Claude if there's none yet).
propose:     Upgrade: the best swaps for a saved deck from the binder, then buys up to a budget ($0 = binder only),
             starting from the deck as it is rather than rebuilding it.
apply:       put the chosen swaps in, keep every other card, save (the old version goes to decks/history/).

An imported or upgraded deck is a fixed list: assemble() derives roles, counts, buys, the export, plan coverage and
the score from the cards given, and never fills or trims.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cardbase  # noqa: E402
import optimize  # noqa: E402
import plan as plans  # noqa: E402
from common import COLLECTION_ID, DECKS, card_json, fits, load_prefs, owned_ok, slug  # noqa: E402
from deckscore import Scorer  # noqa: E402
from taxonomy import DEFAULT_TARGETS, ROLE_ORDER  # noqa: E402

SKIP_SECTIONS = {"sideboard", "maybeboard", "considering", "tokens", "token", "companion", "maybe"}
SECTION = re.compile(r"^(?://\s*)?(commanders?|companion|deck|main|mainboard|sideboard|maybeboard|considering|tokens?|maybe)"
                     r"\s*:?\s*(?:\(\d+\))?$", re.I)
QTY = re.compile(r"^(\d+)\s*x?\s+(.+)$", re.I)
MAX_LINES = 400


def parse(text: str) -> tuple[list[tuple[int, str, bool]], list[str]]:
    """(qty, name, is_commander) per card line, and the lines that couldn't be read."""
    rows, bad = _rows(text)
    return [(r.qty, r.name, r.section) for r in rows], bad


class Row(NamedTuple):
    qty: int
    name: str
    section: bool  # under a Commander heading, or in Archidekt's Commander category
    marked: bool  # marked as the commander itself: *CMDR*, or in that category ("Protect Commander" is another one)
    under: bool  # listed right under a Commander heading, before a gap or a comment
    aside: bool  # not in the deck: Archidekt's maybeboard and other categories left out of it
    counted: bool  # the line starts with a number, as a card line does and a heading ("Creatures (30)") doesn't


def _rows(text: str) -> tuple[list[Row], list[str]]:
    out, bad, section = [], [], "deck"
    block = False  # still in the lines right under a Commander heading: a gap or another heading ends them
    for raw in text.splitlines()[:MAX_LINES]:
        line = raw.strip()
        if not line:
            block = block and not (out and out[-1].under)
            continue
        m = SECTION.match(line)
        if m:
            section = m.group(1).lower().rstrip("s") if m.group(1).lower().startswith("commander") else m.group(1).lower()
            block = section == "commander"
            continue
        if line.startswith(("//", "#")):
            block = block and not (out and out[-1].under)
            continue
        if section in SKIP_SECTIONS:
            continue
        m = QTY.match(line)
        qty, rest = (int(m.group(1)), m.group(2)) if m else (1, line)
        tags = " ".join(re.findall(r"\[([^\]]*)\]", rest))  # Archidekt: "[Commander{top}]"
        name = re.sub(r"\s*\[[^\]]*\]", "", rest)
        name = re.sub(r"\s*\^[^^]*\^", "", name)  # Archidekt colour tags
        name = re.sub(r"\s+\*[A-Z]+\*", "", name)  # foil / etched markers
        name = re.sub(r"\s+#\S+", "", name)  # Moxfield tags
        name = re.sub(r"\s+\([A-Za-z0-9]{2,6}\)(\s+\S+)?\s*$", "", name).strip()  # (SET) number
        if not name or qty < 1:
            bad.append(line)
            continue
        tagged = "commander" in tags.lower()
        own = {t.strip().lower() for t in re.sub(r"\{[^}]*\}", "", tags).split(",")}  # its categories
        marked = bool(own & {"commander", "commanders"}) or "*CMDR*" in rest.upper()
        aside = "{nodeck}" in tags.lower() or bool(own & SKIP_SECTIONS)
        out.append(Row(qty, name, section == "commander" or tagged, marked, block, aside, bool(m)))
    return out, bad


def _lookup(cb, name: str):
    """Exact name, or a double-faced card by its front face. No prefix guessing: an import must not invent cards."""
    key = name.strip().lower()
    while True:
        # Moxfield and others write double-faced cards "Front / Back" with one slash; Scryfall uses " // ".
        dual = key.replace(" // ", " / ").split(" / ")[0].strip() if " / " in key else None
        oid = (cb.by_name.get(key) or cb.by_name.get(key.split(" // ")[0].strip()) or cb.by_name.get(cardbase.fold(key))
               or (dual and (cb.by_name.get(dual) or cb.by_name.get(cardbase.fold(dual)))))
        if oid:
            return cb.cards[oid]
        # Export notes after the name: ManaBox "(Borderless) (F)", Moxfield "(Reprinted Cards)", an id in brackets.
        # Peeled one at a time, and only an exact name counts.
        m = re.match(r"^(.+?)\s*\([^()]*\)$", key)
        if not m:
            return None
        key = m.group(1).strip()


def _context(cb, cmd, gp, prefs, cards, basics_n):
    """The Scorer a saved deck is judged by, exactly as builds and adds score it."""
    from shells import ratings_for, with_fit

    prefs = with_fit(cb, cmd, gp, prefs)
    sc = Scorer(cb, cmd, gp, exclude={n.lower() for n in prefs.get("never", [])}, ratings=ratings_for(cmd, gp))
    sc.ceiling = optimize.ceiling(sc, cmd, gp, cards, basics_n, prefs)
    return sc, prefs


def assemble(cb, cmd, cards: list, basics: dict[str, int], gp: dict | None, prefs: dict, reasons: dict | None = None,
             sc=None, warnings: list[str] | None = None, kept: dict | None = None) -> dict:
    """A deck dict (the same shape builds save) from exactly these cards. kept: saved deck cards by id, whose ownership
    and price stay as saved."""
    import readiness
    from core import Picker
    from finish import build_output, decorate
    from shells import _add_whys

    reasons = reasons or {}
    p = Picker(cb, cmd.ci, 0.0, "owned", prefs)
    for c in cards:
        role = "land" if c.is_land else next((r for r in ROLE_ORDER if r in c.roles), None) or "theme"
        p.take(c, role, reasons.get(c.oid) or ("Land" if c.is_land else "In your list"), forced=True)
        if was := (kept or {}).get(c.oid):
            p.chosen[c.oid].update({k: was[k] for k in ("buy", "usd", "owned", "binders") if k in was})
        if c.name in cmd.partners[1:]:  # the second commander isn't a buy: its price is in the commander's
            p.chosen[c.oid]["buy"] = False
    cmd_buy = 0.0 if owned_ok(cmd, prefs) else (cmd.usd or 0)
    core = {"theme": None, "theme_label": None, "mode": "owned", "upgrades": []}
    tg = {k: tuple(v) for k, v in DEFAULT_TARGETS.items()}
    deck = build_output(cb, cmd, core, p, dict(basics), cmd.ci, 0.0, cmd_buy, list(warnings or []), tg)
    deck = decorate(cb, cmd, deck, gp)
    # Our 36-land floor is a rule for decks we build, not for someone's own list: on an imported deck it's a warning.
    house = [e for e in deck["errors"] if e.startswith("Only ") and e.endswith("(minimum 36)")]
    if house:
        deck["errors"] = [e for e in deck["errors"] if e not in house]
        deck["warnings"] = house + deck["warnings"]
        deck["valid"] = not deck["errors"]
    n_basics = sum(basics.values())
    if sc is None:
        sc, prefs = _context(cb, cmd, gp, prefs, cards, n_basics)
    deck["score"] = sc.score(cards, n_basics)
    deck["readout"] = readiness.readout(cb, cmd, gp or readiness.generic_plan(cb, cmd, None), None, None, deck=deck)
    return _add_whys(deck, gp, prefs, cmd.name)


MANY = re.compile(r"a deck can have (any number of|up to \w+) cards named", re.I)  # Relentless Rats, Seven Dwarves
NO_PAIR = "Transmute can't import decks led by a Doctor and a companion, or a commander and a Background, yet."
NAMED = 20  # the most names one line of the reply lists


def _names(cards) -> str:
    names = list(dict.fromkeys(c if isinstance(c, str) else c.name for c in cards))
    return ", ".join(names[:NAMED]) + (f" and {len(names) - NAMED} more" if len(names) > NAMED else "")


# Two leaders the game allows and CardBase.pair doesn't know yet: a Doctor with a companion, a commander with a Background.
def _unknown_pair(a, b) -> bool:
    says = lambda c, words: words in (c.text or "").lower()  # noqa: E731
    return any((says(x, "doctor's companion") and "Time Lord Doctor" in y.type_line) or (says(x, "choose a background") and "Background" in y.type_line)
               for x, y in ((a, b), (b, a)))


def _commander(cb, found: list[tuple[Row, cardbase.Card | None]]):
    """(the commander, what's wrong) of a pasted list: the one it marks, else its first two rows if they're partners,
    else its first row."""
    leads = [(r, c) for r, c in found if r.marked] or [(r, c) for r, c in found if r.under]
    if not all(c for _, c in leads[:2]):
        return None, None  # it's named with the cards that weren't found
    marked = [c for _, c in leads]
    if len(marked) > 1 and not leads[0][0].marked and not marked[1].can_command and not _unknown_pair(*marked[:2]):
        marked = marked[:1]  # a Commander heading with the rest of the deck right under it: its first card
    if len(marked) > 2 and not leads[0][0].marked:
        marked = marked[:2] if cb.pair(marked[0].name, marked[1].name).can_command or _unknown_pair(*marked[:2]) else marked[:1]
    if len(marked) > 2:
        return None, f"More than two cards are marked as the commander: {_names(marked)}."
    if len(marked) == 2:
        if _unknown_pair(*marked):
            return None, NO_PAIR
        pair = cb.pair(marked[0].name, marked[1].name)
        return (pair, None) if pair.can_command else (None, f"{marked[0].name} and {marked[1].name} can't lead a deck together.")
    if marked:
        return (marked[0], None) if marked[0].can_command else (None, f"{marked[0].name} can't be a commander.")
    first, second = found[0], found[1] if len(found) > 1 else (None, None)
    if not first[1]:
        return None, None  # it's named with the cards that weren't found
    if second[1]:
        pair = cb.pair(first[1].name, second[1].name)
        if pair.can_command:
            return pair, None
        if _unknown_pair(first[1], second[1]):
            return None, NO_PAIR
    if not first[1].can_command:
        return None, f"The first row should be your commander. {first[1].name} can't be one."
    return first[1], None


def check_list(cb, text: str):
    """(commander, the other nonbasic cards, basics, lines that aren't cards) of a pasted list. Raises one ValueError with
    everything that's wrong with it, a line each: a list is fixed where it was made, not guessed at here."""
    rows, bad = _rows(text)
    found = [(r, _lookup(cb, r.name)) for r in rows if not r.aside]
    # In a list with numbers, a line with none that is no card is a heading: "Creatures (30)", "Ramp".
    if any(r.counted for r, _ in found):
        bad += [r.name for r, c in found if not c and not r.counted]
        ended = False
        for i, (r, c) in enumerate(found):  # and it ends what's under "Commander"
            ended = r.under and (ended or (not c and not r.counted))
            if ended:
                found[i] = (r._replace(under=False), c)
        found = [(r, c) for r, c in found if c or r.counted]
    if not found:
        raise ValueError("No cards found. Paste one card per line, like \"1 Sol Ring\".")
    problems = []
    cmd, wrong = _commander(cb, found)
    if wrong:
        problems.append(wrong)
    total = sum(r.qty for r, _ in found)
    if total != 100:
        problems.append(f"{total:,} card{'' if total == 1 else 's'}. A deck needs 100." + (f" Not read as cards: {_names(bad)}." if bad else ""))
    if missing := [r.name for r, c in found if not c]:
        problems.append(f"Not found, or not legal in Commander: {_names(missing)}.")
    count: dict[str, int] = {}
    known: dict[str, cardbase.Card] = {}
    for r, c in found:
        if c:
            count[c.oid], known[c.oid] = count.get(c.oid, 0) + r.qty, c
    repeated = [c for oid, c in known.items() if count[oid] > 1 and not c.basic]
    if many := [c for c in repeated if MANY.search(c.text or "")]:
        problems.append(f"Transmute can't import decks with several copies of {_names(many)} yet.")
    if twice := [c for c in repeated if c not in many]:
        problems.append(f"More than one copy of: {_names(twice)}.")
    if cmd and (outside := [c for c in known.values() if not set(c.ci) <= set(cmd.ci)]):
        problems.append(f"Outside {cmd.name}'s colors: {_names(outside)}.")
    if problems:
        raise ValueError("\n".join(problems))
    lead = cmd.partners[0] if cmd.partners else cmd.name  # a second partner stays among the cards
    cards = [c for c in known.values() if not c.basic and c.name != lead]
    return cmd, cards, {c.name: count[oid] for oid, c in known.items() if c.basic}, bad


def _imported(cmd, cards: list, basics: dict[str, int]) -> dict | None:
    """The saved import that holds exactly this list, if there is one: the same list sent again (the answer to the first
    try was lost) opens that deck instead of saving it twice. One that was changed since is another deck."""
    from finish import write

    want = {**{c.name: 1 for c in cards}, **basics}
    for p in sorted(DECKS.glob(f"{slug(cmd.name)}--imported*.json")):
        try:
            d = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if d.get("build") == "imported" and {c["name"]: c.get("qty") or 1 for c in d["cards"]} == want:
            if not p.with_suffix(".txt").exists():  # the first try was stopped before its text copy
                write(d)
            return d
    return None


def _settled(deck: dict) -> bool:
    """A saved import that sending its list again leaves as it is: it has the list's own plan, or its owner changed it with
    Upgrade (the one way to change an import's cards; a new name is kept either way). One saved while Claude couldn't
    write that plan gets it on the next try, in place."""
    return bool(deck.get("plan_key") or deck.get("optimized"))


def import_deck(text: str, cb=None, save: bool = True) -> dict:
    from finish import write

    cb = cb or cardbase.load()
    prefs = load_prefs()
    cmd, cards, basics, bad = check_list(cb, text)  # before the Claude call below, so a bad list costs nothing

    have = _imported(cmd, cards, basics) if save else None
    if have and _settled(have):  # before the Claude call too
        return have

    # The plan is drafted from this list (its engine, its win, its combos), not the commander alone, and stored apart
    # from the commander's own plan. If Claude can't be reached, the commander's plan stands in.
    # Named after the list, so two lists with one commander, sent at once, don't write over each other's plan.
    from naming import import_slug, stamp

    plan_key = f"imported-{plans.list_sig(cards)}" + (f"-{COLLECTION_ID}" if COLLECTION_ID else "")
    gp = plans.for_list(cb, cmd, cards, plan_key)
    if gp is None:
        if have:
            return have  # still no plan of its own: nothing to add to the saved deck
        plan_key, gp = None, plans.get(cb, cmd)
    gp = plans.narrow(cb, cmd.ci, gp) if gp else None
    reasons = {c.oid: "Partner commander" for c in cards if c.name in cmd.partners}
    deck = assemble(cb, cmd, cards, basics, gp, prefs, reasons=reasons)
    if not deck["valid"]:
        raise ValueError("\n".join(deck["errors"]))
    deck["build"] = "imported"
    deck["playstyle"] = None
    deck["playstyle_label"] = None
    deck["theme_label"] = "Imported"
    deck["plan_key"] = plan_key
    deck["imported"] = {"unread": bad[:20], "at": time.strftime("%Y-%m-%d")}
    # A new import never replaces an earlier one. The free name is picked as the deck is saved, not before the plan:
    # Claude can take minutes, and another list with this commander may have been saved meanwhile.
    import swap

    with swap.lock():
        now = _imported(cmd, cards, basics) if save else None  # maybe saved by another try of this list while this one ran
        if now and (_settled(now) or not plan_key):
            return now
        deck["slug"] = now["slug"] if now else import_slug(slug(cmd.name))
        stamp(deck, deck["slug"])
        if save:
            write(deck)
    return deck


def _saved(deck_slug: str) -> dict:
    p = DECKS / f"{Path(deck_slug).name}.json"
    if not p.exists():
        raise ValueError("That deck isn't saved.")
    return json.loads(p.read_text())


MIN_GAIN = 1.0  # points: the smallest swap Upgrade offers on an imported deck


def propose(deck_slug: str, budget: float = 0.0, cb=None) -> dict:
    """Upgrade: the swaps that raise this deck's score, binder first, then buys up to the budget."""
    import swap
    from adds import _card, _context as deck_context, trade
    from shells import buyable_for

    cb = swap.cards_for(deck_slug, cb)
    deck, cmd, gp, prefs, sc, cards, basics, keep = deck_context(cb, deck_slug)
    budget = max(0.0, min(float(budget or 0), 1000.0))
    pts = lambda g: round(100 * g / sc.ceiling, 1)  # noqa: E731
    base = sc.raw(cards, basics)
    free, owned_swaps, _ = optimize.improve(sc, cards, basics, optimize.owned_candidates(cb, cmd, prefs), keep)
    final, buys, spent = free, [], 0.0
    if budget > 0:
        final, buys, spent = optimize.improve(sc, free, optimize.basics_after(basics, cards, free), buyable_for(sc, free, prefs), keep,
                                              price=lambda c: c.usd, budget=budget)

    if deck.get("build") == "imported":
        # Someone's own list: every card is there on purpose, so only swaps worth a full point are offered.
        final, kept_owned, kept_buys, spent = list(cards), [], [], 0.0
        for kind, seq in (("owned", owned_swaps), ("buy", buys)):
            for c_in, c_out, g in seq:
                if pts(g) < MIN_GAIN or all(x.oid != c_out.oid for x in final):
                    continue
                final = [x for x in final if x.oid != c_out.oid] + [c_in]
                (kept_owned if kind == "owned" else kept_buys).append((c_in, c_out, g))
                if kind == "buy":
                    spent += c_in.usd or 0
        owned_swaps, buys = kept_owned, kept_buys

    # A card swapped in and then out again would be two rows for one change: keep the change. So no row needs another.
    rows: list[tuple] = []
    for c, x, g in [*owned_swaps, *buys]:
        if earlier := next((r for r in rows if r[0].oid == x.oid), None):
            rows.remove(earlier)
            x, g = earlier[1], g + earlier[2]
        if back := next((r for r in rows if r[1].oid == c.oid and not c.basic), None):
            rows[rows.index(back)] = (back[0], x, g + back[2])
        elif c.oid != x.oid:
            rows.append((c, x, g))
    rows.sort(key=lambda r: not owned_ok(r[0], prefs))

    # The optimizer writes a land in a basic's place as one basic; the cut is one of the basics this deck has most of.
    left = dict(deck.get("basics") or {})

    def cut(x):
        if not x.basic or not left:
            return x
        name = max(left, key=lambda n: left[n])
        left[name] -= 1
        return cb.find(name)

    def row(c, x, g):
        buy, x = not owned_ok(c, prefs), cut(x)
        return {"in": _card(c, gp, prefs, cmd.name), "out": card_json(x), **trade(gp, c, x), "gain": pts(g), "buy": buy,
                "land": c.is_land, "usd": (c.usd or 0) if buy else 0}

    return {"slug": deck["slug"], "commander": cmd.name, "budget": budget, "score": sc.shown(base),
            "after": sc.shown(sc.raw(final, basics)), "spend": round(sum(r[0].usd or 0 for r in rows if not owned_ok(r[0], prefs)), 2),
            "swaps": [row(*r) for r in rows]}


def apply(deck_slug: str, swaps: list[dict], budget: float | None = None, cb=None, new_ok: bool = True) -> dict:
    """Make the chosen swaps. A free deck with a card to buy among them stays as it is, and an upgraded copy at this budget
    is saved beside it; every other deck changes in place, its old version kept in history. Decided here, whatever the
    page thought. new_ok: whether a new deck may be saved now.

    The deck saved, plus what isn't in its file: "copy" (it's a new deck), "added" and "skipped", the swaps that couldn't
    be made. Or {"exists": slug, "title"} when there's an upgrade at that budget already: nothing is saved over it."""
    import swap

    cb = swap.cards_for(deck_slug, cb)
    with swap.lock():
        return _apply(cb, deck_slug, swaps[:60], budget, new_ok)


def _keep_old(deck: dict):
    """Keep the version an upgrade is about to replace, in decks/history/. It's the only copy, so it's moved into place whole,
    and a second one in the same second gets a name of its own."""
    hist = DECKS / "history"
    hist.mkdir(parents=True, exist_ok=True)
    name = f"{deck['slug']}--{time.strftime('%Y%m%d-%H%M%S')}"
    path, n = hist / f"{name}.json", 1
    while path.exists():
        path, n = hist / f"{name}-{n + 1}.json", n + 1
    tmp = hist / f".{name}.{os.getpid()}.tmp"
    tmp.write_text(json.dumps(deck, ensure_ascii=False))
    os.replace(tmp, path)


def _apply(cb, deck_slug: str, swaps: list[dict], budget: float | None, new_ok: bool) -> dict:
    import naming
    import swap
    from adds import _context as deck_context
    from finish import write
    from shells import version_of

    deck, cmd, gp, prefs, sc, cards, basics_n, _ = deck_context(cb, deck_slug)
    old, basics = {d["name"]: dict(d) for d in deck["cards"]}, dict(deck.get("basics") or {})
    # A deck saved before each card kept what it replaced says it in lists that this save drops: put it on the cards.
    if not (deck.get("optimized") or {}).get("on_cards"):
        for s in [*(deck.get("reviewer_swaps") or []), *((deck.get("optimized") or {}).get("applied") or [])]:
            if s.get("in") in old and s.get("out") and not swap.replaced(old[s["in"]]):
                old[s["in"]]["replaces"] = s["out"]
    start = list(cards)
    applied, buys, skipped, history = [], [], [], {}
    cuts = [str(s.get("out") or "") for s in swaps]
    if twice := [n for n in dict.fromkeys(cuts) if cuts.count(n) > 1 and n not in basics]:
        raise ValueError(f"{twice[0]} can only be cut once: pick another card for one of those swaps.")
    for s in swaps:
        c, out = cb.find(str(s.get("in") or "")), str(s.get("out") or "")
        here = next((x for x in cards if x.name == out), None)
        gone = not here and not basics.get(out)
        if not c or not fits(c, cmd.ci) or c.basic or c.oid == cmd.oid:
            why = "it can't go in this deck"
        elif any(x.oid == c.oid for x in cards):
            why = "it's already in the deck"
        elif gone:
            why = f"{out or 'the card it replaces'} isn't in the deck any more"
        elif out in cmd.partners:
            why = f"{out} is one of this deck's commanders"
        elif c.is_land != (not here or here.is_land):
            why = "a land only takes a land's place, and a spell a spell's"
        else:
            if here:
                cards = [x for x in cards if x.oid != here.oid]
            else:
                basics = {n: q for n, q in {**basics, out: basics[out] - 1}.items() if q}
            cards = [*cards, c]
            history[c.name] = old.get(out) or {"name": out}
            applied.append({"in": c.name, "out": out})
            if not owned_ok(c, prefs):
                buys.append(c)
            continue
        skipped.append({"in": c.name if c else str(s.get("in") or "A card"), "out": out, "why": why})
    if not applied:
        raise ValueError("None of those swaps can be made in this deck any more.")

    copy = bool(buys) and deck.get("build", "free") == "free"
    if budget is not None and sum(c.usd or 0 for c in buys) > float(budget) + 0.005:
        raise ValueError(f"Those cards cost more than ${float(budget):,.0f}.")
    if copy:
        if not new_ok:
            raise ValueError("An eval round is running: new decks wait until it ends.")
        if not budget or not 0 < float(budget) <= 2000:
            raise ValueError("Pick a budget between $1 and $2,000.")
        if have := naming.upgrade_at(deck["slug"], float(budget)):
            return {"exists": have, "title": naming.display_title(json.loads((DECKS / f"{have}.json").read_text()), have)}

    reasons = {d["oid"]: d.get("reason") for d in deck["cards"]}
    reasons.update({cb.find(a["in"]).oid: f"Replaces {a['out']}" for a in applied})
    # A deck from someone else's collection: only the swapped cards move what's left to buy, as with Replace.
    kept = {d["oid"]: d for d in deck["cards"] if not d.get("qty")} if deck.get("collection") else None
    new = assemble(cb, cmd, cards, basics, gp, prefs, reasons=reasons, sc=sc, kept=kept)
    # An imported list can be short to begin with: only what these swaps broke stops them.
    if broke := [e for e in new["errors"] if e not in (deck.get("errors") or [])]:
        raise ValueError("Those swaps would break the deck: " + "; ".join(broke))
    if deck.get("score"):
        new["score"] = swap._on_scale(deck["score"], sc.score(start, basics_n), new["score"])
    # Everything that says which deck this is, not what's in it: its name (people rename decks), family and dates.
    for k in ("slug", "build", "playstyle", "playstyle_label", "theme", "theme_label", "collection", "budget", "imported", "plan_key",
              "title", "deck_type", "parent", "base_deleted", "version", "built_at", "creator", "baseline"):
        if k in deck:
            new[k] = deck[k]
    for d in new["cards"]:
        was = old.get(d["name"], {})
        if d["name"] in history:
            swap.note_replaced(d, history[d["name"]])
        elif swap.replaced(was) and (d.get("buy") or not copy):  # a copy's story is what this upgrade changed
            d["replaces"], d["replaced"] = swap.replaced(was)[0], swap.replaced(was)
    if copy:
        was = deck.get("score") or {}
        new.update(slug=naming.upgrade_slug(deck["slug"], float(budget)), build="finish", deck_type="upgrade", parent=deck["slug"],
                   budget=float(budget), built_at=time.strftime("%Y-%m-%d"),
                   baseline={**{k: was.get(k) for k in ("score", "grade", "parts")}, "spend": deck.get("spend") or 0})
        new["version"] = version_of(new["slug"])
        new.pop("title", None)
        new.pop("creator", None)  # only the owner upgrades this way: a rater's next build must not take the copy for theirs
        naming.stamp(new, new["slug"])
    else:
        new["optimized"] = {"applied": applied, "on_cards": True, "before": (deck.get("score") or {}).get("score"), "at": time.strftime("%Y-%m-%d")}
        _keep_old(deck)
    write(new)
    return {**new, "copy": copy, "skipped": skipped, "added": [a["in"] for a in applied]}
