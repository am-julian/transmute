"""Offline check that a re-plan sent twice keeps its instruction once (plan.get). When the answer to the first is lost, the
retry used to add the same words to the plan's lessons again, and every later prompt repeated them. Claude is faked."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import plan  # noqa: E402
import swap  # noqa: E402

keep = tempfile.TemporaryDirectory()
plan.PLANS = swap.DATA = Path(keep.name)
Cmd = type("Cmd", (), {"name": "Test Commander"})
plan.save("Test Commander", {"steps": [{"label": "A", "match": {}}], "lessons": ["An earlier lesson."]})
plan.draft = lambda cb, cmd, lessons, ps: {"steps": [{"label": "B", "match": {}}], "lessons": lessons}
for text in ("More dinosaurs", "Fewer lands", " Fewer lands ", "More dinosaurs"):
    plan.get(None, Cmd, redraft=True, instruction=text)
got, want = plan.load("Test Commander")["lessons"], ["An earlier lesson.", "Fewer lands", "More dinosaurs"]
print("replan_twice_check: all passed" if got == want else f"replan_twice_check FAILED: the plan's lessons are {got}, not {want}")
sys.exit(got != want)
