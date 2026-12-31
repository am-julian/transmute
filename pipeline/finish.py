#!/usr/bin/env python3
"""Finish a deck: commander + core -> validated 100 cards, Moxfield list, and buy list.

Open slots go to the cards the commander makes better (shared rare Oracle tags), then the
theme, then quality. Role shortfalls are topped up first. Basics are re-split for the
commander's colors. Validation fails the build on size, singleton, color identity,
legality, or fewer than 36 lands; role shortfalls are warnings.

Usage:
  python3 pipeline/finish.py --core data/cache/core-test.json --commander "Meren of Clan Nel Toth"
  python3 pipeline/finish.py --theme reanimation --colors BG --commander "Meren of Clan Nel Toth"
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cardbase  # noqa: E402
from commanders import HELP_AT, synergy_tags  # noqa: E402
from common import DATA, DECKS, card_json, colors_norm, find_or_die, fits, load_prefs, owned_ok, quality, slug  # noqa: E402
from core import OWNED_BONUS, PRICE_PENALTY, Picker, basic_split, build_core, land_target, theme_weight  # noqa: E402
from taxonomy import BASIC_FOR, MIN_LANDS_HARD, ROLE_ORDER, ROLES  # noqa: E402




ENHANCER = 0.5  # value bonus for a staple that also serves a plan step, worth about 0.2 of quality: prefer enhancers, not at any price


def finish(core: dict, commander_name: str, cb=None, prefs=None, plan: dict | None = None) -> dict:
    """plan: the commander's game plan (plan.py). None = use the cached one if any, else NEEDS."""
    cb = cb or cardbase.load()
    prefs = prefs or load_prefs()
    cmd = find_or_die(cb, commander_name)
    if not cmd.can_command:
        sys.exit(f"{cmd.name} can't be a commander")
    colors = cmd.ci
    theme = core.get("theme")
    mode = core.get("mode", "owned")
    tg = {k: tuple(v) for k, v in core["targets"].items()}
    lands_wanted = land_target(tg)
    budget = float(core.get("budget", 100))
    cmd_buy = 0.0 if owned_ok(cmd, prefs) else (cmd.usd or 0)

    p = Picker(cb, colors, max(0.0, budget - cmd_buy), mode, prefs)
    warnings = []
    for d in core["cards"]:
        c = cb.cards[d["oid"]]
        if c.oid == cmd.oid or not fits(c, colors):
            continue
        p.take(c, d["role"], d["reason"], forced=True)

    import plan as plans

    mine = synergy_tags(cb, cmd)
    plan = plan if plan is not None else plans.load(cmd.name)
    full: set[str] = set()  # plan steps already well past target
    feed = plans.feeder(cb, cmd, plan or {}, full)

    def syn(c) -> float:
        """Shared rare tags plus what the commander consumes, in HELP_AT units (scaled back up)."""
        # Redundancy (same tags as the commander) caps at one unit; feeding its needs counts 1.5x.
        same = min(HELP_AT, sum(cb.idf[s] for s in (mine & c.rolled)))
        return same + 1.5 * HELP_AT * feed(c)[0]

    def val(c, kind: str) -> float:
        s = min(2.0, syn(c) / HELP_AT)
        base = {"role": 2.5 * quality(c.rank) + 0.5 * s + 0.5 * theme_weight(c, theme),
                "fill": 1.5 * s + 1.0 * theme_weight(c, theme) + 1.5 * quality(c.rank)}[kind]
        if owned_ok(c, prefs):
            return base + OWNED_BONUS[mode]
        return base - PRICE_PENALTY[mode] * (c.usd or 0)

    short = cmd.name.split(",")[0].split(" // ")[0]

    def reason(c, fallback: str) -> str:
        w_feed, label = feed(c)
        common = sorted((mine & c.rolled), key=lambda s: -cb.idf[s])
        w_tag = sum(cb.idf[s] for s in common)
        if label and HELP_AT * w_feed >= w_tag and syn(c) >= HELP_AT:
            return f"For {short}: {label}"
        if w_tag >= HELP_AT and common:
            return f"For {short}: {cb.tag_label.get(common[0], common[0]).replace('-', ' ')}"
        return fallback

    pool = [c for c in p.pool if c.oid != cmd.oid]

    # 1. Top up structural roles
    for role in ROLE_ORDER:
        lo = tg[role][0]
        # Staples that also push the plan (enhancers) come first; generic staples only after them.
        for c in sorted((c for c in pool if role in c.roles and not c.is_land),
                        key=lambda c: -(val(c, "role") + ENHANCER * (feed(c)[0] > 0))):
            if p.count(role) >= lo or p.physical(cb, lands_wanted) >= 99:
                break
            if p.can_take(c):
                p.take(c, role, reason(c, ROLES[role]["label"]))
        if p.count(role) < lo:
            warnings.append(f"{ROLES[role]['label']}: {p.count(role)} of {lo}")

    # 1b. Fill the commander's game-plan steps (most important first), like role targets
    if plan:
        for step in sorted(plan["steps"], key=lambda st: -st["weight"]):
            have = sum(1 for d in p.chosen.values() if plans.matches(step["match"], cb.cards[d["oid"]]))
            for c in sorted((c for c in pool if not c.is_land and plans.matches(step["match"], c)), key=lambda c: -val(c, "fill")):
                if have >= step["target"] or p.physical(cb, lands_wanted) >= 99:
                    break
                if p.can_take(c):
                    role = next((r for r in ROLE_ORDER if r in c.roles), None)
                    p.take(c, role or "theme", f"For {short}: {step['label'].lower()}")
                    have += 1

    # 2. Owned nonbasic lands in the commander's colors (a wider commander can unlock more)
    cap = {0: 8, 1: 8, 2: 14, 3: 20, 4: 24, 5: 26}[len(colors)]
    lands = sorted((c for c in pool if c.is_land and not c.basic and owned_ok(c, prefs)),
                   key=lambda c: -(2 * quality(c.rank) + theme_weight(c, theme) + 0.5 * min(2, syn(c) / HELP_AT)))
    for c in lands:
        if p.count("land") >= cap:
            break
        p.take(c, "land", reason(c, "Owned land"))

    # 3. Commander synergy and theme into the open slots
    def place(c):
        role = next((r for r in ROLE_ORDER if r in c.roles), None)
        p.take(c, role or "theme", reason(c, "On theme" if theme_weight(c, theme) else "Strong card in these colors"))

    if plan:
        # Greedy with saturation: once a step has 1.5x its target, it stops pulling cards in,
        # so one broad step can't crowd out the others.
        steps = plan["steps"]
        cap = {st["label"]: max(st["target"] + 1, round(1.5 * st["target"])) for st in steps}
        cand = [c for c in pool if not c.is_land and c.oid not in p.chosen]
        hits = {c.oid: [st["label"] for st in steps if plans.matches(st["match"], c)] for c in cand}
        have = {st["label"]: sum(1 for d in p.chosen.values() if plans.matches(st["match"], cb.cards[d["oid"]])) for st in steps}
        full.update(k for k, n in have.items() if n >= cap[k])
        role_max = {r: tg[r][1] for r in ROLE_ORDER}

        def tier(c) -> int:
            """Open slots go to the plan first: a step that still wants cards, then any step, then a staple
            role still under its maximum. A card that does none of these only gets in if nothing else is left."""
            if any(k not in full for k in hits[c.oid]):
                return 0
            if hits[c.oid]:
                return 1
            if any(r in c.roles and p.count(r) < role_max[r] for r in ROLE_ORDER):
                return 2
            return 3

        while p.physical(cb, lands_wanted) < 99 and cand:
            cand = [c for c in cand if c.oid not in p.chosen and p.can_take(c)]
            if not cand:
                break
            c = min(cand, key=lambda c: (tier(c), -val(c, "fill")))
            place(c)
            for k in hits[c.oid]:
                have[k] += 1
                if have[k] >= cap[k]:
                    full.add(k)
        full.clear()  # reasons below describe every step a card serves
    else:
        for c in sorted((c for c in pool if not c.is_land), key=lambda c: -val(c, "fill")):
            if p.physical(cb, lands_wanted) >= 99:
                break
            if p.can_take(c):
                place(c)

    # A thin pool can run out of nonlands; the deck is still always 100 (extra basics, flagged).
    gap = 99 - p.physical(cb, lands_wanted)
    if gap > 0:
        lands_wanted += gap
        warnings.append(f"Ran out of playable owned cards: {gap} extra basic lands")
    basics = basic_split(cb, p.chosen, colors, lands_wanted)
    deck = build_output(cb, cmd, core, p, basics, colors, budget, cmd_buy, warnings, tg)
    return decorate(cb, cmd, deck, plan, feed)


def decorate(cb, cmd, deck: dict, plan: dict | None, feed=None) -> dict:
    """Plan coverage, each card's plan steps and pull, and the fantasy's named cards (also for imported decks)."""
    import plan as plans

    feed = feed or plans.feeder(cb, cmd, plan or {}, set())
    if plan:
        for d in deck["buy_list"]:  # Finish buys sorted by plan impact
            c = cb.cards.get(d["oid"])
            w = feed(c)[0] if c and c.oid != cmd.oid else 9.0
            d["impact"] = round(w + (0.3 if d.get("role") in ROLES else 0.0), 2)
        deck["buy_list"].sort(key=lambda d: (-d.get("impact", 0), -(d["usd"] or 0)))
    deck["plan"] = plans.coverage(cb, plan, deck["cards"]) if plan else None
    for d in deck["cards"]:
        if plan and d["oid"] in cb.cards and not d.get("qty"):
            c = cb.cards[d["oid"]]
            d["steps"] = plans.card_steps(plan, c)
            d["impact"] = round(feed(c)[0], 2)  # how hard it pulls toward the plan; orders the story's card rows
    if deck["plan"]:
        # The fantasy's named cards, with where they sit: in the deck, on the buy list, or not in this build.
        in_deck = {d["name"] for d in deck["cards"]}
        to_buy = {d["name"] for d in deck["buy_list"]}
        fc = []
        for n in deck["plan"].get("fantasy_cards") or []:
            c = cb.find(n)
            if c and c.oid != cmd.oid and set(c.ci) <= set(cmd.ci):  # never show a card the deck can't legally run
                fc.append(card_json(c, where="deck" if c.name in in_deck else "buy" if c.name in to_buy else "out"))
        deck["plan"]["fantasy_cards"] = fc
    return deck


def build_output(cb, cmd, core, p, basics, colors, budget, cmd_buy, warnings, tg) -> dict:
    cards = sorted(p.chosen.values(), key=lambda d: (d["role"] or "", d["name"]))
    basic_cards = []
    for name, n in basics.items():
        b = cb.find(name)
        basic_cards.append(card_json(b, role="land", reason="Basic land", buy=False, qty=n))
    mdfc = sum(1 for d in cards if d["role"] != "land" and cb.cards[d["oid"]].mdfc_land)
    land_count = sum(1 for d in cards if d["role"] == "land") + sum(basics.values()) + mdfc
    counts = {r: sum(1 for d in cards if d["role"] == r) for r in ROLE_ORDER}
    counts["land"] = land_count
    counts["mdfc"] = mdfc  # spells with a land on the back, counted in "land" (the decklist files them as spells)
    counts["theme"] = sum(1 for d in cards if core.get("theme") and cb.cards[d["oid"]].themes.get(core["theme"]))

    errors = validate(cb, cmd, cards, basics, land_count)
    for role in ROLE_ORDER:
        lo = tg[role][0]
        if counts[role] < lo and not any(w.startswith(ROLES[role]["label"]) for w in warnings):
            warnings.append(f"{ROLES[role]['label']}: {counts[role]} of {lo}")

    buys = [d for d in cards if d["buy"]]
    commander = card_json(cmd, role="commander", reason="Commander", buy=not owned_ok(cmd, load_prefs()))
    buy_list = ([commander] if commander["buy"] else []) + sorted(buys, key=lambda d: -(d["usd"] or 0))
    spend = round(sum(d["usd"] or 0 for d in buy_list), 2)
    total = 1 + len(cards) + sum(basics.values())
    return {
        "kind": "deck",
        "slug": slug(cmd.name),
        "commander": commander,
        "theme": core.get("theme"),
        "theme_label": core.get("theme_label"),
        "colors": colors,
        "mode": core.get("mode"),
        "budget": budget,
        "spend": spend,
        "total": total,
        "counts": counts,
        "basics": basics,
        "cards": cards + basic_cards,
        "buy_list": buy_list,
        "upgrades": [u for u in core.get("upgrades", []) if fits(cb.cards[u["oid"]], colors)
                     and u["oid"] not in p.chosen and u["oid"] != cmd.oid],
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "moxfield": moxfield(commander, cards, basic_cards),
    }


def validate(cb, cmd, cards, basics, land_count) -> list[str]:
    errs = []
    total = 1 + len(cards) + sum(basics.values())
    if total != 100:
        errs.append(f"Deck has {total} cards, not 100")
    names = [d["name"] for d in cards] + [cmd.name]
    dupes = {n for n in names if names.count(n) > 1 and not cb.find(n).basic}
    if dupes:
        errs.append(f"Not singleton: {', '.join(sorted(dupes))}")
    off = [d["name"] for d in cards if not set(d["ci"]) <= set(cmd.ci)]
    if off:
        errs.append(f"Outside {cmd.name}'s colors: {', '.join(off)}")
    illegal = [d["name"] for d in cards if d["oid"] not in cb.cards]
    if illegal:
        errs.append(f"Not legal in Commander: {', '.join(illegal)}")
    if land_count < MIN_LANDS_HARD:
        errs.append(f"Only {land_count} lands (minimum {MIN_LANDS_HARD})")
    return errs


def moxfield(commander: dict, cards: list[dict], basics: list[dict]) -> str:
    def line(d, n=1):
        num = f" {d['number']}" if d.get("number") else ""
        return f"{n} {d['name']} ({d['set']}){num}"

    # A partner pair is stored as "A + B"; Moxfield wants each commander by its own name (B is in the cards).
    lines = [line({**commander, "name": commander["name"].split(" + ")[0]})]
    lines += [line(d) for d in sorted(cards, key=lambda d: d["name"])]
    lines += [f"{d['qty']} {d['name']}" for d in basics]
    return "\n".join(lines) + "\n"


def write(deck: dict) -> Path:
    out = DECKS
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{deck['slug']}.json"
    # Written beside and moved into place: a reader (or a second build of the same deck) never sees half a file.
    for p, text in ((path, json.dumps(deck, indent=1, ensure_ascii=False)), (out / f"{deck['slug']}.txt", deck["moxfield"])):
        tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
        tmp.write_text(text)
        os.replace(tmp, p)
    return path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--commander", required=True)
    ap.add_argument("--core")
    ap.add_argument("--theme")
    ap.add_argument("--colors")
    ap.add_argument("--budget", type=float, default=100.0)
    ap.add_argument("--mode", choices=["owned", "wider"], default="owned")
    ap.add_argument("--no-write", action="store_true")
    a = ap.parse_args()
    cb = cardbase.load()
    if a.core:
        core = json.loads(Path(a.core).read_text())
    else:
        if not a.theme:
            sys.exit("Pass --core, or --theme (colors default to the commander's)")
        colors = colors_norm(a.colors) if a.colors else find_or_die(cb, a.commander).ci
        core = build_core(a.theme, colors, a.budget, a.mode, cb=cb)
    deck = finish(core, a.commander, cb=cb)
    path = None if a.no_write else write(deck)
    print(json.dumps({k: deck[k] for k in ["slug", "total", "counts", "spend", "valid", "errors", "warnings"]}, indent=1))
    if path:
        print(f"wrote {path} and {path.with_suffix('.txt')}", file=sys.stderr)
    sys.exit(0 if deck["valid"] else 2)


if __name__ == "__main__":
    main()
