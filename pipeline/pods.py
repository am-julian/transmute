"""Who plays the next games. The aim is the north star (strength.py): as many commanders as possible proven at or above
precon level (Dec 24, 2026: rework the matchups around it).

- Each pod seats up to SEATS_OURS of our lists and fills up with precons, so one game tests three decks instead of one.
  Two of ours never share a commander.
- A new commander's first list gets FLOOR games. After that a seat goes to the list with the best chance of being proven per game it
  would take. Near-certain lists come first, long shots wait, and a list that keeps losing stops by itself.
- A commander stops playing as soon as it counts (strength.PROVEN), and its games go to the next one (Dec 24:
  breadth). If later games pull it back under the line, it plays again. A list that falls under GIVE_UP or reaches MOST games
  stops too. After a proven improvement it may be built again (explore.IMPROVED): the new list plays like any new one, and
  the old one stays out.
- Only lists within the precons' limits play (openbuild.py). A plain control and the build it is compared with each get
  CONTROL_GAMES, whatever they win.
- The precons are the regular opponents: a fixed set, the least played first, so results stay comparable.

No deck gets games for being a test commander (Dec 24): a rebuilt Gitrog or Abuelo competes for its seats like any
other list. People's own decks no longer play: they have about 150 games each, and those keep counting. The exception is a deck
The owner asks about ("games" in data/human/<person>/decks.json; the first, Dec 30, 2026): it takes one seat of ours in one pod
in ASKED_EVERY until it has that many games. It never counts for the north star.
"""
from __future__ import annotations

import itertools
import math
import random
from collections import Counter, defaultdict

from strength import CONTROL_GAMES, FLOOR, GIVE_UP, MOST, PER_GAME, PROVEN, Z, commander, is_precon, of_field, phi, rebuilt

SEATS_OURS = 3    # our lists per pod. With 1 precon the scale stays tied to the precons, the fixed yardstick
CAP = 0.35        # share of a batch's pods one list may sit in, so a batch tests 9 or more lists against varied tables
ASKED_EVERY = 10  # a deck the owner asked about sits in about one pod in this many: 300 games take 2 to 4 days
AHEAD = (15, 30, 60, 120, 240)  # how many more games a seat could be the start of


def seat_counts(gs: list[dict]) -> dict[str, list[int]]:
    """How often each deck has played from each position in the turn order (1st, 2nd, ...). Only games whose seat order
    is the play order count ("order": "seats", from our Forge patch); before it, Forge flipped for who went first."""
    out: dict[str, Counter] = defaultdict(Counter)
    for g in gs:
        if g.get("order") == "seats":
            for i, s in enumerate(g["seats"]):
                out[s][i] += 1
    return out


def balance_seats(pod: list[dict], seats: dict[str, list[int]], rng: random.Random) -> list[dict]:
    """Seat a pod in the order that most evens out each deck's play positions (the first seat has an edge): every deck
    takes the position it has played least, as far as the others allow; ties are broken at random. Counts the result."""
    best, best_cost = None, None
    for perm in itertools.permutations(pod):
        # Each deck's share of its games at this position (smoothed), so a deck with many games doesn't outweigh a new one.
        n = len(perm)
        cost = sum((seats[d["id"]][i] + 1) / (sum(seats[d["id"]].values()) + n) for i, d in enumerate(perm)) + rng.random() * 1e-6
        if best_cost is None or cost < best_cost:
            best, best_cost = list(perm), cost
    for i, d in enumerate(best):
        seats[d["id"]][i] += 1
    return best


def worth(edge: float, sd: float, given: int) -> float:
    """The best chance per game of proving this deck, `given` games into this batch. Playing n more games shrinks the
    uncertainty by a known amount, so the chance that the estimate then clears the bar is known too."""
    best, now = 0.0, 1 / sd ** 2
    for n in AHEAD:
        later = 1 / (now + PER_GAME * (given + n))      # variance after them
        moves = math.sqrt(sd ** 2 - later)              # how far the estimate can be expected to move by then
        best = max(best, phi((edge - Z * math.sqrt(later)) / moves) / (given + n))
    return best


def sample_pods(decks: list[dict], n: int, size: int, focus: list[dict], gs: list[dict], rng: random.Random,
                min_precons: int = 1, everything: list[dict] | None = None) -> list[list[dict]]:
    """n pods from the playable decks. With focus decks, each pod seats the one of them with the fewest games so far, and
    the other seats go as usual. `everything` is the whole pool, for telling precons and our lists apart in old games."""
    st = of_field(gs, {d["id"]: d for d in everything or decks})
    ours = [d for d in decks if d.get("within")]
    precons = [d for d in decks if is_precon(d)]
    paired = {commander(d) for d in ours if d.get("control")}
    again = rebuilt(ours)
    # A new deck from the fixed rule is tested on its own games, so an older deck of its commander can't settle its hit rate.
    done = {commander(d) for d in ours if not d.get("control") and st[d["id"]]["chance"] >= PROVEN}
    played = Counter({k: v["games"] for k, v in st.items()})
    tried = Counter()  # games per commander, over all its lists
    for d in (d for d in ours if not d.get("control")):
        tried[commander(d)] += st[d["id"]]["games"]
    given, met = Counter(), Counter()  # in this batch: games per list, and per pair of lists
    seats = seat_counts(gs)

    def value(d: dict) -> float:
        v = st[d["id"]]
        new = (v["games"] if d.get("drawn") else tried[commander(d)]) + given[d["id"]] < FLOOR
        finished = v["chance"] >= PROVEN if d.get("drawn") else commander(d) in done
        old = (d.get("retry") or 0) != again.get(commander(d), 0)  # built again since: only its comparison with a plain deck still plays
        if d.get("control") or (d.get("drawn") and not d.get("retry") and commander(d) in paired):
            new = v["games"] + given[d["id"]] < CONTROL_GAMES
            if d.get("control"):
                return float(new)
        elif old:
            return 0.0
        if old or finished or v["games"] >= MOST or (v["chance"] < GIVE_UP and not new):
            return float(new)
        return worth(v["edge"], v["sd"], given[d["id"]]) + new

    pods = []
    asked = [d for d in decks if d.get("asked")]
    for _ in range(n):
        pod = [min(focus, key=lambda d: (played[d["id"]], rng.random()))] if focus else []
        # A chance per pod, not every tenth one: the batches are short (20 games), and a fixed place would favour some of them.
        waiting = [d for d in asked if played[d["id"]] < d["asked"]]
        if waiting and not focus and min_precons < size and rng.random() < 1 / ASKED_EVERY:
            pod = [min(waiting, key=lambda d: (played[d["id"]], rng.random()))]
        fits = lambda d: not set(d["commanders"]) & {c for p in pod for c in p["commanders"]}  # noqa: E731
        while len(pod) < min(SEATS_OURS, size - min_precons):
            rest = [d for d in ours if given[d["id"]] < max(1, CAP * n) and value(d) and fits(d)]
            if not rest:
                break
            # A little against lists already at this table in this batch, so tables vary.
            pod.append(max(rest, key=lambda d: value(d) * 0.8 ** sum(met[frozenset((d["id"], p["id"]))] for p in pod) * rng.uniform(0.95, 1)))
        # Then precons, the least played first; without enough of them, anyone else.
        for group in (precons, [d for d in decks if not is_precon(d)]):
            for d in sorted(group, key=lambda d: (played[d["id"]], rng.random())):
                if len(pod) < size and fits(d):
                    pod.append(d)
        for d in pod:
            played[d["id"]] += 1
            given[d["id"]] += 1
        met.update(frozenset((a["id"], b["id"])) for a, b in itertools.combinations(pod, 2))
        pods.append(balance_seats(pod, seats, rng))
    return pods
