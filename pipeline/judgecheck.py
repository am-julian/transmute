"""How good is the bench's judge? Compare its per-card fit verdicts with the owner's blind labels.

Labels: data/bench/labels/set-1-labels.csv, columns "#" and "Your call" (fits / misfit / unsure), as exported
from the "Transmute judge check" sheet. The key (set-1-key.json) holds the opus judge's three votes per card.
Each --run adds another judge: the per-card verdicts that run gave the same commander and card (for example a
--rereview of noise-v2-1 with --review-model sonnet).

    python3 pipeline/judgecheck.py --run r8-sonnet-judge
"""
import argparse
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LABELS = ROOT / "data" / "bench" / "labels"
RUNS = ROOT / "data" / "bench" / "runs"


def run_verdicts(run: str) -> dict[tuple[str, str], str]:
    """(commander, card) -> fits/misfit from a bench run's v2 per-card review."""
    out = {}
    for f in (RUNS / run).glob("*.json"):
        if f.name == "results.json":
            continue
        saved = json.loads(f.read_text())
        deck, rv = saved.get("deck") or {}, saved.get("review") or {}
        cmd = deck.get("commander")
        cmd = cmd.get("name") if isinstance(cmd, dict) else cmd
        order = [d["name"] for d in deck.get("cards", []) if d.get("role") != "commander" and not d.get("qty")]
        for row in rv.get("cards") or []:
            if isinstance(row, list) and len(row) >= 3 and isinstance(row[0], int) and 1 <= row[0] <= len(order):
                out[(cmd, order[row[0] - 1])] = "fits" if row[2] else "misfit"
    return out


def score(name: str, judge: dict[int, str], human: dict[int, str]) -> str:
    both = [i for i in human if human[i] in ("fits", "misfit") and i in judge]
    if not both:
        return f"{name}: no overlap with the labels"
    agree = sum(judge[i] == human[i] for i in both)
    strict = sum(judge[i] == "misfit" and human[i] == "fits" for i in both)  # judge calls a good card a misfit
    lenient = sum(judge[i] == "fits" and human[i] == "misfit" for i in both)  # judge lets a bad card through
    return (f"{name}: agrees on {agree}/{len(both)} ({agree / len(both):.0%}); "
            f"too strict {strict}, too lenient {lenient}; disagrees on #{', #'.join(str(i) for i in both if judge[i] != human[i]) or '-'}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default="set-1")
    ap.add_argument("--run", action="append", default=[], help="a bench run whose judge to score too")
    a = ap.parse_args()
    key = json.loads((LABELS / f"{a.set}-key.json").read_text())
    with open(LABELS / f"{a.set}-labels.csv", newline="") as f:
        rows = [r for r in csv.reader(f)]
    head = next(i for i, r in enumerate(rows) if r and r[0] == "#")
    col = rows[head].index("Your call")
    human = {int(r[0]): r[col].strip().lower() for r in rows[head + 1:] if r and r[0].isdigit()}
    print(f"{sum(v in ('fits', 'misfit') for v in human.values())} labelled, {sum(v == 'unsure' for v in human.values())} unsure")
    print(score("opus (majority of 3)", {k["n"]: k["judge_majority"] for k in key}, human))
    for run in a.run:
        v = run_verdicts(run)
        print(score(run, {k["n"]: v[(k["commander"], k["card"])] for k in key if (k["commander"], k["card"]) in v}, human))


if __name__ == "__main__":
    main()
