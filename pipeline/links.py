#!/usr/bin/env python3
"""Which cards set off which, read from the simulated games' logs.

  python3 pipeline/links.py            read any new game logs, then write data/sims/links.md
  python3 pipeline/links.py <deck>     one deck's links in full (part of its id)

A trigger's cause is what had just happened when it went on the stack: the spell or ability that had just resolved or
been cast, or a land drop; plus the card the trigger itself names (what entered, died, attacked or dealt damage).
Causes are kept with their controller, so an opponent's wheel feeding our Smothering Tithe is counted, apart from our own.

"You may" costs are tracked too: a card whose offer Forge's AI nearly always declines is being misplayed, and its results
say nothing about the card. An offer the AI couldn't pay looks the same as one it declined.

Files: data/sims/links/<run>.jsonl.gz (one line per game, kept after `sim.py prune` drops the logs), data/sims/links.md.
"""
from __future__ import annotations

import gzip
import json
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SIMS = ROOT / "data" / "sims"
OUT = SIMS / "links"
CURATED = ROOT / "data" / "links.json"
LAND_DROP = "(land drop)"
BASICS = {"Plains", "Island", "Swamp", "Mountain", "Forest", "Wastes"}

ADD = re.compile(r"Add To Stack: P(\d)-\S+ (cast|triggered|activated) (.+?)(?: targeting .*)?$")
SUBJECT = re.compile(r"(?:Zone Changer|Attacker|Damage Source|Sacrificed|Discarded|Card): (.+?) \(\d+\)")
MAY_PAY = re.compile(r"\byou may (?:sacrifice|pay|discard)\b", re.I)
PAID = ("Zone Change:", "Discard:", "Mana:", "Life:")


def read_log(lines) -> dict:
    """One game's links and optional costs, from Forge's log lines (without their 'LOG ' prefix)."""
    edges, offers, hits = Counter(), defaultdict(lambda: [0, 0]), Counter()
    active = None  # whose turn it is: the attacker, when combat damage reaches a player
    stack: list[tuple[int, str, str]] = []
    via = None    # (seat, card) that just resolved, was cast, or was a land drop
    paid = False  # did anything get paid or moved since the last stack or phase line?
    waiting = []  # triggers on the stack whose text (naming their subject) comes when they resolve
    for l in lines:
        m = ADD.match(l)
        if m:
            seat, kind, card = int(m.group(1)), m.group(2), m.group(3)
            stack.append((seat, kind, card))
            waiting.append(via if kind == "triggered" else None)
            if kind != "triggered":
                via = (seat, card)
            paid = False
            continue
        if l.startswith("Resolve Stack:"):
            text = l[len("Resolve Stack:"):].strip()
            i = len(stack) - 1
            # a spell or ability names itself; anything above it on the stack was countered or left without a line
            for j in range(len(stack) - 1, -1, -1):
                if stack[j][1] != "triggered" and re.match(re.escape(stack[j][2]) + r"(?: \(\d+\))?(?: - |$)", text):
                    i = j
                    break
            else:  # a trigger's text doesn't name it: take the top trigger, past any spell that was countered
                i = next((j for j in range(len(stack) - 1, -1, -1) if stack[j][1] == "triggered"), i)
            if i < 0:
                via, paid = None, False
                continue
            seat, kind, card = stack[i]
            cause = waiting[i]
            del stack[i:], waiting[i:]
            if kind == "triggered":
                causes = {cause} if cause else set()
                b = re.search(r"\[(.*)\]\s*$", text)
                s = SUBJECT.search(b.group(1)) if b else None
                if s and s.group(1) == card and cause and cause[1] == LAND_DROP:
                    causes = set()  # a land's own "when this enters", not a link
                if s and s.group(1) not in BASICS and not (cause and cause[1] == LAND_DROP):
                    if not cause or cause[1] != s.group(1):
                        causes.add((-1, s.group(1)))  # the log doesn't say who controls it
                for who, c in causes:
                    if c != card:
                        edges[(seat, card, who, c)] += 1
            if MAY_PAY.search(text.split(" [")[0]):
                offers[(seat, card)][0] += 1
                offers[(seat, card)][1] += int(paid)
            via, paid = (seat, card), False
            continue
        if l.startswith("Phase:") or l.startswith("Turn:"):
            stack, waiting, via, paid = [], [], None, False
            if t := re.match(r"Turn: Turn \d+ \(P(\d)-", l):
                active = int(t.group(1))
        elif l.startswith("Land:"):
            m = re.match(r"Land: P(\d)-", l)
            via = (int(m.group(1)), LAND_DROP) if m else None
        elif l.startswith("Combat:") or l.startswith("Damage:"):
            via = None
            h = re.match(r"Damage: (.+?) \(\d+\) deals (\d+) combat damage to P\d-", l)
            if h and active is not None:
                hits[(active, h.group(1))] += int(h.group(2))
        elif l.startswith(PAID):
            paid = True
    return {"edges": [[*k, n] for k, n in edges.items()], "offers": [[*k, *v] for k, v in offers.items()],
            "hits": [[*k, n] for k, n in hits.items()]}


def _rows(path: Path) -> list[dict]:
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        return [json.loads(x) for x in fh if x.strip()]


def extract(games: list[dict]) -> dict[str, dict]:
    """Links per game id: read from saved files, plus any logs not read yet."""
    have = {}
    for f in sorted(OUT.glob("*.jsonl.gz")) if OUT.exists() else []:
        for r in _rows(f):
            have[r["id"]] = r
    new = defaultdict(list)
    for g in games:
        log = ROOT / g["log"]
        if g["id"] in have or g["winner"] < 0 or not log.exists():
            continue
        with gzip.open(log, "rt", encoding="utf-8", errors="ignore") as fh:
            row = {"id": g["id"], **read_log(x[4:].rstrip("\n") for x in fh if x.startswith("LOG "))}
        have[g["id"]] = row
        new[g["run"]].append(row)
    for run, rows in new.items():
        OUT.mkdir(parents=True, exist_ok=True)
        with gzip.open(OUT / f"{run}.jsonl.gz", "at", encoding="utf-8") as fh:
            fh.writelines(json.dumps(r) + "\n" for r in rows)
    return have


def tally(games: list[dict], rows: dict[str, dict]):
    """deck -> (cause, payoff, whose cause) -> [times, games]; and card -> [offers, taken, decks]."""
    links, offers, played = defaultdict(lambda: defaultdict(lambda: [0, 0])), defaultdict(lambda: [0, 0, set()]), Counter()
    for g in games:
        r = rows.get(g["id"])
        if not r:
            continue
        for s in g["seats"]:
            played[s] += 1
        for seat, payoff, who, cause, n in r["edges"]:
            whose = "?" if who < 0 else "own" if who == seat else "opponent"
            t = links[g["seats"][seat]][(cause, payoff, whose)]
            t[0] += n
            t[1] += 1
        for seat, card, offered, taken in r["offers"]:
            o = offers[card]
            o[0] += offered
            o[1] += taken
            o[2].add(g["seats"][seat])
    return links, offers, played


# ---------- seeded hands ----------

def curated() -> list[dict]:
    return json.loads(CURATED.read_text())["links"] if CURATED.exists() else []


def trials(deck: dict) -> list[dict]:
    """What seeded hands can test in this deck: pairs of its cards from confirmed links in data/links.json. A commander is always
    available, so a link with one is tested with the other card in hand or not."""
    main, cmds = {n for _, n in deck["main"]}, set(deck["commanders"])
    out = []
    for link in curated():
        if link["verdict"] == "proposed":  # games are spent only on links someone has confirmed
            continue
        for a in link["enablers"]:
            for b in link["payoffs"]:
                if a == b or not {a, b} <= main | cmds or not {a, b} & main:
                    continue
                cards = [c for c in (a, b) if c in main]
                arms = {"both": cards, "neither": []}
                if len(cards) == 2:
                    arms.update({"enabler": [a], "payoff": [b]})
                out.append({"link": link["id"], "enabler": a, "payoff": b, "cards": cards, "arms": arms})
    return out


def seeded_ok(hand: dict, opening: list[str]) -> bool:
    """Did the game really start with the hand we asked for?"""
    names = set(opening) | {c.split(" // ")[0] for c in opening}
    has = lambda c: c in names or c.split(" // ")[0] in names
    return all(has(c) for c in hand["in"]) and not any(has(c) for c in hand["out"])


def seeded_section(games: list[dict], rows: dict[str, dict], seats_cards: dict[str, dict]) -> list[str]:
    cells, bad = defaultdict(lambda: defaultdict(list)), 0
    for g in games:
        h = g.get("hand")
        if not h or g["winner"] < 0:
            continue
        info = (seats_cards.get(g["id"]) or {}).get(str(h["seat"]))
        if not info or not seeded_ok(h, info.get("open", [])):
            bad += 1
            continue
        fired = sum(n for seat, p, _, c, n in (rows.get(g["id"]) or {"edges": []})["edges"]
                    if seat == h["seat"] and p == h["payoff"] and c == h["enabler"])
        cells[(g["seats"][h["seat"]], h["enabler"], h["payoff"])][h["arm"]].append(
            (int(g["winner"] == h["seat"]), fired, len(info.get("seen", []))))
    if not cells and not bad:
        return []
    out = ["", "## Seeded hands", "",
           "One seat starts with both cards, one, or neither; these games don't count towards ratings. Extra is what the "
           "pair adds beyond its parts, in win-rate points, ± two standard errors: a range that includes 0 shows nothing yet. "
           "For a link with the commander it's simply with the card against without. A ? means no trigger was seen from one card to the other: "
           "either it never happened, or the link isn't a trigger (a sacrifice, mana, counters), which the log reader can't count.", "",
           "| Deck | Enabler → payoff | Arm | Games | Win % | Link fired per game | Cards seen |", "|---|---|---|---|---|---|---|"]
    extras = []
    for (deck, a, b), arms in sorted(cells.items()):
        mean = {}
        seen_firing = any(x[1] for v in arms.values() for x in v)
        for arm in ("both", "enabler", "payoff", "neither"):
            v = arms.get(arm)
            if not v:
                continue
            n = len(v)
            w = sum(x[0] for x in v) / n
            p = (sum(x[0] for x in v) + 1) / (n + 2)  # smoothed: 0 wins in 3 games isn't certainty
            mean[arm] = (w, p * (1 - p) / n)
            out.append(f"| `{deck}` | {a} → {b} | {arm} | {n} | {100 * w:.0f}% | {f'{sum(x[1] for x in v) / n:.1f}' if seen_firing else '?'} | "
                       f"{sum(x[2] for x in v) / n:.0f} |")
        need = ("both", "neither") if not {"enabler", "payoff"} & set(arms) else ("both", "enabler", "payoff", "neither")
        if all(k in mean for k in need):
            sign = {"both": 1, "neither": -1} if len(need) == 2 else {"both": 1, "neither": 1, "enabler": -1, "payoff": -1}
            d = sum(sign[k] * mean[k][0] for k in need)
            se = math.sqrt(sum(mean[k][1] for k in need))
            extras.append(f"- `{deck}` {a} → {b}: extra {100 * d:+.0f} ± {200 * se:.0f}")
    out += ["", *extras] if extras else []
    if bad:
        out += ["", f"{bad} seeded games left out: the opening hand wasn't the one asked for."]
    return out


# ---------- lines: plans of three or more steps ----------

def lines_section(games: list[dict], rows: dict[str, dict], seats_cards: dict[str, dict], commanders: dict[str, list[str]]) -> list[str]:
    """How often each line's cards came together, whether its finisher connected, and the win rate either way."""
    out = []
    for line in json.loads(CURATED.read_text()).get("lines", []) if CURATED.exists() else []:
        steps = [0] * len(line["steps"])
        n, full, dealt = 0, [], []
        rest = []
        for g in games:
            for i, deck in enumerate(g["seats"]):
                info = (seats_cards.get(g["id"]) or {}).get(str(i))
                if line["deck"] not in commanders.get(deck, []) or not info or g["winner"] < 0:
                    continue
                seen = {x.split(" // ")[0] for x in info.get("seen", [])} | set(commanders[deck])  # a commander is always there
                met = [any(c.split(" // ")[0] in seen for c in st["any"] + st.get("tutors", [])) for st in line["steps"]]
                n += 1
                steps = [a + b for a, b in zip(steps, met)]
                (full if all(met) else rest).append(int(g["winner"] == i))
                hit = sum(h[2] for h in (rows.get(g["id"]) or {}).get("hits", []) if h[0] == i and h[1] == line["finisher"])
                if hit:
                    dealt.append(hit)
        if not n:
            continue
        rate = lambda v: f"{100 * sum(v) / len(v):.0f}% of {len(v)}" if v else "no games"
        out += [f"### {line['id']} ({line['deck']}, {n} games)", "", f"{line['why'][0].upper()}{line['why'][1:]}.", "",
                *[f"- {st['step']}: cards seen in {k} games" for st, k in zip(line["steps"], steps)],
                f"- every step: {len(full)} games. Win rate {rate(full)}, against {rate(rest)} without",
                f"- {line['finisher']} hit a player in {len(dealt)} games"
                + (f", for {sum(dealt) / len(dealt):.0f} damage a game" if dealt else ""), ""]
    return ["", "## Lines", "", "Seeing the cards isn't playing the line: if every step was there but the finisher never hit, "
            "suspect the AI.", "", *out] if out else []


# ---------- report ----------

def report(games: list[dict], seats_cards: dict[str, dict], only: str | None = None,
           commanders: dict[str, list[str]] | None = None) -> str:
    rows = extract(games)
    plain = [g for g in games if not g.get("hand")]
    links, offers, played = tally(plain, rows)
    lines = [f"# Card links ({sum(1 for g in plain if g['id'] in rows)} games read)", "",
             "How often one card set off another. Whose: the deck's own card, an opponent's, or ? where the log doesn't say.",
             "", "## Offers the AI declines", "",
             "Cards with a \"you may sacrifice, pay or discard\" offer that the AI took under 10% of the time (10+ offers). "
             "Don't judge these cards on their results until the AI plays them properly.", "",
             "| Card | Offers | Taken |", "|---|---|---|"]
    bad = sorted((x for x in offers.items() if x[1][0] >= 10 and x[1][1] < 0.1 * x[1][0]), key=lambda kv: -kv[1][0])
    lines += [f"| {c} | {o} | {t} |" for c, (o, t, _) in bad] or ["| none | | |"]
    known = {(a, b) for l in curated() for a in l["enablers"] for b in l["payoffs"]}
    lines += ["", "## Links by deck", "", "✓ marks a link already in data/links.json.", ""]
    for deck in sorted(links, key=lambda d: -played[d]):
        if only and only.lower() not in deck.lower():
            continue
        top = sorted(links[deck].items(), key=lambda kv: (-kv[1][1], -kv[1][0]))
        top = top if only else [x for x in top if x[1][1] >= 2][:10]
        if not top:
            continue
        lines += [f"### `{deck}` ({played[deck]} games)", "", "| Cause → payoff | Whose | Times | Games |", "|---|---|---|---|"]
        lines += [f"| {c} → {p}{' ✓' if (c, p) in known else ''} | {w} | {n} | {k} |" for (c, p, w), (n, k) in top] + [""]
    lines += lines_section(plain, rows, seats_cards, commanders or {})
    lines += seeded_section(games, rows, seats_cards)
    text = "\n".join(lines) + "\n"
    if not only:
        SIMS.mkdir(parents=True, exist_ok=True)
        (SIMS / "links.md").write_text(text)
    return text


def main():
    sys.path.insert(0, str(ROOT / "pipeline"))
    import sim
    print(report(sim.games(True), sim.cards_by_game(), sys.argv[1] if len(sys.argv) > 1 else None,
                 {d["id"]: d["commanders"] for d in sim.pool()}))


if __name__ == "__main__":
    main()
