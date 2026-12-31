#!/usr/bin/env python3
"""How fast the 50 precons in the simulated-games field are, by two things a card list shows: the average mana value of
the nonland cards, and how many of them are ramp. bracket.py compares a deck with these numbers to say which end of its
bracket it may play at. A rough heuristic: it says nothing about how good the cards are.

The Forge precons are read from Forge's own library (python3 pipeline/sim.py setup), or from a folder of the lists the
lab has played (data/sims/decks on the branch sims/daily), which holds the same lists.

Usage: python3 pipeline/bracket_speed.py [--decks FOLDER]     prints the PRECON_ lines for bracket.py"""
from __future__ import annotations

import re
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bracket  # noqa: E402
import cardbase  # noqa: E402
import sim  # noqa: E402
from common import card_json  # noqa: E402


def field(folder: Path | None) -> list[dict]:
    """The precons in the field: the ones in data/precons, then the ones from Forge."""
    out = [d for p in sorted((sim.DATA / "precons").glob("*.txt")) if p != sim.FIELD and (d := sim._precon(p))]
    for name in sim.FIELD.read_text().splitlines():
        if not name.strip() or name.startswith("#"):
            continue
        p = sim.FORGE / sim.FORGE_PRECONS / name.strip()
        if folder:
            title, year = re.sub(r"\s*\[.*", "", name), re.findall(r"\[(\d{4})\]", name)[0]
            stem = re.sub(r"[^a-z0-9]+", "-", f"{title} {year}".lower()).strip("-")
            p = next(iter(sorted(folder.glob(f"{stem}@*.dck"))), p)
        d = sim._forge(p) if p.exists() else None
        if not d:
            sys.exit(f"Missing: {name.strip()} (run python3 pipeline/sim.py setup, or give --decks)")
        out.append(d)
    return out


def main():
    folder = Path(sys.argv[sys.argv.index("--decks") + 1]) if "--decks" in sys.argv else None
    cb, speeds = cardbase.load(), []
    for d in field(folder):
        cards = []
        for qty, name in d["main"]:
            c = cb.find(name)
            if not c:
                sys.exit(f"{d['label']}: no card called {name}")
            cards += [card_json(c)] * qty
        speeds.append(bracket.speed(cards))
    print(f"# {len(speeds)} precons")
    for what, at in (("MV", 0), ("RAMP", 1)):
        low, mid, high = statistics.quantiles([s[at] for s in speeds], n=4, method="inclusive")
        print(f"PRECON_{what} = ({low:.2f}, {mid:.2f}, {high:.2f})")


if __name__ == "__main__":
    main()
