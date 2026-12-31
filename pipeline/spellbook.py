#!/usr/bin/env python3
"""Commander Spellbook (commanderspellbook.com): the combos in a decklist.

find(commanders, cards) asks its find-my-combos endpoint which combos the list already holds, and which are one card
away. Used on import: the combos a deck is built around come from Spellbook rather than Claude's guess, the
plan is drafted around them, and Upgrade never cuts a piece. Only card names are sent. None if it can't be reached.

Usage: python3 pipeline/spellbook.py "Commander" "Card A" "Card B" ...
"""
from __future__ import annotations

import json
import sys
import time
import urllib.request

URL = "https://backend.commanderspellbook.com/find-my-combos?limit=100"
TIMEOUT = 25
NEAR = 12  # one-card-away combos kept, most popular first
PAGES = 20  # the most pages find(every=True) reads


def _combo(v: dict, commanders: set[str]) -> dict:
    return {"cards": [u["card"]["name"] for u in v.get("uses", [])],
            "how": ", ".join(p["feature"]["name"] for p in v.get("produces", []))[:200],
            "needs": len(v.get("requires") or []),  # other cards of some kind it takes, like a sacrifice outlet
            "id": v.get("id"), "popularity": v.get("popularity") or 0}


def _read(r, until: float | None) -> bytes:
    """The whole answer. With a deadline, a slow one is given up on rather than waited for."""
    if until is None:
        return r.read()
    out = b""
    while chunk := r.read1(65536):
        out += chunk
        if time.monotonic() > until:
            raise TimeoutError("out of time")
    return out


def find(commanders: list[str], cards: list[str], every: bool = False, within: float | None = None) -> dict | None:
    """{"included": [combo], "near": [combo + "missing"]} or None if Spellbook can't be reached.
    every: read the pages after the first too, so no combo in the list is missed behind a long line of near ones, and
    give each included one everything it makes, as a list ("makes"). within: seconds for all of it, else None."""
    body = {"commanders": [{"card": n, "quantity": 1} for n in commanders],
            "main": [{"card": n, "quantity": 1} for n in cards if n not in commanders]}
    url, res = URL, {"included": [], "almostIncluded": []}
    until = None if within is None else time.monotonic() + within
    for _ in range(PAGES if every else 1):
        req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "Accept": "application/json",
                                              "User-Agent": "transmute-deckbuilder"})
        try:
            left = TIMEOUT if until is None else until - time.monotonic()
            if left <= 0:
                raise TimeoutError("out of time")
            with urllib.request.urlopen(req, timeout=min(TIMEOUT, left)) as r:
                data = json.loads(_read(r, until))
        except Exception as e:  # noqa: BLE001
            print(f"spellbook: unreachable: {e}", file=sys.stderr)
            return None
        page = data.get("results", data)
        for k in res:
            res[k] += page.get(k) or []
        url = data.get("next") or ""
        if not url.startswith(URL.split("?")[0]):
            break
    have = set(commanders) | set(cards)
    cmds = set(commanders)
    made = lambda v: {"makes": [p["feature"]["name"] for p in v.get("produces", [])]} if every else {}  # noqa: E731
    included = sorted(({**_combo(v, cmds), **made(v)} for v in res.get("included") or []), key=lambda c: -c["popularity"])
    near = []
    for v in sorted(res.get("almostIncluded") or [], key=lambda v: -(v.get("popularity") or 0))[:NEAR]:
        c = _combo(v, cmds)
        c["missing"] = [n for n in c["cards"] if n not in have]
        near.append(c)
    return {"included": included, "near": near}


if __name__ == "__main__":
    print(json.dumps(find([sys.argv[1]], sys.argv[2:]), indent=1))
