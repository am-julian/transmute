"""Shared helpers for the deck pipeline."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fit  # noqa: E402
from cardbase import COLLECTION_ID, COLLECTION_JSON, DECKS, Card, CardBase  # noqa: E402,F401
from taxonomy import COLOR_ORDER, ROLE_ORDER  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
PREFS = DATA / "prefs.json"
DEFAULT_PREFS = {
    "always": ["Sol Ring", "Arcane Signet"],
    "never": [],
    "use_trading": True,
    "votes": {},  # "commander:<name>" or "theme:<key>" -> +1 / -1
}


def load_prefs() -> dict:
    prefs = dict(DEFAULT_PREFS)
    if COLLECTION_ID == "demo":  # the public demo's sample collection: the owner's lists and votes don't shape it
        return prefs
    if PREFS.exists():
        prefs.update(json.loads(PREFS.read_text()))
    return prefs


def quality(rank: int | None) -> float:
    """EDHREC popularity, 1.0 at rank 1, ~0.5 at 2000, ~0.1 at 20000."""
    if rank is None:
        return 0.1
    return 1.0 / (1.0 + rank / 2000.0)


def fits(card: Card, colors: str) -> bool:
    """In the color identity, and not a card that can't work in these colors (fit.dead)."""
    if not set(card.ci) <= set(colors):
        return False
    return fit.dead(card, colors) is None


def primary_role(card: Card) -> str | None:
    if card.is_land or card.mdfc_land:
        return "land"
    for r in ROLE_ORDER:
        if r in card.roles:
            return r
    return None


class UserError(ValueError):
    """A problem the player can fix (a typo, an unknown playstyle): shown as written, with optional suggestions."""

    def __init__(self, message: str, suggestions: list[str] | None = None):
        super().__init__(message)
        self.suggestions = suggestions or []


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def colors_norm(colors: str) -> str:
    up = colors.upper().replace("C", "")
    return "".join(c for c in COLOR_ORDER if c in up)


def pips(card: Card) -> dict[str, int]:
    out = {c: 0 for c in COLOR_ORDER}
    for sym in re.findall(r"\{([^}]+)\}", card.mana_cost or ""):
        for c in COLOR_ORDER:
            if c in sym:
                out[c] += 1
    return out


def card_json(card: Card, **extra) -> dict:
    d = {
        "oid": card.oid,
        "name": card.name,
        "ci": card.ci,
        "type": card.type_line,
        "cost": card.mana_cost,
        "cmc": card.cmc,
        "rank": card.rank,
        "usd": card.usd,
        "image": card.own_image or card.image,
        "owned": card.owned,
        "binders": list(card.binders),
        "set": card.own_set or card.set,
        "number": card.own_number or card.number,
        "roles": list(card.roles),
    }
    d.update(extra)
    return d


def owned_ok(card: Card, prefs: dict) -> bool:
    """Owned and usable (Trading-binder-only cards only when prefs allow)."""
    return card.owned and (prefs.get("use_trading", True) or not card.trading_only)


def emit(obj, out: str | None):
    text = json.dumps(obj, indent=1, ensure_ascii=False)
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(text)
    else:
        print(text)


def find_or_die(cb: CardBase, name: str) -> Card:
    c = cb.find(name)
    if not c:
        sys.exit(f"Unknown or ambiguous card: {name}")
    return c
