"""A note is saved in two files: the lesson it leaves (a plan, a playstyle or every deck) and the note's own row (ratings.jsonl or
feedback.jsonl). A save that dies between them would leave a lesson that shapes decks and no trace of the note behind it.

So what is about to be saved goes in data/unfinished.json first, and that goes once both are in. The next request, whatever
it's for, finds one left behind and finishes it (api.py), so the pages never show half a note. Saves here hold swap.lock().

A note's answer can also put another card in the deck, just before. swap.py has a record of its own for that, which puts the
deck back. So the two never pull apart: until this file is there, all of it is put back; from then on all of it is kept."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import offsite
from common import DATA

FILE = DATA / "unfinished.json"


def _teach(lesson: dict | None):
    """Add the lesson where it goes. Each of these leaves alone one that is already there."""
    import plan as plans
    import playstyle as styles

    if not lesson:
        return
    if lesson["to"] == "all":
        plans.add_shared_lesson(lesson["text"])
    elif lesson["to"] == "playstyle":
        styles.add_lesson(lesson["playstyle"], lesson["text"])
    else:
        plans.add_lesson(lesson["commander"], lesson["text"], lesson.get("playstyle"))


def _add(log: Path, line: str):
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a+", errors="replace") as f:
        f.seek(0)
        text = f.read()
        f.write(("\n" if text and not text.endswith("\n") else "") + line + "\n")  # after a row cut off halfway, a line of its own


def save(log: Path, line: str, lesson: dict | None = None):
    """Both or neither. line: the log's row, as JSON. lesson: {"to": "all" | "playstyle" | "commander", "text", "commander", "playstyle"}."""
    import swap

    if lesson:
        if FILE.exists():  # swap.lock couldn't finish it: the disk is full, say. Writing over it would lose that note
            raise RuntimeError("an earlier note was cut off and couldn't be finished yet")
        tmp = FILE.with_name(f".{FILE.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps({"log": log.name, "line": line, "lesson": lesson, "swap": swap.noted()}))
        os.replace(tmp, FILE)
        if swap.noted():
            swap.keep()
        _teach(lesson)
    _add(log, line)
    if lesson:
        FILE.unlink(missing_ok=True)


def keeps_swap() -> str | bool | None:
    """The card change that came with the note left half done: it stays then (swap.lock asks before it puts one back)."""
    try:
        return json.loads(FILE.read_text()).get("swap")
    except (OSError, ValueError, AttributeError):
        return None


def finish():
    """Finish the note that a save left half done, if there is one. Never raises: the request that finds it is for something else."""
    if not FILE.exists():
        return
    import swap

    try:
        with swap.lock():  # it does the work: any change that takes its turn finishes the note first
            pass
    except Exception as e:  # noqa: BLE001
        print(f"unfinished: couldn't finish a note: {type(e).__name__}: {e}", file=sys.stderr)


def finish_inside():
    """finish(), for swap.lock() itself. Never raises."""
    if not FILE.exists():
        return
    try:
        try:
            left = json.loads(FILE.read_text())
            log, row = FILE.parent / left["log"], left["line"].encode(errors="replace")  # as _add writes it
        except (ValueError, TypeError, KeyError, AttributeError):  # a damaged disk, say: nothing in it can be finished, and it would block every later note
            print("unfinished: the record of a note that was cut off can't be read, and is dropped", file=sys.stderr)
            FILE.unlink()
            return
        try:
            _teach(left["lesson"])
        finally:
            rows = log.read_bytes() if log.exists() else b""
            half = rows[rows.rfind(b"\n") + 1:]
            if half and row.startswith(half):  # this row, cut off halfway: it's written whole below
                os.truncate(log, len(rows) - len(half))
            if row not in rows.split(b"\n")[:-1]:
                _add(log, left["line"])
            FILE.unlink(missing_ok=True)
        offsite.nudge()
    except Exception as e:  # noqa: BLE001
        print(f"unfinished: couldn't finish a note: {type(e).__name__}: {e}", file=sys.stderr)
