"""A log whose last line was cut off by a crash: everything before it still reads, and the next save gets a line of its own.
Star ratings, card feedback and the count of a rater's plans. Offline, on scratch files."""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

# The pipeline keeps its data in the folder beside it. This runs a copy of it in a scratch folder, so nothing here can read or
# write the real data/, whatever the pipeline comes to save there. No key to the second copy on GitHub either.
keep = tempfile.TemporaryDirectory()
tmp = Path(keep.name) / "data"
tmp.mkdir()
sys.path.insert(0, str(shutil.copytree(Path(__file__).resolve().parent, Path(keep.name) / "pipeline")))
for k in [k for k in os.environ if k.startswith("FEEDBACK_GITHUB_")]:
    del os.environ[k]
import feedback  # noqa: E402
import plan  # noqa: E402
import ratings  # noqa: E402

fails = []


def check(what, run, want):
    try:
        got = run()
    except Exception as e:  # noqa: BLE001
        got = f"{type(e).__name__}: {e}"
    if got != want:
        fails.append(f"{what}: got {got!r}, want {want!r}")


def rate(score):
    return ratings.rate("deck", "Krenko, Mob Boss", score, slug="krenko-mob-boss")["score"]


def cut(log: Path):
    """The last row again, as far as a crash let it get: a few bytes, and no line end."""
    log.write_text(log.read_text() + log.read_text().split("\n")[-2][:40])


for log, save, read in [
    (ratings.LOG, rate, lambda: [r["score"] for r in ratings.all_ratings()]),
    (feedback.LOG, lambda n: feedback._log({"commander": "Krenko, Mob Boss", "card": n}), lambda: [r["card"] for r in feedback.history("Krenko, Mob Boss")][::-1]),
    (plan.PLAN_LOG, lambda n: plan.log_plan("r1", f"Commander {n}"), lambda: list(range(1, plan.plans_today("r1") + 1))),
]:
    save(1)
    cut(log)
    check(f"{log.name}: read with a line cut off", read, [1])
    check(f"{log.name}: the next save", lambda: save(2) and None, None)  # noqa: B023
    check(f"{log.name}: read after it", read, [1, 2])
    whole = [x for x in log.read_text().split("\n") if x.startswith("{") and x.endswith("}")]
    check(f"{log.name}: whole lines", lambda: len([json.loads(x) for x in whole]), 2)  # noqa: B023

# Cut inside a letter: "é" is two bytes, and only the first was saved.
import offsite  # noqa: E402

ratings.LOG.write_bytes(ratings.LOG.read_bytes() + b'{"ts": 9, "note": "caf\xc3')
check("ratings.jsonl: read with a letter cut in half", lambda: [r["score"] for r in ratings.all_ratings()], [1, 2])
check("the second copy on GitHub: rows with a letter cut in half", lambda: [r["row"]["score"] for r in offsite.rows() if r["log"] == "ratings"], [1, 2])

if fails:
    sys.exit("cut_line_check: " + "\n  ".join(["", *fails]))
print("cut_line_check: ok")
