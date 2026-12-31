"""Offline check that a deck survives a rename, or the delete of the deck it upgrades, that is stopped halfway
(pipeline/naming.py): both used to write straight over the deck, and half a file opened no page of that commander."""
import json
import os
import resource
import signal
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import naming  # noqa: E402

fails = []
keep = tempfile.TemporaryDirectory()
naming.DECKS = d = Path(keep.name)
deck = {"commander": {"name": "Test Commander"}, "slug": "test--finish", "deck_type": "upgrade", "parent": "test", "title": "Test $100 Upgrade",
        "cards": [{"name": f"Card {i}"} for i in range(99)]}
p = d / "test--finish.json"


def stopped_halfway(change) -> int | None:
    """Run change in a process of its own that the system ends once it has written half a deck. Returns the signal."""
    pid = os.fork()
    if not pid:
        signal.signal(signal.SIGXFSZ, signal.SIG_DFL)  # past the limit: ended on the spot, nothing gets to clean up
        half = len(json.dumps(deck)) // 2
        resource.setrlimit(resource.RLIMIT_FSIZE, (half, half))
        change()
        os._exit(0)
    status = os.waitpid(pid, 0)[1]
    return os.WTERMSIG(status) if os.WIFSIGNALED(status) else None


for what, change in (("a rename", lambda: naming.rename("test--finish", "Big Dinos")), ("deleting its base", lambda: naming.base_deleted("test"))):
    p.write_text(json.dumps(deck))
    if stopped_halfway(change) != signal.SIGXFSZ:
        fails.append(f"{what}: wasn't stopped halfway, so this proves nothing")
    try:
        if json.loads(p.read_text()) != deck:
            fails.append(f"{what}, stopped halfway, changed the deck")
    except ValueError:
        fails.append(f"{what}, stopped halfway, left {p.stat().st_size} bytes of a deck that can't be read")
p.write_text(json.dumps(deck))
naming.rename("test--finish", "Big Dinos")
if (got := json.loads(p.read_text())) != {**deck, "title": "Big Dinos"}:
    fails.append(f"a rename that isn't stopped: {got.get('title')!r}")
print("\n".join(["half_renamed_check FAILED:"] + fails) if fails else "half_renamed_check: all passed")
sys.exit(bool(fails))
