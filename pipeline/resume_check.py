"""Offline checks for a plan draft that is cut off (pipeline/plan.py): the answers Claude already gave are kept, the next
try pays only for the calls that are left, a rater's first retries don't count towards their daily plans, and each call's
time is logged. Claude is faked. The draft itself needs card data (npm run index); without it only the cap checks run."""
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import cardbase  # noqa: E402
import feedback  # noqa: E402
import plan  # noqa: E402

fails = []


def check(what, got, want):
    if got != want:
        fails.append(f"{what}: got {got!r}, want {want!r}")


tmp = Path(tempfile.mkdtemp())
stored = json.loads((plan.PLANS / "ghalta-primal-hunger.json").read_text())
plan.DATA, plan.PLANS, plan.TIMINGS, plan.PLAN_LOG = tmp, tmp / "plans", tmp / "timings.jsonl", tmp / "drafts.jsonl"
Cmd = type("Cmd", (), {"name": "Test Commander"})

# A rater's cap: a first try counts; picking a cut-off draft of the same prompt back up doesn't, twice; then it counts.
os.environ["TRANSMUTE_PLAN_CAP"] = "2"
state = {"key": "k", "resumes": 0, "answers": {}}
plan._count_attempt("r1", Cmd, None, state)
state["answers"]["draft"] = {"q": "q", "a": {}}
for _ in range(3):
    plan._count_attempt("r1", Cmd, None, state)
check("a first try and the retry past the free ones count", (plan.plans_today("r1"), state["resumes"]), (2, 2))
try:
    plan._count_attempt("r1", Cmd, None, state)
    check("the cap still holds", "no error", "refused")
except ValueError:
    pass
# Kept answers are for one prompt only, and a pasted list's draft is kept apart from the commander's own.
path = plan._resume_path("Test Commander")
plan._keep(path, {"key": "k", "at": plan.time.time(), "answers": {"draft": {}}})
check("another prompt's answers aren't picked up", plan._resume(path, "other"), {})
check("the same prompt's are", bool(plan._resume(path, "k")), True)
check("a list's draft has its own file", plan._resume_path("Test Commander", None, True) != path, True)
# A plan another live request is writing isn't started twice; one whose process is gone is picked up.
now = plan.time.time()
check("our own process", plan._writing({"pid": os.getpid(), "beat": now}), False)
check("a live process that gave a sign of life", plan._writing({"pid": os.getppid(), "beat": now}), True)
check("a process that is gone", plan._writing({"pid": 2 ** 22 + 12345, "beat": now}), False)
# The file outlives a restart and process ids are reused: a live id with an old claim is not the writer.
check("a live but unrelated process, old claim", plan._writing({"pid": os.getppid(), "beat": now - plan._lock_seconds() - 1}), False)
check("a claim with no sign of life at all", plan._writing({"pid": os.getppid()}), False)
path.unlink()

if not cardbase.CACHE.exists():
    print("resume_check: no card data, cap checks only" + ("" if not fails else "\n" + "\n".join(fails)))
    sys.exit(1 if fails else 0)

# The draft: Claude answers the draft, the review finds a problem, and the fix is cut off. The next try asks only the fix.
cb = cardbase.load()
cmd = cb.find("Ghalta, Primal Hunger")
calls, real_claude, real_review = [], feedback.run_claude, plan.review
state = {"fail_fix": True, "reviews": 0}


def fake_claude(prompt, model="haiku", timeout=120):
    step = "fix" if "A rules review of your first draft" in prompt else "draft"
    calls.append(step)
    if step == "fix" and state["fail_fix"]:
        raise RuntimeError("cut off")
    return json.loads(json.dumps(stored))


def fake_review(cmd, plan_, **kw):
    state["reviews"] += 1
    return ["Step one misreads the card."]


feedback.run_claude, plan.review = fake_claude, fake_review
try:
    plan.draft(cb, cmd)
    check("the first try", "finished", "cut off")
except RuntimeError:
    pass
check("first try: draft, then the fix that was cut off", calls, ["draft", "fix"])
kept = json.loads(plan._resume_path(cmd.name).read_text())
check("a draft that ended in an error gives the plan up", "pid" in kept, False)
check("kept from the first try", sorted(kept["answers"]), ["draft", "review"])
state["fail_fix"] = False
got = plan.draft(cb, cmd)
check("second try: only the fix", (calls, state["reviews"]), (["draft", "fix", "fix"], 1))
check("the plan carries the review", got.get("review"), ["Step one misreads the card."])
check("nothing is kept once the plan is done", plan._resume_path(cmd.name).exists(), False)
rows = [json.loads(x) for x in plan.TIMINGS.read_text().splitlines()]
check("timings logged", [r["step"] for r in rows], ["draft", "review", "fixed", "done"])
check("the done line says what was picked up", rows[-1].get("resumed"), ["draft", "review"])
# A new lesson changes the prompt: the draft starts over, and for a rater it counts (no free ride on old answers).
state["fail_fix"] = True
try:
    plan.draft(cb, cmd)
except RuntimeError:
    pass
calls.clear()
os.environ.update(TRANSMUTE_PLAN_WHO="r2", TRANSMUTE_PLAN_CAP="1")
state["fail_fix"] = False
plan.draft(cb, cmd, ["Prefer cheap creatures."])
check("a different prompt starts over, and counts", (calls[0], plan.plans_today("r2")), ("draft", 1))
# An answer that doesn't read as a plan is never kept: the next try asks again instead of failing the same way.
calls.clear()
bad = {"on": True}
good_claude = feedback.run_claude
feedback.run_claude = lambda *a, **k: {"steps": []} if bad["on"] else good_claude(*a, **k)
os.environ["TRANSMUTE_PLAN_CAP"] = "9"
try:
    plan.draft(cb, cmd, ["Another lesson."])
    check("a plan with no steps", "accepted", "refused")
except Exception:  # noqa: BLE001
    pass
bad["on"] = False
check("the next try gets a plan", bool(plan.draft(cb, cmd, ["Another lesson."]).get("steps")), True)
check("and asked Claude for the draft again", calls[0], "draft")
del os.environ["TRANSMUTE_PLAN_WHO"]
feedback.run_claude, plan.review = real_claude, real_review

print("resume_check: all good" if not fails else "\n".join(fails))
sys.exit(1 if fails else 0)
