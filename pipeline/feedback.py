#!/usr/bin/env python3
"""Per-card feedback on a built deck.

replace: drop a card for this commander (or everywhere); the best other card takes the slot and the
         other 99 stay (swap.py). Bans live in data/prefs.json ("commander_bans" / "never").
answer:  the site's notes: the swap is already made, then Claude reads your reason, replies, and may
         put a card that suits it better in the slot.
note:    the same from the command line, in one step: Claude decides first (replace, ban everywhere, or keep).

Every note and decision is appended to data/feedback.jsonl for later tuning.

Usage: python3 pipeline/feedback.py "Meren of Clan Nel Toth" "Card Name" "too slow for this deck"
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import re
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cardbase  # noqa: E402
import offsite  # noqa: E402
from common import DATA, PREFS, SENT_AGAIN, append_row, load_prefs, slug, write_whole  # noqa: E402
from shells import rebuild_like, saved_deck  # noqa: E402

LOG = DATA / "feedback.jsonl"
ACTIONS = {"replace", "ban_everywhere", "keep"}


def _save_prefs(prefs: dict):
    write_whole(PREFS, json.dumps(prefs, indent=1))


def _deck_names(commander: str, deck_slug: str | None = None) -> set[str]:
    saved = saved_deck(deck_slug, commander)
    return {d["name"] for d in saved.get("cards", []) if not d.get("qty")}


def _log(entry: dict):
    append_row(LOG, {"ts": time.time(), **entry})
    offsite.nudge()


def history(commander: str) -> list[dict]:
    if not LOG.exists():
        return []
    rows = []
    for line in LOG.read_text().splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue  # a blank line, or one a crash cut off
    told = {r["follows"] for r in rows if r.get("follows")}  # a swap whose note was answered later is one change, not two
    return [r for r in rows if r.get("commander") == commander and r["ts"] not in told][::-1]


def _ban(prefs: dict, commander: str, card: str, scope: str):
    if scope == "everywhere":
        if card not in prefs["never"]:
            prefs["never"] = [*prefs["never"], card]
    else:
        bans = prefs.setdefault("commander_bans", {}).setdefault(commander, [])
        if card not in bans:
            bans.append(card)


def replace(commander: str, card: str, scope: str = "commander", cb=None, log: bool = True, deck_slug: str | None = None) -> dict:
    """Drop a card and put the best other card in its slot; nothing else in a saved deck changes (swap.py)."""
    import swap

    cb = swap.cards_for(deck_slug, cb)
    c, cmd = cb.find(card), cb.find(commander)
    if not c or not cmd:
        raise ValueError(f"Couldn't find {card if not c else commander}")
    with swap.lock():
        prefs = load_prefs()
        if swap.saved(deck_slug):
            ctx = swap.context(cb, deck_slug)
            if not swap.in_deck(ctx, c.name):
                raise ValueError(f"{c.name} isn't a card this deck can swap out.")
            if c.name in cmd.partners:
                raise ValueError(f"{c.name} is one of this deck's commanders.")
            into = swap.best(cb, ctx, c)
            deck = swap.change(cb, ctx, c, into)
            deck["added"] = [into.name]
            _ban(prefs, cmd.name, c.name, scope)
            _save_prefs(prefs)
        else:
            _ban(prefs, cmd.name, c.name, scope)
            _save_prefs(prefs)
            before = _deck_names(cmd.name, deck_slug)
            deck = rebuild_like(deck_slug, cmd.name, cb=cb, prefs=prefs, locked=True)
            after = {d["name"] for d in deck["cards"] if not d.get("qty")}
            deck["added"] = sorted(after - before) if before else []
        deck["removed"] = c.name
        if log:
            _log({"commander": cmd.name, "card": c.name, "note": None, "action": "ban_everywhere" if scope == "everywhere" else "replace",
                  "reply": None, "added": deck["added"], "slug": deck_slug})
    return deck


def _stand_in(ctx, commander: str, card: str, deck_slug: str | None):
    """The card now in the slot `card` left in this deck: what replaced it, or what replaced that. None if it's gone."""
    import swap

    rows = [r for r in history(commander)[::-1] if r.get("slug") == deck_slug and r.get("action") in ("replace", "ban_everywhere", "add")]
    at, name = 0, card
    while True:
        out = lambda r: r.get("cut") if r["action"] == "add" else r.get("card")  # noqa: E731
        step = next((i for i in range(len(rows) - 1, at - 1, -1) if out(rows[i]) == name), None)
        if step is None or not rows[step].get("added"):
            return None
        at, name = step + 1, rows[step]["added"][0]
        if found := swap.in_deck(ctx, name):
            return found


def _banned_everywhere(commander: str, card: str) -> bool:
    """Did a change to this commander's decks put the card on the never list, since it was last undone? (No history: yes.)"""
    rows = [r["action"] for r in history(commander) if r.get("card") == card and r.get("action") in ("replace", "ban_everywhere", "undo")
            and r.get("of") != "add"]  # undoing an added card lifts no ban
    return not rows or "ban_everywhere" in rows[:rows.index("undo") if "undo" in rows else None]


def unban(commander: str, card: str, deck_slug: str | None = None, cb=None) -> dict:
    """Undo a replace or ban. In the deck it left, the card goes back in for the one that took its place."""
    import swap

    def lift():
        prefs = load_prefs()
        bans = prefs.get("commander_bans", {}).get(commander, [])
        prefs.setdefault("commander_bans", {})[commander] = [n for n in bans if n != card]
        if _banned_everywhere(commander, card):  # not one that another commander's deck banned everywhere
            prefs["never"] = [n for n in prefs.get("never", []) if n != card]
        _save_prefs(prefs)
        _log({"commander": commander, "card": card, "note": None, "action": "undo", "reply": None, "slug": deck_slug})
        return prefs

    with swap.lock():
        was = swap.saved(deck_slug)
        if not was:
            return rebuild_like(deck_slug, commander, prefs=lift(), locked=True)
        cb = swap.cards_for(deck_slug, cb)
        c = cb.find(card)
        if not c:
            raise ValueError(f"Couldn't find {card}")
        ctx = swap.context(cb, deck_slug, back=c.name)
        if swap.in_deck(ctx, c.name):
            deck = {**was, "added": [c.name]}  # pressed twice, or again after an undo that was cut off: it's back, so say so
        else:
            out = _stand_in(ctx, commander, card, deck_slug)
            if out:
                deck = {**swap.change(cb, ctx, out, c, reason="You brought it back"), "added": [c.name]}
            else:  # swapped in another deck, or its slot has changed since: only the ban goes, no other card pays for it
                deck = {**was, "added": []}
        lift()
    return deck


def _claude_bin() -> str | None:
    return os.environ.get("CLAUDE_BIN") or shutil.which("claude") or next(
        (p for p in [str(Path.home() / ".local/bin/claude"), "/opt/homebrew/bin/claude", "/usr/local/bin/claude"]
         if Path(p).exists()), None)


def ask_claude(cmd, card, deck_card: dict, theme_label: str | None, note: str, ps_key: str | None = None) -> dict:
    import plan as plans

    gp = plans.load(cmd.name, ps_key)
    plan_txt = (f"Game plan: {gp['summary']}\nSteps: " + "; ".join(s["label"] for s in gp["steps"]) + "\n") if gp else ""
    prompt = f"""You help tune a Commander (EDH) deck that was auto-built from the player's own collection.
The player left a note on one card. Reply in 1-2 short sentences (agree or push back honestly, be specific
about how the card does or doesn't work with the commander), then decide what to do.

Commander: {cmd.name} ({cmd.type_line})
{cmd.text}
{plan_txt}
Deck plan: {theme_label or 'general goodstuff'}
Card: {card.name} ({card.type_line}, {card.mana_cost})
{card.text}
Why the builder picked it: {deck_card.get('reason') or 'n/a'} (slot: {deck_card.get('role') or 'theme'})

Player's note: "{note}"

Actions:
- "replace": drop it from this commander's deck; the builder fills the slot with the next-best owned card
- "ban_everywhere": the player never wants this card in any deck
- "keep": leave it (the note is a question, a compliment, or the card really is right here)
Follow the player's intent: if they say cut it, cut it, even if you'd keep it (say so in the reply).

Also, if the note says something general (not just this one card), write it as a one-line "lesson", e.g.
"Prefer creatures with mana value 3 or less". Then set "lesson_scope": "commander" when it is about what this
commander wants, or "all" when it is a rule of the game or of deckbuilding that holds for every deck (e.g. "Extra
combats are not extra turns", "A creature that draws one card when it enters is not a draw engine").
Otherwise lesson is null.

Return only JSON: {{"action": "replace" | "ban_everywhere" | "keep", "reply": "...", "lesson": "..." | null, "lesson_scope": "commander" | "all"}}"""
    out = run_claude(prompt)
    if out.get("action") not in ACTIONS:
        out["action"] = "replace"
    return out


SYSTEM = "You are an expert Commander (EDH) deckbuilding assistant inside a deckbuilder app. Answer with JSON only."


# The CLI's model aliases, as API model ids (Sonnet for plans and card fit, Haiku for card notes).
API_MODELS = {"sonnet": "claude-sonnet-5-5", "haiku": "claude-haiku-5-5"}


def _ask_api(prompt: str, model: str, timeout: int) -> str:
    """Claude through the Anthropic API (hosted on Fly). The key and its monthly spend cap live in the
    Console workspace; the key reaches the app as the ANTHROPIC_API_KEY secret."""
    import anthropic

    client = anthropic.Anthropic(timeout=float(timeout), max_retries=1)
    mid = API_MODELS.get(model, model)
    kw = {"model": mid, "max_tokens": 32000, "system": SYSTEM, "messages": [{"role": "user", "content": prompt}]}
    try:
        if mid == "claude-sonnet-5-5":  # on a policy decline, let the API retry on its default fallback model
            with client.beta.messages.stream(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kw) as s:
                msg = s.get_final_message()
        else:
            with client.messages.stream(**kw) as s:
                msg = s.get_final_message()
    except anthropic.AuthenticationError:
        raise RuntimeError("the Anthropic API key was rejected (check the ANTHROPIC_API_KEY secret)") from None
    except anthropic.RateLimitError:
        raise RuntimeError("Claude is rate-limited right now; try again in a minute") from None
    except anthropic.APIStatusError as e:  # includes a spent monthly limit
        raise RuntimeError(f"Claude API error {e.status_code}: {e.message}"[:200]) from None
    except anthropic.APIConnectionError:
        raise RuntimeError("couldn't reach the Claude API") from None
    if msg.stop_reason == "refusal":
        raise RuntimeError("Claude declined this request")
    return "".join(b.text for b in msg.content if b.type == "text")


def _ask_cli(prompt: str, model: str, timeout: int) -> str:
    """Claude through the local claude CLI, headless (no tools).

    --strict-mcp-config and a short --system-prompt keep the CLI from loading the user's MCP servers and Claude Code's
    own system prompt: those added up to ~259K tokens and overflowed Haiku's context on a card note. A bare call is ~400.
    """
    exe = _claude_bin()
    if not exe:
        raise RuntimeError("claude CLI not found (or set ANTHROPIC_API_KEY to use the API)")
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}  # with a key set, the CLI would bill the API too
    counted = "TRANSMUTE_USAGE" in os.environ  # the sim lab logs what each call uses (usage.py); the stream also has the plan's limits
    shape = ["--output-format", "stream-json", "--verbose"] if counted else ["--output-format", "json"]
    try:
        r = subprocess.run([exe, "-p", prompt, "--model", model, *shape, "--tools", "",
                            "--no-session-persistence", "--strict-mcp-config", "--system-prompt", SYSTEM],
                           capture_output=True, text=True, timeout=timeout, cwd=tempfile.gettempdir(), stdin=subprocess.DEVNULL, env=env)
    except subprocess.TimeoutExpired:
        if counted:
            import usage
            usage.log_call([], {}, model, timeout=True)  # its tokens are lost, but it was a call
        raise
    try:
        if counted:
            import usage
            events = usage.events(r.stdout)
            body = next(e for e in reversed(events) if e.get("type") == "result" or "result" in e)
            usage.log_call(events, body, model)
        else:
            body = json.loads(r.stdout)
    except (json.JSONDecodeError, StopIteration):
        raise RuntimeError((r.stderr or r.stdout).strip()[:200] or "no output") from None
    text = body.get("result", "")
    if r.returncode != 0 or body.get("is_error"):
        if "authenticate" in text.lower() or "login" in text.lower():
            raise RuntimeError("the claude CLI needs you to sign in again (run `claude` in a terminal)")
        raise RuntimeError(text[:200] or "claude CLI failed")
    return text


def run_claude(prompt: str, model: str = "haiku", timeout: int = 120) -> dict:
    """Ask Claude and parse the JSON object in its answer: the API when ANTHROPIC_API_KEY is set, else the local CLI.
    The sim lab sets TRANSMUTE_NO_API=1: it never spends API credits, whatever keys are around (Dec 24).
    TRANSMUTE_NO_CLAUDE (set for a public-demo guest, src/app/api/brew/route.ts): never ask at all; the caller's own
    fallback for "Claude can't be reached" applies."""
    if os.environ.get("TRANSMUTE_NO_CLAUDE"):
        raise RuntimeError("Claude is off for this request")
    if os.environ.get("ANTHROPIC_API_KEY") and os.environ.get("TRANSMUTE_NO_API") != "1":
        text = _ask_api(prompt, model, timeout)
    else:
        text = _ask_cli(prompt, model, timeout)
    start, end = text.find("{"), text.rfind("}")
    if start < 0:
        raise RuntimeError("Claude didn't return JSON")
    body = text[start:end + 1]
    try:
        return json.loads(body)
    except json.JSONDecodeError as e:
        if e.msg == "Extra data":  # two objects back to back: keep the first
            return json.JSONDecoder().raw_decode(body)[0]
        # Long answers sometimes carry a trailing comma ("[2, [0],]"): drop them and try once more.
        return json.loads(re.sub(r",\s*([\]}])", r"\1", body))


NOTE_PROMPT = """You help tune a Commander (EDH) deck built from the player's own collection. The player replaced one card and
said why. The builder already put its best guess in the slot; you have the last word on which card it should be.

Commander: {commander} ({type})
{text}
Game plan: {summary}
Steps: {steps}

Taken out: {out}
Why it had been picked: {why}
Put in: {into}
Player's note: "{note}"

Other cards that could take the slot (name | cost | type | plan steps | text):
{options}

{named}1. "pick": if one of these other cards clearly suits the note better than the one put in, its exact name; else null.
2. "ban_everywhere": true only if the player never wants the card they took out in any deck.
3. "reply": 1-2 short sentences to the player about the card now in the slot: why it answers the note. If the note is a
   question, answer it. If the card they took out was right for this deck, say so; they can undo.
4. "lesson": if the note says something general (not just about this card), one line, e.g. "Prefer creatures with mana value 3
   or less"; else null. "lesson_scope": "commander" when it's about what this commander wants, "all" when it holds for every deck.

Return only JSON: {{"pick": "..." | null, "ban_everywhere": false, "reply": "...", "lesson": "..." | null, "lesson_scope": "commander" | "all"}}"""


_WITH = re.compile(r"(?:^|\b(?:replace|swap|switch|change|trade)\b[^.,;!?]*?\b)(?:with|for|to)\s+$", re.I)
_ADD = re.compile(r"\b(?:try|use|add|want|prefer|run|play|put in|rather have)\s+$", re.I)
_NO = re.compile(r"\b(?:\w+n['’]t|(?:do|does|did|is|are|was|were|wo|would|could|should|ca)nt|cannot|not|never|no|why|too)\b", re.I)


def _asks_for(before: str, after: str) -> bool:
    """Whether a note asks for the card named between these two halves of it: "with X", "try X", "X instead". Not when the
    clause turns it down or wonders about it ("I don't want X", "why use X?")."""
    clause = re.sub(r"\bwhy (?:not|don['’]?t (?:we|you))\b", "", re.split(r"[.,;:!?\n]", before)[-1], flags=re.I)
    return not _NO.search(clause) and bool(_WITH.search(before) or _ADD.search(before) or re.match(r"\s+instead\b", after, re.I))


def named_cards(cb, text: str) -> list[tuple]:
    """(card, asked for it) for each card a note names, longest name first where names overlap. Asked: the note is just
    the name, or says to put it in (_asks_for), rather than mentioning it. A one-word name in small letters may be a plain
    word or an ability ("fear", "I want lifelink"): it's a card only after "with", and then only on offer, not asked for."""
    words = [(m.start(), m.end()) for m in re.finditer(r"[^\s]+", text)]
    trim = " .,;:!?\"'()“”‘’"
    out, at = [], 0
    while at < len(words):
        for end in range(min(len(words), at + 10), at, -1):
            start, stop = words[at][0], words[end - 1][1]
            raw = text[start:stop].replace("’", "'")
            name = raw.strip(trim)
            oid = cb.by_name.get(raw.lower().lstrip(trim)) or cb.by_name.get(name.lower()) if len(name) > 2 else None  # "Kaboom!" keeps its mark
            if not oid:
                continue
            head = text[:start].rstrip("\"'(“‘")
            alone = not (text[:start] + text[stop:]).strip(trim)
            asked = alone or _asks_for(head, text[stop:])
            if end - at == 1 and not alone:
                if name[:1].isupper():
                    if not asked and (not head.strip() or head.rstrip()[-1:] in ".!?"):
                        continue  # the capital only starts a sentence
                elif asked and _WITH.search(head):
                    asked = False
                else:
                    continue
            out.append((cb.cards[oid], asked))
            at = end - 1
            break
        at += 1
    return list({c.oid: (c, a) for c, a in out[::-1]}.values())[::-1]


def _with_what(cb, ctx, out, now, text: str) -> tuple[list, list, list[str]]:
    """The cards a note names that could take `out`'s slot, those of them it asks for, and why others it asks for can't
    (a land for a spell, the wrong colors). `now`, the card already in the slot, needs no asking."""
    import swap
    from common import fits

    cmd = ctx[1]
    can, wanted, no = [], [], []
    for c, asked in named_cards(cb, text):
        if c.name in (out.name, now.name) or c.name in (cmd.partners or (cmd.name,)) or c.oid == cmd.oid:
            continue
        if c.basic or not swap.slot(c, out):
            why = (f"{c.name} is a basic land, and the mana base sets those." if c.basic
                   else f"{c.name} isn't a land, and the slot is a land's." if swap.is_land(out)
                   else f"{c.name} counts as a land, and the slot is a spell's.")
        elif not fits(c, cmd.ci):
            why = f"{c.name} is outside {cmd.name}'s colors."
        elif swap.in_deck(ctx, c.name):
            why = f"{c.name} is already in the deck."
        else:
            can.append(c)
            wanted += [c] if asked else []
            continue
        no += [why] if asked else []
    return can, wanted, no


@contextlib.contextmanager
def one_try(*what: str):
    """The same note sent again waits for the first try's answer, which can take Claude a minute, and then hands that back.
    Other notes don't wait, but for the odd one that shares a lock file (there are 256 at most). A try that dies lets go."""
    path = DATA / "cache" / f"note-{hashlib.sha1(json.dumps(what).encode()).hexdigest()[:2]}.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def answer(commander: str, card: str, text: str, into: str, deck_slug: str, cb=None) -> dict:
    """Claude's answer to a note on a card that's already been swapped: a reply, and another card for the slot if one
    suits the note better. Runs after the swap, so the player never waits for it."""
    import evals
    import plan as plans
    import swap
    import unfinished

    cb = swap.cards_for(deck_slug, cb)
    c, cmd, now = cb.find(card), cb.find(commander), cb.find(into)
    deck = swap.saved(deck_slug)
    if not c or not cmd or not now or not deck:
        raise ValueError("That deck or card isn't here any more.")
    was = next((r for r in history(cmd.name) if r.get("card") == c.name and r.get("slug") == deck_slug), {})
    again = was.get("note") == text and time.time() - was["ts"] < SENT_AGAIN
    if again and "lesson" in was:  # the same note, sent again: Claude has answered it
        return {**{k: was[k] for k in ("action", "reply", "added", "card", "lesson")},
                **({"deck": {**deck, "added": was["added"]}} if was["added"] not in ([], [now.name]) else {})}
    ctx = swap.context(cb, deck_slug)
    gp = ctx[2] or {}
    labels = lambda x: ", ".join(gp["steps"][i]["label"] for i in plans.card_steps(gp, x)) if gp.get("steps") else ""  # noqa: E731
    line = lambda x: f"{x.name} | {x.mana_cost or '-'} | {x.type_line} | {labels(x) or '-'} | {' '.join((x.text or '').split())[:260]}"  # noqa: E731
    options = swap.shortlist(cb, ctx, now, {c.name}) if swap.in_deck(ctx, now.name) else []
    # "With what": a card the note names can go in even if nobody owns it and it's over the budget.
    named, wanted, refused = _with_what(cb, ctx, c, now, text) if swap.in_deck(ctx, now.name) else ([], [], [])
    options = list({x.oid: x for x in [*named, *options] if x.oid != now.oid}.values())
    told = "".join([f"The player names {', '.join(x.name for x in named)}. If they want it in the slot, pick it, even if another card is stronger.\n" if named else "",
                    f"They also asked for a card that can't go in, and are told so: {' '.join(refused)}\n" if refused else ""])
    said = lambda *reply: " ".join(x for x in [*refused, *reply] if x)  # noqa: E731
    last = next((r for r in history(cmd.name) if r.get("card") == c.name and r.get("slug") == deck_slug and now.name in (r.get("added") or [])), {})
    offline = False
    try:
        got = run_claude(NOTE_PROMPT.format(
            commander=cmd.name, type=cmd.type_line, text=cmd.text, summary=gp.get("summary", "none"),
            steps="; ".join(s["label"] for s in gp.get("steps") or []) or "none", out=line(c), into=line(now), note=text, named=told and told + "\n",
            why=labels(c) or "a staple slot", options="\n".join(line(x) for x in options) or "(none)"))
    except Exception as e:  # noqa: BLE001  no Claude: the swap stands, unless the note itself says which card to put in
        if not wanted:
            out = {"action": "replace", "added": [now.name], "reply": said(f"Couldn't weigh in: {e}.")}
            if last and not again:
                with swap.lock():  # a swap that's cut off puts the history back to where it began: nothing else may land in between
                    _log({"commander": cmd.name, "card": c.name, "note": text, **out, "slug": deck_slug, "follows": last["ts"]})
            return {**out, "card": c.name, "offline": True}
        got = {"pick": wanted[0].name, "reply": f"Couldn't weigh in: {e}."}
        offline = True
    deck, done = None, []
    lesson = got.get("lesson").strip() if isinstance(got.get("lesson"), str) else ""
    pick = next((x for x in options if x.name == got.get("pick")), None)
    with swap.lock():
        ctx = swap.context(cb, deck_slug)  # the deck may have changed while Claude was reading
        if pick and not evals.frozen() and swap.in_deck(ctx, now.name) and not swap.in_deck(ctx, pick.name):
            deck = swap.change(cb, ctx, now, pick, reason=f"Replaces {c.name}")
            now = pick
            never = pick in named and pick.name.lower() in {n.lower() for n in ctx[3].get("never", [])}
            done = [f"{pick.name} is in, as you asked."] if offline else []
            done += [f"{pick.name} is on your never list, so a rebuild will leave it out."] if never else []
            prefs = load_prefs()  # asked for by name: an earlier Replace doesn't keep it out of the next build
            if pick in named and pick.name in prefs.get("commander_bans", {}).get(cmd.name, []):
                prefs["commander_bans"][cmd.name] = [n for n in prefs["commander_bans"][cmd.name] if n != pick.name]
                _save_prefs(prefs)
        undone = bool(swap.in_deck(ctx, c.name))
        everywhere = got.get("ban_everywhere") is True
        if everywhere and c.name in load_prefs().get("commander_bans", {}).get(cmd.name, []):  # not if it was undone meanwhile
            prefs = load_prefs()
            _ban(prefs, cmd.name, c.name, "everywhere")
            _save_prefs(prefs)
        else:
            everywhere = False
        out = {"action": "keep" if undone else "ban_everywhere" if everywhere else "replace", "reply": said(*done, str(got.get("reply") or "")),
               "added": [] if undone else [now.name]}
        # "all": a rule for every deck. Ghalta's note can fix the next commander too.
        teach = {"to": "all" if got.get("lesson_scope") == "all" else "commander", "text": lesson, "commander": cmd.name, "playstyle": ctx[0].get("playstyle")}
        unfinished.save(LOG, json.dumps({"ts": time.time(), "commander": cmd.name, "card": c.name, "note": text, **out, "lesson": lesson or None,
                                         "slug": deck_slug, "lesson_scope": got.get("lesson_scope") if lesson else None, "follows": last.get("ts")}),
                        teach if lesson else None)
    offsite.nudge()
    return {**out, "card": c.name, "lesson": lesson or None, **({"deck": {**deck, "added": [now.name]}} if deck else {})}


def note(commander: str, card: str, text: str, cb=None, deck_slug: str | None = None) -> dict:
    import swap

    cb = swap.cards_for(deck_slug, cb)  # first: a deck that can't be changed costs no Claude call
    c, cmd = cb.find(card), cb.find(commander)
    if not c or not cmd:
        raise ValueError(f"Couldn't find {card if not c else commander}")
    saved = saved_deck(deck_slug, cmd.name)
    ps_key = saved.get("playstyle")
    dc = next((d for d in saved.get("cards", []) if d["name"] == c.name), {})
    try:
        decision = ask_claude(cmd, c, dc, saved.get("theme_label"), text, ps_key)
    except Exception as e:  # noqa: BLE001  no LLM: your note still wins
        decision = {"action": "replace", "reply": f"Replaced it. (Claude couldn't weigh in: {e}.)", "offline": True}
    lesson = decision.get("lesson")
    if isinstance(lesson, str) and lesson.strip():
        import plan as plans

        with swap.lock():
            if decision.get("lesson_scope") == "all":  # a rule for every deck: Ghalta's note can fix the next commander too
                plans.add_shared_lesson(lesson.strip())
            else:
                plans.add_lesson(cmd.name, lesson.strip(), ps_key)
    out = {"action": decision["action"], "reply": decision["reply"], "card": c.name, "lesson": lesson or None}
    if decision["action"] != "keep":
        out["deck"] = replace(cmd.name, c.name, "everywhere" if decision["action"] == "ban_everywhere" else "commander",
                              cb=cb, log=False, deck_slug=deck_slug)
    with swap.lock():
        _log({"commander": cmd.name, "card": c.name, "note": text, "action": decision["action"], "reply": decision["reply"],
              "lesson": lesson or None, "lesson_scope": decision.get("lesson_scope") if lesson else None,
              "added": out.get("deck", {}).get("added", [])})
    return out


if __name__ == "__main__":
    print(json.dumps(note(*sys.argv[1:4]), indent=1)[:2000])
