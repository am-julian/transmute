#!/usr/bin/env python3
"""Write data/collection.json for the Collection page: one row per ManaBox printing plus stats.

Replaces the old TypeScript index build (which called the Scryfall search API); everything
now comes from the cached bulk files via cardbase.

Usage: python3 pipeline/collection.py [--label "ManaBox export"]
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cardbase  # noqa: E402
from common import DATA, write_whole  # noqa: E402


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def build(label: str = "ManaBox export", cb=None) -> dict:
    cb = cb or cardbase.load()
    raw = cardbase.COLLECTION.read_bytes()
    rows = list(csv.DictReader(io.StringIO(raw.decode(), newline="")))
    cards, unresolved = [], 0
    seen_keys: dict[str, int] = {}  # a list can repeat a printing on separate lines: keys stay unique
    by_set = None  # (set, collector number) -> Scryfall ID, for lists with no Scryfall ID column (a friend's export)
    for r in rows:
        sid = r.get("Scryfall ID", "")
        if not sid and r.get("Set code"):
            if by_set is None:
                by_set = {(v["set"].lower(), str(v["number"])): k for k, v in cb.printings.items() if v.get("set")}
            sid = by_set.get((r["Set code"].lower(), str(r.get("Collector number", ""))), "")
        pr = cb.printings.get(sid)
        oid = pr["oid"] if pr else cb.by_name.get(r["Name"].lower())
        c = cb.cards.get(oid) if oid else None
        if not c:
            unresolved += 1
            continue
        foil = r.get("Foil") or "normal"
        price = (pr.get("usd_foil") if foil != "normal" else pr.get("usd")) if pr else None
        if price is None and pr:
            price = pr.get("usd") or pr.get("usd_foil")
        if price is None:
            price = c.usd
        key = f"{sid or c.name + ':' + r.get('Set code', '') + ':' + r.get('Collector number', '')}:{foil}:{r.get('Binder Name', '')}"
        seen_keys[key] = seen_keys.get(key, 0) + 1
        cards.append({
            "key": key if seen_keys[key] == 1 else f"{key}#{seen_keys[key]}",
            "scryfallId": sid,
            "name": c.name,
            "set": pr["set"] if pr else r.get("Set code", "").upper(),
            "setName": pr["set_name"] if pr else r.get("Set name", ""),
            "collectorNumber": pr["number"] if pr else r.get("Collector number", ""),
            "foil": foil,
            "rarity": (pr or {}).get("rarity") or r.get("Rarity", ""),
            "quantity": int(r.get("Quantity") or 1),
            "binder": r.get("Binder Name", ""),
            "manaCost": c.mana_cost,
            "cmc": c.cmc,
            "typeLine": c.type_line,
            "oracleText": c.text,
            "colorIdentity": list(c.ci),
            "image": (pr or {}).get("image") or c.image,
            "imageLarge": (pr or {}).get("image_large") or c.image,
            "priceUsd": price,
            "cheapestUsd": c.usd,  # the cheapest paper printing of the card, owned or not
            "purchasePrice": _num(r.get("Purchase price")),
            "themes": sorted(c.themes),
            "roles": list(c.roles),
        })
    return {"generatedAt": datetime.now(timezone.utc).isoformat(), "sourceLabel": label,
            "csv": hashlib.sha256(raw).hexdigest(),  # the list these rows came from: src/app/api/bootstrap/route.ts checks it
            "stats": stats(cards, unresolved), "cards": cards}


def stats(cards: list[dict], unresolved: int) -> dict:
    copies = sum(c["quantity"] for c in cards)
    market = sum((c["priceUsd"] or c["purchasePrice"] or 0) * c["quantity"] for c in cards)
    paid = sum((c["purchasePrice"] or 0) * c["quantity"] for c in cards)
    binders, colors, rarities = Counter(), Counter({k: 0 for k in "WUBRGC"}), Counter()
    for c in cards:
        binders[c["binder"]] += c["quantity"]
        rarities[c["rarity"]] += c["quantity"]
        for x in c["colorIdentity"] or ["C"]:
            colors[x] += c["quantity"]
    valuable = sorted((c for c in cards if (c["priceUsd"] or 0) > 0), key=lambda c: -c["priceUsd"])[:8]
    return {
        "rows": len(cards) + unresolved,
        "unique": len({c["name"].lower() for c in cards}),
        "copies": copies,
        "unresolved": unresolved,
        "marketValue": round(market, 2),
        "purchaseValue": round(paid, 2),
        "binders": [{"name": k, "count": v} for k, v in binders.most_common()],
        "colors": [{"color": k, "count": colors[k]} for k in "WUBRGC"],
        "rarities": [{"rarity": k, "count": v} for k, v in rarities.most_common() if k],  # a plain list has none
        "valuable": [{"name": c["name"], "scryfallId": c["scryfallId"], "priceUsd": c["priceUsd"], "image": c["image"]}
                     for c in valuable],
    }


def main():
    label = sys.argv[sys.argv.index("--label") + 1] if "--label" in sys.argv else "ManaBox export"
    out = build(label)
    write_whole(cardbase.COLLECTION_JSON, json.dumps(out, ensure_ascii=False))
    s = out["stats"]
    print(f"collection.json: {s['rows']} rows, {s['unique']} unique, {s['copies']} copies, "
          f"${s['marketValue']:.0f} market, {s['unresolved']} unresolved")


if __name__ == "__main__":
    main()
