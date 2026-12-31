#!/usr/bin/env python3
"""Change one card of a saved deck and leave the other 99 alone (Replace, its Undo, Add a card).

These used to rebuild the whole deck. That was slow, and it changed cards nobody asked about whenever the plan, the
card ratings or the builder had moved on since the deck was built (Dec 23: one note on Otter-Penguin swapped 28 cards
of the Irulan deck, because her plan had been rewritten that morning). Re-plan still starts over.

best:   the card that leaves the deck strongest in this slot: from the binder, or a buy the deck's budget still covers.
change: take one card out, put one in, re-score, save.
"""
from __future__ import annotations

import contextlib
import json
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cardbase  # noqa: E402
import optimize  # noqa: E402
import plan as plans  # noqa: E402
from common import DATA, DECKS, card_json, owned_ok  # noqa: E402


@contextlib.contextmanager
def lock():
    """One change at a time to the prefs and saved decks: a note's answer can land while another swap is running."""
    import fcntl

    import unfinished

    path = DATA / "cache" / "swap.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    global _inside, _noted
    with path.open("w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        # What was cut off, whoever finds it: a note whose save had begun is finished, with the card it put in; any other
        # change is put back.
        kept = unfinished.keeps_swap()
        _put_back(kept)
        if not (kept and BEFORE.exists()):  # it can't be cleared right now: with the note finished, nothing would say to keep its card
            unfinished.finish_inside()
        _inside, _noted = True, None
        try:
            yield
        except BaseException:
            if _noted:
                _put_back(kept=unfinished.keeps_swap())
            raise
        else:
            if _noted:
                BEFORE.unlink(missing_ok=True)  # all of it is saved
        finally:
            _inside, _noted = False, None


def turn():
    """lock(), for what is also called inside one: this process holding it already is enough (taken twice, it waits forever)."""
    return contextlib.nullcontext() if _inside else lock()


# A swap saves the deck, its list to download, the bans and a row of feedback, one after the other. Stopped in between, the
# deck had changed but nothing said so: a rebuild brought the old card back, there was nothing to undo, and trying again
# was refused. So before the first of them is saved, this file holds what they all were, until the last one is.
BEFORE = DATA / "cache" / "swap-before.json"
_inside, _noted = False, None  # this process holds the lock; the change that has noted what it writes over


def keep_before(deck_slug: str):
    """Note what a change to this deck is about to write over, before its first save. Only inside lock(): outside it (a check
    that calls change() by itself) nothing would take the note away again."""
    global _noted
    if not _inside:
        return
    if BEFORE.exists():
        raise RuntimeError("an earlier change was cut off and couldn't be put back yet")
    import feedback

    files = [DECKS / f"{deck_slug}.json", DECKS / f"{deck_slug}.txt", feedback.PREFS]
    change = f"{os.getpid()}-{time.time_ns()}"
    _whole(BEFORE, json.dumps({"id": change, "files": {_name(p): p.read_text() if p.exists() else None for p in files}, "log": _name(feedback.LOG),
                               "log_size": feedback.LOG.stat().st_size if feedback.LOG.exists() else 0}, ensure_ascii=False))
    _noted = change


def noted() -> str | None:
    """The change this process is inside, if it has noted what it writes over."""
    return _noted


def keep():
    """Keep the change made inside this lock whatever happens next: what follows it has its own record (unfinished.py)."""
    global _noted
    BEFORE.unlink(missing_ok=True)
    _noted = None


def _name(p: Path) -> str:
    return os.path.relpath(p, DATA)  # a copy of the site's data elsewhere is put back there


def _put_back(kept: str | bool | None = None):
    """If a change was cut off before all of it was saved, put everything back as it was: trying again is then safe. Where that
    can't be done now (the disk is full), the note stays for the next try, and reading and deleting go on."""
    try:
        was = json.loads(BEFORE.read_text())
        # This very change is being kept (keep(), above, was cut off). Records from before changes had an id say only True.
        if kept and was.get("id", True) == kept:
            BEFORE.unlink()
            return
        files, log, size = was["files"].items(), DATA / was["log"], int(was["log_size"])
    except FileNotFoundError:
        return  # nothing was cut off
    except OSError as e:
        print(f"swap: a change that was cut off isn't put back yet: {e}", file=sys.stderr)
        return
    except (ValueError, TypeError, KeyError, AttributeError):  # a damaged disk, say: a cut-off save can't do this, it's moved into place whole
        print("swap: the record of a change that was cut off can't be read, and is dropped", file=sys.stderr)
        with contextlib.suppress(OSError):
            BEFORE.unlink()
        return
    try:
        for name, text in files:
            p = DATA / name
            if text is None:
                p.unlink(missing_ok=True)
            elif not p.exists() or p.read_text() != text:
                _whole(p, text)
        if log.exists() and log.stat().st_size > size:  # its row, or half of it
            os.truncate(log, size)
        BEFORE.unlink()
    except OSError as e:
        print(f"swap: a change that was cut off isn't put back yet: {e}", file=sys.stderr)


def finish_cut_off():
    """Before anything is read: a change that was cut off is put back (api.py, at the start of every request)."""
    if BEFORE.exists():
        with lock():
            pass


def _whole(path: Path, text: str):
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(text)
        os.replace(tmp, path)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


def is_land(c) -> bool:
    """A land, or a spell with a land on the back: both count toward the deck's lands."""
    return bool(c.is_land or c.mdfc_land)


def slot(c, out) -> bool:
    """Can c take out's place? A land for a land, a spell for a spell; a spell with a land on the back gives way to
    either kind that still counts as a land."""
    return bool(c.is_land) if out.is_land else is_land(c) if out.mdfc_land else not is_land(c)


def cards_for(deck_slug: str | None, cb=None):
    """The card data to change this deck with: the collection it was built from says what's owned (cardbase.for_deck).
    Every op that changes a saved deck, or offers a change to it, starts here."""
    p = DECKS / f"{Path(deck_slug).name}.json" if deck_slug else None
    return cardbase.for_deck(json.loads(p.read_text()) if p and p.exists() else {}, cb)


def context(cb, deck_slug: str, back: str | None = None):
    from adds import _context

    return _context(cb, deck_slug, back)


def ranked(cb, ctx, out, banned: set[str] = frozenset()) -> list[tuple]:
    """(card, raw score with it in out's place), best first. Lands replace lands and spells replace spells. If the
    card held a payoff step at its minimum, cards that refill that step come first."""
    from deckscore import _land_colors
    from shells import buyable_for, land_name_misfits

    deck, cmd, gp, prefs, sc, cards, basics, _ = ctx
    rest = [c for c in cards if c.oid != out.oid]
    here = {c.oid for c in cards}
    others = [d for d in deck["cards"] if d["oid"] != out.oid]
    skip = {n.lower() for n in banned} | {out.name.lower()}

    def fits_slot(c):
        return c.oid not in here and c.name.lower() not in skip and slot(c, out) and not (
            c.is_land and c.name in land_name_misfits(cb, {"cards": [*others, card_json(c, role="land")]}))

    pool = {c.oid: c for c in optimize.owned_candidates(cb, cmd, prefs) if fits_slot(c)}
    if deck.get("build") == "finish":  # the budget is for the 99; the commander's own price doesn't count against it
        left = float(deck.get("budget") or 0) - sum(d.get("usd") or 0 for d in deck["cards"] if d.get("buy") and d["oid"] != out.oid)
        pool.update({c.oid: c for c in buyable_for(sc, rest, prefs) if fits_slot(c) and c.usd <= left})
    floor = {i for i in sc._plan_idx if sc.buckets[i]["kind"] == "payoff" and i in sc.member(out)
             and sum(1 for c in cards if i in sc.member(c)) <= sc.buckets[i]["n"]}

    makes = _land_colors(out, cmd.ci) if out.is_land else set()

    def order(row):
        c, raw = row
        # A buy has to beat the binder by a real margin.
        # A land makes the colors the old one made before it does anything else (Maze of Ith is no Adarkar Wastes).
        colors = len(_land_colors(c, cmd.ci) & makes)
        return (colors, not floor or bool(floor & set(sc.member(c))), raw - (0 if owned_ok(c, prefs) else optimize.MIN_GAIN), -(c.rank or 10**9))

    return sorted(((c, sc.raw(rest + [c], basics)) for c in pool.values()), key=order, reverse=True)


def best(cb, ctx, out, banned: set[str] = frozenset()):
    rows = ranked(cb, ctx, out, banned)
    if not rows:
        raise ValueError(f"Nothing in your binders can take {out.name}'s place.")
    return rows[0][0]


def shortlist(cb, ctx, out, banned: set[str] = frozenset()) -> list:
    """What Claude may choose from: the strongest cards for the slot, and the best few for each plan step, so a note
    that asks for a payoff or an enabler has some to pick from."""
    rows, sc = [c for c, _ in ranked(cb, ctx, out, banned)], ctx[4]
    picks = rows[:8]
    for i in sc._plan_idx:
        picks += [c for c in rows if i in sc.member(c)][:4]
    return list({c.oid: c for c in picks}.values())


def in_deck(ctx, name: str):
    """The deck's card by that name (not a basic), or None."""
    return next((c for c in ctx[5] if c.name == name), None)


def replaced(d: dict) -> list[str]:
    """What this deck card replaced, latest first: the card it came in for, the one that card had come in for, ..."""
    return list(d.get("replaced") or ([d["replaces"]] if d.get("replaces") else []))


def note_replaced(d: dict, out: dict):
    """Record on card d that it came in for the deck card `out`. A card that comes back takes up its own history again."""
    chain = [out["name"], *replaced(out)]
    if d["name"] in chain:
        chain = chain[chain.index(d["name"]) + 1:]
    d.pop("replaces", None), d.pop("replaced", None)
    if chain:
        d["replaces"], d["replaced"] = chain[0], chain


def _on_scale(saved: dict | None, before: dict, after: dict) -> dict:
    """The score's parts and steps as saved, plus what this change did to them (the total is already on that scale)."""
    if not saved or not saved.get("parts"):
        return after
    clamp = lambda v: max(0, min(100, v))  # noqa: E731
    for k, v in after["parts_raw"].items():  # uncapped, so a cut shows even in a part that is past 100
        if v is not None and before["parts_raw"].get(k) is not None and saved["parts"].get(k) is not None:
            after["parts"][k] = clamp(round(saved["parts"][k] + v - before["parts_raw"][k]))
    was = {(b["key"], b["label"]): b for b in before["buckets"]}
    own = {(b["key"], b["label"]): b for b in saved.get("buckets") or []}
    for b in after["buckets"]:
        k = (b["key"], b["label"])
        if k in was and k in own:
            b["fill"] = clamp(own[k]["fill"] + b["fill"] - was[k]["fill"])
            b["cards"] = max(0, own[k]["cards"] + b["cards"] - was[k]["cards"])
    after["weakest"] = min(after["buckets"], key=lambda r: (r["fill"], r["part"] != "plan"))
    return after


def change(cb, ctx, out, into, reason: str | None = None) -> dict:
    """The deck with `into` in `out`'s place, saved. Every other card keeps its role and its reason."""
    import readiness
    from finish import build_output, decorate, write
    from shells import _add_whys
    from taxonomy import ROLE_ORDER

    deck, cmd, gp, prefs, sc, cards, basics_n, _ = ctx
    if out.name in cmd.partners:
        raise ValueError(f"{out.name} is one of this deck's commanders.")
    before = sc.score(cards, basics_n)
    old_buys = {d["oid"]: d for d in deck.get("buy_list") or []}
    role = "land" if into.is_land else next((r for r in ROLE_ORDER if r in into.roles), None) or "theme"
    chosen = {d["oid"]: dict(d) for d in deck["cards"] if not d.get("qty") and d["oid"] != out.oid}
    chosen[into.oid] = card_json(into, role=role, reason=reason or f"Replaces {out.name}", buy=not owned_ok(into, prefs))
    was = next(d for d in deck["cards"] if d["oid"] == out.oid)
    if deck.get("build") == "finish" or chosen[into.oid]["buy"] or replaced(was):  # it belongs with the deck's upgrades
        note_replaced(chosen[into.oid], was)
    cards = [c for c in cards if c.oid != out.oid] + [into]

    ups = [u for u in deck.get("upgrades") or [] if u.get("replaces") != out.name]
    core = {"theme": deck.get("theme"), "theme_label": deck.get("theme_label"), "mode": deck.get("mode"), "upgrades": ups}
    pair = {n: d.get("buy") for d in chosen.values() if (n := d["name"]) in cmd.partners[1:]}
    for d in chosen.values():  # the second commander isn't a buy: its price is in the commander's
        if d["name"] in pair:
            d["buy"] = False
    cmd_buy = 0.0 if owned_ok(cmd, prefs) else (cmd.usd or 0)
    new = build_output(cb, cmd, core, SimpleNamespace(chosen=chosen), dict(deck.get("basics") or {}), cmd.ci,
                       deck.get("budget"), cmd_buy, [], plans.role_targets(gp))
    for d in new["cards"]:
        if d["name"] in pair:
            d["buy"] = pair[d["name"]]
    new = decorate(cb, cmd, new, gp)
    if not new["valid"]:
        raise ValueError("That swap would break the deck: " + "; ".join(new["errors"]))
    for d in new["buy_list"]:
        for k in ("gain", "replaces"):
            if k in old_buys.get(d["oid"], {}):
                d[k] = old_buys[d["oid"]][k]
    new["buy_list"].sort(key=lambda d: (d.get("role") != "commander", -(d.get("gain") or 0)))
    new["score"] = _on_scale(deck.get("score"), before, sc.score(cards, basics_n))
    ps = readiness._resolve(deck.get("playstyle"), cb)
    new["readout"] = readiness.readout(cb, cmd, gp or readiness.generic_plan(cb, cmd, ps), None, ps, deck=new)
    new = _add_whys(new, gp, prefs, cmd.name)
    # Which deck this is (slug, title, family, budget, dates, its upgrade baseline) stays as it was.
    out_deck = {**deck, **new, **{k: deck[k] for k in ("slug", "budget", "mode", "theme", "theme_label", "commander") if k in deck}}
    if json.loads((DECKS / f"{deck['slug']}.json").read_text()) != deck:  # a rebuild finished while this ran: don't undo it
        raise ValueError("The deck changed while this ran. Try again.")
    keep_before(deck["slug"])
    write(out_deck)
    return out_deck


def saved(deck_slug: str | None) -> dict | None:
    """The saved deck, if it's one of ours to edit card by card (never an imported list)."""
    p = DECKS / f"{Path(deck_slug).name}.json" if deck_slug else None
    if not p or not p.exists():
        return None
    d = json.loads(p.read_text())
    return d if d.get("build", "free") in ("free", "finish") else None
