#!/usr/bin/env python3
"""How many people left an email to hear when Transmute opens (data/waitlist.jsonl, written by src/lib/waitlist.ts).

Usage: python3 pipeline/waitlist.py count     the number, and nothing else: the addresses are never printed
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DATA  # noqa: E402

FILE = DATA / "waitlist.jsonl"


def count() -> int:
    emails = set()
    for line in FILE.read_text().splitlines() if FILE.exists() else []:
        try:
            emails.add(json.loads(line)["email"])
        except (ValueError, KeyError, TypeError):
            continue
    return len(emails)


if __name__ == "__main__":
    if sys.argv[1:] != ["count"]:
        sys.exit(__doc__)
    print(count())
