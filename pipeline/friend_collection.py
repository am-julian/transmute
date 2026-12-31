#!/usr/bin/env python3
"""Build a friend's collection CSV (data/collections/<id>.csv, gitignored) from the card lists kept in the repo
(data/collection-sources/<id>/), so a new checkout can rebuild it. idle/ holds binders the builder may use freely,
decks/ the lists of decks the friend has built (Binder Type "deck"). Each file is one binder, named after the file.

Lines are ManaBox/Moxfield text: "1 Card Name (SET) 123" with an optional "*F*" for foil.

Usage: python3 pipeline/friend_collection.py r1
"""
from __future__ import annotations

import csv
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DATA  # noqa: E402

LINE = re.compile(r"^(\d+)\s+(.+?)\s+\(([A-Za-z0-9]+)\)\s+(\S+)(\s+\*[FE]\*)?\s*$")
HEADER = ["Binder Name", "Binder Type", "Name", "Set code", "Set name", "Collector number", "Foil", "Rarity", "Quantity",
          "ManaBox ID", "Scryfall ID", "Purchase price", "Misprint", "Altered", "Signed", "Condition", "Language", "Proxy",
          "Purchase price currency", "Added"]


def build(cid: str) -> Path:
    src = DATA / "collection-sources" / cid
    rows, bad = [], []
    for kind, btype in (("idle", "binder"), ("decks", "deck")):
        for f in sorted((src / kind).glob("*.txt")):
            for line in f.read_text().splitlines():
                if not line.strip():
                    continue
                m = LINE.match(line.strip())
                if not m:
                    bad.append(f"{f.name}: {line}")
                    continue
                qty, name, code, num, foil = m.groups()
                row = dict.fromkeys(HEADER, "")
                row.update({"Binder Name": f.stem, "Binder Type": btype, "Name": name, "Set code": code.upper(),
                            "Collector number": num, "Foil": "foil" if foil else "normal", "Quantity": qty,
                            "Language": "en", "Condition": "near_mint"})
                rows.append(row)
    out = DATA / "collections" / f"{cid}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=HEADER)
        w.writeheader()
        w.writerows(rows)
    print(f"{out}: {len(rows)} rows, {sum(int(r['Quantity']) for r in rows)} cards")
    for b in bad:
        print("skipped:", b)
    return out


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else "r1")
