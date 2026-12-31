"""A note on a rating can hold a line break of another kind (U+2028, U+0085: they come with pasted text): the rating is saved
and every rating still reads. Offline, on a scratch file."""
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
import plan  # noqa: E402
import ratings  # noqa: E402

plan.load = lambda *a, **k: None  # no plan to put a lesson on
notes = ["plain", "one\u2028two", "one\u2029two", "one\u0085two", "one\ntwo"]
for n in notes:
    ratings.rate("deck", "Krenko, Mob Boss", 4, note=n, slug="krenko-mob-boss")
try:
    got = [r["note"] for r in ratings.all_ratings()]
except ValueError as e:
    got = f"unreadable: {e}"
if got != notes:
    sys.exit(f"note_line_break_check: got {got!r}, want {notes!r}")
print("note_line_break_check: ok")
