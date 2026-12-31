"""Checks for A/B tests (ab.py): fair pairs, stopping and going on, and nothing leaking into the ratings. No Forge."""
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ab  # noqa: E402
import sim  # noqa: E402

fails = 0


def check(what: str, ok: bool):
    global fails
    if not ok:
        fails += 1
        print(f"FAIL {what}", file=sys.stderr)  # stdout is muted while tests play


def deck(id_, *commanders):
    return {"id": id_, "source": f"dck:{id_}", "commanders": list(commanders), "main": [(100 - len(commanders), "Forest")], "missing": []}


twin, old, new = deck("twin@1", "Omnath"), deck("liesa@1", "Liesa"), deck("liesa@2", "Liesa")
field = [deck(f"pre@{i}", f"Boss {i}") for i in range(8)] + [deck("pre@omnath", "Omnath"), deck("pre@boss0", "Boss 0")]
pairs = [(twin, twin), (old, new)]
bs = ab.blocks("t", pairs, field, 80, False)
check("the same name gives the same pairs", bs == ab.blocks("t", pairs, field, 80, False))
check("a longer test starts with the shorter one", ab.blocks("t", pairs, field, 200, False)[:80] == bs)
check("another name gives other pairs", ab.blocks("u", pairs, field, 80, False) != bs)
check("no pod holds one commander twice", all(
    len({c for d in b["opponents"] + [pairs[b["pair"]][0]] for c in d["commanders"]}) == 4 for b in bs))
check("decks take turns and seats rotate", set(Counter((b["pair"], b["seat"]) for b in bs).values()) == {10})
met = Counter(d["id"] for b in bs if b["pair"] == 1 for d in b["opponents"])
check("each deck meets the field evenly", len(met) == 10 and max(met.values()) - min(met.values()) <= 5)
check("own seeds differ everywhere", len({s for b in bs for s in b["seeds"]}) == 160)
check("a same-seed test shares the seed within a pair", all(b["seeds"][0] == b["seeds"][1] for b in ab.blocks("t", pairs, field, 9, True)))


def g(block, side, won, pair=0):
    return {"block": block, "side": side, "pair": pair, "seat": 2, "winner": 2 if won else -1 if block % 2 else 0, "seconds": 100}


t = ab.tally([g(i, s, i < (5 if s == "a" else 8)) for i in range(20) for s in "ab"] + [g(20, "b", True)])
check("the gap counts finished pairs only", (t["n"], t["a"], t["b"], t["gap"]) == (20, 5, 8, 15.0))
check("its error is the binomial one", abs(t["se"] - 100 * (2 * 0.325 * 0.675 / 20) ** 0.5) < 1e-9)
check("no games, no gap", ab.tally([g(0, "a", True)]) == {"n": 0})


def verdict(decks, wins):
    """The report's verdict on 300 pairs where B wins `wins` more than A's 60."""
    with tempfile.TemporaryDirectory() as tmp:
        old_ab, ab.AB = ab.AB, Path(tmp)
        (ab.AB / "v").mkdir()
        (ab.AB / "v" / "test.json").write_text(json.dumps({"rules": "", "same_seed": False, "decks": [[f"o@{i}", f"n@{i}"] for i in range(decks)]}))
        rows = [{**g(i, s, i < 60 + (wins if s == "b" else 0), i % decks), "id": f"v-{i}-{s}"} for i in range(300) for s in "ab"]
        (ab.AB / "v" / "games.jsonl").write_text("\n".join(map(json.dumps, rows)))
        text = ab.report("v")
        ab.AB = old_ab
        return "PASS" if "Verdict: PASS" in text else "no" if "not proven" in text else "none"


check("a 7-point gain over 6 decks passes, 6 points don't", (verdict(6, 21), verdict(6, 18)) == ("PASS", "no"))
check("fewer than 6 decks never pass", verdict(3, 60) == "none")
with tempfile.TemporaryDirectory() as tmp:
    a, b = Path(tmp) / "a" / "x@1.dck", Path(tmp) / "b" / "x@1.dck"
    for f, card in ((a, "Forest"), (b, "Island")):
        f.parent.mkdir()
        f.write_text(f"[Commander]\n1 Omnath\n[Main]\n99 {card}\n")
    keep, sim.forge_names = sim.forge_names, lambda: {"omnath", "forest", "island"}
    check("two lists under one file name aren't twins", ab.load_deck(str(a))["id"] != ab.load_deck(str(b))["id"])
    sim.forge_names = keep

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    sim.ROOT, sim.SIMS, sim.CACHE, sim.GAMES, ab.AB = root, root / "sims", root / "cache", root / "sims" / "games.jsonl", root / "sims" / "ab"
    sim.check_forge_build = lambda: None
    sim.compile_harness, sim.patch_ai, sim.forge_name = lambda: root, lambda: [], lambda n: n
    rules = ["v1"]
    ab.rules_id, ab.field_decks = lambda: rules[0], lambda: field
    ab.load_deck = lambda n: {"twin": twin, "old": old, "new": new}[n]
    calls = []

    def play(queues, meta, work, classes, timeout, mc, hours, games_file, errors_file, cards_file):
        """Stands in for Forge: the seat after ours wins; it stops after 7 games, as a time limit would."""
        lines = [l for q in queues for l in q]
        calls.append(len(lines))
        for l in lines[:7]:
            m = meta[l.split("|")[0]]
            seats = l.split("|")[3:]
            check("a queue line has four decks, the tested one in its seat", len(seats) == 4 and Path(seats[m["seat"]]).stem == m["seats"][m["seat"]][:-2])
            with open(games_file, "a") as fh:
                fh.write(json.dumps({**m, "winner": (m["seat"] + 1) % 4, "turns": 30, "seconds": 60}) + "\n")
        return lines[7:]

    sim.play = play
    start = lambda name="t1", a=["twin", "old"], b=[], n=10, same=False: ab.run(name, a, b, n, same, 2, None, 900)

    def refused(**kw):
        try:
            start(**kw)
        except SystemExit:
            return True
        return False

    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        for _ in range(3):
            start()
        gs = ab.games("t1")
        check("going on plays only what's left", calls == [20, 13, 6] and len({x["id"] for x in gs}) == 20)
        check("twins keep apart by their side", {s for x in gs for s in x["seats"] if s.startswith("twin")} == {"twin@1#a", "twin@1#b"})
        check("both sides meet the same table", all(
            [s.split("#")[0] for s in x["seats"]] == [s.split("#")[0] for s in y["seats"]] and x["seat"] == y["seat"]
            for x in gs for y in gs if x["block"] == y["block"]))
        start(n=14)
        check("a higher number adds games", calls[-1] == 8)
        check("nothing reaches the ratings", not sim.GAMES.exists() and not (sim.SIMS / "decks").exists())
        check("a twin report says it's noise", "any gap is noise" in ab.report("t1"))
        rules[0] = "v2"
        check("a test never mixes two AI versions", refused())
        rules[0] = "v1"
        check("the first rules may go on", not refused(n=14))
        check("nor two sets of decks", refused(a=["twin"]))
        with open(ab.AB / "t1" / "errors.jsonl", "a") as fh:
            fh.write(json.dumps({"id": "t1-0099-b", "side": "b"}) + "\n" + json.dumps({"id": "t1-0000-a", "side": "a"}) + "\n")
        check("games Forge failed on are reported by side", "0 of A's games and 1 of B's" in ab.report("t1"))
        check("sides must pair up", refused(name="t2", b=["new"]))
        start(name="t3", a=["old"], b=["new"], n=3, same=True)
        check("no verdict on a short test", "No verdict" in ab.report("t3"))

if fails:
    sys.exit(f"{fails} checks failed")
print("ab_check: all good")
