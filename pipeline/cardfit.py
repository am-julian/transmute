#!/usr/bin/env python3
"""Claude reads each candidate card's rules text and rates how well it fits this commander and plan.

Popularity (EDHREC rank) says what people play overall, not whether a card does its job here. Eval rounds 1
and 2 kept finding cards that the plan's tags matched but whose text doesn't do the step (Valley Floodcaller
doesn't untap Irulan; Solemn Simulacrum isn't a second draw every turn; Dewdrop Cure can't gift to yourself).

For each candidate card, Claude returns:
  fit    0 wrong here (doesn't do what it seems to, needs what the deck lacks), 1 generic filler,
         2 good, 3 core (does a step's job well for its cost)
  steps  the plan steps the card really does, by its own text

How they're used (deckscore.Scorer):
  - fit 0: out of the deck and out of the "best that exists" ideal.
  - quality = popularity x FIT_MULT[fit].
  - plan-step membership: a rated card belongs to the steps Claude named, not the ones the tags matched.
Unrated cards keep the old behavior, at a small discount.

Candidates: every owned card in the colors that serves a step or a role, plus the most popular cards in print
for each step and role (they set what 100 means). Ratings are cached per commander and plan in
data/cache/cardfit/. A rewritten plan needs new ratings; after a new shared rule the old ones still count.

Usage: python3 pipeline/cardfit.py "<commander>" [--playstyle KEY] [--force]
"""
from __future__ import annotations

import hashlib
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DATA, fits, owned_ok, slug, write_whole  # noqa: E402

DIR = DATA / "cache" / "cardfit"
MODEL = "sonnet"
BATCH = 90
WORKERS = 4
FIT_MULT = {0: 0.0, 1: 0.5, 2: 1.0, 3: 1.4}
UNRATED = 0.8

PROMPT = """You are an expert Commander (EDH) deckbuilder reviewing cards for one deck. Read each card's rules
text carefully and judge it for THIS commander and THIS game plan, not in general.

Commander: {name} ({ci})
{type}
{text}

Game plan: {summary}
Steps (index: label [kind] - what it needs):
{steps}

Rate each card:
  "fit": 3 = core: by its own text it does one of the steps' jobs well for its mana cost
         2 = good: does a step's job, or is efficient ramp / card draw / removal / protection this deck wants
         1 = filler: works, but generic, clunky or expensive for what it does here
         0 = wrong here: its text doesn't do what it seems to for this deck (needs a creature type, card type,
             counters or resource the deck won't have; only works on itself; triggers on the wrong thing;
             an effect that helps opponents more than you), or it is far too expensive to matter
  "steps": indices of the steps the card really does by its own text (empty if none). Be strict: a card that
         untaps only Birds does not untap the commander; a creature that draws one card when it enters is not
         a repeatable draw engine; "trample" is not evasion for small creatures.
Check the rules, not the theme (eval round 3 found each of these):
  - A spell cast without paying its mana cost, or copied, has X = 0 (Torment of Hailfire, Crackle with Power do
    nothing then), and still needs its additional costs paid (spree modes, kicker, "as an additional cost").
  - Evasion or protection a creature gives only itself does not help the rest of the team.
  - A card that needs a permanent type, creature type, counters, sacrifice fodder or an empty hand the deck
    won't have does nothing (Their Name Is Death without artifact creatures; Braids without fodder; Phial of
    Galadriel in a deck that keeps a full hand).
  - Timing: a sorcery-speed or "your turn" effect can't hit an opponent's turn. If the plan needs something to
    happen at a certain time (an opponent's second draw of their own turn), only instant-speed or their-turn
    effects do it.
  - Cost reducers (including the commander's) only reduce generic mana: a card whose cost is all colored pips
    gets no discount, and heavy pips of several colors are hard to cast.
  - Targets: "target player draws" is not group hug if you'd only ever target yourself.
  - Cards whose payoff is incidental to this deck (an Uprising that wants big creatures in a deck with few, a
    4-mana permanent that does nothing the turn it lands) are 1 at best.
  - Blink and cascade reset what was paid: X is 0 and squad, kicker or X counters are lost, so Wan Shi Tong,
    Zephyrim, Genesis Wave and Animist's Awakening do nothing when blinked or cascaded into.
  - The real cost includes additional costs: Benevolent River Spirit is 2 plus waterbend 5, so 7, not "cheap".
  - Mana that only pays for X costs or one card type (Nexos) is not ramp for a deck without those; color fixing
    (Joiner Adept, Dune Chanter) adds no mana and does nothing in a one-color deck.
  - A creature only gains from a keyword it doesn't already have: flying for Drakes adds nothing.
(the owner's labels, Dec 22:) Technically doing a step's job is not enough; rate how well it does it for its cost.
  - Card advantage: "refill" means repeatable or burst draw; a 2-mana cantrip refills nothing.
  - Rate: 3 mana for one temporary token, or 8 mana in total to get menace, is filler at best.
  - Conditional payoffs need enablers: a card that pays off only when you gain 5 life in a turn, cast many
    creature spells, have nontoken artifacts entering, or control a creature type is 1 at best unless another
    step of the plan supplies that condition, and 0 if nothing does.
  - A card the deck relies on dying (Rapacious Guest) usually dies in the same wipe as everything else.
Judge cards at 5+ mana harshly unless they win the game or are the plan's payoff.
Think through every turn, including opponents' turns: "each turn" triggers also fire on their turns, and cards
that draw you cards on opponents' turns can count. Give 0 only when you are sure the card can't work here,
and say why in a few words; when in doubt, give 1.
Every deck still runs a few board wipes and removal spells: rate those 1-2 on how efficient they are, never 0
just because they also hit your own board.

{shared}Cards (name | cost | type | power/toughness | text):
{cards}

Return ONLY JSON with every card above: {{"Exact card name": [fit, [step indices]], ...}}; for fit 0 add the
reason as a third item: [0, [], "only untaps Birds, Frogs, Otters and Rats"]."""


RULES = 2  # bump when the rating rules above change, so every commander re-rates (2: the owner's labels, Dec 22)


def _shared() -> list[str]:
    import plan as plans
    return plans.shared_lessons()


def _guidelines(gp: dict | None) -> str:
    import plan as plans
    return plans.guidelines(gp)


def steps_key(gp: dict | None) -> str:
    """The plan as the rater saw it (_ask): each step's name, kind and need. Its matchers aren't shown to it."""
    seen = [(s["label"], s.get("kind", "enabler"), s.get("need") or s.get("why", "")) for s in (gp or {}).get("steps") or []]
    return hashlib.sha1(json.dumps(seen).encode()).hexdigest()[:12]


def _plan_hash(gp: dict | None) -> str:
    """The plan's steps plus the shared rules: rate() starts over when either changes (a new rule from any deck re-rates
    every commander's cards). Until it runs, load() still uses ratings made for the same steps."""
    steps = [(s["label"], s.get("kind"), s.get("need"), json.dumps(s["match"], sort_keys=True)) for s in (gp or {}).get("steps") or []]
    shared = _shared()
    if (gp or {}).get("set_aside"):  # the rater is shown these too
        steps.append(("set aside", json.dumps(gp["set_aside"])))
    return hashlib.sha1(json.dumps([steps, shared, RULES] if shared else [steps, RULES]).encode()).hexdigest()[:12]


def path(cmd_name: str, ps_key: str | None) -> Path:
    return DIR / f"{slug(cmd_name)}{'--' + ps_key if ps_key else ''}.json"


def _for_plan(d: dict, gp: dict | None) -> bool:
    return d.get("plan") == _plan_hash(gp) or d.get("steps") == steps_key(gp)


def load(cmd, gp: dict | None, ps_key: str | None = None) -> dict[str, tuple[int, list[int]]]:
    """name -> (fit, steps) for this commander and plan; {} if not rated (or rated for another plan).
    Ratings from before the newest shared rule count too: one new rule used to switch off every deck's ratings."""
    p = path(cmd.name, ps_key)
    if not p.exists():
        return {}
    d = json.loads(p.read_text())
    if not _for_plan(d, gp):
        return {}
    return {n: (int(v[0]), list(v[1])) for n, v in d["cards"].items()}


def reasons(cmd, gp: dict | None, ps_key: str | None = None) -> dict[str, str]:
    """name -> why Claude rated it 0 ("wrong here")."""
    p = path(cmd.name, ps_key)
    if not p.exists():
        return {}
    d = json.loads(p.read_text())
    return {n: v[2] for n, v in d["cards"].items() if _for_plan(d, gp) and v[0] == 0 and len(v) > 2}


def candidates(cb, cmd, gp: dict | None, prefs: dict) -> list:
    from deckscore import Scorer

    never = {n.lower() for n in prefs.get("never", [])}
    sc = Scorer(cb, cmd, gp, exclude=never)
    out = {c.oid: c for c in cb.owned() if owned_ok(c, prefs) and fits(c, cmd.ci) and not c.basic and not c.is_land
           and c.oid != cmd.oid and c.name.lower() not in never and sc.member(c)}
    for i, b in enumerate(sc.buckets):
        top = sorted((c for c in sc.playable if not c.is_land and i in sc.member(c)), key=lambda c: c.rank)[: 3 * b["n"]]
        out.update({c.oid: c for c in top})
    return sorted(out.values(), key=lambda c: c.name)


def _num(v) -> str:
    return "*" if v is None else f"{v:g}"


def _line(c) -> str:
    """Printed facts first: The Gitrog's cards were judged on text alone, with no power to read."""
    text = " ".join((c.text or "").split())
    pt = f"{_num(c.power)}/{_num(c.toughness)}" if "Creature" in c.type_line else "-"
    return f"{c.name} | {c.mana_cost or '-'} (mana value {c.cmc:g}) | {c.type_line} | {pt} | {text[:420]}"


def _bar(cmd) -> str:
    import plan as plans
    return plans.thresholds_text(cmd)


def _ask(cmd, gp, batch: list) -> dict:
    from feedback import run_claude

    steps = "\n".join(f"{i}: {s['label']} [{s.get('kind', 'enabler')}] - {s.get('need') or s.get('why', '')}"
                      for i, s in enumerate((gp or {}).get("steps") or []))
    prompt = PROMPT.format(name=cmd.name, ci=cmd.ci or "colorless", type=cmd.type_line, text=cmd.text,
                           summary=(gp or {}).get("summary", ""), steps=steps or "(no plan)",
                           cards="\n".join(_line(c) for c in batch),
                           shared=f"{shared}\n" if (shared := _guidelines(gp)) else "")
    prompt = prompt.replace("Cards (name |", _bar(cmd) + "Cards (name |", 1)
    raw = run_claude(prompt, model=MODEL, timeout=420)
    names = {c.name for c in batch}
    out = {}
    for n, v in raw.items():
        if n in names and isinstance(v, list) and v and isinstance(v[0], (int, float)):
            row = [max(0, min(3, int(v[0]))), [int(i) for i in (v[1] if len(v) > 1 and isinstance(v[1], list) else [])
                                               if isinstance(i, (int, float))]]
            if row[0] == 0 and len(v) > 2 and isinstance(v[2], str):
                row.append(v[2][:120])
            out[n] = row
    return out


def rate(cb, cmd, gp: dict | None, prefs: dict, ps_key: str | None = None, force: bool = False, log=print) -> dict:
    """Rate every candidate not yet rated for this plan; returns the full name -> (fit, steps) map."""
    p = path(cmd.name, ps_key)
    h = _plan_hash(gp)
    old = json.loads(p.read_text()) if p.exists() and not force else {}
    have = dict(old.get("cards", {})) if old.get("plan") == h else {}
    todo = [c for c in candidates(cb, cmd, gp, prefs) if c.name not in have]
    batches = [todo[i:i + BATCH] for i in range(0, len(todo), BATCH)]
    log(f"cardfit: {cmd.name}: {len(have)} rated, {len(todo)} to rate in {len(batches)} batches")

    def one(b):
        for attempt in range(2):
            try:
                return _ask(cmd, gp, b)
            except Exception as e:  # noqa: BLE001
                log(f"cardfit: batch failed ({e}); {'retrying' if attempt == 0 else 'skipping'}")
        return {}

    with ThreadPoolExecutor(WORKERS) as ex:
        for got in ex.map(one, batches):
            have.update(got)
    DIR.mkdir(parents=True, exist_ok=True)
    write_whole(p, json.dumps({"commander": cmd.name, "playstyle": ps_key, "plan": h, "steps": steps_key(gp), "model": MODEL,
                             "cards": dict(sorted(have.items()))}, indent=0, ensure_ascii=False))
    log(f"cardfit: {cmd.name}: {len(have)} rated ({sum(1 for v in have.values() if v[0] == 0)} wrong here)")
    return {n: (v[0], v[1]) for n, v in have.items()}


def main():
    import cardbase
    import plan as plans
    import readiness
    from common import load_prefs
    from shells import with_bans, with_fit

    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    ps_key = sys.argv[sys.argv.index("--playstyle") + 1] if "--playstyle" in sys.argv else None
    if ps_key:
        args = [a for a in args if a != ps_key]
    cb = cardbase.load()
    cmd = cb.find(args[0])
    ps = readiness._resolve(ps_key, cb)
    gp = plans.narrow(cb, cmd.ci, plans.load(cmd.name, ps) or readiness.generic_plan(cb, cmd, ps))
    prefs = with_bans(load_prefs(), cmd.name)
    prefs = with_fit(cb, cmd, gp, prefs, use_ratings=False)
    rate(cb, cmd, gp, prefs, ps_key, force="--force" in sys.argv)


if __name__ == "__main__":
    main()
