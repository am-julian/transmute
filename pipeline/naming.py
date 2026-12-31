"""Deck titles and family links.

A deck's slug is its internal id and never changes. Its title is what people see, and they can rename it. New decks get
a title by these rules (Dec 22):

  first deck of a commander       "Ghalta"
  every other deck                "Ghalta v2", "Ghalta v3", ...
  an upgrade                      "<its base's title> $100 Upgrade", "... $0 Upgrade" when nothing is bought
  an imported list                "Ghalta - Imported", then "Ghalta - Imported (1)", "(2)", ...

Each deck also stores its deck_type ("base", "upgrade" or "import") and, for an upgrade, its parent: the slug of the deck it
upgrades. A base can have any number of upgrades, one per budget. Decks saved before titles existed get the same
title from their slug when read (display_title), so nothing needs migrating.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from common import DECKS, write_whole

_BUDGET_TAG = re.compile(r"--b\d+(?:-\d+)?(?=--finish$)")


def short(commander: str) -> str:
    """"Ghalta, Primal Hunger" -> "Ghalta"; partners keep both: "Thrasios + Tymna"."""
    return " + ".join(n.split(" // ")[0].split(",")[0].strip() for n in commander.split(" + "))


def kind_of(d: dict, slug: str | None = None) -> str:
    if d.get("deck_type"):
        return d["deck_type"]
    s = slug or d.get("slug") or ""
    b = d.get("build") or ("finish" if s.endswith("--finish") else "imported" if "--imported" in s else "free")
    return "import" if b == "imported" else "upgrade" if b == "finish" else "base"


def parent_of(d: dict, slug: str | None = None) -> str | None:
    """The base an upgrade came from: stored, or (older decks) its slug without the budget tag and "--finish"."""
    if kind_of(d, slug) != "upgrade":
        return None
    if d.get("parent"):
        return d["parent"]
    s = slug or d.get("slug") or ""
    return _BUDGET_TAG.sub("", s)[: -len("--finish")] if s.endswith("--finish") else None


def upgrade_title(base_title: str, budget: float | int | None) -> str:
    b = int(round(float(budget if budget is not None else 100)))
    return f"{base_title} ${b} Upgrade"


_OLD_ZERO = " Binder-Only Upgrade"  # what a $0 upgrade was called until Dec 30, 2026


def _renamed(d: dict, slug: str) -> bool:
    """Whether a stored title is the old automatic one of a $0 upgrade: "<its base's title> Binder-Only Upgrade". One
    that someone typed is theirs, whatever it says."""
    t = d["title"]
    if not t.endswith(_OLD_ZERO) or kind_of(d, slug) != "upgrade" or float(d.get("budget") or 0) != 0:
        return False
    parent = parent_of(d, slug)
    name = short((d.get("commander") or {}).get("name") or "")
    p = DECKS / f"{parent}.json" if parent else None
    bases = {_base_title(name, parent or slug)}
    if p and p.exists():
        bases.add(display_title(json.loads(p.read_text()), parent))
    return t[: -len(_OLD_ZERO)] in bases


def _decks_of(commander: str, skip: str | None = None) -> list[tuple[str, dict]]:
    out = []
    for p in DECKS.glob("*.json"):
        if p.stem == skip:
            continue
        try:
            d = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if (d.get("commander") or {}).get("name") == commander:
            out.append((p.stem, d))
    return out


def display_title(d: dict, slug: str | None = None) -> str:
    """The title to show: the stored one, else what the naming rules give from the slug (decks saved before titles)."""
    s = slug or d.get("slug") or ""
    if d.get("title"):
        return upgrade_title(d["title"][: -len(_OLD_ZERO)], 0) if _renamed(d, s) else d["title"]
    name = short((d.get("commander") or {}).get("name") or s)
    k = kind_of(d, s)
    if k == "import":
        m = re.search(r"--imported-(\d+)$", s)
        return f"{name} - Imported" + (f" ({int(m.group(1)) - 1})" if m else "")
    if k == "upgrade":
        parent = parent_of(d, s)
        p = DECKS / f"{parent}.json" if parent else None
        base = display_title(json.loads(p.read_text()), parent) if p and p.exists() else _base_title(name, parent or s)
        return upgrade_title(base, d.get("budget"))
    return _base_title(name, s)


def _base_title(name: str, s: str) -> str:
    m = re.search(r"--v(\d+)(?:--b\d+(?:-\d+)?)?(?:--finish)?$", s)
    return f"{name} v{m.group(1)}" if m else name


def new_title(d: dict, slug: str) -> str:
    """The title for a deck being saved for the first time."""
    commander = (d.get("commander") or {}).get("name") or ""
    name = short(commander)
    k = kind_of(d, slug)
    if k == "upgrade":
        parent = d.get("parent")
        p = DECKS / f"{parent}.json" if parent else None
        base = display_title(json.loads(p.read_text()), parent) if p and p.exists() else _base_title(name, parent or slug)
        return upgrade_title(base, d.get("budget"))
    taken = {display_title(x, s) for s, x in _decks_of(commander, skip=slug)}
    if k == "import":
        t, n = f"{name} - Imported", 0
        while t in taken:
            n += 1
            t = f"{name} - Imported ({n})"
        return t
    if name not in taken:
        return name
    n = 2
    while f"{name} v{n}" in taken:
        n += 1
    return f"{name} v{n}"


def stamp(d: dict, slug: str):
    """Give a deck about to be saved its kind, parent and title: kept from the saved deck at this slug (a rebuild),
    else new ones."""
    p = DECKS / f"{slug}.json"
    saved = {}
    if p.exists():
        try:
            saved = json.loads(p.read_text())
        except (OSError, ValueError):
            saved = {}
    d["deck_type"] = saved.get("deck_type") or kind_of(d, slug)
    if d["deck_type"] == "upgrade":
        d["parent"] = saved.get("parent") or d.get("parent") or parent_of(d, slug)
    if not saved:
        d["title"] = new_title(d, slug)
        return
    kept = display_title(saved, slug)
    # An upgrade rebuilt at another budget: its automatic title follows the budget; a name someone gave it stays.
    if d["deck_type"] == "upgrade" and d.get("budget") != saved.get("budget") and kept == display_title({**saved, "title": None}, slug):
        kept = display_title({**d, "title": None}, slug)
    d["title"] = kept


def upgrades_of_slug(base_slug: str) -> list[tuple[str, dict]]:
    """Every saved upgrade whose base is this slug, whether or not the base itself is still saved."""
    out = []
    for p in DECKS.glob(f"{base_slug}--*finish.json"):
        if not re.fullmatch(re.escape(base_slug) + r"(?:--b\d+(?:-\d+)?)?--finish", p.stem):
            continue
        try:
            d = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if parent_of(d, p.stem) == base_slug:
            out.append((p.stem, d))
    return out


def base_deleted(base_slug: str):
    """Mark the upgrades of a deck being deleted, so a later deck doesn't take its slug and become their base."""
    for s, d in upgrades_of_slug(base_slug):
        d["base_deleted"] = base_slug
        write_whole(DECKS / f"{s}.json", json.dumps(d, indent=1, ensure_ascii=False))


def upgrades_of(base_slug: str) -> list[tuple[str, dict]]:
    """Every saved upgrade of a base deck, any budget."""
    base = DECKS / f"{base_slug}.json"
    if not base.exists():
        return []
    commander = (json.loads(base.read_text()).get("commander") or {}).get("name") or ""
    return [(s, d) for s, d in _decks_of(commander) if kind_of(d, s) == "upgrade" and parent_of(d, s) == base_slug]


def upgrade_at(base_slug: str, budget: float) -> str | None:
    """The saved upgrade of this base at this budget, if there is one (whether or not the base is saved)."""
    for s, d in upgrades_of_slug(base_slug):
        if float(d.get("budget") if d.get("budget") is not None else 100) == float(budget):
            return s
    return None


def upgrade_slug(base_slug: str, budget: float) -> str:
    """Where a new upgrade of this base at this budget is saved: "<base>--finish" if free, else with the budget in it
    ("<base>--b250--finish"), so one base can have an upgrade at every budget."""
    first = f"{base_slug}--finish"
    if not (DECKS / f"{first}.json").exists():
        return first
    s = f"{base_slug}--b{int(round(budget))}--finish"
    n = 2
    while (DECKS / f"{s}.json").exists():
        s = f"{base_slug}--b{int(round(budget))}-{n}--finish"
        n += 1
    return s


def import_slug(cmd_slug: str) -> str:
    """"<commander>--imported", then "--imported-2", "-3": a new import never replaces an earlier one."""
    s, n = f"{cmd_slug}--imported", 2
    while (DECKS / f"{s}.json").exists():
        s = f"{cmd_slug}--imported-{n}"
        n += 1
    return s


def rename(slug: str, title: str) -> dict:
    title = " ".join(str(title).split())[:80]
    if not title:
        raise ValueError("A deck needs a name.")
    p = DECKS / f"{Path(slug).name}.json"
    if not p.exists():
        raise ValueError("That deck isn't saved.")
    d = json.loads(p.read_text())
    d["title"] = title
    write_whole(p, json.dumps(d, indent=1, ensure_ascii=False))
    return {"slug": p.stem, "title": title}
