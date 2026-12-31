"""When the lab's 2027 setup starts, and how its games and new decks are shared out from then on (Dec 28, 2026). Until then nothing here changes what the lab does.

sim/game-budget.json holds it all. Change it with a pull request: the lab goes by it from its next shift, at most 6 hours
after the merge (a shift takes main in when it starts). The lesson tests read it from main, at once.
  starts        the moment it all begins. For the lesson tests too
  pauses        [from, to] pairs in which no lesson or playstyle test plays; what was going on carries on after
  games_a_day   about how many games all machines play together in a day
  share         each kind of work's part of them: lessons, playstyles, new_commanders, rebuilds
  decks_a_day   new decks a day: new_commanders (15; it was 40) and playstyles
"""
from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

FILE = Path(__file__).resolve().parent.parent / "sim" / "game-budget.json"


def settings() -> dict:
    return json.loads(FILE.read_text())


def instant(text: str) -> float:
    return datetime.fromisoformat(text).timestamp()


def started() -> bool:
    return time.time() >= instant(settings()["starts"])


def paused() -> str | None:
    """Until when the tests stand still now, or None."""
    return next((to for from_, to in settings().get("pauses", []) if instant(from_) <= time.time() < instant(to)), None)


def hours_left() -> float:
    """Hours until the next pause; a very long time without one."""
    return min([(instant(from_) - time.time()) / 3600 for from_, _ in settings().get("pauses", []) if instant(from_) > time.time()], default=1e6)


def share(kind: str) -> float:
    """This kind of work's part of all the games."""
    return float(settings().get("share", {}).get(kind, 0))


def decks_a_day(kind: str, before: int) -> int:
    """How many new decks of this kind a day: `before` until the start, then the number in the file."""
    return int(settings().get("decks_a_day", {}).get(kind, before)) if started() else before
