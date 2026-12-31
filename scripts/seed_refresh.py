#!/usr/bin/env python3
"""Refresh the code-owned data on the Fly volume from the image's seed, on every boot (go-live).

The volume (/app/data) is the source of truth for what the site writes at runtime; the seed (/app/seed, the repo's
data/ baked into the image) is the source of truth for what the code builds: decks, plans, lessons, the card-fit
cache, eval rounds. Before this, the seed was copied only on first boot, so re-planned decks never reached the site.

The rule, per file under CODE_OWNED: the seed wins when this image changed the file since the last refresh (its
checksum differs from the one in data/.seed-manifest.json); otherwise the volume's copy stays, so a deck rebuilt,
renamed or deleted on the site is left alone until the code changes that same file. A volume file the seed
overwrites is backed up first to data/.seed-backup/<time>/. Files are never deleted. Idempotent: a second boot of
the same image copies nothing. Data safety beats freshness, so the site's copy stays (and the log says so) when:
  - the volume's file is newer than the seed's (edited on the site after the code's version was made), or
  - the volume no longer has the file (deleted or renamed on the site): it's never brought back. A file new in the
    code is still copied: with a manifest, one the last image didn't have; on the first boot with this script (no
    manifest yet), one whose seed copy is newer than data/.seeded (changed after the volume was first seeded).
A copied file keeps the seed's modification time, so a later edit on the site reads as newer.

Never touched (written at runtime): prefs.json (the owner's settings and votes), ratings.jsonl, feedback.jsonl,
evals/<rater>.json (everyone's ratings), collection.csv and collections/ (uploads), collection*.json and
archetypes.json (rebuilt from the collection), cache/*.pkl, scryfall/, sims/, validation/. Two files in those
folders are the code's all the same: collections/demo.csv (the public demo's sample collection) and
sims/rankings.json (the rankings page's data, committed after a batch).

Two special cases:
  evals/state.json  the round (assign, order, kind, round) is code's, set with `evals.py assign`; whether eval mode
                    is on (active, started) is the site's, toggled on the Eval page. When the seed changes it, take
                    the seed's round and keep the site's on/off if it's the same round.
  decks under eval  while eval mode is on, the round's decks are frozen: they aren't refreshed (logged).

Usage: python3 scripts/seed_refresh.py [seed_dir] [data_dir]   (defaults /app/seed /app/data)
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import time
from pathlib import Path

CODE_OWNED = ["decks", "plans", "lessons", "cache/cardfit", "evals", "collection-sources", "precons", "human",
              "demo_owned.csv", "links.json", "testset.json", "collections/demo.csv", "sims/rankings.json"]
NEVER = ("prefs.json", "ratings.jsonl", "feedback.jsonl")  # belt and braces: runtime files, wherever they turn up
EVAL_STATE = "evals/state.json"
MANIFEST = ".seed-manifest.json"


def _sum(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _code_owned(rel: str) -> bool:
    if Path(rel).name in NEVER or "__pycache__" in rel:
        return False
    if rel.startswith("evals/"):  # the round files and archived rounds; never a rater's ratings
        parts = rel.split("/")
        return rel == EVAL_STATE or (len(parts) > 2 and parts[1].startswith("round"))
    return any(rel == c or rel.startswith(c + "/") for c in CODE_OWNED)


def _read_json(p: Path, default):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return default


def _write(dst: Path, data: bytes):
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".seed-tmp")
    tmp.write_bytes(data)
    os.replace(tmp, dst)  # atomic: the app never reads half a file


def _merge_state(seed: Path, live: Path) -> bytes:
    new, cur = _read_json(seed, {}), _read_json(live, {})
    if cur and cur.get("round") == new.get("round"):
        for k in ("active", "started"):
            if k in cur:
                new[k] = cur[k]
    return (json.dumps(new, indent=1) + "\n").encode()


def refresh(seed: Path, data: Path) -> dict:
    old = _read_json(data / MANIFEST, {})
    st = _read_json(data / EVAL_STATE, {})
    frozen = {f"decks/{s}.{ext}" for s in st.get("order", []) for ext in ("json", "txt")} if st.get("active") else set()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    first = not old  # no manifest yet: the first boot with this script
    marker = data / ".seeded"
    seeded_at = marker.stat().st_mtime if marker.exists() else 0.0  # when the volume was first seeded
    manifest, copied, kept_frozen, kept_site = {}, [], [], []
    for p in sorted(seed.rglob("*")):
        rel = p.relative_to(seed).as_posix()
        if not p.is_file() or p.is_symlink() or not _code_owned(rel):
            continue
        h = manifest[rel] = _sum(p)
        if old.get(rel) == h:
            continue  # the code didn't change it: the volume's copy (edited, or deleted, on the site) stays
        dst = data / rel
        body = _merge_state(p, dst) if rel == EVAL_STATE else p.read_bytes()
        if dst.exists() and dst.read_bytes() == body:
            continue
        if rel in frozen:
            kept_frozen.append(rel)
            manifest[rel] = old.get(rel, "")  # try again on the boot after the round ends
            continue
        if rel != EVAL_STATE:  # the eval state is merged above: the site's on/off is kept either way
            if not dst.exists():
                # Gone from the volume: deleted or renamed on the site, unless it's new in the code. Never bring back
                # a file the site removed. With a manifest, "new" means the last image didn't have it; on the first
                # boot, that the seed's copy changed after the volume was first seeded.
                gone = rel in old if not first else p.stat().st_mtime <= seeded_at
                if gone:
                    kept_site.append(f"{rel} (removed on the site)")
                    continue
            elif dst.stat().st_mtime > p.stat().st_mtime:
                # Changed on the site after the code's copy was made: the site's edit stays. Data safety beats
                # freshness; the manifest records the seed so this isn't asked again until the code changes it.
                kept_site.append(f"{rel} (edited on the site)")
                continue
        if dst.exists():
            bak = data / ".seed-backup" / stamp / rel
            bak.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dst, bak)
        _write(dst, body)
        st_ = p.stat()
        os.utime(dst, (st_.st_atime, st_.st_mtime))  # the seed's time, so a later edit on the site reads as newer
        copied.append(rel)
    _write(data / MANIFEST, json.dumps(manifest, indent=1, sort_keys=True).encode())
    return {"copied": copied, "frozen": kept_frozen, "kept": kept_site}


def main():
    seed = Path(sys.argv[1] if len(sys.argv) > 1 else "/app/seed")
    data = Path(sys.argv[2] if len(sys.argv) > 2 else "/app/data")
    if not seed.is_dir():
        print(f"seed-refresh: no seed at {seed}; nothing to do")
        return
    out = refresh(seed, data)
    print(f"seed-refresh: {len(out['copied'])} file(s) from the image"
          + (f" ({', '.join(out['copied'][:8])}{', ...' if len(out['copied']) > 8 else ''})" if out["copied"] else "")
          + (f"; {len(out['frozen'])} frozen by the eval round, left as they are" if out["frozen"] else ""))
    for k in out["kept"]:
        print(f"seed-refresh: kept the site's copy of {k}")


if __name__ == "__main__":
    main()
