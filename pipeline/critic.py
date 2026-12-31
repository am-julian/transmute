#!/usr/bin/env python3
"""The review-and-fix pass: after the builder picks a deck, a Claude critic reads the 99 card by card and proposes
swaps (a card out, a better one in), which are checked and applied within the budget.

Why: the builder's score is relative to its own best attempt, so it stops at "100" with weak cards in and budget
unspent (Dec 21 bench: Light-Paws spent $4.56 of $100 with an empty step). A critic that reads card text catches
what scoring misses: Wan Shi Tong is X=0 when blinked, Blood Artist doesn't reach Sygg's 3 life, Tannuk has no blink.

The bench judges with a different prompt and model, and with checks the critic never sees, so the builder isn't
simply graded by its own critic.

Off until the bench shows it helps; TRANSMUTE_CRITIC=1 turns it on.
"""
from __future__ import annotations

import os

from common import fits, owned_ok

MODEL = "sonnet"
MAX_SWAPS = 12

PROMPT = """You are a strong Commander (EDH) player improving a deck an automatic builder made. Read every card's
text and judge it by how it plays with this commander.

Commander: {commander}
{cmd_text}

The plan:
{summary}
{steps}

{shared}
{bar}
Budget: cards marked "owned" are free. You may also bring in cards the player doesn't own, up to ${budget:.2f} in all
(the builder checks prices). Lands are cards: a land can come in for a basic land or another land.

The 99 (name | owned or $price | mana value | type | plan steps | text):
{cards}

Propose up to {n} swaps, most important first. Swap out cards whose own text doesn't do their step's job, that don't
work with this commander, or that are clearly weaker than an option at the same job. Bring in real cards, legal in
Commander and in the commander's colors ({ci}), that do the job better. Keep the deck's shape: a land for a land, a
spell for a spell. Fix gaps the plan needs (protection for a commander that must survive, a way to win).
Return only JSON:
{{"swaps": [{{"out": "card in the 99 (or \\"Basic land\\")", "in": "card name", "why": "a few words"}}]}}"""


def enabled() -> bool:
    return os.environ.get("TRANSMUTE_CRITIC", "0") == "1"


def _row(cb, c, prefs, labels) -> str:
    own = "owned" if owned_ok(c, prefs) else f"${c.usd or 0:.2f}"
    text = (c.text or "").replace("\n", " / ")[:300]
    return f"{c.name} | {own} | {c.cmc:g} | {c.type_line} | {labels(c) or '-'} | {text}"


def review(cb, cmd, gp: dict | None, cards: list, basics: int, prefs: dict, budget: float, steps_of) -> list[dict]:
    """Claude's proposed swaps, unchecked."""
    import plan as plans
    from feedback import run_claude

    rows = [_row(cb, c, prefs, steps_of) for c in cards] + [f"(plus {basics} basic lands)"]
    steps = "\n".join(f"- {s['label']}: {s.get('need') or s.get('why', '')}" for s in (gp or {}).get("steps") or [])
    prompt = PROMPT.format(commander=cmd.name, cmd_text=cmd.text, summary=(gp or {}).get("summary", ""), steps=steps,
                           shared=plans.guidelines(gp), bar=plans.thresholds_text(cmd),
                           budget=budget, cards="\n".join(rows), n=MAX_SWAPS, ci=cmd.ci or "colorless")
    out = run_claude(prompt, model=MODEL, timeout=600)
    return [s for s in out.get("swaps") or [] if isinstance(s, dict)]


def apply(cb, cmd, cards: list, basics: int, swaps: list[dict], prefs: dict, budget: float, keep: set[str],
          free_only: bool) -> tuple[list, int, list[tuple], float]:
    """Check each swap and apply the ones that hold: the card exists, is legal here, isn't already in, fits the
    budget (or is owned), and keeps a land for a land. Returns (cards, basics, applied [(in, out or None, why)], spent)."""
    never = {n.lower() for n in prefs.get("never", [])}
    by_name = {c.name.lower(): c for c in cards}
    cards = list(cards)
    applied, spent = [], 0.0
    for s in swaps[:MAX_SWAPS]:
        new = cb.find(str(s.get("in", "")))
        out_name = str(s.get("out", "")).strip().lower()
        if not new or new.oid == cmd.oid or not fits(new, cmd.ci) or new.name.lower() in never or new.basic:
            continue
        if any(c.oid == new.oid for c in cards):
            continue
        owned = owned_ok(new, prefs)
        cost = 0.0 if owned else (new.usd or 0.0)
        if not owned and (free_only or not new.usd or spent + cost > budget):
            continue
        if out_name in ("basic land", "basic", "a basic land") or out_name in {"plains", "island", "swamp", "mountain", "forest", "wastes"}:
            if not new.is_land or basics <= 0:
                continue
            cards.append(new)
            basics -= 1
            applied.append((new, None, str(s.get("why", ""))))
        else:
            old = by_name.get(out_name)
            if not old or old.name.lower() in keep or old.is_land != new.is_land:
                continue
            cards = [c for c in cards if c.oid != old.oid] + [new]
            by_name.pop(out_name, None)
            applied.append((new, old, str(s.get("why", ""))))
        by_name[new.name.lower()] = new
        spent += cost
    return cards, basics, applied, spent
