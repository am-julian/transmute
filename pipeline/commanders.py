#!/usr/bin/env python3
"""Rank commanders for a core (Brewlab step 08).

A commander "makes a core card better" when they share enough rare Oracle tags (IDF-weighted,
using the rolled-up tag sets). Candidates must cover the core's colors; one extra color is
allowed and marked, with a count of owned on-theme cards it would unlock.

Usage: python3 pipeline/commanders.py --core data/cache/core-test.json [--limit 10] [--out ...]
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cardbase  # noqa: E402
from common import card_json, emit, load_prefs, owned_ok, quality  # noqa: E402
from taxonomy import COLOR_ORDER, THEMES  # noqa: E402

IDF_MIN = 3.0  # ignore tags on more than ~5% of legal cards (generic mechanics)
HELP_AT = 6.0  # shared-tag weight at which a card counts as "made better"
IGNORE = {"triggered-ability", "activated-ability", "static-ability", "evasion"}


def shared(cb, a, b) -> tuple[float, list[str]]:
    common = [s for s in (a.rolled & b.rolled)
              if s not in IGNORE and s not in cb.role_family and cb.idf.get(s, 0) >= IDF_MIN]
    return sum(cb.idf[s] for s in common), common


def synergy_tags(cb, c) -> frozenset[str]:
    return frozenset(s for s in c.rolled if s not in IGNORE and s not in cb.role_family and cb.idf.get(s, 0) >= IDF_MIN)


def support(cb, cmd, cards, core_ids=frozenset()) -> dict:
    """How much of `cards` works with `cmd`: shared rare tags (same-theme) plus feeding its needs."""
    rules = cb.active_needs(cmd)
    mine = synergy_tags(cb, cmd)
    helped, in_core, total = 0, 0, 0.0
    feeds, tags = Counter(), Counter()
    for card in cards:
        if card.oid == cmd.oid or not set(card.ci) <= set(cmd.ci):
            continue
        common = list(mine & card.rolled)
        w_tag = sum(cb.idf[s] for s in common) / HELP_AT
        w_feed, label = cb.feed(rules, card)
        w = w_tag + w_feed
        if w >= 1.0:
            helped += 1
            in_core += card.oid in core_ids
            total += min(2.0, w)
            if label and w_feed >= w_tag:
                feeds[label] += 1
            elif common:
                tags.update(common)
    reasons = [f"{n} {lab}" if lab[0].isupper() else f"{n} {lab}" for lab, n in feeds.most_common(2)]
    if len(reasons) < 2:
        reasons += [cb.tag_label.get(s, s).replace("-", " ") for s, _ in tags.most_common(2 - len(reasons))]
    return {"helped": helped, "in_core": in_core, "support": total, "reasons": reasons}


def rank_commanders(core: dict, limit: int = 6, cb=None, prefs=None) -> dict:
    """Score commanders against your owned spells in their colors; return owned and to-buy lists."""
    cb = cb or cardbase.load()
    prefs = prefs or load_prefs()
    colors = core["colors"]
    theme = core.get("theme")
    votes = prefs.get("votes", {})
    core_ids = {d["oid"] for d in core["cards"]}
    theme_tags = set()
    if theme:
        theme_tags = cb.theme_slugs[theme]["tight"] | cb.theme_slugs[theme]["broad"]
        for _, sl in cb.group_slugs[theme]:
            theme_tags |= sl
    owned_spells = [o for o in cb.owned() if owned_ok(o, prefs) and not o.is_land and not o.basic]

    scored = []
    for c in cb.cards.values():
        if not c.can_command or not set(colors) <= set(c.ci):
            continue
        extra = "".join(x for x in COLOR_ORDER if x in c.ci and x not in colors)
        if len(extra) > 1 or (not colors and len(c.ci) > 1):
            continue
        if not c.owned and c.usd is None:
            continue  # not buyable in paper
        if theme and not (c.themes.get(theme) or (c.tags & theme_tags)):
            continue
        r = support(cb, c, owned_spells, core_ids)
        theme_fit = {"tight": 1.0, "broad": 0.5}.get(c.themes.get(theme or "", ""), 0.0)
        score = 60 * min(1.0, r["support"] / 120) + 25 * theme_fit + 15 * quality(c.rank)
        if extra:
            score -= 5  # less focused; the unlock count says what you gain
        score += 8 * votes.get(f"commander:{c.name}", 0)
        unlock = 0
        if extra and theme:
            unlock = sum(1 for o in owned_spells if o.themes.get(theme)
                         and set(o.ci) <= set(c.ci) and not set(o.ci) <= set(colors))
        scored.append((score, c, r, extra, unlock))

    def row(t):
        score, c, r, extra, unlock = t
        why = f"{r['helped']} of your cards work with it"
        if r["in_core"]:
            why += f", {r['in_core']} already in the core"
        if r["reasons"]:
            why += f" ({' and '.join(r['reasons'])})"
        why += "."
        if extra:
            why += f" Adds {extra}: {unlock} more of your on-theme cards become legal."
        return card_json(c, score=max(0, min(99, round(score))), helped=r["helped"], in_core=r["in_core"],
                         wider=extra or None, unlock=unlock, why=why, theme_fit=c.themes.get(theme or ""))

    scored.sort(key=lambda t: (-t[0], t[1].rank or 10**9))
    owned = [row(t) for t in scored if t[1].owned][:limit]
    buy = [row(t) for t in scored if not t[1].owned][:limit]
    return {"colors": colors, "theme": theme, "owned": owned, "buy": buy}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--core", required=True)
    ap.add_argument("--limit", type=int, default=6)
    ap.add_argument("--out")
    a = ap.parse_args()
    emit(rank_commanders(json.loads(Path(a.core).read_text()), a.limit), a.out)


if __name__ == "__main__":
    main()
