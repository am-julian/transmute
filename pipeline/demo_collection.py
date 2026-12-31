#!/usr/bin/env python3
"""Write the public demo's sample collection (data/collections/demo.csv), the cards a guest's builds come from.

Nobody's real cards: the precons kept in data/precons/ plus the most-played inexpensive cards in print, the kind of
pile a few years of buying precons and cheap singles leaves. No purchase prices. The file is committed, so the demo's
decks don't shift when prices or play rates do; run this again on purpose to refresh it.

Usage: python3 pipeline/demo_collection.py [--staples 1400] [--lands 150] [--max-usd 2]
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cardbase  # noqa: E402
from common import DATA  # noqa: E402

OUT = DATA / "collections" / "demo.csv"
PRECONS = DATA / "precons"
LINE = re.compile(r"^(\d+)\s+(.+?)(?:\s+[(\[].*)?$")  # "1 Card Name (Borderless) [ECC] (F)"


def precon_cards() -> list[tuple[str, str]]:
    """(binder, card name) for every card in the precon lists (forge-field.txt names decks, not cards)."""
    out = []
    for f in sorted(PRECONS.glob("*.txt")):
        if f.name == "forge-field.txt":
            continue
        for line in f.read_text().splitlines():
            m = LINE.match(line.strip())
            if m:
                out.append((f"Precon: {f.stem.replace('-', ' ')}", m.group(2).strip()))
    return out


def build(staples: int, lands: int, max_usd: float) -> list[tuple[str, str]]:
    cb = cardbase.load()
    rows, have = [], set()
    for binder, name in precon_cards():
        c = cb.find(name)
        if c and not c.basic and c.name not in have:
            have.add(c.name)
            rows.append((binder, c.name))
    cheap = sorted((c for c in cb.cards.values() if c.rank and c.usd is not None and c.usd <= max_usd and not c.basic),
                   key=lambda c: (c.rank, c.name))
    for binder, want, is_land in (("Staples", staples, False), ("Lands", lands, True)):
        n = 0
        for c in cheap:
            if n >= want:
                break
            if ("Land" in c.type_line) != is_land or c.name in have:
                continue
            have.add(c.name)
            rows.append((binder, c.name))
            n += 1
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--staples", type=int, default=1400)
    ap.add_argument("--lands", type=int, default=150)
    ap.add_argument("--max-usd", type=float, default=2.0)
    a = ap.parse_args()
    rows = build(a.staples, a.lands, a.max_usd)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["Binder Name", "Binder Type", "Name", "Quantity"])
        w.writerows((b, "binder", n, 1) for b, n in rows)
    print(f"{OUT}: {len(rows)} cards")


if __name__ == "__main__":
    main()
