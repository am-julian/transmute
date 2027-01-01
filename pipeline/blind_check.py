"""Offline checks that a rater gets no scores from the server while an eval round is on, on a scratch data folder.

The deck and list ops run for real. A readout and a build need card data, so those two are stubbed with scored replies."""
import contextlib
import copy
import io
import json
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import adds  # noqa: E402
import api  # noqa: E402
import bracket  # noqa: E402
import evals  # noqa: E402
import naming  # noqa: E402
import ratings  # noqa: E402
import readiness  # noqa: E402
import shells  # noqa: E402

fails = []


def check(what, got, want=True):
    if got != want:
        fails.append(f"{what}: got {got!r}, want {want!r}")


data = Path(tempfile.mkdtemp())
decks = data / "decks"
decks.mkdir()
api.DATA = evals.DATA = data
api.DECKS = naming.DECKS = decks
api.COLLECTION_ID = ""
evals.DIR, evals.STATE = data / "evals", data / "evals" / "state.json"
evals.DIR.mkdir()
ratings.LOG = data / "ratings.jsonl"
bracket.COMBOS = data / "combos"

SECRET = 87.654  # every score in the scratch data, so finding one anywhere in a reply is finding a leak
GRADE = "Leaked"
BUCKET = {"key": "step0", "part": "plan", "label": "Step", "kind": "enabler", "cards": 9, "fill": SECRET}
PARTS = {"plan": SECRET, "staples": SECRET, "mana": SECRET}
CHANGER = {"oid": "2", "name": "Ancient Tomb", "type": "Land"}  # puts every deck here in bracket 4 (bracket.py)
CARD = {"oid": "1", "name": "Mulldrifter", "type": "Creature", "why": "Draws cards.", "gain": SECRET, "usd": 1}


def deck(slug, commander, **kw):
    d = {"slug": slug, "commander": {"name": commander}, "build": "finish" if slug.endswith("--finish") else "free",
         "colors": "U", "spend": 1, "valid": True, "errors": [], "cards": [CARD, CHANGER], "buy_list": [CARD], "upgrades": [CARD],
         "swaps": [{"in": "A", "out": "B", "gain": SECRET}], "plan": {"summary": "Blink.", "score": SECRET, "steps": []},
         "score": {"score": SECRET, "raw": SECRET, "ceiling": SECRET, "grade": GRADE, "parts": PARTS, "buckets": [BUCKET],
                   "weakest": BUCKET, "curve": {"lands": 38}},
         "baseline": {"score": SECRET, "grade": GRADE, "parts": PARTS, "spend": 0}, "readout": readout(commander),
         "optimized": {"applied": [], "before": SECRET, "at": "2026-12-28"}, **kw}
    (decks / f"{slug}.json").write_text(json.dumps(d))
    return d


def readout(commander):
    return {"commander": {"name": commander}, "playstyle": None, "playstyle_label": None, "readiness": SECRET, "grade": GRADE,
            "basis": "deck", "parts": PARTS, "weakest": BUCKET, "why": f"Scores the deck: plan {SECRET}.",
            "bracket": bracket.estimate(["Ancient Tomb"]),
            "steps": [{"label": "Step", "kind": "enabler", "have": 9, "target": 0, "fill": SECRET}]}


ROUND, BASE, OTHER, OTHER_UP = "abuelo--finish", "abuelo", "ghalta", "ghalta--finish"
deck(ROUND, "Abuelo")
deck(BASE, "Abuelo")
deck(OTHER, "Ghalta")
deck(OTHER_UP, "Ghalta")
ratings.LOG.write_text("".join(json.dumps({"ts": 1, "kind": "deck", "commander": c, "score": 5, "slug": s}) + "\n"
                               for s, c in ((ROUND, "Abuelo"), (OTHER, "Ghalta"))))

readiness.check = lambda name, *a, **kw: readout(name)
readiness.for_playstyle = lambda text: {"playstyle": {"key": text, "label": text}, "readouts": [readout("Ghalta"), readout("Abuelo")]}
shells.build_for = lambda name, **kw: copy.deepcopy(json.loads((decks / f"{ROUND if name == 'Abuelo' else OTHER}.json").read_text()))
api._rater_slot = lambda *a: (None, True)
import finish  # noqa: E402

finish.write = lambda d: None  # a rater's build isn't saved here
adds.options = lambda slug, card, taken=(): {"score": SECRET, "cuts": []}
adds.potential = lambda slug: {"valuable": [], "near": [{"name": "A", "delta": SECRET}]}


def set_round(on):
    evals.STATE.write_text(json.dumps({"active": on, "order": [ROUND], "assign": {"r1": [ROUND], "r2": []}}))


def ask(who, op, **kw):
    return api.run({"op": op, "rater": who, **kw})


def leaks(x):
    text = json.dumps(x)
    return str(SECRET) in text or GRADE in text or "Bracket 4" in text


def stars(x):
    return x.get("rating") is not None


def brackets(x):
    """Every bracket anywhere in a reply."""
    if isinstance(x, list):
        return [b for v in x for b in brackets(v)]
    if not isinstance(x, dict):
        return []
    return [b for k, v in x.items() for b in ([v["title"]] if k == "bracket" and v else [] if k == "bracket" else brackets(v))]


READS = [("decks", {}), ("deck", {"slug": ROUND}), ("deck", {"slug": BASE}), ("scout", {"commander": "Abuelo"}),
         ("scout", {"playstyle": "blink"}), ("brew", {"commander": "Abuelo"})]
ADDS = [("add_options", {"slug": ROUND, "card": "A"}), ("potential_adds", {"slug": BASE})]

set_round(True)
for who in ("r1", "r2"):  # r2 has no deck in the round: its scores are still not theirs to see
    for op, kw in READS:
        check(f"round on, {who}: {op} {kw} has no scores", leaks(ask(who, op, **kw)), False)
    for op, kw in ADDS:
        try:
            ask(who, op, **kw)
            fails.append(f"round on, {who}: {op} on a round commander's deck should be refused")
        except ValueError:
            pass
    check(f"round on, {who}: no stars in the list", any(stars(r) for r in ask(who, "decks")["decks"]), False)
    d = ask(who, "deck", slug=ROUND)
    check(f"round on, {who}: no stars on the deck", stars(d), False)
    check(f"round on, {who}: the page is told", d.get("scores_hidden"))
    check(f"round on, {who}: the list and the mana curve stay", (d["cards"][0]["name"], d["cards"][0]["why"], d["score"]["curve"]),
          ("Mulldrifter", "Draws cards.", {"lands": 38}))
    check(f"round on, {who}: every deck is still listed", len(ask(who, "decks")["decks"]), 4)
    d = ask(who, "deck", slug=OTHER)
    check(f"round on, {who}: a deck outside the round keeps its own score", d["score"]["score"], SECRET)
    check(f"round on, {who}: but not its siblings'", (len(d["siblings"]), leaks(d["siblings"])), (1, False))
    check(f"round on, {who}: adds work outside the round", leaks(ask(who, "potential_adds", slug=OTHER)))
check("round on: the eval shows no score before rating", leaks(ask("r1", "eval_state")), False)

on = {(op, str(kw)): ask(api.OWNER, op, **kw) for op, kw in READS + ADDS}
guest = ask(api.GUEST, "decks")
check("round on, guest: the round's deck isn't listed", sorted(r["slug"] for r in guest["decks"]), sorted([BASE, OTHER, OTHER_UP]))
check("round on, guest: only other commanders' decks show scores", sorted(r["slug"] for r in guest["decks"] if leaks(r)), [OTHER, OTHER_UP])
check("round on, guest: the round commander's other build has no scores", leaks(ask(api.GUEST, "deck", slug=BASE)), False)
check("round on, guest: a deck outside the round keeps its score", ask(api.GUEST, "deck", slug=OTHER)["score"]["score"], SECRET)
check("round on, guest: and its siblings'", leaks(ask(api.GUEST, "deck", slug=OTHER)["siblings"]))
(decks / f"{ROUND}.json").rename(decks / "aside")
for who in ("r1", api.GUEST):
    check(f"round on, {who}: a round deck's file gone, its commander stays blind", leaks(ask(who, "deck", slug=BASE)), False)
(decks / "aside").rename(decks / f"{ROUND}.json")
api.COLLECTION_ID = "demo"
check("round on, guest: a build from the sample collection keeps its score", leaks(ask(api.GUEST, "decks")["decks"]))
api.COLLECTION_ID = ""


def through_main(**req):
    """The way the site asks: JSON on stdin, JSON on stdout (src/lib/pipeline.ts)."""
    was = sys.stdin, sys.argv
    sys.stdin, sys.argv, out = io.StringIO(json.dumps(req)), ["api.py"], io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            api.main()
    finally:
        sys.stdin, sys.argv = was
    return json.loads(out.getvalue())


check("round on: the site's way in hides a rater's scores", leaks(through_main(op="deck", slug=ROUND, rater="r1")), False)
check("round on: and keeps the owner's", leaks(through_main(op="deck", slug=ROUND, rater=api.OWNER)))
try:
    ask(api.GUEST, "deck", slug=ROUND)
    fails.append("round on, guest: the round's deck should be refused")
except ValueError:
    pass

set_round(False)
for op, kw in READS + ADDS:
    off = ask(api.OWNER, op, **kw)
    check(f"owner: {op} {kw} has its scores with a round on", leaks(on[op, str(kw)]))
    if op == "decks":  # the page's own switch for hiding the list's scores: it follows the round for the owner too, as before
        check("owner: eval_active follows the round", (on[op, str(kw)].pop("eval_active"), off.pop("eval_active")), (True, False))
    if (op, kw) in READS:
        check(f"owner: {op} {kw} has its bracket with a round on", set(brackets(on[op, str(kw)])), {"Bracket 4"})
    check(f"owner: {op} {kw} is the same with a round on or off", on[op, str(kw)], off)
    check(f"round off: a rater's {op} {kw} has its scores", leaks(ask("r1", op, **kw)))
check("round off, guest: every deck is listed", len(ask(api.GUEST, "decks")["decks"]), 4)

# A new op raters may call has to say what happens to its scores during a round.
access = (Path(__file__).resolve().parent.parent / "src/lib/access.ts").read_text()
names = lambda const: set(re.findall(r'"(\w+)"', re.search(rf"export const {const} = new Set\(\[(.*?)\]\)", access, re.S)[1]))
rater_ops = names("RATER_OPS") | names("RATER_BUILD_OPS")
known = [api.BLIND_ALL, api.BLIND_DECK, api.BLIND_REFUSED, api.BLIND_FREE]
check("the rater ops were read", len(rater_ops) > 15)
check("every op a rater may call is in one BLIND_ set (pipeline/api.py)",
      sorted(op for op in rater_ops if sum(op in s for s in known) != 1), [])

if fails:
    print("\n".join(f"FAIL {f}" for f in fails))
    sys.exit(1)
print("blind_check: ok")
