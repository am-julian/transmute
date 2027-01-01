#!/usr/bin/env python3
"""Rank a list of commanders from most to least complete shell in your collection.

For each commander: build the ideal deck as if you owned every card (same role targets,
theme, and commander needs; owned lands + basics for the mana base so fetch/dual prices
don't dominate), then measure how much of it you already own.

  completeness = 50% share of the ideal nonland-ish slots you own
               + 50% share of its on-plan cards (commander synergy / theme) you own

Also reports the cost to finish the ideal list, the most important missing cards, and
whether an owned-only build still meets every role target.

Usage: python3 pipeline/shells.py "Meren of Clan Nel Toth" "Muldrotha, the Gravetide" ...
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cardbase  # noqa: E402
from common import OWNER, card_json, emit, load_prefs, owned_ok  # noqa: E402
from core import build_core  # noqa: E402
from finish import finish  # noqa: E402
from plan import card_steps, narrow as plans_narrow
import plan as plans  # noqa: E402


def plans_steps(gp, c) -> list[int]:
    return card_steps(gp, c) if gp else []  # noqa: E402
from taxonomy import THEMES  # noqa: E402

MAX_COMMANDERS = 20


def candidate_themes(cb, cmd) -> list[str | None]:
    """Themes the commander consumes (from its needs) first; else its own themes; else none."""
    from_needs = []
    for r in cb.active_needs(cmd):
        if r.get("theme") and r["theme"] not in from_needs:
            from_needs.append(r["theme"])
    if from_needs:
        return from_needs
    return sorted(cmd.themes, key=lambda t: cmd.themes[t] != "tight") or [None]


def shell(cb, cmd, prefs) -> dict:
    """Evaluate each of the commander's themes and keep the most complete shell."""
    best = None
    for theme in candidate_themes(cb, cmd):
        r = shell_for(cb, cmd, prefs, theme)
        # Keep the primary theme unless another is clearly more complete.
        if best is None or r["completeness"] >= best["completeness"] + 3:
            best = r
    best["owned_build"] = owned_build(cb, cmd, prefs, best["theme"])
    return best


def owned_build(cb, cmd, prefs, theme) -> dict:
    """Owned-only build: can you sleeve it up tonight without role holes?"""
    deck = finish(build_core(theme, cmd.ci, 0, "owned", cb=cb, prefs=prefs), cmd.name, cb=cb, prefs=prefs)
    return {"valid": deck["valid"], "warnings": deck["warnings"], "counts": deck["counts"]}


def shell_for(cb, cmd, prefs, theme) -> dict:
    ideal_core = build_core(theme, cmd.ci, 1e9, "ideal", cb=cb, prefs=prefs)
    ideal = finish(ideal_core, cmd.name, cb=cb, prefs=prefs)
    slots = [d for d in ideal["cards"] if not cb.cards[d["oid"]].basic]
    plan = [d for d in slots if d["reason"].startswith("For ") or (theme and cb.cards[d["oid"]].themes.get(theme))]
    have = [d for d in slots if owned_ok(cb.cards[d["oid"]], prefs)]
    have_plan = [d for d in plan if owned_ok(cb.cards[d["oid"]], prefs)]
    missing = [d for d in slots if not owned_ok(cb.cards[d["oid"]], prefs)]
    cmd_owned = owned_ok(cmd, prefs)
    cost = sum(d["usd"] or 0 for d in missing) + (0 if cmd_owned else (cmd.usd or 0))

    def importance(d):
        c = cb.cards[d["oid"]]
        return (not d["reason"].startswith("For "), c.rank or 10**9)

    pct_all = len(have) / max(1, len(slots))
    pct_plan = len(have_plan) / max(1, len(plan))
    completeness = round(100 * (0.5 * pct_all + 0.5 * pct_plan))

    return {
        "commander": card_json(cmd),
        "theme": theme,
        "theme_label": THEMES[theme]["label"] if theme else None,
        "completeness": completeness,
        "owned": len(have),
        "slots": len(slots),
        "plan_owned": len(have_plan),
        "plan": len(plan),
        "cost_to_complete": round(cost, 2),
        "missing": [card_json(cb.cards[d["oid"]], reason=d["reason"]) for d in sorted(missing, key=importance)[:8]],
        "ideal_core": ideal_core,
    }


def with_bans(prefs: dict, commander: str) -> dict:
    """Fold this commander's replaced cards into never-include (they also beat always-include), and the
    cards you added to this commander's deck into always-include (so the swap pass never cuts them)."""
    banned = prefs.get("commander_bans", {}).get(commander, [])
    added = [n for n in prefs.get("commander_adds", {}).get(commander, []) if n not in banned]
    if not banned and not added:
        return prefs
    low = {n.lower() for n in banned}
    always = [n for n in prefs.get("always", []) if n.lower() not in low]
    return {**prefs, "never": list(prefs.get("never", [])) + banned,
            "always": always + [n for n in added if n not in always]}


def with_fit(cb, cmd, gp: dict | None, prefs: dict, use_ratings: bool = True) -> dict:
    """Fold the cards that can't do their job for this commander into never-include: fit.bans (generic filler,
    payoffs for creature types the deck doesn't run) and, when rated, the cards Claude rated 0 (cardfit).
    Cards you added yourself and the plan's fantasy cards stay."""
    import fit
    unfit = set(fit.bans(cb, cmd, gp, prefs))
    if use_ratings:
        keep = {n.lower() for n in prefs.get("always", [])} | {
            (n["name"] if isinstance(n, dict) else n).lower() for n in (gp or {}).get("fantasy_cards") or []}
        rated = ratings_for(cmd, gp)
        unfit |= {n for n, (f, _) in rated.items() if f == 0 and n.lower() not in keep}
        # Eval round 5: Etali, The Great Henge and Chimil kept landing in the card-draw and ramp slots of decks they
        # barely help. A 5+ mana card whose only job is draw or ramp has to really fit the plan to earn the slot.
        unfit |= {n for n, (f, _) in rated.items() if f == 1 and n.lower() not in keep and (c := cb.find(n))
                  and not c.is_land and c.cmc >= 5 and c.roles and set(c.roles) <= {"draw", "ramp"}}
    if not unfit:
        return prefs
    return {**prefs, "never": list(prefs.get("never", [])) + sorted(unfit)}


def ratings_for(cmd, gp: dict | None) -> dict:
    """Claude's card-fit ratings for this commander and plan (cardfit.py), {} when not rated yet."""
    import cardfit
    return cardfit.load(cmd, gp, (gp or {}).get("playstyle"))


FINISH_BUDGET = 100.0  # Finish = the best version of the deck for up to $100 of buys (the default)
BUDGETS = (25.0, 50.0, 100.0, 250.0, 500.0)  # what the deck page offers
MODES = ("free", "finish")


def variant_slug(name: str, ps_key: str | None = None, mode: str = "free") -> str:
    """Saved-deck slug: commander, then playstyle, then mode ("the-ur-dragon--goad--finish")."""
    from common import slug

    s = slug(name)
    if ps_key:
        s += f"--{slug(ps_key)}"
    return s + ("--finish" if mode == "finish" else "")


def next_free_slug(base: str) -> str:
    """The first unused slug for one more build of the same commander, playstyle and mode: the base itself, then
    the base with "--v2", "--v3" before the mode ("ghalta-primal-hunger--v2--finish"). A commander can have any
    number of decks; a new build never overwrites an old one."""
    from common import DECKS

    stem, fin = (base[: -len("--finish")], "--finish") if base.endswith("--finish") else (base, "")
    n = 1
    while True:
        s = stem + (f"--v{n}" if n > 1 else "") + fin
        # A free build and its upgrade share a number, so --v2 and --v2--finish stay a pair: take the first number
        # whose half in this mode is free, which fills in the missing half of an existing build before starting a new one.
        # A free build's slug is also taken while upgrades of a deleted base there are still saved (delete_deck marks
        # them): reusing it would make the new deck the base of those unrelated upgrades.
        if not (DECKS / f"{s}.json").exists() and not (not fin and _orphaned(s)):
            return s
        n += 1


def _orphaned(base_slug: str) -> bool:
    """Whether upgrades of a deleted deck at this slug are still saved."""
    import naming

    return any(d.get("base_deleted") == base_slug for _, d in naming.upgrades_of_slug(base_slug))


def pair_slug(slug_: str, mode: str) -> str:
    """The same build in the other mode: "x--v2" <-> "x--v2--finish"."""
    base = slug_[: -len("--finish")] if slug_.endswith("--finish") else slug_
    return base + ("--finish" if mode == "finish" else "")


def version_of(slug_: str) -> int:
    """2 for "ghalta--v2" or "ghalta--v2--finish", else 1."""
    import re

    m = re.search(r"--v(\d+)(?:--b\d+(?:-\d+)?)?(?:--finish)?$", slug_)
    return int(m.group(1)) if m else 1


def _slug_fits(s: str, base: str) -> bool:
    """A slug a rebuild may save to: this commander, playstyle and mode, first deck or a numbered one."""
    import re

    stem, fin = (base[: -len("--finish")], "--finish") if base.endswith("--finish") else (base, "")
    budget = r"(?:--b\d+(?:-\d+)?)?" if fin else ""  # an upgrade at another budget: "x--b250--finish"
    return re.fullmatch(re.escape(stem) + r"(?:--v\d+)?" + budget + re.escape(fin), s) is not None


def _just_saved(deck: dict, base: str, who: str) -> dict | None:
    """Their own deck of this commander, playstyle and mode that was saved minutes ago with exactly these cards, if any."""
    import json
    import time
    from common import DECKS, SENT_AGAIN

    for p in DECKS.glob("*.json"):
        if not _slug_fits(p.stem, base) or time.time() - p.stat().st_mtime > SENT_AGAIN:
            continue
        try:
            d = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if d.get("moxfield") == deck["moxfield"] and (d.get("creator") or OWNER) == who and d.get("budget") == deck.get("budget"):
            return d
    return None


def deck_prefs(prefs: dict, cmd) -> dict:
    """The preferences one commander's deck is built with. Shared with the reveal card's preview (readiness.check), so
    what it shows is the deck that gets saved."""
    prefs = with_bans(prefs, cmd.name)
    if cmd.partners:  # the second partner is the other commander: always in the deck, so the list stays 100
        prefs = {**prefs, "always": [*prefs.get("always", []), *cmd.partners[1:]]}
    return prefs


def mark_partner(deck: dict, cmd):
    """The second partner is a commander, not a buy (its price is in the commander's)."""
    for other in cmd.partners[1:]:
        for c in deck["cards"]:
            if c["name"] == other:
                c["reason"] = "Partner commander"
        deck["buy_list"] = [c for c in deck["buy_list"] if c["name"] != other]


def build_for(name: str, save: bool = True, cb=None, prefs=None, use_plan: bool = True,
              redraft: bool = False, instruction: str | None = None, playstyle=None, mode: str = "free",
              budget: float | None = None, slug: str | None = None, new: bool = False, locked: bool = False, creator: str | None = None,
              once: str | None = None, keep: set[str] | frozenset = frozenset()) -> dict:
    """One commander (optionally shaped by a playstyle) in, one finished deck out.

    mode "free": owned cards only (a full, legal 100). mode "finish": up to $100 of buys.
    slug: save over this deck (a rebuild, Replace, Re-plan). new: save beside any deck already there.
    locked: the caller already holds swap.lock.
    creator: the playgroup rater whose deck this is, in it from its first save (an unmarked deck is the owner's).
    once: with new, who asks (OWNER or a rater's id). The same build sent again (its answer was lost, or it's still
    running) hands back the deck the first one saved, not a second copy.
    keep: decks that must stay as they are (an eval round is on): a build that would go over one isn't saved.
    """
    import contextlib
    from finish import write
    import plan as plans
    import readiness
    import swap

    before = _cards_saved(slug) if slug and save else None  # first: a swap from here on is one this build hasn't seen
    cb = cb or cardbase.load()
    prefs = prefs or load_prefs()
    cmd = cb.find(name)
    if not cmd:
        raise ValueError(f"Couldn't find \"{name}\". Check the spelling, or it isn't Commander-legal.")
    if not cmd.can_command:
        raise ValueError(f"{cmd.name} can't be a commander.")
    mode = mode if mode in MODES else "free"
    ps = readiness._resolve(playstyle, cb)

    prefs = deck_prefs(prefs, cmd)
    gp = plans.get(cb, cmd, redraft=redraft, instruction=instruction, ps=ps) if use_plan else None
    if not gp and ps:
        gp = readiness.generic_plan(cb, cmd, ps)  # no Claude: the playstyle's own steps still shape it
    budget = float(FINISH_BUDGET if budget is None else budget)  # $0 is a binder-only upgrade, not the default
    deck = build_with(cb, cmd, gp, prefs, mode, budget=budget)
    mark_partner(deck, cmd)
    base = variant_slug(cmd.name, ps["key"] if ps else None, mode)
    if slug and not _slug_fits(Path(slug).name, base):
        raise ValueError("That deck belongs to another commander or build, so it can't be rebuilt from here.")
    deck["slug"] = Path(slug).name if slug else next_free_slug(base) if new else base
    deck["version"] = version_of(deck["slug"])
    import naming

    if mode == "finish":
        deck["deck_type"] = "upgrade"
        deck["parent"] = naming.parent_of({"build": "finish"}, deck["slug"])
        deck["budget"] = budget
    deck["built_at"] = __import__("datetime").date.today().isoformat()
    deck["build"] = mode
    deck["playstyle"] = ps["key"] if ps else None
    deck["playstyle_label"] = ps["label"] if ps else None
    if ps:
        deck["theme_label"] = ps["label"]
    deck["readout"] = readiness.readout(cb, cmd, gp or readiness.generic_plan(cb, cmd, ps), None, ps, deck=deck)
    if creator:
        deck["creator"] = creator
    if not (save and deck["valid"]) or deck["slug"] in keep:
        naming.stamp(deck, deck["slug"])
        return deck
    with contextlib.nullcontext() if locked else swap.lock():
        if new and once and (same := _just_saved(deck, base, once)):
            return same
        if slug and (now := _cards_saved(slug)) != before:  # changed while this ran, minutes when Claude rewrote the plan
            if now is None:
                raise ValueError("That deck was deleted while this ran.")
            # Its new bans and adds count too. From the plan on file: no Claude call while other changes wait.
            return build_for(name, cb=cb, use_plan=use_plan and plans.path_for(cmd.name, ps).exists(), playstyle=playstyle, mode=mode, budget=budget, slug=slug, locked=True, creator=creator)
        if new and (free := next_free_slug(base)) != deck["slug"]:  # another build took this name while this one ran
            deck["slug"], deck["version"] = free, version_of(free)
            deck.pop("title", None), deck.pop("parent", None)
        naming.stamp(deck, deck["slug"])
        write(deck)
    return deck


def _cards_saved(deck_slug: str) -> list | None:
    """The cards of the deck saved at this slug, to tell whether it changed. None: there is no such deck."""
    import json
    from common import DECKS

    p = DECKS / f"{Path(deck_slug).name}.json"
    return sorted((c["name"], c.get("qty") or 1) for c in json.loads(p.read_text())["cards"]) if p.exists() else None


ROLE_VERB = {"ramp": "ramps", "draw": "draws cards", "removal": "removes a threat", "wipe": "wipes the board",
             "protection": "protects your board"}


def _join(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def why(d: dict, gp: dict | None, prefs: dict, commander: str) -> str:
    """One line on why a card is in the deck: the plan steps it serves, then the staple jobs it does,
    then where it came from when that's news (your pick, a swap, a buy)."""
    if d.get("role") == "commander":
        return "Commander"
    if d.get("role") == "land" or d.get("qty"):
        return d.get("reason") or "Land"
    name = d["name"]
    picks = {n.lower() for n in prefs.get("always", []) + prefs.get("commander_adds", {}).get(commander, [])}
    steps = (gp or {}).get("steps", [])
    mine = [steps[i] for i in d.get("steps") or [] if i < len(steps)]
    pay = [s["label"] for s in mine if s.get("kind") == "payoff"]
    feed = [s["label"] for s in mine if s.get("kind") != "payoff"]
    said = " ".join(s["label"].lower() for s in mine)
    # Staple jobs the plan steps don't already say ("Extra draw fuel" needn't add "draws cards").
    jobs = [ROLE_VERB[r] for r in d.get("roles") or [] if r in ROLE_VERB and r[:4] not in said
            and not (r == "removal" and "remov" in said)]
    bits = []
    if gp and name in (gp.get("fantasy_cards") or []):
        bits.append("Part of the fantasy.")
    if pay:
        bits.append("Payoff: " + " · ".join(pay) + ".")
    if feed:
        bits.append(" · ".join(feed) + ".")
    if jobs:
        j = _join(jobs[:3])
        bits.append(("Also " if mine else j[0].upper()) + (j if mine else j[1:]) + ".")
    line = " ".join(bits) or "A strong card in these colors."
    if name.lower() in picks:
        line += " Your pick."
    elif d.get("replaces"):
        line += f" Replaces {d['replaces']}."
    elif (d.get("reason") or "").startswith("Swapped in over "):
        line += f" {d['reason']}."
    return line


def _add_whys(deck: dict, gp: dict | None, prefs: dict, commander: str) -> dict:
    for d in deck["cards"] + deck.get("upgrades", []):
        d["why"] = why(d, gp, prefs, commander)
    return _short_steps(deck, gp)


def _short_steps(deck: dict, gp: dict | None) -> dict:
    """Bench r6: Tannuk's deck filled 2 of its 3 'keep warped cards' slots and said nothing. A step the deck can't
    fill is a fact the player and the bench should see, not a silent gap."""
    if not gp:
        return deck
    have = [0] * len(gp["steps"])
    for d in deck["cards"]:
        for i in d.get("steps") or []:
            if isinstance(i, int) and i < len(have):
                have[i] += 1
    for i, st in enumerate(gp["steps"]):
        if have[i] < st["target"]:
            deck.setdefault("warnings", []).append(f'Step "{st["label"]}": {have[i]} of {st["target"]} cards')
    for w in gp.get("warnings") or []:
        deck.setdefault("warnings", []).append(f"Plan: {w}")
    return deck


def buyable_for(sc, cards: list, prefs: dict) -> list:
    """Cards worth spending on for this deck.

    Round 6: the budget kept going to popular staples that serve no plan step (Black Market Connections in 5 of 8
    black upgrades, as "ramp"). A buy must push the plan, or fill a staple role the deck is actually short on."""
    never = {n.lower() for n in prefs.get("never", [])}
    buyable = [c for c in sc.playable if not owned_ok(c, prefs) and c.usd
               and c.name.lower() not in never]
    plan_idx, role_idx = set(sc._plan_idx), set(sc._role_idx)
    short = {i for i in role_idx if sum(1 for d in cards if i in sc.member(d)) < sc.buckets[i]["n"]}
    return [c for c in buyable if (set(sc.member(c)) & plan_idx) or (set(sc.member(c)) & short)]


_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}


def land_name_misfits(cb, deck: dict) -> list[str]:
    """Cards that need N or more lands with different names when the deck can't have them. The owner (Dec 21): no Field
    of the Dead with 7 or fewer differently named lands in the deck; it needs a margin over the 7 it asks for."""
    import re
    lands = {d["name"] for d in deck["cards"] if d.get("role") == "land" or "Land" in (d.get("type") or "").split("//")[0]}
    out = []
    for d in deck["cards"]:
        c = cb.cards.get(d.get("oid"))
        m = c and re.search(r"\b(\w+) or more lands with different names", (c.text or "").lower())
        if m:
            need = _WORDS.get(m.group(1)) or (int(m.group(1)) if m.group(1).isdigit() else 0)
            if len(lands) <= need:
                out.append(d["name"])
    return out


def build_with(cb, cmd, gp: dict | None, prefs: dict, mode: str = "free", budget: float = FINISH_BUDGET) -> dict:
    """The deck itself, scored.

    1. The greedy builder (finish.py) gives the deck its shape from your cards.
    2. The guarded swap pass (optimize.py) improves it with the rest of your binder.
    3. The ceiling: the same pass with every card in print sets what 100 means (cached).
    4. Finish mode only: the swaps that add the most score per dollar, up to the budget (default $100).
    """
    import optimize
    from common import card_json
    from deckscore import Scorer
    from taxonomy import ROLE_ORDER

    gp = plans_narrow(cb, cmd.ci, gp)
    prefs = with_fit(cb, cmd, gp, prefs)
    if gp:
        # The plan drives the build: keep only always-includes and lands from the generic core, so
        # role and theme slots are chosen knowing what this commander wants.
        core = build_core(gp.get("theme"), cmd.ci, 0, "owned", cb=cb, prefs=prefs, targets=plans.role_targets(gp))
        core["cards"] = [d for d in core["cards"] if d["role"] == "land" or d["reason"] == "On your always-include list"]
    else:
        core = build_core(candidate_themes(cb, cmd)[0], cmd.ci, 0, "owned", cb=cb, prefs=prefs, targets=plans.role_targets(gp))
    greedy = finish(core, cmd.name, cb=cb, prefs=prefs, plan=gp or {})

    sc = Scorer(cb, cmd, gp, exclude={n.lower() for n in prefs.get("never", [])}, ratings=ratings_for(cmd, gp))
    keep = optimize.protected(gp, prefs)
    cards = [cb.cards[d["oid"]] for d in greedy["cards"] if not d.get("qty")]
    basics = sum(d.get("qty") or 0 for d in greedy["cards"])
    before = cards
    cards, owned_swaps, _ = optimize.improve(sc, cards, basics, optimize.owned_candidates(cb, cmd, prefs), keep)
    basics = optimize.basics_after(basics, before, cards)
    sc.ceiling = optimize.ceiling(sc, cmd, gp, cards, basics, prefs)

    def rebuild(cards, notes: dict) -> dict:
        """Run the chosen 99 back through finish() for roles, basics, validation and the export."""
        by = {d["oid"]: d for d in greedy["cards"] if not d.get("qty")}
        forced = []
        for c in cards:
            if c.oid in by and c.oid not in notes:
                forced.append(by[c.oid])
            else:
                role = "land" if c.is_land else (next((r for r in ROLE_ORDER if r in c.roles), None) or "theme")
                forced.append(card_json(c, role=role, reason=notes.get(c.oid, "Improves the deck"),
                                        buy=not owned_ok(c, prefs)))
        return finish({**core, "cards": forced}, cmd.name, cb=cb, prefs=prefs, plan=gp or {})

    free_notes = {c.oid: f"Swapped in over {x.name}" for c, x, _ in owned_swaps}

    def critique(cards, basics, budget_left, free_only):
        """The review-and-fix pass (critic.py): Claude proposes swaps, which are checked and applied."""
        import critic
        if not critic.enabled() or not gp:
            return cards, basics, [], 0.0
        labels = lambda c: ", ".join(gp["steps"][i]["label"] for i in plans_steps(gp, c) if i < len(gp["steps"]))  # noqa: E731
        try:
            swaps = critic.review(cb, cmd, gp, cards, basics, prefs, budget_left, labels)
        except Exception as e:  # the critic is an improvement, never a reason a build fails
            print(f"critic: skipped ({e})", file=sys.stderr)
            return cards, basics, [], 0.0
        return critic.apply(cb, cmd, cards, basics, swaps, prefs, budget_left, keep, free_only)

    if mode != "finish":
        cards, basics, fixes, _ = critique(cards, basics, 0.0, True)
        free_notes.update({c.oid: f"Reviewer: {why}" for c, _, why in fixes})
    deck = rebuild(cards, free_notes)
    deck["swaps"] = [{"in": c.name, "out": x.name, "gain": round(100 * g / sc.ceiling, 1)} for c, x, g in owned_swaps]
    free_score = sc.score(cards, basics)
    if mode != "finish":
        if bad := land_name_misfits(cb, deck):
            cards = [c for c in cards if c.name not in bad]
            deck = rebuild(cards, free_notes)
            deck.setdefault("warnings", []).append(f"Left out {', '.join(bad)}: not enough lands with different names")
        deck["score"] = free_score
        return _add_whys(deck, gp, prefs, cmd.name)

    free_spend = deck["spend"]
    total_budget = budget  # for the 99: buying the commander itself doesn't count against it
    buyable = buyable_for(sc, cards, prefs)
    up_cards, buys, _ = optimize.improve(sc, cards, basics, buyable, keep, price=lambda c: c.usd, budget=budget)
    up_basics = optimize.basics_after(basics, cards, up_cards)
    pts = lambda g: round(100 * g / sc.ceiling, 1)  # noqa: E731  raw gain in shown points
    notes = {**free_notes, **{c.oid: f"Replaces {x.name}" for c, x, _ in buys}}
    bought = sum(c.usd or 0 for c, _, _ in buys)
    up_cards, up_basics, fixes, _ = critique(up_cards, up_basics, max(0.0, budget - bought), False)
    notes.update({c.oid: f"Reviewer: {why}" + (f" (replaces {x.name})" if x else "") for c, x, why in fixes})
    deck_fixes = [{"in": c.name, "out": x.name if x else "Basic land", "why": why} for c, x, why in fixes]
    deck = rebuild(up_cards, notes)
    if bad := land_name_misfits(cb, deck):
        up_cards = [c for c in up_cards if c.name not in bad]
        up_basics += sum(1 for c in cb.cards.values() if c.name in bad and c.is_land)
        deck = rebuild(up_cards, notes)
        deck.setdefault("warnings", []).append(f"Left out {', '.join(bad)}: not enough lands with different names")
    deck["swaps"] = [{"in": c.name, "out": x.name, "gain": pts(g)} for c, x, g in owned_swaps]
    deck["reviewer_swaps"] = deck_fixes
    deck["budget"] = total_budget
    gains = {c.oid: (pts(g), x.name) for c, x, g in buys}
    for d in deck["buy_list"]:
        if d["oid"] in gains:
            d["gain"], d["replaces"] = gains[d["oid"]]
    deck["buy_list"].sort(key=lambda d: (d.get("role") != "commander", -(d.get("gain") or 0)))
    # Going further: the next best swaps at any price.
    _, more, _ = optimize.improve(sc, up_cards, up_basics, buyable, keep, max_swaps=6)
    deck["upgrades"] = [card_json(c, role=next((r for r in ROLE_ORDER if r in c.roles), None) or "theme", buy=True,
                                  replaces=x.name, gain=pts(g), reason=f"Replaces {x.name}",
                                  steps=plans_steps(gp, c)) for c, x, g in more]
    deck["score"] = sc.score(up_cards, up_basics)
    deck["baseline"] = {"score": free_score["score"], "grade": free_score["grade"], "parts": free_score["parts"],
                        "spend": free_spend}
    for d in deck["cards"]:  # a bought card says what it replaced
        if d["oid"] in gains:
            d["replaces"] = gains[d["oid"]][1]
    return _add_whys(deck, gp, prefs, cmd.name)


def rebuild_like(deck_slug: str | None, commander: str, **kw) -> dict:
    """Rebuild a saved deck with the same playstyle and mode (for Replace, Note, Undo, Re-plan)."""
    import json
    from common import DECKS

    saved = {}
    if deck_slug:
        p = DECKS / f"{Path(deck_slug).name}.json"
        if p.exists():
            saved = json.loads(p.read_text())
    kw.setdefault("budget", saved.get("budget") if saved.get("build") == "finish" else None)
    if saved.get("build", "free") in MODES:  # rebuild this deck where it is (never over an imported list)
        kw.setdefault("slug", saved.get("slug") or Path(deck_slug).name)
    return build_for(commander, playstyle=saved.get("playstyle"), mode=saved.get("build", "free"), **kw)


def saved_deck(deck_slug: str | None, commander: str) -> dict:
    import json
    from common import DECKS, slug

    p = DECKS / f"{Path(deck_slug or slug(commander)).name}.json"
    return json.loads(p.read_text()) if p.exists() else {}


def search_commanders(q: str, limit: int = 8, cb=None) -> list[dict]:
    """Commander autocomplete: owned first, then by popularity."""
    cb = cb or cardbase.load()
    q = q.strip().lower()
    if len(q) < 2:
        return []
    hits = [c for c in cb.cards.values() if c.can_command and q in c.name.lower()]
    hits.sort(key=lambda c: (not c.name.lower().startswith(q), not c.owned, c.rank or 10**9))
    return [{"name": c.name, "ci": c.ci, "image": c.own_image or c.image, "owned": c.owned, "type": c.type_line}
            for c in hits[:limit]]


def rank_shells(names: list[str], cb=None, prefs=None) -> dict:
    cb = cb or cardbase.load()
    prefs = prefs or load_prefs()
    seen, rows, problems = set(), [], []
    for raw in names:
        name = raw.strip().lstrip("0123456789x ").strip()  # tolerate "1 Meren" / "1x Meren"
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        if len(seen) > MAX_COMMANDERS:
            problems.append(f"Only the first {MAX_COMMANDERS} commanders were ranked.")
            break
        cmd = cb.find(name)
        if not cmd:
            problems.append(f"Couldn't find \"{name}\" (check the spelling, or it isn't Commander-legal).")
            continue
        if not cmd.can_command:
            problems.append(f"{cmd.name} can't be a commander.")
            continue
        rows.append(shell(cb, cmd, prefs))
    rows.sort(key=lambda r: (-r["completeness"], r["cost_to_complete"]))
    for r in rows:
        r.pop("ideal_core")
    return {"shells": rows, "problems": problems}


def main():
    names = sys.argv[1:] or [line for line in sys.stdin.read().splitlines() if line.strip()]
    out = rank_shells(names)
    if sys.stdout.isatty():
        for i, r in enumerate(out["shells"], 1):
            ob = "ready" if not r["owned_build"]["warnings"] else "; ".join(r["owned_build"]["warnings"])
            print(f"{i:2}. {r['completeness']:3}%  {r['commander']['name']:40} {r['commander']['ci'] or 'C':5} "
                  f"own {r['owned']}/{r['slots']}, plan {r['plan_owned']}/{r['plan']}, "
                  f"${r['cost_to_complete']:.0f} to finish  [{r['theme_label'] or 'no theme'}]  owned build: {ob}")
            print("      missing:", ", ".join(f"{m['name']} (${m['usd']})" for m in r["missing"][:5]))
        for p in out["problems"]:
            print("!", p)
    else:
        emit(out, None)


if __name__ == "__main__":
    main()
