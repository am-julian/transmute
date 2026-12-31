#!/usr/bin/env python3
"""Build a deck core (Brewlab step 07): archetype + colors + budget -> ~70 cards, before any commander.

The core holds the mana base (owned nonbasics + basics) and the structural roles, ranked
theme-first. The remaining ~29 slots are left for whatever the commander asks for (finish.py).

Usage:
  python3 pipeline/core.py --theme reanimation --colors BG --budget 100 [--mode owned|wider]
         [--target ramp=12 --target land=38 ...] [--out data/cores/x.json]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cardbase  # noqa: E402
import fit  # noqa: E402
from common import card_json, colors_norm, emit, fits, load_prefs, owned_ok, pips, quality  # noqa: E402
from taxonomy import BASIC_FOR, DEFAULT_TARGETS, ROLE_ORDER, ROLES, THEMES  # noqa: E402

CORE_SIZE = 70
# ideal = as if you owned everything; finish = the best deck for up to the budget ("Finish" mode)
OWNED_BONUS = {"owned": 1.5, "wider": 0.1, "ideal": 0.0, "finish": 0.15}
BUY_CAP = {"owned": None, "wider": 5.0, "ideal": None, "finish": None}  # max price for a single suggested buy (None = budget)
PRICE_PENALTY = {"owned": 0.04, "wider": 0.04, "ideal": 0.0, "finish": 0.01}  # value lost per dollar of a buy
NONBASIC_CAP = {0: 8, 1: 8, 2: 14, 3: 20, 4: 24, 5: 26}


def theme_weight(card, theme: str | None) -> float:
    if not theme:
        return 0.0
    return {"tight": 1.0, "broad": 0.5}.get(card.themes.get(theme, ""), 0.0)


def group_of(cb, card, theme: str | None) -> str | None:
    if not theme:
        return None
    for label, slugs in cb.group_slugs[theme]:
        if card.tags & slugs:
            return label
    return None


# Role slots: card quality dominates, theme breaks ties. Theme slots: theme dominates.
WEIGHTS = {"role": (0.75, 3.0), "theme": (2.0, 1.5), "land": (1.0, 2.0)}


def value(card, theme, mode, extra: float = 0.0, kind: str = "theme") -> float:
    wt, wq = WEIGHTS[kind]
    v = wt * theme_weight(card, theme) + wq * quality(card.rank) + extra
    if card.owned:
        v += OWNED_BONUS[mode]
    else:
        v -= PRICE_PENALTY[mode] * (card.usd or 0)
    return v


def land_target(targets) -> int:
    lo, hi = targets["land"]
    return (lo + hi) // 2


class Picker:
    """Tracks chosen cards, role counts, and the buy budget."""

    def __init__(self, cb, colors, budget, mode, prefs):
        self.cb, self.colors, self.budget, self.mode, self.prefs = cb, colors, budget, mode, prefs
        self.chosen: dict[str, dict] = {}
        self.spend = 0.0
        never = {n.lower() for n in prefs.get("never", [])}
        cap = BUY_CAP[mode]
        self.pool = []
        for c in cb.cards.values():
            if c.basic or not fits(c, colors) or c.name.lower() in never:
                continue
            if owned_ok(c, prefs):
                self.pool.append(c)
            elif c.usd is not None and c.usd <= (cap if cap is not None else budget) and c.usd <= budget:
                if mode in ("ideal", "finish") and (c.rank is None or c.rank > 20000):
                    continue  # the ideal deck is built from cards people actually play
                self.pool.append(c)

    def can_take(self, c) -> bool:
        if c.oid in self.chosen:
            return False
        return owned_ok(c, self.prefs) or (c.usd is not None and self.spend + c.usd <= self.budget + 1e-9)

    def take(self, c, role: str | None, reason: str, forced=False) -> bool:
        if c.oid in self.chosen:
            return False
        buy = not owned_ok(c, self.prefs)
        if buy and not forced and not self.can_take(c):
            return False
        if buy:
            self.spend += c.usd or 0
        self.chosen[c.oid] = card_json(c, role=role, reason=reason, buy=buy)
        return True

    def count(self, role: str) -> int:
        if role == "land":
            return sum(1 for d in self.chosen.values() if d["role"] == "land")
        return sum(1 for d in self.chosen.values() if d["role"] == role)

    def physical(self, cb, lands_wanted: int) -> int:
        nonbasic = self.count("land")
        # Spells with a land back (MDFCs) don't stand in for lands: 38 real lands (eval round 2).
        return len(self.chosen) + max(0, lands_wanted - nonbasic)

    def nonland(self) -> int:
        return sum(1 for d in self.chosen.values() if d["role"] != "land")


def build_core(theme: str | None, colors: str, budget: float = 100.0, mode: str = "owned",
               targets: dict | None = None, size: int = CORE_SIZE, cb=None, prefs=None) -> dict:
    cb = cb or cardbase.load()
    prefs = prefs or load_prefs()
    colors = colors_norm(colors)
    tg = {**DEFAULT_TARGETS, **(targets or {})}
    lands_wanted = land_target(tg)
    p = Picker(cb, colors, budget, mode, prefs)
    warnings: list[str] = []

    # 1. Always-include list
    for name in prefs.get("always", []):
        c = cb.find(name)
        if c and fits(c, colors):
            role = next((r for r in ROLE_ORDER if r in c.roles), None)
            p.take(c, role, "On your always-include list", forced=True)

    # 2. Nonbasic lands you own (utility and fixing), capped so basics still cast your spells
    cap = NONBASIC_CAP[len(colors)]
    lands = [c for c in p.pool if c.is_land and not c.basic and owned_ok(c, prefs)]
    if len(colors) <= 1:  # pure fixers do nothing in mono-color
        lands = [c for c in lands if not ({"mana-fixing", "rainbow-land"} & c.rolled) or theme_weight(c, theme)]
    lands.sort(key=lambda c: -(value(c, theme, mode, kind="land") + fit.land_bonus(c, colors, landfall=theme == "landfall")))
    for c in lands[:cap]:
        g = group_of(cb, c, theme)
        p.take(c, "land", f"Owned land{': ' + g.lower() if g and theme_weight(c, theme) else ''}")

    # 3. Structural roles, theme-first
    for role in ROLE_ORDER:
        lo = tg[role][0]
        cands = sorted((c for c in p.pool if role in c.roles and not c.is_land),
                       key=lambda c: -value(c, theme, mode, kind="role"))
        for c in cands:
            if p.count(role) >= lo:
                break
            if not p.can_take(c):
                continue
            g = group_of(cb, c, theme)
            why = ROLES[role]["label"] if not g or not theme_weight(c, theme) else f"{ROLES[role]['label']} that is also {g.lower()}"
            p.take(c, role, why)
        if p.count(role) < lo:
            warnings.append(f"{ROLES[role]['label']}: {p.count(role)} of {lo} (pool or budget too thin)")

    # 4. Theme fill until the core (cards + basics still needed) reaches its size
    cands = sorted((c for c in p.pool if not c.is_land and theme_weight(c, theme) > 0), key=lambda c: -value(c, theme, mode))
    for c in cands:
        if p.physical(cb, lands_wanted) >= size:
            break
        if not p.can_take(c):
            continue
        role = next((r for r in ROLE_ORDER if r in c.roles), None)
        g = group_of(cb, c, theme) or THEMES[theme]["label"]
        p.take(c, role or "theme", g)

    # 5. Basics to the land target (MDFC land backs count)
    basics = basic_split(cb, p.chosen, colors, lands_wanted)

    out = summarize(cb, p, theme, colors, budget, mode, tg, basics, warnings, size)
    out["upgrades"] = upgrades(cb, p, theme, colors, budget - p.spend, prefs)
    return out


def upgrades(cb, p: Picker, theme, colors, budget_left: float, prefs, limit: int = 12) -> list[dict]:
    """Unowned cards that would rank above the median pick in their bucket, best value per dollar, within budget."""
    never = {n.lower() for n in prefs.get("never", [])}

    def raw(c, kind):  # value with no owned bonus and no price penalty
        wt, wq = WEIGHTS[kind]
        return wt * theme_weight(c, theme) + wq * quality(c.rank)

    buckets = {}
    for role in ROLE_ORDER:
        mine = [cb.cards[d["oid"]] for d in p.chosen.values() if d["role"] == role]
        buckets[role] = ("role", mine, lambda c, r=role: r in c.roles)
    mine_theme = [cb.cards[d["oid"]] for d in p.chosen.values()
                  if d["role"] != "land" and theme_weight(cb.cards[d["oid"]], theme) > 0]
    buckets["theme"] = ("theme", mine_theme, lambda c: theme_weight(c, theme) > 0)

    offers = {}
    for bucket, (kind, mine, member) in buckets.items():
        if not mine:
            continue
        vals = sorted(raw(c, kind) for c in mine)
        median = vals[len(vals) // 2]
        weakest = min(mine, key=lambda c: raw(c, kind))
        for c in cb.cards.values():
            if c.owned or c.basic or c.is_land or not c.usd or c.oid in p.chosen or c.name.lower() in never:
                continue
            if not fits(c, colors) or not member(c):
                continue
            v = raw(c, kind)
            if v <= median:
                continue
            score = (v - raw(weakest, kind)) / (c.usd ** 0.5)
            if c.oid not in offers or offers[c.oid][0] < score:
                offers[c.oid] = (score, c, bucket, weakest)
    out, spent = [], 0.0
    for score, c, bucket, weakest in sorted(offers.values(), key=lambda o: -o[0]):
        if spent + c.usd > budget_left:
            continue
        spent += c.usd
        label = ROLES[bucket]["label"] if bucket in ROLES else (THEMES[theme]["label"] if theme else "Theme")
        g = group_of(cb, c, theme) if bucket == "theme" else None
        out.append(card_json(c, role=bucket, buy=True, replaces=weakest.name,
                             reason=f"{g or label}; stronger than {weakest.name}"))
        if len(out) >= limit:
            break
    return out


def basic_split(cb, chosen: dict, colors: str, lands_wanted: int) -> dict[str, int]:
    nonbasic = sum(1 for d in chosen.values() if d["role"] == "land")
    need = max(0, lands_wanted - nonbasic)
    if not colors:
        return {"Wastes": need} if need else {}
    weight = {c: 0 for c in colors}
    for d in chosen.values():
        for c, n in pips(cb.cards[d["oid"]]).items():
            if c in weight:
                weight[c] += n
    raw_total = sum(weight.values())
    for c in colors:  # smooth so a splash color still gets enough basics for land-fetch ramp
        weight[c] += max(1, raw_total) * 0.2
    total = sum(weight.values())
    out = {c: max(1, round(need * (weight[c] or 1) / total)) for c in colors} if need else {}
    # fix rounding so the sum is exact
    while out and sum(out.values()) > need:
        k = max(out, key=out.get)
        out[k] -= 1
    while out and sum(out.values()) < need:
        k = max(colors, key=lambda c: weight[c])
        out[k] += 1
    return {BASIC_FOR[c]: n for c, n in out.items() if n > 0}


def summarize(cb, p: Picker, theme, colors, budget, mode, tg, basics, warnings, size) -> dict:
    cards = list(p.chosen.values())
    counts = {r: p.count(r) for r in ROLE_ORDER}
    mdfc = sum(1 for d in cards if d["role"] != "land" and cb.cards[d["oid"]].mdfc_land)
    counts["land"] = p.count("land") + sum(basics.values()) + mdfc
    counts["theme"] = sum(1 for d in cards if theme and cb.cards[d["oid"]].themes.get(theme))
    total = len(cards) + sum(basics.values())
    buys = [d for d in cards if d["buy"]]
    return {
        "kind": "core",
        "theme": theme,
        "theme_label": THEMES[theme]["label"] if theme else None,
        "colors": colors,
        "budget": budget,
        "mode": mode,
        "targets": tg,
        "size": total,
        "open_slots": 99 - total,
        "owned_count": sum(1 for d in cards if not d["buy"]) + sum(basics.values()),
        "buy_count": len(buys),
        "spend": round(p.spend, 2),
        "counts": counts,
        "mdfc_lands": mdfc,
        "basics": basics,
        "cards": sorted(cards, key=lambda d: (d["role"] or "", d["name"])),
        "buys": sorted(buys, key=lambda d: -(d["usd"] or 0)),
        "warnings": warnings,
    }


def parse_targets(items: list[str]) -> dict:
    out = {}
    for it in items or []:
        k, v = it.split("=")
        lo, _, hi = v.partition("-")
        out[k] = (int(lo), int(hi or lo))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--theme", required=True, choices=list(THEMES))
    ap.add_argument("--colors", required=True)
    ap.add_argument("--budget", type=float, default=100.0)
    ap.add_argument("--mode", choices=["owned", "wider", "ideal", "finish"], default="owned")
    ap.add_argument("--target", action="append", help="role=min[-max], e.g. ramp=12 or land=37-39")
    ap.add_argument("--out")
    a = ap.parse_args()
    emit(build_core(a.theme, a.colors, a.budget, a.mode, parse_targets(a.target)), a.out)


if __name__ == "__main__":
    main()
