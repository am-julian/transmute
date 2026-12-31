"""Offline check: a plan is saved whole or not at all. The system ends the process halfway through writing it (a file-size
limit, whose signal kills); before, that left half a plan and every later build or import of the commander failed."""
import json
import resource
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import plan  # noqa: E402

plan.PLANS = Path(sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp())


def made_up(word: str) -> dict:
    return {"commander": "Test Commander", "steps": [{"label": f"Step {i}", "why": word * 40, "match": {"tags": []}} for i in range(40)]}


if len(sys.argv) > 1:  # the process that is ended
    limit = len(json.dumps(made_up("new"), indent=1)) // 2
    signal.signal(signal.SIGXFSZ, signal.SIG_DFL)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))
    plan.save("Test Commander", made_up("new"))
    sys.exit()

fails = []
for old in (None, made_up("old")):
    path = plan.path_for("Test Commander")
    path.unlink(missing_ok=True)
    if old:
        plan.save("Test Commander", old)
    ended = subprocess.run([sys.executable, __file__, str(plan.PLANS)]).returncode
    if ended != -signal.SIGXFSZ:
        fails.append(f"the save wasn't ended halfway (exit {ended})")
    try:
        if plan.load("Test Commander") != old:
            fails.append("a save that was cut off changed the plan")
        plan.save("Test Commander", made_up("new"))
        if plan.load("Test Commander") != made_up("new"):
            fails.append("the next save didn't go through")
    except ValueError as e:
        fails.append(f"a save that was cut off left half a plan ({'over the old one' if old else 'where there was none'}): {e}")
print("\n".join(["plan_save_check FAILED:"] + fails) if fails else "plan_save_check: all passed")
sys.exit(bool(fails))
