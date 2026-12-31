"""How strong each deck is, from every game at once, and the north star: how many commanders Transmute has built a deck for
that we are confident is at or above precon level (Dec 24, 2026).

The rule: a commander counts when one of our lists for it has at least a 90% chance (PROVEN) of being as strong as the
median precon in the field or stronger, judged on that list's own games. It counts once, by its best list. Every count is worked out afresh from all the games, so when the bar or an
opponent turns out stronger or weaker than it looked, a list can slip under the line: it then leaves the count and gets
games again (pods.py). Only lists within the precons' limits count (openbuild.py: no Game Changers and so on); it doesn't
matter when they were built or from which cards. A list strong enough whose
two-card combo check is missing is provisional: it stops playing, and counts as soon as the check comes back clean. The plain
controls never count.

Beside the count stands the hit rate (days.py): of the commanders whose testing is finished, how many count. A fixed rule
that doesn't look at strength picks the commanders (explore.pick). The count alone would grow just by building more.

The yardstick is the fixed set of 50 precons in the field (the 6 lists in data/precons and data/precons/forge-field.txt). They span a lot: of
the first 24, the best win about half their games and the worst about 1 in 14, so the median stands for a typical one. Its
own uncertainty (about 2 points of win rate) is counted in every deck's chance. Results stay comparable while that set,
the Forge commit and our AI rules stay the same. After a change to the AI, drift() says whether the precons still win as
expected; if they don't, the older games no longer measure the same thing. Changing the set moves the bar.

The model: in a 4-player game each deck wins in proportion to exp(strength), so who it played is weighed in. All games
are fitted together, starting every one of our lists from the same modest guess (OURS), so a short lucky run isn't enough
and checking often doesn't add false passes the way a plain test would. Unlike the Glicko ratings (sim.ratings) it has no
floor on its uncertainty and doesn't depend on the order of the games. Fitted to the 2,243 games of Dec 22-24: win chances
on held-out games come out right, with one of our builds at the table or with four.
"""
from __future__ import annotations

import math
import random
from collections import Counter
from operator import mul
from statistics import NormalDist, median, pvariance

PROVEN = 0.90        # chance of being at or above the median precon for a commander to count (Dec 24: 90%, for breadth).
#                      The only place it's set: raise it and the lists that no longer clear it simply get more games
Z = NormalDist().inv_cdf(PROVEN)  # how many standard deviations over the bar that takes
VERSIONS = 0.2       # how much two lists of ours for one commander differ in strength by chance (Dec 22-24 rebuilds)
CONTROL_GAMES = 60   # games for a plain control and for the build it is compared with
FLOOR = 15           # games a new commander gets before we may give up on it
GIVE_UP = 0.10       # under this chance of being at precon level, we give up on a list
MOST = 400           # games after which we give up on a list, whatever its chance: it is too close to call, and others wait
FAR = 1000           # needing more games than this to be proven is "too close to call"
KNOWN = 50           # games under the old rules that make a precon one drift() can check
DRIFT = 1.7          # drift() over this is luck about 1 time in 50. A shift of 0.7 in every strength shows 1 time in 2 after 300
#                      games, nearly always after 800 (simulated on the real log)
OURS = (-0.3, 0.6)   # where one of our lists starts: mean and spread of strengths. The field's mean is 0; e^0.3 is 1.35 times
FIELD = (0.0, 0.7)   # the odds. Both were fitted to the Dec 22-24 games (they make those games most likely)
PER_GAME = 0.17      # what one game tells us about a deck: 1/variance grows by about this (p(1-p) near par)


def chol(a: list[list[float]]) -> list[list[float]]:
    """Lower Cholesky factor of a symmetric positive matrix. In plain Python: a few hundred decks take under a second."""
    low: list[list[float]] = []
    for i, row in enumerate(a):
        new: list[float] = []
        for j in range(i):
            new.append((row[j] - sum(map(mul, new, low[j]))) / low[j][j])
        new.append(math.sqrt(row[i] - sum(x * x for x in new)))
        low.append(new)
    return low


def forward(low: list[list[float]], b: list[float]) -> list[float]:
    y: list[float] = []
    for row, x in zip(low, b):
        y.append((x - sum(map(mul, row, y))) / row[-1])
    return y


def solve(low: list[list[float]], b: list[float]) -> list[float]:
    y, n = forward(low, b), len(b)
    for i in range(n - 1, -1, -1):
        y[i] /= low[i][i]
        for j in range(i):
            y[j] -= low[i][j] * y[i]
    return y


def phi(x: float) -> float:
    """Chance that a standard normal is below x."""
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def fit(gs: list[dict], ours: set[str], precons: set[str], also: list[str] = ()) -> dict[str, dict]:
    """Deck -> strength against the median precon ("edge", 0 is level with it), its uncertainty ("sd"), the chance it is at
    or above that precon ("chance"), games and wins. Decks in `also` that haven't played get their starting guess."""
    gs = [g for g in gs if len(g["seats"]) > 1]
    ids = sorted({s for g in gs for s in g["seats"]} | set(also))
    at = {d: i for i, d in enumerate(ids)}
    n = len(ids)
    prior = [OURS if d in ours else FIELD for d in ids]
    out = {d: {"games": 0, "wins": 0} for d in ids}
    rows = []
    for g in gs:
        for i, s in enumerate(g["seats"]):
            out[s]["games"] += 1
            out[s]["wins"] += g["winner"] == i
        if g["winner"] >= 0:  # a draw (time limit) says nothing about who is stronger
            rows.append(([at[s] for s in g["seats"]], g["winner"]))
    s = [m for m, _ in prior]
    for _ in range(25):
        grad = [(m - x) / sd ** 2 for x, (m, sd) in zip(s, prior)]
        info = [[0.0] * n for _ in ids]
        for i, (_, sd) in enumerate(prior):
            info[i][i] = 1 / sd ** 2
        for seats, w in rows:
            e = [math.exp(s[i]) for i in seats]
            total = sum(e)
            grad[seats[w]] += 1
            for i, x in zip(seats, e):
                p = x / total
                grad[i] -= p
                info[i][i] += p
                for j, y in zip(seats, e):
                    info[i][j] -= p * y / total
        low = chol(info)
        step = solve(low, grad)
        s = [x + d for x, d in zip(s, step)]
        if max(map(abs, step), default=0) < 1e-6:
            break
    field = [at[d] for d in ids if d in precons]
    bar = median(s[i] for i in field) if field else 0.0
    # Uncertainty of (deck - the precons' average): the variance of a contrast is |L^-1 c|^2.
    share = [0.0] * n
    for i in field:
        share[i] = 1 / len(field)
    base = forward(low, share) if ids else []
    # The bar is their median, and which precons sit in the middle is itself uncertain: what that adds to the average's own
    # uncertainty, from draws of the field (the same draws every time).
    rng, shift = random.Random(0), 0.0
    if field:
        spread = [(s[i], math.sqrt(sum(x * x for x in forward(low, [float(j == i) for j in range(n)])))) for i in field]
        draws = [[rng.gauss(m, sd) for m, sd in spread] for _ in range(2000)]
        shift = pvariance([median(x) - sum(x) / len(x) for x in draws])
    for d, i in at.items():
        unit = [0.0] * n
        unit[i] = 1.0
        sd = math.sqrt(sum((a - b) ** 2 for a, b in zip(forward(low, unit), base)) + shift)
        out[d] |= {"edge": s[i] - bar, "sd": sd, "chance": phi((s[i] - bar) / sd) if sd else 0.5}
    return out


def is_precon(d: dict) -> bool:
    """A precon: one in data/precons or one of Forge's in the field."""
    return d["source"].startswith(("precon:", "forge:"))


def is_ours(deck: str, decks: dict[str, dict]) -> bool:
    """One of our lists, older versions that have left the pool included (told by their file name)."""
    if deck in decks:
        return decks[deck]["source"].startswith(("build:", "explore:"))
    stem = deck.split("@")[0]
    return stem.startswith("explore-") or "--finish" in stem or any(d["source"] == f"build:{stem}" for d in decks.values())


def of_field(gs: list[dict], decks: dict[str, dict]) -> dict[str, dict]:
    """fit() over the pool: decks is id -> deck (sim.pool)."""
    played = {s for g in gs for s in g["seats"]}
    return fit(gs, {d for d in played | set(decks) if is_ours(d, decks)},
               {k for k, d in decks.items() if is_precon(d)}, also=list(decks))


def commander(d: dict) -> str:
    return " + ".join(sorted(d["commanders"]))


def rebuilt(decks: list[dict]) -> dict[str, int]:
    """Commander -> the number of its latest rebuild (`retry`: 1, 2 ...), for those we gave up on and built again after a proven
    improvement (explore.IMPROVED). From then on that list speaks for the commander: the older ones no longer play or count."""
    out: dict[str, int] = {}
    for d in decks:
        if d.get("retry") and d.get("within") and d.get("explore") not in ("archived", "retired"):
            out[commander(d)] = max(d["retry"], out.get(commander(d), 0))
    return out


def drift(gs: list[dict], decks: dict[str, dict]) -> tuple[int, float] | None:
    """Whether the yardstick moved with the latest Forge and AI rules: (games under them, how far the precons' wins are from
    what the games before the change predict). About 1 is luck; past DRIFT, measure again. Only precons with KNOWN games from
    before are checked, and None until they have 200 seats since: too few to say. Needs no games of its own, since every pod
    seats a precon."""
    rules = lambda g: (g.get("forge"), g.get("ai"), tuple(sorted(g.get("ai_hints") or [])))  # noqa: E731
    now = [g for g in gs if rules(g) == rules(gs[-1]) and g["winner"] >= 0] if gs else []
    old = [g for g in gs if rules(g) != rules(gs[-1])] if gs else []
    seats = Counter(s for g in old for s in g["seats"])
    known = {k for k, d in decks.items() if is_precon(d) and seats[k] >= KNOWN}
    if len(known) < 2 or sum(s in known for g in now for s in g["seats"]) < 200:
        return None
    # The precons as they were; everyone else as all games show them, on the same scale.
    was, all_ = of_field(old, decks), of_field(gs, decks)
    shift = sum(was[k]["edge"] - all_[k]["edge"] for k in known) / len(known)
    s = {k: was[k]["edge"] if k in known else v["edge"] + shift for k, v in all_.items()}
    off, var = Counter(), Counter()
    for g in now:
        e = [math.exp(s[k]) for k in g["seats"]]
        for i, k in enumerate(g["seats"]):
            if k in known:
                p = e[i] / sum(e)
                off[k] += (g["winner"] == i) - p
                var[k] += p * (1 - p)
    # Luck in the new games, and in what the old ones say about each precon.
    return len(now), sum(off[k] ** 2 / (var[k] + (var[k] * was[k]["sd"]) ** 2) for k in var) / len(var)


def place(edge: float, sd: float, others: list[dict]) -> tuple[int, int, int]:
    """Where a deck stands among others (their fits), by strength: the percent of them it is stronger than, and that percent at
    the low and high end of a 90% range for its own strength. Each of the others counts by the chance that it is weaker: most
    of our builds have few games, so their estimates bunch up at the starting guess and can't simply be counted."""
    under = lambda x: round(100 * sum(phi((x - o["edge"]) / o["sd"]) for o in others) / len(others)) if others else 0  # noqa: E731
    return under(edge), under(edge - 1.645 * sd), under(edge + 1.645 * sd)


def asked(st: dict[str, dict], decks: dict[str, dict]) -> list[dict]:
    """Each deck the owner asked about (pods.ASKED_EVERY), with its place among the precons and among our explore builds: those
    from the fixed rule with FLOOR games or more, without the plain controls and the broken (archived) lists. `why` says what
    keeps it from playing, if anything does (sim.run leaves such a deck out)."""
    why = lambda d: f"Forge lacks {', '.join(d['missing'])}" if d.get("missing") else f"{d['size']} cards" if not 96 <= d.get("size", 100) <= 100 else None  # noqa: E731
    precons = [st[k] for k, d in decks.items() if is_precon(d)]
    builds = [st[k] for k, d in decks.items() if d.get("drawn") and not d.get("control") and d.get("explore") != "archived" and st[k]["games"] >= FLOOR]
    return [{"id": k, "label": d.get("label", k), "wanted": d["asked"], "why": why(d), "games": v["games"], "wins": v["wins"], "chance": round(v["chance"], 3),
             "precons": place(v["edge"], v["sd"], precons), "builds": place(v["edge"], v["sd"], builds)}
            for k, d in decks.items() if d.get("asked") for v in [st[k]]]


def asked_section(rows: list[dict]) -> list[str]:
    """Those decks in the report (data/sims/latest.md)."""
    if not rows:
        return []
    lines = ["", "## Decks we were asked about", "",
             "Percentile: how many of them this deck is stronger than, in percent, with a 90% range. Before a deck has its games this leans on a "
             "starting guess. These decks don't count for the north star.", "",
             "| Deck | Games | Win % | Among the precons | Among our builds | At or above the median precon |", "|---|---|---|---|---|---|"]
    for r in rows:
        cells = ["-"] * 4
        if r["games"]:
            cells = [f"{100 * r['wins'] / r['games']:.0f}%", *(f"{p} ({low} to {high})" for p, low, high in (r["precons"], r["builds"])), f"{r['chance']:.0%}"]
        lines.append(f"| {r['label']} `{r['id']}` | {r['games']} of {r['wanted']}{f" (can't play: {r['why']})" if r['why'] else ''} | {' | '.join(cells)} |")
    return lines


def games_needed(edge: float, sd: float) -> int | None:
    """About how many more games until this deck would count, if it's as strong as it looks. None: not at all likely."""
    if phi(edge / sd) >= PROVEN:
        return 0
    if edge <= 0.02:
        return None
    return math.ceil(((Z / edge) ** 2 - 1 / sd ** 2) / PER_GAME)


def status(lists: list[dict]) -> str:
    """Where a commander's testing stands, from the fits of its lists: counted, provisional (strong enough, but its two-card
    combo check is still missing), given up, playing or waiting (no games yet). `checked` on each fit is whether that check
    was done."""
    games = sum(v["games"] for v in lists)
    if passed := [v for v in lists if v["chance"] >= PROVEN]:
        return "counted" if any(v["checked"] for v in passed) else "provisional"
    if not games:
        return "waiting"
    return "given up" if games >= FLOOR and all(v["chance"] < GIVE_UP or v["games"] >= MOST for v in lists) else "playing"


def north_star(gs: list[dict], decks: dict[str, dict]) -> dict:
    """The count, one row per commander with a list within the limits (its best one), best first, and how our builds compare
    with their plain controls."""
    st = of_field(gs, decks)
    moved = drift(gs, decks)
    best: dict[str, dict] = {}
    lists: dict[str, list[dict]] = {}
    plain: dict[str, dict] = {}
    again = rebuilt(list(decks.values()))
    drawn: dict[str, dict] = {}  # the list built for each picked commander, even where an older one does better
    for k, d in decks.items():
        if not d.get("within") or d.get("explore") in ("archived", "retired"):
            continue
        v = st[k] = {**st[k], "checked": d.get("combos") is not None}
        if d.get("control"):
            plain[commander(d)] = v
            continue
        row = {"commander": commander(d), "id": k, "games": v["games"], "wins": v["wins"],
               "edge": round(v["edge"], 2), "sd": round(v["sd"], 2), "chance": round(v["chance"], 3),
               "more_games": games_needed(v["edge"], v["sd"]), "retry": d.get("retry") or 0}
        if d.get("drawn") and not d.get("retry"):
            drawn[row["commander"]] = row
        if row["retry"] != again.get(row["commander"], 0):
            continue
        lists.setdefault(row["commander"], []).append(v)
        old = best.get(row["commander"])
        # A list that counts speaks for its commander first. One that hasn't played says nothing while another has.
        rank = lambda r: (r["chance"] >= PROVEN and st[r["id"]]["checked"], r["games"] > 0, r["chance"])  # noqa: E731
        if not old or rank(row) > rank(old):
            best[row["commander"]] = row
    for r in best.values():
        r["status"] = status(lists[r["commander"]])
    rows = sorted(best.values(), key=lambda r: (r["status"] != "counted", -r["chance"]))
    proven = [r for r in rows if r["status"] == "counted"]
    # The hit rate is about first tries: a commander we rebuilt had been given up on, and stays so there.
    new = {c: "given up" if c in again else status([st[drawn[c]["id"]]]) for c in sorted({*drawn, *again})}
    second = Counter(best[c]["status"] for c in again)
    # Ours against plain, commander by commander, once both have played enough. The gap is in strength: 0.2 is about 4
    # points of win rate. Its error allows for how much two lists of one commander differ anyway.
    pairs = [(st[r["id"]], plain[r["commander"]]) for r in drawn.values() if r["commander"] in plain
             and min(r["games"], plain[r["commander"]]["games"]) >= CONTROL_GAMES]
    control = None
    if len(pairs) >= 4:
        control = {"pairs": len(pairs), "gap": round(sum(a["edge"] - b["edge"] for a, b in pairs) / len(pairs), 2),
                   "error": round(math.sqrt(sum(a["sd"] ** 2 + b["sd"] ** 2 + 2 * VERSIONS ** 2 for a, b in pairs)) / len(pairs), 2),
                   "plain_proven": sum(status([b]) == "counted" for _, b in pairs), "ours_proven": sum(status([a]) == "counted" for a, _ in pairs)}
    return {"proven": len(proven), "provisional": sum(r["status"] == "provisional" for r in rows), "commanders": len(rows), "drawn": len(new), "drawn_proven": sum(x == "counted" for x in new.values()),
            "new": new, "rebuilt": {"commanders": len(again), "counted": second["counted"], "given_up": second["given up"]},
            "led": sorted({commander(d) for d in decks.values() if d.get("led")} & set(new)),  # those picked by decks led (days.py)
            "unchecked": sum(bool(d.get("within")) and d.get("combos") is None and not d.get("explore") in ("archived", "retired") for d in decks.values()),
           
            "likely": round(sum(r["chance"] for r in rows), 1), "control": control, "drift": moved, "rows": rows, "asked": asked(st, decks)}


def section(ns: dict) -> list[str]:
    """The north star in the report (data/sims/latest.md)."""
    lines = ["## North star: commanders proven at precon level", "",
             f"**{ns['proven']} of {ns['commanders']} commanders** at {PROVEN:.0%} sure. A commander counts when its best list within the precons' "
             f"limits (no Game Changers) has a {PROVEN:.0%} chance or better of being at least as strong as the median precon, on its "
             f"own games (pipeline/strength.py). About {ns['likely']:.0f} are likely there, proven or not.", ""]
    if (b := ns.get("rebuilt") or {}).get("commanders"):
        lines += [f"**First try: {ns['proven'] - b['counted']}. On a rebuild: {b['counted']}**, of {b['commanders']} commanders we had given up on and built again after a proven "
                  f"improvement ({b['given_up']} given up on again). A rebuild starts afresh, like any new list, and stays out of the hit rate (sim/REBUILDS.md).", ""]
    if c := ns["control"]:
        lines += [f"Against plain decks of the most played cards, for the same {c['pairs']} commanders: ours are stronger by {c['gap']:+.2f} ± "
                  f"{2 * c['error']:.2f} (0.2 is about 4 points of win rate); proven, {c['ours_proven']} of ours and {c['plain_proven']} plain.", ""]
    if ns["unchecked"]:
        more = f" Commanders strong enough that only wait for that check: {ns['provisional']}." if ns["provisional"] else ""
        lines += [f"Not yet checked for two-card combos (Commander Spellbook): {ns['unchecked']} of our lists. They play, but can't count until they are.{more}", ""]
    lines += ["| Commander | Chance | Games | Win % | Games still needed |", "|---|---|---|---|---|"]
    for r in ns["rows"]:
        need = ("not played yet" if not r["games"] else "counts" if r["status"] == "counted" else "provisional: no combo check yet" if r["status"] == "provisional" else f"~{r['more_games']}" if (r["more_games"] or FAR) < FAR
                else "too close to call" if r["chance"] > 0.3 else "looks weaker")
        if r["status"] == "given up":
            need = "given up"
        win = f"{100 * r['wins'] / r['games']:.0f}%" if r["games"] else "-"
        lines.append(f"| {r['commander']}{' (rebuilt)' if r.get('retry') else ''} `{r['id']}` | {r['chance']:.0%} | {r['games']} | {win} | {need} |")
    if ns["drift"] and ns["drift"][1] > DRIFT:
        lines += ["", f"**The yardstick may have moved:** in the {ns['drift'][0]} games since Forge or our AI rules last changed, the "
                  f"precons' wins are off by {ns['drift'][1]:.1f} times what luck allows. Count only games since the change."]
    return lines
