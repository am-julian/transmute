#!/usr/bin/env python3
"""Score the themes the owner's collection is deep in (Brewlab steps 04-05) -> data/archetypes.json.

Score formula is the one from the original build_archetypes.py:
  3.0*payoffs + 0.35*all + 2.0*payoff_quality + 0.5*all_quality + 0.02*market_usd
Each theme also gets its color concentration, a core-depth bar, sub-role groups, anchor
cards, and owned / to-buy commander suggestions from a default core.

Usage: python3 pipeline/archetypes.py [--no-commanders]
"""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cardbase  # noqa: E402
from commanders import rank_commanders  # noqa: E402
from common import DATA, card_json, emit, load_prefs, owned_ok, quality  # noqa: E402
from core import build_core  # noqa: E402
from taxonomy import COLOR_ORDER, THEMES  # noqa: E402

DEPTH_FULL = 60


def concentration(cards) -> tuple[str, dict[str, int]]:
    touch = {c: 0 for c in COLOR_ORDER}
    for c in cards:
        for x in c.ci:
            touch[x] += 1
    ranked = sorted(touch.items(), key=lambda kv: -kv[1])
    lead = ranked[0][1] if ranked else 0
    keep = [c for c, n in ranked if n > 0 and n >= 0.4 * lead][:3]
    return "".join(c for c in COLOR_ORDER if c in keep), touch


def score_themes(cb=None, prefs=None, with_commanders=True) -> dict:
    cb = cb or cardbase.load()
    prefs = prefs or load_prefs()
    votes = prefs.get("votes", {})
    owned = [c for c in cb.owned() if owned_ok(c, prefs)]
    themes = []
    for key, spec in THEMES.items():
        members = [c for c in owned if key in c.themes]
        tight = [c for c in members if c.themes[key] == "tight"]
        q_t = sum(quality(c.rank) for c in tight)
        q_a = sum(quality(c.rank) for c in members)
        usd = sum(c.usd or 0 for c in members)
        score = 3.0 * len(tight) + 0.35 * len(members) + 2.0 * q_t + 0.5 * q_a + 0.02 * usd
        score *= 1.0 + 0.2 * votes.get(f"theme:{key}", 0)
        colors, touch = concentration(members)
        in_colors = [c for c in members if set(c.ci) <= set(colors)]
        ranks = sorted(c.rank for c in members if c.rank)
        groups = []
        for label, slugs in cb.group_slugs[key]:
            g = sorted((c for c in owned if c.tags & slugs and set(c.ci) <= set(colors) and not c.basic),
                       key=lambda c: (c.rank or 10**9))
            if g:
                groups.append({"label": label, "count": len(g),
                               "cards": [card_json(c, note=_note(cb, c, slugs)) for c in g[:8]]})
        anchors = sorted(tight or members, key=lambda c: (c.is_land and key != "landfall", c.rank or 10**9))[:10]
        themes.append({
            "key": key,
            "label": spec["label"],
            "score": round(score, 1),
            "payoffs": len(tight),
            "cards": len(members),
            "in_colors": len(in_colors),
            "depth": min(DEPTH_FULL, len(in_colors)),
            "depth_full": DEPTH_FULL,
            "median_rank": ranks[len(ranks) // 2] if ranks else None,
            "market_usd": round(usd, 2),
            "colors": colors,
            "touch": touch,
            "summary": _summary(spec["label"], len(members), len(in_colors), colors, groups),
            "groups": groups,
            "anchors": [card_json(c) for c in anchors],
            "vote": votes.get(f"theme:{key}", 0),
        })
    themes.sort(key=lambda t: -t["score"])
    if with_commanders:
        for t in themes:
            core = build_core(t["key"], t["colors"], 100, "owned", cb=cb, prefs=prefs)
            ranked = rank_commanders(core, limit=3, cb=cb, prefs=prefs)
            t["commanders"] = {"owned": ranked["owned"], "buy": ranked["buy"]}
    return {
        "owned_cards": len(owned),
        "untagged_owned": cb.untagged_owned,
        "themes": themes,
    }


def _note(cb, c, slugs) -> str:
    hit = sorted(c.tags & slugs, key=lambda s: -cb.idf.get(s, 0))
    return cb.tag_label.get(hit[0], hit[0]).replace("-", " ") if hit else ""


def _summary(label, n, n_in, colors, groups) -> str:
    names = {"W": "white", "U": "blue", "B": "black", "R": "red", "G": "green"}
    col = "/".join(colors) if colors else "colorless"
    thin = [g["label"].lower() for g in groups if g["count"] < 4]
    strong = [g["label"].lower() for g in sorted(groups, key=lambda g: -g["count"])[:2]]
    s = f"{n} of your cards are {label.lower()} cards. {n_in} sit in {col}, so the theme lives there."
    if strong:
        s += f" Strong on {' and '.join(strong)}."
    if thin:
        s += f" Thin on {', '.join(thin)}."
    return s.replace("are reanimation and graveyard cards", "care about the graveyard")


def main():
    out = score_themes(with_commanders="--no-commanders" not in sys.argv)
    emit(out, str(DATA / "archetypes.json"))
    for t in out["themes"]:
        own = ", ".join(c["name"] for c in t.get("commanders", {}).get("owned", []))
        print(f"{t['score']:7.1f}  {t['label']:28} {t['colors'] or 'C':4} payoffs={t['payoffs']:3} all={t['cards']:3} "
              f"depth={t['depth']}/{t['depth_full']}  owned cmdrs: {own}")


if __name__ == "__main__":
    main()
