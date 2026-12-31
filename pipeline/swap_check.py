"""Offline checks for one-card changes (pipeline/swap.py) and for the plan an older deck is judged by (plan.built_with).

The swaps need card data (npm run index); without it only the plan checks run. It builds its own decks, from the plans in
data/plans and your card list, in a temporary folder: no deck is touched, and none has to be there."""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

os.environ["TRANSMUTE_NO_CLAUDE"] = "1"
sys.path.insert(0, str(Path(__file__).parent))
import adds  # noqa: E402
import cardfit  # noqa: E402
import deckscore  # noqa: E402
import feedback  # noqa: E402
import finish  # noqa: E402
import plan  # noqa: E402
import swap  # noqa: E402
from common import DATA, load_prefs  # noqa: E402

fails = []


def check(what, got, want):
    if got != want:
        fails.append(f"{what}: got {got!r}, want {want!r}")


def step(label):
    return {"label": label, "match": {"tags": ["x"]}}


tmp = Path(tempfile.mkdtemp())
real_plans, plan.PLANS = plan.PLANS, tmp
old, new = {"steps": [step("A"), step("B")]}, {"steps": [step("C")]}
plan.save("Test Commander", old)
plan.save("Test Commander", {**old, "lessons": ["a lesson changes no step"]})
check("a lesson archives nothing", (tmp / "old").exists(), False)
plan.save("Test Commander", new)
labels = lambda p: [s["label"] for s in (p or {}).get("steps", [])]  # noqa: E731
check("plan on file", labels(plan.load("Test Commander")), ["C"])
check("old deck keeps its plan", labels(plan.built_with("Test Commander", {"plan": old})), ["A", "B"])
check("new deck gets the new plan", labels(plan.built_with("Test Commander", {"plan": new})), ["C"])
check("unknown plan", plan.built_with("Test Commander", {"plan": {"steps": [step("Z")]}}), None)
# A plan step's target isn't a cap: cards past it count, each half as much, scaled from an unread card (0) to the best (1).
bucket = {"part": "plan", "n": 2, "ideal": 2.0, "zero": 0.3}
check("a step at its target", deckscore.step_fill(bucket, [1, 1]), (1.0, 0.0))
check("cards past a step's target", deckscore.step_fill(bucket, [1, 1, 1, 1]), (1.0, 0.375))
check("a decent card past the target", round(deckscore.step_fill(bucket, [1, 1, 0.65])[1], 4), 0.0813)
check("an unread card past the target", deckscore.step_fill(bucket, [1, 1, 0.3]), (1.0, 0.0))
check("past the target with no ratings, or for a role", deckscore.step_fill({**bucket, "zero": None}, [1, 1, 1]), (1.0, 0.0))

# The draft a waiting page can read: each phase, then nothing once a run fails.
real_data, plan.DATA = plan.DATA, tmp
real_draft = plan._draft
Cmd = type("Cmd", (), {"name": "Test Commander"})
full = {"fantasy": "Win.", "steps": [{**step("A"), "kind": "payoff", "example": "Sol Ring"}]}
phases = []


def fake(cb, cmd, lessons, ps, check, deck_cards, known, show):
    phases.append(plan.progress(cmd.name).get("phase"))
    show("checking", full)
    phases.append(plan.progress(cmd.name)["phase"])
    if lessons:
        raise RuntimeError("Claude is down")
    return full


plan._draft = fake
plan.draft(None, Cmd)
check("draft phases", [*phases, plan.progress("Test Commander")["phase"]], [None, "checking", "done"])
check("draft by playstyle", plan.progress("Test Commander", "goad"), {})
try:
    plan.draft(None, Cmd, ["fail"])
except RuntimeError:
    pass
check("a failed draft is taken down", (phases[2], plan.progress("Test Commander")), (None, {}))
plan._draft, plan.DATA = real_draft, real_data
plan.PLANS = real_plans

# Shared lessons are guidelines wherever they are used: a plan can set one aside, and later prompts respect that.
real_lessons, plan.shared_lessons = plan.shared_lessons, lambda: ["Run sweepers.", "Run ramp."]
aside = {"steps": [step("A")], "set_aside": [{"lesson": "Run sweepers.", "why": "a token deck"}]}
check("lessons read as guidelines", "guidelines, not strict rules" in plan.guidelines() and "- Run ramp." in plan.guidelines(), True)
check("no lesson set aside, none mentioned", "sets these aside" in plan.guidelines({"steps": []}), False)
check("a lesson set aside comes with its reason", "- Run sweepers. Why: a token deck" in plan.guidelines(aside), True)
check("the player's own feedback isn't repeated as a guideline", "Run ramp" in plan.guidelines(skip=["Run ramp."]), False)
raw_plan = {"steps": [{"label": "A", "match": {"type": "Creature"}}], "set_aside": [{"lesson": "Run sweepers.", "why": "a token deck"}, {"lesson": "Run ramp.", "why": ""},
            {"lesson": "The player said no infinite combos", "why": "more power"}, "junk"]}
check("a plan keeps the shared lessons it set aside with a reason, and nothing else", plan.validate(type("Cb", (), {"tag_label": {}, "find": lambda *_: None}), raw_plan, set()).get("set_aside"),
      aside["set_aside"])
asked = []
real_claude, feedback.run_claude = feedback.run_claude, lambda prompt, **_: asked.append(prompt) or {}
RealCmd = type("RealCmd", (), {"name": "Test Commander", "mana_cost": "{G}", "cmc": 1.0, "ci": "G", "text": "Trample", "type_line": "Legendary Creature", "oid": "test"})
plan.review(RealCmd, aside)
cardfit._ask(RealCmd, aside, [])
check("the plan review and the card ratings see it", ["Run sweepers. Why: a token deck" in p for p in asked], [True, True])
check("the review judges the reason, the ratings take it as settled", ["don't hold the deck to them" in p for p in asked], [False, True])
asked.clear()
plan.review(RealCmd, aside, own_deck=True)
plan.review(RealCmd, aside, feedback_on_deck=["No infinite combos."])
check("the player's own list isn't held to lessons", "Lessons from other decks" in asked[0], False)
check("the review can't overrule the player's feedback", "player's own feedback on this deck:\n  - No infinite combos." in asked[1], True)
feedback.run_claude, plan.shared_lessons = real_claude, real_lessons

# Card-fit ratings outlast a new shared rule, but not a rewritten plan.
real_dir, cardfit.DIR = cardfit.DIR, tmp
real_shared, cardfit._shared = cardfit._shared, lambda: ["rule one"]
rated = {"plan": cardfit._plan_hash(old), "steps": cardfit.steps_key(old), "cards": {"Sol Ring": [2, [0]], "Bad Card": [0, [], "no"]}}
cardfit.path(Cmd.name, None).write_text(json.dumps(rated))
cardfit._shared = lambda: ["rule one", "a new rule"]
check("ratings after a new shared rule", cardfit.load(Cmd, old), {"Sol Ring": (2, [0]), "Bad Card": (0, [])})
check("reasons after a new shared rule", cardfit.reasons(Cmd, old), {"Bad Card": "no"})
check("ratings after a new plan", cardfit.load(Cmd, new), {})
cardfit.DIR, cardfit._shared = real_dir, real_shared

if (DATA / "scryfall" / "oracle-cards.jsonl.gz").exists():
    import cardbase
    import shells

    cb = cardbase.load()
    adds.DECKS = swap.DECKS = finish.DECKS = tmp
    import unfinished
    swap.BEFORE, unfinished.FILE = tmp / "swap-before.json", tmp / "unfinished.json"  # a killed check leaves nothing behind for the real decks
    names = lambda d: sorted(c["name"] for c in d["cards"] for _ in range(c.get("qty") or 1))  # noqa: E731
    ghalta, irulan = "Ghalta, Primal Hunger", "Princess Irulan Corrino"
    built = {}
    for name, how in ((ghalta, {}), (ghalta, {"mode": "finish", "budget": 50}), (irulan, {}), (irulan, {"mode": "finish", "budget": 50}),
                      ("Joel, Resolute Survivor + Abby, Merciless Soldier", {}), ("The Ur-Dragon", {"playstyle": "goad"})):
        d = shells.build_for(name, save=False, cb=cb, prefs=load_prefs(), **how)
        built[d["slug"]] = json.dumps(d)
    put = lambda slug: (tmp / f"{slug}.json").write_text(built[slug])  # noqa: E731  the deck as it was built
    # Irulan's plan is rewritten after her deck is built: a swap still goes by the plan the deck came from (a full rebuild
    # would change many of its cards).
    plan.PLANS = tmp / "plans"
    shutil.copytree(real_plans, plan.PLANS)
    on_file = plan.load(irulan)
    plan.save(irulan, {**on_file, "steps": on_file["steps"][:-1] + [{**on_file["steps"][-1], "label": "Rewritten"}]})
    check("the rewritten plan is on file", labels(plan.load(irulan))[-1], "Rewritten")
    for slug in ("princess-irulan-corrino", "ghalta-primal-hunger--finish"):
        put(slug)
        was = json.loads(built[slug])
        for land in (False, True):
            ctx = swap.context(cb, slug)
            out = next(c for c in ctx[5] if c.is_land == land and not c.mdfc_land and c.name not in load_prefs()["always"])
            into = swap.best(cb, ctx, out)
            got = swap.change(cb, ctx, out, into)
            kind = f"{slug} {out.name} → {into.name}"
            check(f"{kind}: only that card changes", (set(names(was)) - set(names(got)), set(names(got)) - set(names(was))), ({out.name}, {into.name}))
            check(f"{kind}: land for land", bool(into.is_land), land)
            check(f"{kind}: score stays near", abs(got["score"]["score"] - was["score"]["score"]) <= 5, True)
            check(f"{kind}: size", got["total"], 100)
            check(f"{kind}: plan steps", labels(got["plan"]), labels(was["plan"]))
            back = swap.change(cb, swap.context(cb, slug), into, out)
            check(f"{kind}: undo", (names(back), back["score"]["score"]), (names(was), was["score"]["score"]))
            if was.get("build") == "finish":
                check(f"{kind}: in budget", sum(d["usd"] or 0 for d in got["cards"] if d.get("buy")) <= max(
                    was["budget"], sum(d["usd"] or 0 for d in was["cards"] if d.get("buy"))), True)

    # What a card came in for is kept, through later swaps and back again.
    slug = "ghalta-primal-hunger--finish"
    put(slug)
    on = lambda n: next((c.get("replaces") for c in json.loads((tmp / f"{slug}.json").read_text())["cards"] if c["name"] == n), None)  # noqa: E731
    first, was = next((c["name"], c["replaces"]) for c in json.loads((tmp / f"{slug}.json").read_text())["cards"] if c.get("replaces"))
    names_in = [first]
    for _ in range(2):
        ctx = swap.context(cb, slug)
        out = swap.in_deck(ctx, names_in[-1])
        names_in.append(swap.change(cb, ctx, out, swap.best(cb, ctx, out, banned=set(names_in) | {was})) and None or next(
            c["name"] for c in json.loads((tmp / f"{slug}.json").read_text())["cards"] if c.get("replaces") == out.name))
    check("a card says which one it came in for", [on(n) for n in names_in], [None, None, names_in[1]])
    ctx = swap.context(cb, slug)
    swap.change(cb, ctx, swap.in_deck(ctx, names_in[2]), cb.find(first))
    check("a card that comes back says what it said before", on(first), was)
    free = "ghalta-primal-hunger"
    put(free)
    ctx = swap.context(cb, free)
    out = next(c for c in ctx[5] if not c.is_land and not c.mdfc_land and c.name.lower() not in ctx[7])
    dear = next(c for c in cb.cards.values() if not c.owned and not c.is_land and not c.mdfc_land and c.ci == "G" and c.usd and not swap.in_deck(ctx, c.name))
    got = swap.change(cb, ctx, out, dear)
    check("a card to buy on a free deck says it too", [b.get("replaces") for b in got["buy_list"] if b["name"] == dear.name], [out.name])

    # Partners: the second commander is never a cut or a buy. Playstyle decks keep their playstyle.
    slug = "joel-resolute-survivor-abby-merciless-soldier"
    put(slug)
    ctx = swap.context(cb, slug)
    abby = ctx[1].partners[1]
    check("partner is protected", abby.lower() in ctx[7], True)
    out = next(c for c in ctx[5] if not swap.is_land(c) and c.name.lower() not in ctx[7])
    got = swap.change(cb, ctx, out, swap.best(cb, ctx, out))
    check("partner isn't a buy", (abby in [b["name"] for b in got["buy_list"]], got["spend"]), (False, round(sum(b["usd"] or 0 for b in got["buy_list"]), 2)))
    try:
        swap.change(cb, swap.context(cb, slug), swap.in_deck(ctx, abby), out)
        fails.append("the partner was swapped out")
    except ValueError:
        pass
    slug = "the-ur-dragon--goad"
    put(slug)
    ctx = swap.context(cb, slug)
    out = next(c for c in ctx[5] if not swap.is_land(c) and c.name.lower() not in ctx[7])
    check("playstyle kept", swap.change(cb, ctx, out, swap.best(cb, ctx, out))["readout"]["playstyle"], "goad")

    # A note that says "with what" (Claude stubbed): the named card is on offer and preferred, owned or not, over budget or not.
    who = lambda t: [(c.name, a) for c, a in feedback.named_cards(cb, t)]  # noqa: E731
    for t in ("swap this, it doesn't work with Kodama's Reach", "It isn't good with Kodama's Reach", "trade it, it dies to Kodama's Reach"):
        check(f"{t!r} doesn't ask for the card", who(t), [("Kodama's Reach", False)])
    check("a name on its own", who("craterhoof behemoth"), [("Craterhoof Behemoth", True)])
    check("with a card", who("Too slow. Replace it with Craterhoof Behemoth, please"), [("Craterhoof Behemoth", True)])
    check("a card mentioned", who("it does what Craterhoof Behemoth does"), [("Craterhoof Behemoth", False)])
    for t in ("I don't want Craterhoof Behemoth here", "never play Craterhoof Behemoth", "why use Craterhoof Behemoth?", "too weak to run Craterhoof Behemoth with"):
        check(f"turned down, not asked for: {t}", who(t), [("Craterhoof Behemoth", False)])
    check("a no in another clause doesn't count", who("not good, replace with Craterhoof Behemoth"), [("Craterhoof Behemoth", True)])
    check("why not is a yes", who("why not try Craterhoof Behemoth?"), [("Craterhoof Behemoth", True)])
    for t in ("I want lifelink", "I want flight", "I want regeneration"):
        check(f"an ability, not a card: {t}", who(t), [])
    check("a one-word name in small letters is on offer, no more", who("replace with fog"), [("Fog", False)])
    check("with a capital it's asked for", who("replace with Fog"), [("Fog", True)])
    check("a name that ends in a mark", who("replace with To Arms!"), [("To Arms!", True)])
    check("plain words aren't cards", who("too slow, and I fear the opposition will murder it"), [])
    slug = "ghalta-primal-hunger--finish"
    feedback.LOG, feedback.PREFS = tmp / "notes.jsonl", tmp / "note-prefs.json"
    real_prefs, feedback.load_prefs = feedback.load_prefs, lambda: json.loads(feedback.PREFS.read_text())
    real_claude, asked = feedback.run_claude, []

    def note_on(text, says, land=False):
        """Swap a card out, answer the note, and hand back (reply, the deck on file, the prompt)."""
        put(slug)
        feedback.PREFS.write_text(json.dumps(load_prefs()))
        asked.clear()
        feedback.run_claude = lambda prompt, **_: (asked.append(prompt), says(prompt))[1]
        ctx = swap.context(cb, slug)
        out = next(c for c in ctx[5] if c.is_land == land and not c.mdfc_land and c.name.lower() not in ctx[7])
        into = feedback.replace(ghalta, out.name, cb=cb, deck_slug=slug)["added"][0]
        got = feedback.answer(ghalta, out.name, text(into) if callable(text) else text, into, slug, cb=cb)
        return got, json.loads((tmp / f"{slug}.json").read_text()), asked[0], into

    def down(_):
        raise RuntimeError("Claude is down")

    dear = next(c for c in sorted(cb.cards.values(), key=lambda c: -(c.usd or 0)) if c.usd and c.ci == "G" and not c.owned and not c.is_land and not c.mdfc_land
                and len(c.name.split()) > 1 and feedback.named_cards(cb, f"with {c.name}") == [(c, True)])
    got, deck, prompt, into = note_on(f"Replace it with {dear.name}", lambda _: {"pick": dear.name, "reply": "In it goes."})
    bought = next((c for c in deck["cards"] if c["name"] == dear.name), {})
    check("a named card is offered to Claude first", (f"\n{dear.name} | " in prompt, f"The player names {dear.name}" in prompt), (True, True))
    check("a named card goes in, over budget too", (got["added"], bought.get("buy"), dear.usd > deck["budget"]), ([dear.name], True, True))
    check("and shows among the cards to buy, with its price", [b["usd"] for b in deck["buy_list"] if b["name"] == dear.name], [dear.usd])
    got, deck, _, into = note_on(f"with {dear.name}", down)
    check("Claude is down: the card asked for still goes in", got["added"], [dear.name])
    got, deck, _, into = note_on(f"too much like {dear.name}", down)
    check("Claude is down: a card only mentioned doesn't", got["added"], [into])
    got, deck, prompt, into = note_on("replace with Boseiju, Who Endures", lambda _: {"pick": "Boseiju, Who Endures", "reply": "Kept my pick."})
    check("a land for a spell is refused in the reply", (got["added"], got["reply"]), ([into], "Boseiju, Who Endures counts as a land, and the slot is a spell's. Kept my pick."))
    got, deck, _, into = note_on(f"replace with {dear.name}", lambda _: {"pick": dear.name, "reply": ""}, land=True)
    check("a spell for a land is refused too", (got["added"], "isn't a land" in got["reply"]), ([into], True))
    got, *_ = note_on("replace with Counterspell", lambda _: {"pick": "Counterspell", "reply": ""})
    check("a card outside the colors is refused", "outside Ghalta, Primal Hunger's colors" in got["reply"], True)
    got, *_ = note_on("replace with Forest", lambda _: {"reply": ""}, land=True)
    check("a basic is refused for what it is", got["reply"], "Forest is a basic land, and the mana base sets those.")
    got, deck, prompt, into = note_on(lambda into: f"replace with {into}", lambda _: {"reply": "Already there."})
    check("asking for the card that just went in isn't refused", (got["reply"], got["added"], "can't go in" in prompt), ("Already there.", [into], False))

    def undone(_):  # the slot moves on while Claude is out
        d = json.loads((tmp / f"{slug}.json").read_text())
        d["cards"] = [c for c in d["cards"] if c["name"] != slot_card[0]]
        (tmp / f"{slug}.json").write_text(json.dumps(d))
        raise RuntimeError("Claude is down")

    slot_card = []
    got, deck, _, into = note_on(lambda into: slot_card.append(into) or f"with {dear.name}", undone)
    check("a card that couldn't go in isn't said to be in", (f"{dear.name} is in" in got["reply"], any(c["name"] == dear.name for c in deck["cards"])), (False, False))
    feedback.run_claude, feedback.load_prefs = real_claude, real_prefs

    # Undo: back into the slot it left, through later swaps; never into another deck or at another card's cost.
    slug = "princess-irulan-corrino"
    feedback.LOG, feedback.PREFS = tmp / "log.jsonl", tmp / "prefs.json"
    feedback.load_prefs = adds.load_prefs = lambda: json.loads(feedback.PREFS.read_text())
    feedback.PREFS.write_text(json.dumps(load_prefs()))
    start, ctx = names(json.loads((tmp / f"{slug}.json").read_text())), swap.context(cb, slug)
    gone = next(c.name for c in ctx[5] if not swap.is_land(c) and c.name.lower() not in ctx[7])
    a = feedback.replace(irulan, gone, cb=cb, deck_slug=slug)["added"][0]
    b = feedback.replace(irulan, a, cb=cb, deck_slug=slug)["added"][0]
    check("undo through two swaps", names(feedback.unban(irulan, gone, slug, cb)), start)
    now = names(feedback.unban(irulan, a, slug, cb))
    check("a slot that's gone costs no card", now, start)
    other = "princess-irulan-corrino--finish"
    put(other)
    mine = names(json.loads((tmp / f"{other}.json").read_text()))
    feedback.replace(irulan, gone, cb=cb, deck_slug=slug)
    check("undo from another deck leaves it alone", names(feedback.unban(irulan, gone, other, cb)), mine)

print("\n".join(["swap_check FAILED:"] + fails) if fails else "swap_check: all passed")
sys.exit(bool(fails))
