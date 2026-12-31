#!/usr/bin/env python3
"""Find a home for a card (Brewlab step 06), and list valuable owned cards sitting in no deck.

Fit = synergy (40) + color match (30) + role need (30), per archetype.

Usage:
  python3 pipeline/home.py "Survival of the Fittest"
  python3 pipeline/home.py --idle [--min-usd 10]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cardbase  # noqa: E402
from common import DATA, DECKS, card_json, emit, find_or_die, load_prefs, owned_ok  # noqa: E402
from taxonomy import DEFAULT_TARGETS, ROLE_ORDER, ROLES, THEMES  # noqa: E402


def load_archetypes() -> dict:
    path = DATA / "archetypes.json"
    if not path.exists():
        from archetypes import score_themes

        return score_themes(with_commanders=False)
    return json.loads(path.read_text())


def decked_oids() -> set[str]:
    out = set()
    for p in (DECKS).glob("*.json"):
        d = json.loads(p.read_text())
        out.add(d["commander"]["oid"])
        out.update(c["oid"] for c in d["cards"])
    return out


def find_home(name: str, cb=None, prefs=None) -> dict:
    cb = cb or cardbase.load()
    prefs = prefs or load_prefs()
    card = find_or_die(cb, name)
    arch = load_archetypes()
    owned = [c for c in cb.owned() if owned_ok(c, prefs)]
    rows = []
    for t in arch["themes"]:
        key, colors = t["key"], t["colors"]
        # Synergy: payoff 40, enabler 28, sub-role member 18
        syn, why_syn = 0, ""
        if card.themes.get(key) == "tight":
            syn, why_syn = 40, "a payoff for it"
        elif card.themes.get(key) == "broad":
            syn, why_syn = 28, "an enabler for it"
        else:
            for label, slugs in cb.group_slugs[key]:
                if card.tags & slugs:
                    syn, why_syn = 18, f"one of its {label.lower()}"
                    break
        # Colors
        if set(card.ci) <= set(colors):
            col = 30
        elif set(card.ci) & set(colors):
            col = 15
        else:
            col = 0
        # Role need: how thin is this theme's owned pool in this card's role?
        need, why_need = 0, ""
        for role in ROLE_ORDER:
            if role not in card.roles:
                continue
            have = sum(1 for o in owned if role in o.roles and set(o.ci) <= set(colors) and key in o.themes)
            lo = DEFAULT_TARGETS[role][0]
            n = round(30 * max(0.0, 1 - have / (2 * lo)))
            if n > need:
                need, why_need = n, f"{key} decks in your colors have {have} on-theme {ROLES[role]['label'].lower()} cards"
        if syn == 0 and need == 0:
            continue
        score = syn + col + need
        bits = []
        if why_syn:
            bits.append(f"It is {why_syn}")
        payoffs = t["payoffs"]
        if syn:
            bits.append(f"{payoffs} of your cards are payoffs here")
        if why_need and need >= 10:
            bits.append(why_need.capitalize())
        rows.append({"key": key, "label": t["label"], "colors": colors, "score": score,
                     "synergy": syn, "color_match": col, "role_need": need,
                     "why": ". ".join(bits) + "."})
    rows.sort(key=lambda r: -r["score"])
    decked = decked_oids()
    return {"card": card_json(card, in_deck=card.oid in decked), "homes": rows[:6],
            "idle": idle(cb, prefs, decked=decked)[:10]}


def idle(cb=None, prefs=None, min_usd: float = 10.0, decked=None) -> list[dict]:
    cb = cb or cardbase.load()
    prefs = prefs or load_prefs()
    decked = decked if decked is not None else decked_oids()
    cards = [c for c in cb.owned() if c.oid not in decked and (c.usd or 0) >= min_usd and not c.basic]
    cards.sort(key=lambda c: -(c.usd or 0))
    return [card_json(c, themes=sorted(c.themes)) for c in cards]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("card", nargs="?")
    ap.add_argument("--idle", action="store_true")
    ap.add_argument("--min-usd", type=float, default=10.0)
    ap.add_argument("--out")
    a = ap.parse_args()
    if a.idle or not a.card:
        emit(idle(min_usd=a.min_usd), a.out)
    else:
        emit(find_home(a.card), a.out)


if __name__ == "__main__":
    main()
