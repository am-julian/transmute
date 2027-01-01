#!/usr/bin/env python3
"""JSON-in / JSON-out entry point for the Next app.

stdin: {"op": "...", ...args}. stdout: JSON result. Errors: {"error": "..."} with exit code 1.

ops:
  refresh                         rebuild cardbase, archetypes.json, collection.json
  archetypes                      data/archetypes.json (built if missing)
  core       theme colors budget mode targets
  commanders core
  finish     core commander save
  home       card
  idle       min_usd
  names      q                    owned card names for autocomplete
  brew       commander [playstyle] [mode free|finish] [budget]  one commander -> finished deck (saved if valid)
  add_options slug card           the three best cuts if this card comes in, with the score after each
  potential_adds slug             owned cards that fit the plan, most valuable first
  add_card   commander card cut slug   add a card for this commander in the cut's place, ban the cut
  undo_add   commander card [cut] slug take an add back out
  card_search q colors            any nonland card in these colors, owned first
  scout      commander [playstyle] [draft] | playstyle   readout(s): score, grade, one-line plan
  rate       kind commander score [playstyle mode note scope]  log a 1-5 rating; a note becomes a scoped lesson
  replan     commander [instruction]  ask Claude for a fresh game plan (with your lessons) and rebuild
  plan_draft commander [playstyle]  the plan being written right now, while a scout, brew or replan waits for it
  search_commanders q             commander autocomplete
  replace_card commander card [scope] slug  drop a card (this commander or everywhere); the best other card takes its slot
  card_note  commander card note [into slug]  Claude answers a note; into: the card already swapped in for it
  unban_card commander card       undo a replace
  delete_deck slug                remove a saved deck
  shells     names                rank up to 20 commanders by how complete their shell is
  prefs      [set: {...}]         read or update data/prefs.json
  import_deck text                check a pasted decklist and save it as a deck, or say everything that's wrong with it
  optimize   slug [budget]        suggested swaps for a saved deck: binder first, then buys up to the budget
  optimize_apply slug swaps budget  put the chosen swaps in: saved in place, or as an upgraded copy when a free deck would have cards to buy
  rate_public slug score          a guest's stars for a showcase deck or their own demo build (public_ratings.py)
  demo_commanders                 the commanders a public-demo guest can build (the ones with a stored plan), with their card and plan line
"""
from __future__ import annotations

import functools
import json
import os
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bracket  # noqa: E402
import cardbase  # noqa: E402
import unfinished  # noqa: E402
from common import COLLECTION_ID, COLLECTION_JSON, DATA, DECKS, OWNER, PREFS, load_prefs, write_whole  # noqa: E402


def binder_value(d: dict) -> float:
    """What your own cards in this deck are worth (Scryfall prices; basics left out): where your binder's money goes."""
    cards = [d.get("commander") or {}] + d.get("cards", [])
    return round(sum(c.get("usd") or 0 for c in cards if c.get("owned") and not c.get("buy") and not c.get("qty")), 2)


# Older builds kept on disk but out of the deck list and the "other builds" on a deck page (go-live, Dec 23): only the
# sim-checked "--finish" builds show, and Magar's is parked. The owner's collection only. Take a slug out to show it again.
# Only the listings hide them: a reveal, the deck page's buttons and the upgrade op still see them, so nothing builds
# over one. A deck rebuilt on the site (built_at on or after HIDDEN_ON) shows again by itself.
HIDDEN_ON = "2026-12-23"
HIDDEN_DECKS = {
    "avatar-aang-aang-master-of-elements", "betor-ancestor-s-voice", "ghalta-primal-hunger",
    "joel-resolute-survivor-abby-merciless-soldier", "julian-bashir-frontier-doctor", "kagha-shadow-archdruid",
    "krenko-mob-boss", "magar-of-the-magic-strings", "magar-of-the-magic-strings--finish", "meren-of-clan-nel-toth",
    "omnath-locus-of-rage", "princess-irulan-corrino", "tatyova-steward-of-tides", "the-ur-dragon--goad",
    "thor-god-of-thunder", "vraska-soul-of-stone",
}


def _is_hidden(slug_: str, d: dict) -> bool:
    return not COLLECTION_ID and slug_ in HIDDEN_DECKS and str(d.get("built_at") or "") < HIDDEN_ON


def _may_see(d: dict, rater: str) -> bool:
    """A deck built from a friend's collection ("collection": "R1") is for the owner and that friend only (rater id
    "r1"), like the collection itself (src/lib/collections.ts). The route sets "rater" from who's signed in."""
    own = str(d.get("collection") or "").strip().lower()
    return not own or rater in (OWNER, own)


def _not_here(rater: str) -> str:
    """Why a deck didn't open. A guest of the public demo has no collection switch to be sent to."""
    if rater == GUEST:
        return "That deck isn't part of the public demo."
    return "That deck isn't in this collection. Switch collections in the header."


def _check_may_see(slug_: str, rater: str):
    """Every op that names a deck (deck, add_options, potential_adds, eval_submit, ...) refuses a rater a deck that
    isn't theirs to see, in one place. A deck that doesn't exist is left to the op to report."""
    name = Path(slug_).name
    for p in (DECKS / f"{name}.json", DATA / "decks" / f"{name}.json"):
        if p.exists():
            if not _may_see(json.loads(p.read_text()), rater):
                raise ValueError(_not_here(rater))
            return


# The public demo (PUBLIC_DEMO=1 on the site): a guest's request arrives with rater "guest" and TRANSMUTE_NO_CLAUDE
# set (src/app/api/brew/route.ts). A guest builds only commanders whose plan is already stored, so no visit costs a
# Claude call, and reads only the builds the deck list shows.
GUEST = "guest"
NO_CLAUDE = bool(os.environ.get("TRANSMUTE_NO_CLAUDE"))


def _demo_plans() -> dict[str, str]:
    """Commanders with a stored plan of their own (not a pasted list's plan), by name, with the plan in a line."""
    out = {}
    for p in (DATA / "plans").glob("*.json"):
        if "--" in p.stem:  # a pasted list's plan, or a plan for one playstyle: the bare commander wouldn't build
            continue
        try:
            stored = json.loads(p.read_text())
            name = stored.get("commander")
        except (OSError, ValueError):
            continue
        if isinstance(name, str) and name:
            out[name] = str(stored.get("line") or "")
    return dict(sorted(out.items()))


def _demo_commanders() -> list[dict]:
    """What the demo's front page shows of each commander it can build. One the card data doesn't know is left out."""
    cb = cardbase.load()
    out = []
    for name, line in _demo_plans().items():
        c = cb.find(name)
        if c:
            out.append({"name": name, "ci": c.ci, "image": c.own_image or c.image, "type": c.type_line, "line": line})
    return out


def _need_stored_plan(commander: str, playstyle):
    """With Claude off, refuse a commander nobody has planned yet, and say which ones are ready."""
    import plan as plans
    import readiness
    from common import UserError

    cb = cardbase.load()
    cmd = cb.find(commander)
    if not cmd:
        return  # the op itself says the name is wrong
    if not plans.load(cmd.name, readiness._resolve(playstyle or None, cb)):
        what = f"{cmd.name} as a {playstyle} deck" if playstyle else cmd.name
        raise UserError(f"{what} isn\u2019t in the demo yet: nobody has written its game plan. Try one of these.",
                        list(_demo_plans()))


def _rater_slot(commander: str, playstyle, mode: str, rater: str) -> tuple[str | None, bool]:
    """Where a rater's build of this commander is saved: over their own earlier build of it if there is one, else
    beside whatever is there (never over the owner's deck or another rater's). Returns build_for's (slug, new)."""
    import readiness
    from shells import _slug_fits, variant_slug

    cb = cardbase.load()
    cmd = cb.find(commander)
    if not cmd:
        return None, True  # build_for says the name is wrong
    ps = readiness._resolve(playstyle or None, cb)
    base = variant_slug(cmd.name, ps["key"] if ps else None, mode if mode == "finish" else "free")
    for p in sorted(DECKS.glob(f"{base.split('--finish')[0]}*.json")):
        if _slug_fits(p.stem, base):
            try:
                if json.loads(p.read_text()).get("creator") == rater:
                    return p.stem, False
            except (OSError, ValueError):
                continue
    return None, True


def _save_upgrade(deck: dict, base: str, budget: float) -> dict:
    """Save a built upgrade, unless one was saved while it was building: at this budget, that one is opened; at another,
    this one goes beside it."""
    import swap
    from shells import version_of
    from finish import write
    from naming import stamp, upgrade_at, upgrade_slug

    with swap.lock():
        if have := upgrade_at(base, budget):
            return {"slug": have, "built": False}
        slug_ = upgrade_slug(base, budget)
        if slug_ != deck["slug"]:
            deck["slug"], deck["version"] = slug_, version_of(slug_)
            deck.pop("title", None)
            stamp(deck, slug_)
        write(deck)
    return {"slug": slug_, "built": True}


def _stamp_creator(slug_: str, rater: str):
    """Mark a saved deck as built by this rater (the deck list shows it)."""
    from finish import write

    p = DECKS / f"{slug_}.json"
    if p.exists():
        d = json.loads(p.read_text())
        if d.get("creator") != rater:
            d["creator"] = rater
            write(d)


def _guest_may_open(slug_: str, d: dict) -> bool:
    """Of the owner's decks, a guest opens the ones the deck list shows: Transmute's builds, not pasted lists
    and not the older builds kept out of the list. While an eval round is on, not its decks either: a rater could
    sign out and read the scores the round hides from them."""
    from naming import kind_of

    return (kind_of(d, slug_) != "import" and "--imported" not in slug_ and not _is_hidden(slug_, d)
            and slug_ not in _eval_order() and not d.get("creator"))  # nor a rater's playtest build


FROZEN_OPS = {"replace_card", "card_note", "unban_card", "replan", "add_card", "undo_add", "delete_deck"}


def _eval_order() -> set[str]:
    """Slugs under eval while eval mode is on (empty otherwise): those decks don't change."""
    import evals

    return evals.frozen()


def _round_slugs() -> set[str]:
    """Every deck in the eval round, on or off: they live in data/decks whichever collection is switched on."""
    import evals

    return set(evals._read(evals.STATE, {}).get("order", []))


# While an eval round is on, raters score blind, so what the server sends a rater has no scores in it: a page
# that only hides them still hands them over. Lists and readouts lose every score, as the pages show none. A single deck
# loses its own when its commander is in the round: the base deck, an upgrade or a rater's own rebuild gives it away too.
# The owner sees everything. A guest may be a rater who signed out: the showcase doesn't open the round's decks
# (_guest_may_open) and shows the same commanders' other builds without scores.
# pipeline/blind_check.py fails when an op raters may call is in none of these.
BLIND_ALL = {"decks", "scout"}  # every score goes
BLIND_DECK = {"deck", "brew"}  # one deck: its scores go if its commander is in the round, its siblings' always
BLIND_REFUSED = {"add_options", "potential_adds"}  # nothing but scores of what a card would add: not for a round's deck
# No deck's score in the reply. The eval's own shows a deck's score once the rater has rated it, on purpose.
BLIND_FREE = {"eval_state", "eval_submit", "names", "home", "idle", "card_search", "search_commanders", "archetypes",
              "commanders", "core", "shells", "card_feedback", "prefs", "plan_draft", "upgrade"}


def _commander_of(slug_: str) -> str | None:
    name = Path(slug_).name
    for p in (DECKS / f"{name}.json", DATA / "decks" / f"{name}.json"):
        if p.exists():
            return (json.loads(p.read_text()).get("commander") or {}).get("name")
    return None


def _blind(op: str, out: dict) -> dict:
    """A reply to a rater while a round is on, without the scores they mustn't see."""
    import evals

    if op in BLIND_ALL:
        out = evals.without_scores(out)
        for r in out.get("readouts", []):
            r["scores_hidden"] = True
    elif op in BLIND_DECK:
        if evals.in_round((out.get("commander") or {}).get("name")):
            return {**evals.without_scores(out), "scores_hidden": True}
        if "siblings" in out:
            out = {**out, "siblings": evals.without_scores(out["siblings"])}
    return out


def _blind_guest(op: str, out: dict) -> dict:
    """A showcase reply to a guest while a round is on: no scores for any build of the round's commanders."""
    import evals

    if op == "decks":
        names = evals.round_commanders()
        return {**out, "decks": [evals.without_scores(r) if evals.in_round((r.get("commander") or {}).get("name"), names) else r
                                 for r in out["decks"]]}
    return _blind(op, out) if op == "deck" and evals.in_round((out.get("commander") or {}).get("name")) else out


_unchecked: list[str] = []  # decks in this reply whose combos nobody has looked up yet: main() starts the lookup


def _bracket(d: dict, slug_: str | None = None) -> dict:
    """A deck's estimated bracket (bracket.py). slug_: a saved deck's."""
    b = bracket.of(d)
    if slug_ and not b["combos_checked"]:
        _unchecked.append(slug_)
    return b


# These read a saved deck and write it back, or remove it: they wait for a swap that is still saving, which would otherwise
# lose the new name, or bring the deck back. Every other change to a saved deck takes the same lock itself (swap.py).
TAKES_TURNS = {"rename_deck", "delete_deck"}


def _answer(req: dict):
    """The op's reply. One that is a whole deck, from whichever op, carries its bracket."""
    if req.get("op") in TAKES_TURNS:
        import swap

        with swap.lock():
            return _run(req)
    out = _run(req)
    if isinstance(out, dict) and isinstance(out.get("commander"), dict) and isinstance(out.get("cards"), list):
        out["bracket"] = _bracket(out, out.get("slug"))
    return out


def run(req: dict):
    if (DATA / "cache" / "swap-before.json").exists():  # a swap is still saving, or was cut off halfway
        import swap

        swap.finish_cut_off()
    op, rater = req.get("op"), str(req.get("rater") or OWNER)
    if rater == OWNER or not _eval_order():
        return _answer(req)
    if rater == GUEST:  # their own builds, from the sample collection, are other decks and keep their scores
        return _answer(req) if COLLECTION_ID else _blind_guest(op, _answer(req))
    if op in BLIND_REFUSED:
        import evals

        if evals.in_round(_commander_of(str(req["slug"]))):
            raise ValueError("That commander is in the current eval round: scores are hidden until it ends.")
    return _blind(op, _answer(req))


def _run(req: dict):
    op = req.get("op")
    rater = str(req.get("rater") or OWNER)
    if rater != OWNER and req.get("slug"):
        _check_may_see(str(req["slug"]), rater)
    if op in FROZEN_OPS and op != "delete_deck" and not req.get("slug"):
        raise ValueError("Which deck? This change needs the deck's slug.")
    if op in FROZEN_OPS and _eval_order():
        raise ValueError("Eval mode is on: decks are frozen. Turn it off on the Eval page to change them.")
    if NO_CLAUDE and op in ("brew", "scout") and req.get("commander"):
        _need_stored_plan(str(req["commander"]), req.get("playstyle"))
    if op == "demo_commanders":
        return {"commanders": _demo_commanders()}
    if op == "eval_state":
        import evals

        return evals.state(str(req.get("rater") or OWNER))
    if op == "eval_start":
        import evals

        return evals.start()
    if op == "eval_stop":
        import evals

        return evals.stop()
    if op == "eval_submit":
        import evals

        # The route sets "rater" from who's signed in (src/lib/access.ts); the page can't pick it.
        rater = str(req.get("rater") or OWNER)
        evals.submit(rater, str(req["slug"]), dict(req.get("scores") or {}), req.get("note"))
        return evals.state(rater)
    if op == "refresh":
        import archetypes
        import collection

        cb = cardbase.load()
        if not COLLECTION_ID:  # the theme rankings are the owner's; another collection only refreshes its own page
            write_whole(DATA / "archetypes.json", json.dumps(archetypes.score_themes(cb=cb), ensure_ascii=False))
        write_whole(COLLECTION_JSON, json.dumps(collection.build(req.get("label", "ManaBox export"), cb=cb), ensure_ascii=False))
        return {"ok": True, "owned": sum(1 for _ in cb.owned())}
    if op == "archetypes":
        path = DATA / "archetypes.json"
        if not path.exists() or req.get("rebuild"):
            import archetypes

            write_whole(path, json.dumps(archetypes.score_themes(), ensure_ascii=False))
        out = json.loads(path.read_text())
        if rater != OWNER:  # the themes' votes are the owner's, as in prefs
            for t in out.get("themes", []):
                t["vote"] = 0
        return out
    if op == "core":
        from core import build_core

        targets = {k: tuple(v) if isinstance(v, list) else (int(v), int(v)) for k, v in (req.get("targets") or {}).items()}
        return build_core(req["theme"], req.get("colors", ""), float(req.get("budget", 100)), req.get("mode", "owned"), targets)
    if op == "commanders":
        from commanders import rank_commanders

        return rank_commanders(req["core"], int(req.get("limit", 6)))
    if op == "finish":
        from finish import finish, write

        deck = finish(req["core"], req["commander"])
        if req.get("save", True) and deck["valid"]:
            write(deck)
        return deck
    if op == "home":
        from home import find_home

        return find_home(req["card"])
    if op == "idle":
        from home import idle

        return {"cards": idle(min_usd=float(req.get("min_usd", 10)))}
    if op == "shells":
        from shells import rank_shells

        names = req.get("names") or []
        if isinstance(names, str):
            names = names.splitlines()
        return rank_shells([str(n) for n in names])
    if op == "brew":
        from shells import build_for

        frozen = set() if rater == GUEST else _eval_order()  # a guest's builds are in the demo's folder, not the round's
        by_rater = rater not in (OWNER, GUEST)
        slug_, new = req.get("slug") or None, bool(req.get("new"))
        if by_rater:  # a rater's build goes in their own slot, whatever the page asked for
            slug_, new = _rater_slot(str(req["commander"]), req.get("playstyle"), req.get("mode") or "free", rater)
        deck = build_for(str(req["commander"]), save=req.get("save", True), playstyle=req.get("playstyle") or None,
                         mode=req.get("mode") or "free", budget=float(req["budget"]) if req.get("budget") is not None else None,
                         slug=slug_, new=new, creator=rater if by_rater else None, once=rater if rater != GUEST else None, keep=frozen)
        if frozen and deck["slug"] in frozen:  # don't overwrite a deck under eval: hand back the saved one
            return json.loads((DECKS / f"{deck['slug']}.json").read_text())
        return deck
    if op == "add_options":
        from adds import options

        return options(str(req["slug"]), str(req["card"]), taken=list(req.get("taken") or [])[:60])
    if op == "potential_adds":
        from adds import potential

        return potential(str(req["slug"]))
    if op == "add_card":
        from adds import add

        return add(str(req["commander"]), str(req["card"]), str(req["cut"]), str(req["slug"]))
    if op == "undo_add":
        from adds import undo_add

        return undo_add(str(req["commander"]), str(req["card"]), req.get("cut"), str(req["slug"]))
    if op == "card_search":
        import swap
        from adds import search

        return {"cards": search(str(req.get("q") or ""), str(req.get("colors") or ""), swap.cards_for(req.get("slug")))}
    if op == "plan_draft":
        import plan as plans

        return plans.progress(str(req["commander"]), req.get("playstyle") or None)
    if op == "replan":
        from shells import rebuild_like

        return rebuild_like(req.get("slug"), str(req["commander"]), redraft=True,
                            instruction=(req.get("instruction") or "").strip()[:400] or None)
    if op == "search_commanders":
        from playstyle import suggest
        from shells import search_commanders

        q = req.get("q") or ""
        cb = cardbase.load()
        hits = search_commanders(q, cb=cb)
        have = _deck_counts(rater) if hits and rater != GUEST else {}
        return {"commanders": [{**h, "decks": have.get(h["name"], 0)} for h in hits], "playstyles": suggest(q, cb=cb)}
    if op == "scout":
        # One entry box: a commander (optionally checked against a playstyle), or a playstyle -> top 50.
        import readiness
        from ratings import key, latest

        if req.get("commander"):
            budget = float(req.get("budget") or 0)
            if not 0 <= budget <= 2000:
                raise ValueError("Pick a budget between $0 and $2,000.")
            out = {"readouts": [readiness.check(str(req["commander"]), req.get("playstyle") or None,
                                                draft=req.get("draft", True), budget=budget)]}
            ps = out["readouts"][0]
            out["playstyle"] = {"key": ps["playstyle"], "label": ps["playstyle_label"]} if ps["playstyle"] else None
        else:
            out = readiness.for_playstyle(str(req["playstyle"]))
        last = latest()
        for r in out["readouts"]:
            got = last.get(key("readout", r["commander"]["name"], r["playstyle"]))
            r["rating"] = got["score"] if got and rater != GUEST else None  # the stars are the owner's
        if req.get("commander"):
            r = out["readouts"][0]
            r["existing"] = _existing(r["commander"]["name"], rater=rater)
        return out
    if op == "rate":
        from ratings import rate

        return rate(str(req["kind"]), str(req["commander"]), int(req["score"]), playstyle=req.get("playstyle") or None,
                    mode=req.get("mode") or None, note=req.get("note"), scope=req.get("scope", "commander"),
                    readiness=req.get("readiness"), basis=req.get("basis") or req.get("confidence"),
                    slug=Path(str(req["slug"])).name if req.get("slug") else None)
    if op == "replace_card":
        from feedback import replace

        return replace(str(req["commander"]), str(req["card"]), req.get("scope", "commander"), deck_slug=req.get("slug"))
    if op == "card_note":
        from feedback import answer, note, one_try

        if req.get("into"):  # the site: already swapped, now Claude reads why
            with one_try(str(req["slug"]), str(req["card"]), str(req["note"])):
                return answer(str(req["commander"]), str(req["card"]), str(req["note"])[:500], str(req["into"]), str(req["slug"]))
        return note(str(req["commander"]), str(req["card"]), str(req["note"])[:500], deck_slug=req.get("slug"))
    if op == "card_feedback":
        from feedback import history

        return {"entries": history(str(req["commander"]))}
    if op == "unban_card":
        from feedback import unban

        return unban(str(req["commander"]), str(req["card"]), deck_slug=req.get("slug"))
    if op == "rename_deck":
        from naming import rename

        if Path(str(req["slug"])).name in _eval_order():
            raise ValueError("That deck is in the current eval round: rename it when the round ends.")
        return rename(str(req["slug"]), str(req.get("title") or ""))
    if op == "upgrade":
        # Open the upgrade of this deck's base at this budget, or build it: a new budget is a new deck, so a base can
        # have an upgrade at every budget. The base's own playstyle and commander carry over.
        from naming import kind_of, parent_of, upgrade_at, upgrade_slug
        from shells import build_for

        name = Path(str(req["slug"])).name
        p = DECKS / f"{name}.json"
        if not p.exists():
            raise ValueError("That deck isn't saved.")
        d = json.loads(p.read_text())
        if kind_of(d, name) == "import":
            raise ValueError("Imported lists upgrade in place, from their page.")
        base = parent_of(d, name) if kind_of(d, name) == "upgrade" else name
        budget = float(req.get("budget") if req.get("budget") is not None else 100)
        if budget < 0 or budget > 2000:
            raise ValueError("Pick a budget between $0 and $2,000.")
        if have := upgrade_at(base, budget):
            return {"slug": have, "built": False}
        b = DECKS / f"{base}.json"
        src = json.loads(b.read_text()) if b.exists() else d
        if rater != GUEST and _eval_order():
            raise ValueError("An eval round is running: new decks wait until it ends.")
        deck = build_for(src["commander"]["name"], playstyle=src.get("playstyle"), mode="finish", budget=budget,
                         slug=upgrade_slug(base, budget), save=False)
        if not deck["valid"]:
            raise ValueError("; ".join(deck.get("errors") or ["Couldn't build that upgrade."]))
        if rater not in (OWNER, GUEST):
            deck["creator"] = rater
        return _save_upgrade(deck, base, budget)
    if op == "delete_deck":
        from naming import base_deleted

        name = Path(str(req["slug"])).name
        base_deleted(name)
        for ext in (".txt", ".json"):  # the deck last: stopped in between, it's still listed and can be deleted again
            (DECKS / f"{name}{ext}").unlink(missing_ok=True)
        return {"ok": True}
    if op == "names":
        q = (req.get("q") or "").lower()
        cb = cardbase.load()
        hits = sorted((c for c in cb.owned() if q in c.name.lower() and not c.basic), key=lambda c: -(c.usd or 0))
        return {"names": [{"name": c.name, "usd": c.usd, "image": c.own_image or c.image} for c in hits[:12]]}
    if op == "decks":
        hidden = _behind_imports()
        from naming import display_title, kind_of, parent_of
        from ratings import by_slug, deck_rating, latest

        last, slugs = latest(), by_slug()
        out = []
        for p in sorted((DECKS).glob("*.json"), key=lambda p: -p.stat().st_mtime):
            if p.stem in hidden:
                continue
            d = json.loads(p.read_text())
            if not _may_see(d, rater) or _is_hidden(p.stem, d) or (rater == GUEST and not _guest_may_open(p.stem, d)):
                continue
            row = {k: d.get(k) for k in ["slug", "commander", "theme_label", "colors", "spend", "valid", "counts",
                                         "build", "playstyle", "playstyle_label", "budget", "creator"]}
            planless = ((d.get("score") or {}).get("parts") or {}).get("plan") is None
            row["readiness"] = None if planless else (d.get("readout") or {}).get("readiness")
            row["grade"] = None if planless else (d.get("score") or {}).get("grade")
            row["version"] = d.get("version") or _version(p.stem)
            row["built_at"] = d.get("built_at") or _mtime_date(p)
            row["binder_value"] = binder_value(d)
            row["bracket"] = _bracket(d, p.stem)
            row["title"], row["deck_type"], row["parent"] = display_title(d, p.stem), kind_of(d, p.stem), parent_of(d, p.stem)
            row["rating"] = None if rater == GUEST else deck_rating({**d, "version": row["version"]}, p.stem, last, slugs)
            out.append(row)
        # eval_active hides the list's scores. A guest's list never holds the round's decks (_guest_may_open), so it keeps
        # them. Decided here, not on the page: a page opened as a guest can outlive a rater signing in from another tab.
        return {"decks": out, "eval_active": rater != GUEST and bool(_eval_order())}
    if op == "deck":
        from ratings import by_slug, deck_rating, latest

        name = Path(req["slug"]).name
        in_round = name in _round_slugs() and not (rater == GUEST and COLLECTION_ID)  # a guest's own build stays theirs
        p = DATA / "decks" / f"{name}.json" if in_round else DECKS / f"{name}.json"
        if not p.exists():
            raise ValueError(_not_here(rater))
        d = json.loads(p.read_text())
        if not _may_see(d, rater) or (rater == GUEST and p.parent == DATA / "decks" and not _guest_may_open(name, d)):
            raise ValueError(_not_here(rater))
        d["rating"] = None if rater == GUEST else deck_rating({**d, "version": d.get("version") or _version(name)}, name, latest(), by_slug())
        from naming import display_title, kind_of, parent_of

        every = [x for x in _existing(d["commander"]["name"], rater=rater) if x["slug"] != name]
        d["siblings"] = [x for x in every if not x["hidden"]]
        d["title"] = display_title(d, name)
        d["deck_type"] = kind_of(d, name)
        d["parent"] = parent_of(d, name)
        base = d["parent"] if d["deck_type"] == "upgrade" else name
        # This deck's family: its base and every upgrade of it, one per budget.
        d["family"] = {"base": _variants_open_to({"base": base}, rater).get("base") if (DECKS / f"{base}.json").exists() else None,
                       "upgrades": sorted(({"slug": x["slug"], "budget": x["budget"], "title": x["title"]}
                                           for x in every + [{"slug": name, "title": d["title"], "budget": d.get("budget"),
                                                                      "deck_type": d["deck_type"], "parent": d["parent"]}]
                                           if x["deck_type"] == "upgrade" and x["parent"] == base),
                                          key=lambda x: x["budget"] if x["budget"] is not None else 100)}
        d.setdefault("version", _version(name))
        d.setdefault("built_at", _mtime_date(p))
        d["replaced_images"] = _replaced_images(d)
        d["variants"] = v = _variants_open_to(_variants(d["commander"]["name"], name), rater)
        if d.get("plan"):  # decks saved before plan.coverage() did this
            import plan as plans

            names = [c["name"] for c in d["cards"]] + [d["commander"]["name"]]
            cards = functools.cache(cardbase.on_hand)  # read once, and only if a name has to be looked up
            known = lambda n: cards() is not None and plans.is_card(cards(), n)
            for k in ("summary", "line", "fantasy"):
                if d["plan"].get(k):
                    d["plan"][k] = plans.only_cards_in(d["plan"][k], names, known)
        if rater != OWNER:  # "Your pick" is the owner's pick: to anyone else it's wrong
            for c in d.get("cards", []) + d.get("upgrades", []) + d.get("buy_list", []):
                if c.get("why"):
                    c["why"] = c["why"].removesuffix(" Your pick.")
        if name in (v.get("scratch"), v.get("scratch_up")) and v.get("list"):
            # A Transmute build next to the player's own list: how much of the list it kept.
            mine = json.loads((DECKS / f"{v['list']}.json").read_text())
            theirs = {c["name"] for c in mine["cards"] if "Land" not in c.get("type", "")}
            here = {c["name"] for c in d["cards"]}
            combos = (mine.get("plan") or {}).get("combos") or []
            d["from_list"] = {"kept": len(theirs & here), "of": len(theirs), "combos": len(combos),
                              "combos_kept": sum(all(n in here or n == d["commander"]["name"] for n in c["cards"]) for c in combos)}
        return d
    if op == "import_deck":
        from decklist import import_deck

        return import_deck(str(req.get("text") or "")[:60_000])
    if op == "optimize":
        from decklist import propose

        return propose(str(req["slug"]), float(req.get("budget") or 0))
    if op == "optimize_apply":
        from decklist import apply

        frozen = _eval_order()
        if Path(str(req["slug"])).name in frozen:
            raise ValueError("That deck is in the current eval round: it doesn't change until the round ends.")
        return apply(str(req["slug"]), list(req.get("swaps") or []), budget=req.get("budget"), new_ok=not frozen)
    if op == "rate_public":
        from public_ratings import rate_public

        if rater != GUEST:
            raise ValueError("Public ratings are for guests: sign out to leave one.")
        name = Path(str(req["slug"])).name
        p = DECKS / f"{name}.json"
        # The same check as opening it: never a deck of an eval round, a pasted list or a friend's collection.
        if not p.exists() or not (COLLECTION_ID or _guest_may_open(name, json.loads(p.read_text()))):
            raise ValueError(_not_here(rater))
        return rate_public("demo" if COLLECTION_ID else "showcase", name, req.get("score"))
    if op == "prefs":
        if isinstance(req.get("set"), dict) or isinstance(req.get("vote"), dict):
            import swap

            with swap.lock():  # a swap that is running saves its ban in the same file
                prefs = load_prefs()
                if isinstance(req.get("set"), dict):
                    prefs.update(req["set"])
                if isinstance(req.get("vote"), dict):  # {"key": "commander:Name", "value": -1|0|1}
                    prefs.setdefault("votes", {})[req["vote"]["key"]] = int(req["vote"]["value"])
                write_whole(PREFS, json.dumps(prefs, indent=1))
        prefs = load_prefs()
        if rater != OWNER:  # the owner's votes are private: a rater sees the settings, not the votes
            prefs = {**prefs, "votes": {}}
        return prefs
    raise ValueError(f"unknown op: {op}")


def _behind_imports() -> set[str]:
    """A commander with an imported deck lists only that deck: its $50 upgrade and Transmute builds open from its page."""
    return {s for cmd_s in {p.stem.split("--imported")[0] for p in DECKS.glob("*--imported*.json")}
            for s in _variants_for(cmd_s).values() if "--imported" not in s}


def _deck_counts(rater: str) -> dict[str, int]:
    """How many saved decks each commander has that this viewer's deck list would show."""
    out: dict[str, int] = {}
    hidden = _behind_imports()
    for p in DECKS.glob("*.json"):
        if p.stem in hidden:
            continue
        try:
            d = json.loads(p.read_text())
            name = d["commander"]["name"]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if _may_see(d, rater) and not _is_hidden(p.stem, d):
            out[name] = out.get(name, 0) + 1
    return out


def _replaced_images(d: dict) -> dict[str, str]:
    """The pictures of the cards this deck's cards came in for. They aren't in the deck any more: the deck it upgrades
    usually has them, and the card data has the rest."""
    names = {c.get("replaces") for c in d.get("cards", [])} | {
        s.get("out") for s in [*((d.get("optimized") or {}).get("applied") or []), *(d.get("reviewer_swaps") or [])]}
    names -= {None, "Basic land"}
    if not names:
        return {}
    base = DECKS / f"{d.get('parent')}.json"
    known = json.loads(base.read_text())["cards"] if d.get("parent") and base.exists() else []
    out = {c["name"]: c["image"] for c in [*known, *d["cards"]] if c["name"] in names and c.get("image")}
    if names - set(out):
        cb = cardbase.load()
        out.update({n: c.own_image or c.image for n in names - set(out) if (c := cb.find(n)) and (c.own_image or c.image)})
    return out


def _version(slug_: str) -> int:
    from shells import version_of
    return version_of(slug_)


def _mtime_date(p: Path) -> str:
    import datetime
    return datetime.date.fromtimestamp(p.stat().st_mtime).isoformat()


def _existing(commander: str, rater: str = OWNER) -> list[dict]:
    """Every saved deck of this commander, newest first: what a reveal says is already built. Hidden builds included
    (marked "hidden"), so a rebuild opens or replaces a saved deck knowingly instead of building over it."""
    from naming import display_title, kind_of, parent_of

    out = []
    for p in sorted(DECKS.glob("*.json"), key=lambda p: -p.stat().st_mtime):
        try:
            d = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if (d.get("commander") or {}).get("name") != commander or not _may_see(d, rater):
            continue
        if rater == GUEST and not COLLECTION_ID and not _guest_may_open(p.stem, d):
            continue
        sc = d.get("score") or {}
        planless = (sc.get("parts") or {}).get("plan") is None
        out.append({"slug": p.stem, "hidden": _is_hidden(p.stem, d), "title": display_title(d, p.stem), "deck_type": kind_of(d, p.stem), "parent": parent_of(d, p.stem),
                    "build": d.get("build", "free"), "budget": d.get("budget"),
                    "playstyle_label": d.get("playstyle_label"), "score": None if planless else sc.get("score"),
                    "grade": None if planless else sc.get("grade"), "version": d.get("version") or _version(p.stem),
                    "built_at": d.get("built_at") or _mtime_date(p), "spend": d.get("spend"),
                    "bracket": _bracket(d, p.stem)})
    return out


def _imports(cmd_slug: str) -> list[str]:
    """A commander's imported lists, newest first: "x--imported", "x--imported-2", ..."""
    import re

    hits = [p for p in DECKS.glob(f"{cmd_slug}--imported*.json") if re.fullmatch(re.escape(cmd_slug) + r"--imported(-\d+)?", p.stem)]
    num = lambda s: int(s.rsplit("-", 1)[1]) if re.search(r"--imported-\d+$", s) else 1
    return sorted((p.stem for p in hits), key=num, reverse=True)


def _variants_for(cmd_slug: str, list_slug: str | None = None) -> dict:
    """The saved versions of a commander that has an imported deck (empty otherwise): the player's list (this import,
    else the newest), the list + $50, Transmute from scratch, and that + $50."""
    imports = _imports(cmd_slug)
    if not imports:
        return {}
    mine = list_slug if list_slug in imports else imports[0]
    names = {"list": mine, "list_up": f"{mine}--plus50", "scratch": cmd_slug, "scratch_up": f"{cmd_slug}--finish"}
    return {k: v for k, v in names.items() if (DECKS / f"{v}.json").exists()}


def _variants_open_to(variants: dict, rater: str) -> dict:
    """The versions this viewer can open. The page links to each one, so a guest of the showcase isn't sent to the
    owner's pasted list or a hidden build, which they may not see."""
    out = {}
    for k, s in variants.items():
        d = json.loads((DECKS / f"{s}.json").read_text())
        if _may_see(d, rater) and (rater != GUEST or COLLECTION_ID or _guest_may_open(s, d)):
            out[k] = s
    return out


def _variants(commander: str, list_slug: str | None = None) -> dict:
    from common import slug
    return _variants_for(slug(commander), list_slug)


def main():
    try:
        req = {"op": sys.argv[1]} if len(sys.argv) > 1 else json.loads(sys.stdin.read() or "{}")
        unfinished.finish()  # a note whose save died halfway
        print(json.dumps(run(req), ensure_ascii=False))
        if _unchecked:
            bracket.nudge()
    except SystemExit as e:  # finish/find_or_die use sys.exit with a message
        print(json.dumps({"error": str(e.code)}))
        sys.exit(1)
    except ValueError as e:  # the player's problem to fix (a typo, a frozen deck): say it as written
        traceback.print_exc(file=sys.stderr)
        print(json.dumps({"error": str(e), "suggestions": getattr(e, "suggestions", [])}, ensure_ascii=False))
        sys.exit(1)
    except Exception as e:  # noqa: BLE001
        traceback.print_exc(file=sys.stderr)
        print(json.dumps({"error": f"Something went wrong on our side. Try again. ({type(e).__name__}: {e})"}))
        sys.exit(1)


if __name__ == "__main__":
    main()
