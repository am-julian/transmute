#!/usr/bin/env python3
"""A/B tests in Forge: does one version of a deck win more than another?

  python3 pipeline/ab.py run NAME --decks A[,A2,...] [--against B[,B2,...]] [--games 300] [--same-seed] [--hours 10]
  python3 pipeline/ab.py report NAME

A deck is a file name from data/decks (without .json) or a path to a .dck list. Each A plays against the field, and so
does its B, in the same seat with the same three opponents: one pair of games. Without --against, both sides are the
same deck (a twin test): any gap is luck, which is how we measure the noise.

--games is games per side, over all the decks. It's a target: run it again to go on where it stopped, or with a higher
number to add more (stop at half when B is level or behind, and save the rest).

The field is the Forge precons in data/precons/forge-field.txt, so every test uses the same yardstick and needs no card
data. Both sides must play the same Forge and the same AI rules, so a test refuses to go on after either changes.

--same-seed deals both games of a pair the same opening hands and libraries. They still play out differently: Forge's
strong AI doesn't repeat itself, even from the same seed (checked Dec 24). The report's correlation says how much luck
that cancels; a twin test shows the most it can.

Nothing here touches the ratings: games, logs and the report stay in data/sims/ab/NAME/. A side is marked #a or #b, since
twins share a deck id.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import math
import random
import re
import subprocess
from collections import Counter
from pathlib import Path

import sim

AB = sim.SIMS / "ab"
# The bar for a lesson, from the Dec 24 noise study: 300 games a side over 6+ decks, rebuilt both ways. A useless lesson
# clears +7 about 1 time in 25; a real 10-point gain is found about 3 times in 4.
GAMES, DECKS, PASS = 300, 6, 7.0


def load_deck(name: str) -> dict:
    """A deck to test: one of our saved builds, or a .dck list."""
    if name.endswith(".dck"):
        d = sim._previous(Path(name), "dck:" + Path(name).stem.split("@")[0])
        if not d["commanders"]:
            raise SystemExit(f"{name}: no commander")
    else:
        path = sim.DATA / "decks" / f"{name}.json"
        d = sim._built(path) if path.exists() else None
        if not d:
            raise SystemExit(f"{name}: not one of our builds in data/decks (give its file name, or a path to a .dck)")
    return check_deck(d)


def check_deck(d: dict) -> dict:
    d["id"] = sim.deck_id(d)  # always from the cards, even for a .dck: two different lists must never pass for twins
    names = sim.forge_names()
    d["missing"] = [n for _, n in d["main"] + [(1, c) for c in d["commanders"]]
                    if n.lower() not in names and n.split(" // ")[0].lower() not in names]
    size = sum(q for q, _ in d["main"]) + len(d["commanders"])
    if d["missing"] or size != 100:
        raise SystemExit(f"{d['id']} can't play: {size} cards" + (f", Forge lacks {', '.join(d['missing'])}" if d["missing"] else ""))
    return d


def field_decks() -> list[dict]:
    out = []
    for name in sim.FIELD.read_text().splitlines():
        path = sim.FORGE / sim.FORGE_PRECONS / name.strip()
        if name.strip() and not name.startswith("#") and path.exists() and (d := sim._forge(path)):
            out.append(check_deck(d))
    return out


def blocks(name: str, pairs: list[tuple[dict, dict]], field: list[dict], n: int, same_seed: bool) -> list[dict]:
    """n pairs of games: which decks, their seat, their three opponents and the seeds. The same name always gives the
    same list, and a longer one starts with the shorter one, so a test can stop and go on. Decks take turns, seats
    rotate, and each deck meets the whole field evenly."""
    rng = random.Random(f"ab-{name}")
    met, seeds, out = [Counter() for _ in pairs], set(), []

    def seed() -> int:
        while (s := rng.randrange(1, 2**31)) in seeds:
            pass
        seeds.add(s)
        return s

    for i in range(n):
        k = i % len(pairs)
        taken, opponents = set(pairs[k][0]["commanders"]) | set(pairs[k][1]["commanders"]), []
        while len(opponents) < 3:
            rest = [d for d in field if not set(d["commanders"]) & taken]
            if not rest:
                raise SystemExit("The field is too small for this test")
            d = min(rest, key=lambda d: met[k][d["id"]] + rng.random())
            opponents.append(d)
            taken |= set(d["commanders"])
            met[k][d["id"]] += 1
        a = seed()
        out.append({"pair": k, "seat": i // len(pairs) % 4, "opponents": opponents, "seeds": (a, a if same_seed else seed())})
    return out


def rules_id() -> str:
    """Which Forge and which AI rules are playing: a test must not mix two."""
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=sim.FORGE, capture_output=True, text=True, check=True).stdout.strip()
    h = hashlib.sha256(sim.patch_fingerprint().encode())
    for f in [sim.HARNESS, sim.AI_PATCHES, sim.AI_EDITS, *sorted(sim.AI_CLASSES.rglob("*.java"))]:
        h.update(f.read_bytes() if f.exists() else b"")
    return f"Forge {head}, AI rules {h.hexdigest()[:12]}"


def run(name: str, a: list[str], b: list[str], n: int, same_seed: bool, parallel: int, hours: float | None, timeout: int):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name):
        raise SystemExit("A test's name is lowercase letters, digits and dashes")
    if b and len(a) != len(b):
        raise SystemExit(f"--decks has {len(a)} decks and --against {len(b)}: they pair up in order")
    sim.check_forge_build()
    classes = sim.compile_harness()
    hints = sim.patch_ai() + sorted(f.stem for f in sim.AI_CLASSES.rglob("*.java"))
    pairs = [(load_deck(x), load_deck(y)) for x, y in zip(a, b or a)]
    field = field_decks()
    out = AB / name
    test = {"name": name, "rules": rules_id(), "timeout": timeout, "same_seed": same_seed, "decks": [[x["id"], y["id"]] for x, y in pairs],
            "field": [d["id"] for d in field]}
    if (out / "test.json").exists():
        old = json.loads((out / "test.json").read_text())
        if changed := [k for k in test if old.get(k) != test[k]]:
            raise SystemExit(f"{name} was started with a different {', '.join(changed)} ({'; '.join(str(old.get(k)) for k in changed)}). "
                             "Mixing them would spoil the test: use a new name, or go back to what it started with.")
    (out / "logs").mkdir(parents=True, exist_ok=True)
    work = sim.CACHE / "runs" / f"ab-{name}"
    work.mkdir(parents=True, exist_ok=True)
    lock = open(work / "lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)  # let go when this process ends, however it ends
    except OSError:
        raise SystemExit(f"{name} is already being played by another process")
    (out / "test.json").write_text(json.dumps(test, indent=1) + "\n")
    played = {g["id"] for g in games(name)}
    meta, queues = {}, [[] for _ in range(parallel)]
    for i, bl in enumerate(blocks(name, pairs, field, n, same_seed)):
        for side in (0, 1) if (i // len(pairs) + bl["pair"]) % 2 == 0 else (1, 0):  # neither side always plays first
            gid = f"{name}-{i:04d}-{'ab'[side]}"
            if gid in played:
                continue
            deck = pairs[bl["pair"]][side]
            seats = list(bl["opponents"])
            seats.insert(bl["seat"], deck)
            ids = [d["id"] for d in seats]
            ids[bl["seat"]] += "#" + "ab"[side]
            log = out / "logs" / f"{gid}.log.gz"
            meta[gid] = {"id": gid, "block": i, "pair": bl["pair"], "side": "ab"[side], "seat": bl["seat"], "seed": bl["seeds"][side],
                         "seats": ids, "log": str(log.relative_to(sim.ROOT)), "mc": True, "order": "seats",
                         "forge": sim.forge_build_id(), "ai_hints": hints}
            queues[i % parallel].append("|".join([gid, str(bl["seeds"][side]), str(log),
                                                  *[str(sim.write_dck(d, out / "decks")) for d in seats]]))
    if meta:
        left = sim.play([q for q in queues if q], meta, work, classes, timeout, True, hours, out / "games.jsonl",
                        out / "errors.jsonl", out / "cards.jsonl")
        if left:
            print(f"{len(left)} games still to play: run the same command again to go on.", flush=True)
    print(report(name))


def games(name: str, file: str = "games.jsonl") -> list[dict]:
    f = AB / name / file
    return [json.loads(x) for x in f.read_text().splitlines() if x.strip()] if f.exists() else []


def tally(gs: list[dict]) -> dict:
    """Wins of each side over the finished pairs, the gap in points, and how sure it is. A draw is a game not won."""
    done: dict[int, dict[str, dict]] = {}
    for g in gs:
        done.setdefault(g["block"], {})[g["side"]] = g
    rows = [(p["a"]["pair"], *[int(p[s]["winner"] == p[s]["seat"]) for s in "ab"]) for _, p in sorted(done.items()) if len(p) == 2]
    n = len(rows)
    if not n:
        return {"n": 0}
    wa, wb = sum(r[1] for r in rows), sum(r[2] for r in rows)
    luck = both = 0.0  # what luck alone would do, deck by deck; and how far the two sides of a pair move together
    per = {}
    for k in sorted({r[0] for r in rows}):
        x = [r for r in rows if r[0] == k]
        a, b = sum(r[1] for r in x), sum(r[2] for r in x)
        p = (a + b) / (2 * len(x))
        per[k] = {"n": len(x), "a": a, "b": b}
        luck += 2 * len(x) * p * (1 - p)
        both += sum((r[1] - a / len(x)) * (r[2] - b / len(x)) for r in x)
    return {"n": n, "a": wa, "b": wb, "gap": 100 * (wb - wa) / n, "se": 100 * math.sqrt(luck) / n, "per": per,
            "together": 2 * both / luck if luck else 0.0}


def report(name: str) -> str:
    gs = games(name)
    if not gs:
        raise SystemExit(f"No games for {name} yet")
    test, t = json.loads((AB / name / "test.json").read_text()), tally(gs)
    if not t["n"]:
        return f"{name}: no finished pairs yet"
    twins = all(x == y for x, y in test["decks"])
    pct = lambda w, n: f"{100 * w / n:.0f}%"
    draws, hours = sum(g["winner"] < 0 for g in gs), sum(g["seconds"] for g in gs) / 3600
    lines = [f"# A/B test {name}: {'the same decks on both sides' if twins else 'A against B'}", "",
             f"{t['n']} pairs of games ({test['rules']}; {'same seed' if test['same_seed'] else 'own seeds'}). "
             f"{draws} draws. {hours:.1f} hours of play, {3600 * hours / len(gs):.0f} s a game.", "",
             f"- A won {t['a']} ({pct(t['a'], t['n'])}), B won {t['b']} ({pct(t['b'], t['n'])}): B {t['gap']:+.1f} points.",
             f"- Luck alone gives ±{1.96 * t['se']:.1f} points (95%), so this gap is {t['gap'] / t['se'] if t['se'] else 0:+.1f} standard errors.",
             f"- The two games of a pair move together: correlation {t['together']:+.2f} (0 means pairing saves no games)."]
    ids = {g["id"] for g in gs}
    broke = Counter(side for _, side in {(g["id"], g["side"]) for g in games(name, "errors.jsonl") if g["id"] not in ids})
    if broke:  # a pair with a missing game counts for neither side
        lines.append(f"- Forge failed on {broke['a']} of A's games and {broke['b']} of B's (errors.jsonl), so those pairs are left out. "
                     "If one side fails much more, fix that before reading the gap. A higher --games makes up the number.")
    enough = len({y for _, y in test["decks"]}) >= DECKS
    if twins:
        lines.append(f"- Identical decks, so any gap is noise. A lesson's bar of +{PASS:.0f} would have "
                     f"{'passed' if t['gap'] >= PASS else 'rejected'} this one.")
    elif t["n"] < GAMES:
        half = t["n"] >= GAMES // 2 and t["gap"] <= 0
        lines.append(f"- No verdict before {GAMES} games a side." + (" B isn't ahead at half: stop here." if half else ""))
    elif t["gap"] >= PASS and not enough:
        lines.append(f"- No verdict: it clears the bar of +{PASS:.0f}, but on fewer than {DECKS} decks, and rebuilds differ by themselves.")
    else:
        lines.append(f"- Verdict: {'PASS' if t['gap'] >= PASS else 'not proven'} (the bar is +{PASS:.0f} points).")
    lines += ["", "| A | B | Games a side | A wins | B wins | Gap |", "|---|---|---|---|---|---|"]
    for k, v in t["per"].items():
        x, y = test["decks"][k]
        lines.append(f"| {x} | {'same' if x == y else y} | {v['n']} | {pct(v['a'], v['n'])} | {pct(v['b'], v['n'])} | {100 * (v['b'] - v['a']) / v['n']:+.0f} |")
    text = "\n".join(lines) + "\n"
    (AB / name / "report.md").write_text(text)
    return text


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("name")
    r.add_argument("--decks", required=True, help="side A: decks, separated by commas")
    r.add_argument("--against", help="side B, in the same order (default: the same decks, a twin test)")
    r.add_argument("--games", type=int, default=GAMES, help="games per side, all decks together")
    r.add_argument("--same-seed", action="store_true", help="deal both games of a pair the same cards")
    r.add_argument("--parallel", type=int, default=sim.default_parallel())
    r.add_argument("--hours", type=float, help="stop starting new games after this long")
    r.add_argument("--timeout", type=int, default=900, help="seconds before a game is called a draw")
    p = sub.add_parser("report")
    p.add_argument("name")
    a = ap.parse_args()
    if a.cmd == "report":
        print(report(a.name))
    else:
        run(a.name, a.decks.split(","), a.against.split(",") if a.against else [], a.games, a.same_seed, a.parallel, a.hours, a.timeout)


if __name__ == "__main__":
    main()
