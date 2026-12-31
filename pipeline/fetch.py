#!/usr/bin/env python3
"""Download Scryfall bulk files (Oracle Cards, Default Cards, Oracle Tags) into data/scryfall/.

Files are refreshed only when the local copy is older than MAX_AGE_HOURS (default 24).
Usage: python3 pipeline/fetch.py [--force]
"""
from __future__ import annotations

import json
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "scryfall"
TYPES = {"oracle_cards": "oracle-cards", "default_cards": "default-cards", "oracle_tags": "oracle-tags"}
MAX_AGE_HOURS = 24
HEADERS = {"User-Agent": "Transmute/2.0 (personal deckbuilder)", "Accept": "application/json"}


def get(url: str) -> bytes:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=300) as resp:
        return resp.read()


def fresh(path: Path) -> bool:
    return path.exists() and (time.time() - path.stat().st_mtime) < MAX_AGE_HOURS * 3600


def main(force: bool = False) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    targets = {kind: OUT / f"{stem}.jsonl.gz" for kind, stem in TYPES.items()}
    if not force and all(fresh(p) for p in targets.values()):
        print("Scryfall bulk files are fresh; skipping download.")
        return
    index = json.loads(get("https://api.scryfall.com/bulk-data"))
    for entry in index["data"]:
        kind = entry["type"]
        if kind not in targets:
            continue
        dest = targets[kind]
        if not force and fresh(dest):
            print(f"{kind}: fresh")
            continue
        url = entry.get("jsonl_download_uri") or entry.get("download_uri")
        print(f"{kind}: downloading {url}")
        tmp = dest.with_suffix(".part")
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=600) as resp, open(tmp, "wb") as fh:
            while chunk := resp.read(1 << 20):
                fh.write(chunk)
        tmp.replace(dest)
        (OUT / f"{TYPES[kind]}.updated_at").write_text(entry["updated_at"])
        time.sleep(0.2)


if __name__ == "__main__":
    main(force="--force" in sys.argv)
