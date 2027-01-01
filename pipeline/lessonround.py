#!/usr/bin/env python3
"""Who can tell a good deck lesson on sight? The owner and a fresh Claude each predict, without seeing the other's answers, whether a
proposed lesson helps (Dec 28, 2026). The question is ASK, the rule is HELPS, and sim/LESSON-TESTS.md says how the games are played.

  python3 pipeline/lessonround.py status           counts only: who has answered what, never an answer
  python3 pipeline/lessonround.py predict          a fresh Claude answers the lessons it hasn't answered yet, and it's sealed at once.
                                                   One call through the claude CLI, on the plan, never the API. Prints no answer
  python3 pipeline/lessonround.py ask              what it is asked, to read
  python3 pipeline/lessonround.py mine < answers   save the owner's: {"<lesson id>": {"chance": 70, "note": "", "v": "..."}}
                                                   v: the first 12 or more characters of the hash of the wording they saw (`asked`)
  python3 pipeline/lessonround.py open             both, side by side. Refuses until the owner has answered every lesson, then closes the
                                                   round: no new lesson, wording or answer after that
  python3 pipeline/lessonround.py score            the predictions against the games, all opened rounds together (or the one named): measured.json
                                                   in each round's folder (sim/LESSON-TESTS.md says how to get it),
                                                   {"<id>": {"gap": 3.1, "se": 1.6, "asked": "<hash of the wording that was played>"}}

Everything is in data/rounds/<round>/: the first round unless a second argument names another folder there. A sealed answer is packed, so nobody reads it by accident, and carries a hash of what it says
and of the lesson's wording: changing either later shows. That stops accidents, not someone who wants to look. Commit sealed.json
before the owner answers, so the history shows the order.
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import random
import secrets
import sys
import tempfile
import time
import zlib
from pathlib import Path
from statistics import NormalDist

ROUNDS = Path(__file__).resolve().parent.parent / "data" / "rounds"
ROUND = ROUNDS / "2026-12-31"
FILES = ("lessons.json", "sealed.json", "opened.json", "measured.json")  # a round's files. The one other holds the owner's answers
CHANCES = (10, 30, 50, 70, 90)
# The first round also asked whether a lesson is right for the decks it's for. Later rounds ask only the chance (Dec 28).
FITS = {"all": "all of them", "some": "only some of them", "none": "few or none of them"}
HELPS = 2.0    # points of win rate a lesson must add, in the decks it's for, to have helped
SPREAD = 3.0   # how far a lesson's true effect typically is from 0, before any game: one lesson moves a deck little
START = 1 - NormalDist(0, SPREAD).cdf(HELPS)   # so about 1 lesson in 4 helps, before any game
DRAWS = 4000
VAGUE = 20     # a standard error this wide or wider means the test couldn't run properly: it doesn't count as measured
ENOUGH, SURE = 6, 0.1   # measured lessons before we name a better judge, and how often luck alone may do it
MODEL, TIMEOUT = "opus", 900  # as for the deck predictions; seconds for the whole list

ASK = """You are an expert Commander (EDH) deckbuilder. An automatic deckbuilder makes 100-card Commander decks. Claude writes each
deck's plan and rates its cards with a list of short guidelines in the prompt. A deck can set a guideline aside when it has a reason.
Some new guidelines are proposed. You say which ones would win its decks more games than they win now, before anyone has tested them.

The question is NOT whether a guideline is true or good advice. A true one that the builder already follows, or that changes few lists,
doesn't help.

How a guideline will be judged: many decks are built with it and many without it, for different commanders. Each deck plays
4-player Commander games against preconstructed Commander decks from 2022 to 2026 and other decks from the same builder. A computer
(the AI of Forge, an open-source rules engine) plays every seat: it plays cards one at a time on their merits, attacks and blocks
sensibly, and doesn't plan long combos or politics. A deck wins about 25 games in 100. The builder already has
role counts for ramp, draw, removal and sweepers by kind of deck, a mana curve, the commander's text, and about 30 guidelines, among them
early blockers, real removal, and ways to win without the commander.

A guideline has helped if the decks it's for win at least 2 more games in 100 with it than without it.

There is one question for each, answered on its own, as if it were the only one: would adding this guideline win our decks more games
than they win today?
- "chance": how likely that is. One of 10, 30, 50, 70, 90 (percent). Bet honestly: of the ones you give 70, about 70 in 100 should help.
  Use the whole range.
- "why": one sentence. If it's too situational, say which decks it really suits.

The guidelines:
{lessons}

Also "told": true if anything before this message told you how these guidelines did or what someone thinks of them, else false.

Answer with JSON only: {{"told": false, "answers": [{{"id": "...", "chance": 50, "why": "..."}}]}}"""


def sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def read(name: str, empty):
    p = ROUND / name
    return json.loads(p.read_text()) if p.exists() else empty


def write(name: str, data):
    (ROUND / name).write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")


def lessons() -> dict[str, dict]:
    return {x["id"]: x for x in read("lessons.json", {"lessons": []})["lessons"]}


def asked(x: dict) -> str:
    """What both were asked about this lesson. An answer counts only for this exact wording."""
    return f"{x['text']}\nFor: {x['for']}"


def current(rows: dict, ls: dict) -> dict:
    """The answers given to the wording the lesson has now."""
    return {k: r for k, r in rows.items() if k in ls and r["asked"] == sha(asked(ls[k]))}


def problem(a: dict) -> str | None:
    ok = a.get("chance") in CHANCES and not isinstance(a.get("chance"), bool)
    return None if ok else f"the chance must be one of {', '.join(map(str, CHANCES))}"


def mine() -> str:
    """The owner's answers in this round: whatever that file is called, or named after OWNER_ID in a round that has none yet."""
    return next((p.name for p in sorted(ROUND.glob("*.json")) if p.name not in FILES), f"{os.environ.get('OWNER_ID') or 'owner'}.json")


def files() -> str:
    return sha("".join((ROUND / f).read_text() for f in ("lessons.json", "sealed.json", mine())))


def still_open():
    if (ROUND / "opened.json").exists():
        raise SystemExit("This round is open: both sides have been seen, so nothing in it changes. A new or reworded lesson goes into a new round.")


def due() -> dict[str, dict]:
    ls = lessons()
    have = current(read("sealed.json", {}), ls)
    return {k: x for k, x in ls.items() if k not in have}


def ask() -> str:
    todo = due()
    if not todo:
        raise SystemExit("Every lesson has a sealed answer.")
    return ASK.format(lessons="\n".join(f'\nid: {k}\nFor: {x["for"]}\n"{x["text"]}"' for k, x in todo.items()))


def seal(got: dict, put: dict[str, dict]) -> int:
    """All the answers or none, each for the wording that was `put` to Claude. An answer that is already sealed stays as it is."""
    rows = read("sealed.json", {})
    answers = got.get("answers") if isinstance(got.get("answers"), list) else []
    by_id = {a.get("id"): a for a in answers if isinstance(a, dict)}
    if len(by_id) != len(answers) or set(by_id) != set(put):
        raise SystemExit(f"The answers aren't for exactly the {len(put)} lessons asked about, once each. Nothing was sealed.")
    for k, a in by_id.items():
        if p := problem(a):
            raise SystemExit(f"{k}: {p}. Nothing was sealed.")  # says what is allowed, never what was answered
    for k, a in by_id.items():
        body = json.dumps({"id": k, "chance": a["chance"], "why": str(a.get("why") or "")[:400], "salt": secrets.token_hex(16)}, ensure_ascii=False)
        rows[k] = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "by": f"claude CLI, {MODEL}", "asked": sha(asked(put[k])),
                   "seal": sha(body), "sealed": base64.b64encode(zlib.compress(body.encode())).decode()}
    write("sealed.json", rows)
    return len(by_id)


def predict() -> int:
    """One bare call: no tools, a new empty folder, no project notes, so it knows only what `ask` says. A subagent of a chat session is
    no substitute: it starts with that chat's notes, the owner's views among them (tried on Dec 28 and thrown away)."""
    still_open()
    put, question = due(), ask()
    os.environ["TRANSMUTE_NO_API"] = "1"  # the plan pays, whatever keys are around (Dec 24)
    import feedback
    was, tempfile.tempdir = tempfile.tempdir, tempfile.mkdtemp()  # where feedback starts the CLI
    try:
        got = feedback.run_claude(question, model=MODEL, timeout=TIMEOUT)
    except Exception as e:  # noqa: BLE001  (its message may quote an answer, so only its kind is told)
        raise SystemExit(f"The call failed ({type(e).__name__}). Nothing was sealed. Is the claude CLI signed in here?") from None
    finally:
        tempfile.tempdir = was
    if got.get("told") is not False:
        raise SystemExit("It had been told about these lessons, or didn't say. Nothing was sealed: run it where Claude has no notes on them.")
    return seal(got, put)


def unseal(row: dict) -> dict:
    body = zlib.decompress(base64.b64decode(row["sealed"])).decode()
    if sha(body) != row["seal"]:
        raise SystemExit("A sealed answer was changed after it was sealed.")
    return json.loads(body)


def answer(text: str) -> int:
    """Save the owner's answers."""
    still_open()
    ls, rows = lessons(), read(mine(), {})
    for k, a in json.loads(text).items():
        if k not in ls:
            raise SystemExit(f"{k}: not a lesson of this round")
        if p := problem(a):
            raise SystemExit(f"{k}: {p}")
        if len(v := str(a.get("v") or "")) < 12 or not sha(asked(ls[k])).startswith(v):
            raise SystemExit(f"{k}: answered for another wording than lessons.json has now. Nothing was saved.")
        rows[k] = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "asked": sha(asked(ls[k])), "chance": a["chance"],
                   "note": str(a.get("note") or "")}
    write(mine(), rows)
    return len(current(rows, ls))


def both() -> dict[str, tuple[dict, dict]]:
    """Lesson -> (the owner's answer, Claude's). Only once every lesson has both."""
    ls = lessons()
    j, c = current(read(mine(), {}), ls), current(read("sealed.json", {}), ls)
    for who, have in (("the owner", j), ("the fresh Claude", c)):
        if missing := [k for k in ls if k not in have]:
            raise SystemExit(f"Still sealed: {who} hasn't answered {len(missing)} of {len(ls)} lessons ({', '.join(missing)}).")
    return {k: (j[k], unseal(c[k])) for k in ls}


def status() -> str:
    ls = lessons()
    j, c = current(read(mine(), {}), ls), current(read("sealed.json", {}), ls)
    return (f"{len(ls)} lessons. The fresh Claude has answered {len(c)}, sealed; the owner {len(j)}. "
            f"{sum(not x['seen'] for x in ls.values())} are lessons the owner has seen no results on.")


def show() -> str:
    ls, out = lessons(), []
    both()
    if not (ROUND / "opened.json").exists():
        write("opened.json", {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "files": files()})
    for k, (j, c) in sorted(both().items(), key=lambda kv: -(kv[1][0]["chance"] + kv[1][1]["chance"])):
        of = lambda a: f"{a['chance']}%" + (f" for {FITS[a['fits']]}" if "fits" in a else "")  # noqa: E731
        out.append(f"{k}{' (seen)' if ls[k]['seen'] else ''}: the owner {of(j)}; Claude {of(c)}" + (f" ({c['which']})" if c.get("which") else "") + f". {c['why']}" + (f" The owner: {j['note']}" if j["note"] else ""))
    return "\n".join(out)


# ---------- scoring ----------

def odds(gap: float, se: float) -> float:
    """How many times likelier the measured gap is if the lesson helps than if it doesn't. Near 1: the games can't say."""
    v = 1 / (1 / SPREAD ** 2 + 1 / se ** 2)
    p = min(max(1 - NormalDist(gap * v / se ** 2, math.sqrt(v)).cdf(HELPS), 1e-6), 1 - 1e-6)
    return p / (1 - p) / (START / (1 - START))


def fits(chance: float, o: float) -> float:
    """How well a chance (in percent) foretold these games, in log units."""
    return math.log(chance / 100 * o + 1 - chance / 100)


def ahead(rows: list[tuple[float, float, float]]) -> tuple[float, float]:
    """The owner's lead over Claude on (their chance, Claude's, odds) rows, and how often luck alone would give one as big either way: the
    share of draws that do, with each lesson's difference counted for one or the other by a coin."""
    d = [fits(j, o) - fits(c, o) for j, c, o in rows]
    rng, lead = random.Random(0), sum(d)
    as_big = sum(abs(sum(x if rng.random() < 0.5 else -x for x in d)) >= abs(lead) - 1e-9 for _ in range(DRAWS))
    return lead, as_big / DRAWS


def results() -> dict[str, tuple[dict, dict, dict, dict]]:
    """For this round's measured lessons: the lesson, the owner's answer, Claude's and the games. A test that measured next to nothing isn't one."""
    ls, pairs, measured = lessons(), both(), read("measured.json", {})
    if read("opened.json", {}).get("files") != files():
        raise SystemExit("The lessons or answers changed after the round was opened, or it hasn't been opened yet.")
    if wrong := [k for k, m in measured.items() if k not in ls or m.get("asked") != sha(asked(ls[k]))]:
        raise SystemExit(f"Played with another wording than the one predicted: {', '.join(wrong)}. That's a new lesson, for a new round.")
    return {k: (ls[k], *pairs[k], m) for k, m in measured.items() if m["se"] < VAGUE}


def score(rounds: list[Path] | None = None) -> str:
    """This round, or several together: a judge is named over all the lessons they predicted, whichever round those were in."""
    global ROUND
    was, ls, got = ROUND, {}, {}
    try:
        for ROUND in rounds or [was]:
            ls |= lessons()
            got |= results()
    finally:
        ROUND = was
    out, unseen, seen = [], [k for k in ls if not ls[k]["seen"]], [k for k in ls if ls[k]["seen"]]
    groups = [("Lessons the owner had seen no results on (the one that counts)", unseen), ("Lessons the owner had seen results on", seen)]
    for name, keys in groups + ([("All of them", list(ls))] if unseen and seen else []):
        rows = {k: (got[k][1]["chance"], got[k][2]["chance"], odds(got[k][3]["gap"], got[k][3]["se"])) for k in keys if k in got}
        out.append(f"{name}: {len(rows)} of {len(keys)} measured")
        for k, (j, c, o) in rows.items() if name != "All of them" else ():  # listed once, in their group
            m = got[k][3]
            out.append(f"  {k}: {m['gap']:+.1f} ± {1.96 * m['se']:.1f} points, {o:.2g} to 1 that it helps against the start. The owner {j}%, Claude {c}%")
        if not rows:
            continue
        lead, luck = ahead(list(rows.values()))
        same = START * 100
        out.append(f"  Against always saying {same:.0f}%: the owner {sum(fits(j, o) - fits(same, o) for j, _, o in rows.values()):+.2f}, "
                   f"Claude {sum(fits(c, o) - fits(same, o) for _, c, o in rows.values()):+.2f} (above 0 is better)")
        out.append(f"  The owner against Claude: {lead:+.2f} (luck alone does that {luck:.0%} of the time): "
                   + (f"too few lessons to say who judges better (it takes {ENOUGH})." if len(rows) < ENOUGH else "too close to call." if luck > SURE
                      else f"{'The owner' if lead > 0 else 'Claude'} judged them better."))
    return "\n".join(out)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) in (2, 3) else ""
    if len(sys.argv) == 3:
        ROUND = ROUNDS / sys.argv[2]
        if not (ROUND / "lessons.json").exists():
            raise SystemExit(f"No round {sys.argv[2]}: put its lessons in {ROUND / 'lessons.json'} first.")
    if cmd == "predict":
        print(f"Sealed {predict()} answers.")
    elif cmd == "mine":
        print(f"The owner has answered {answer(sys.stdin.read())} of {len(lessons())} lessons.")
    elif cmd == "score":
        print(score([ROUND] if len(sys.argv) == 3 else sorted(p.parent for p in ROUNDS.glob("*/opened.json"))))
    elif cmd in ("status", "ask", "open"):
        print({"status": status, "ask": ask, "open": show}[cmd]())
    else:
        raise SystemExit(__doc__)
