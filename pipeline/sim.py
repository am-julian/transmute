#!/usr/bin/env python3
"""Simulated Commander games in Forge, with Elo ratings.

Decks are judged by playing them: 4-player games between Forge's AI players, every game logged so it can be audited.

  python3 pipeline/sim.py setup                 clone and build Forge (once per machine, ~10 min), compile the harness
  python3 pipeline/sim.py pool                  list the decks in the pool, with any cards Forge doesn't know
  python3 pipeline/sim.py run --games 100       play mixed pods of 4 decks, log each game, update ratings
        [--parallel 4] [--mc] [--focus ghalta] [--pod-size 4] [--hours 4]
        [--seeded 0.3]                        in this share of games one seat starts with a chosen hand, to test a link
                                              from data/links.json (pipeline/links.py reports them; they're never rated)
  python3 pipeline/sim.py report                ratings, results by opponent playstyle, card stats -> data/sims/latest.md
  python3 pipeline/sim.py pick-field            choose the Forge precons in the field (--since 2022; 24 precons with those in data/precons)
  python3 pipeline/sim.py show <game id>        one game turn by turn: hands, casts, attacks
  python3 pipeline/sim.py prune                 past --keep-days (14), keep the logs of ~1% of games (results stay)

Pool: our latest builds (data/decks/*.json: free builds and upgrades, not imported lists) and the stock precons (data/precons/*.txt). A deck's id carries a
hash of its list, so a rebuilt deck is rated afresh rather than inheriting the old build's rating.
Explore builds (data/sims/explore/decks, from pipeline/explore.py) play like our other lists; retired and archived ones no
longer play, but their games still count.

Pods (pipeline/pods.py): up to three of our lists and at least one precon. Seats go where they are most likely to prove
another commander at or above precon level, the north star (pipeline/strength.py).

Ratings: Elo from 1500. A free-for-all game counts as the winner beating each other player, K split across them.
Draws (Forge's time limit) count for games played but don't move ratings.

Files: data/sims/games.jsonl (one line per game), data/sims/logs/<run>/<game id>.log.gz (hands each turn + Forge's
full log), data/sims/latest.md (the report). Forge itself lives outside the repo ($FORGE_HOME, default
card-forge/forge next to the repo).
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import days as daily  # noqa: E402
import openbuild  # noqa: E402
import strength  # noqa: E402
from pods import sample_pods, seat_counts  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SIMS = DATA / "sims"
GAMES = SIMS / "games.jsonl"
CARDS = SIMS / "cards"  # per run: the cards each seat saw and its opening hand
LOGS = SIMS / "logs"
CACHE = DATA / "cache" / "sim"
FORGE = Path(os.environ.get("FORGE_HOME", ROOT.parent / "card-forge" / "forge"))  # next to the repo by default
JAR_GLOB = "forge-gui-desktop/target/forge-gui-desktop-*-jar-with-dependencies.jar"
HARNESS = ROOT / "sim" / "TransmuteSim.java"
AI_PATCHES = ROOT / "sim" / "ai-patches.json"
AI_CLASSES = ROOT / "sim" / "forge"  # our versions of Forge AI classes, used in place of its own
AI_EDITS = ROOT / "sim" / "ai-code-edits.json"  # small edits to Forge AI classes, compiled the same way
EXPLORE = SIMS / "explore"  # explore builds (pipeline/explore.py): new commanders tried in sims, never listed on the site
EXPLORE_DECKS = EXPLORE / "decks"
EXPLORE_HISTORY = EXPLORE / "history.json"
COMBOS = SIMS / "combos.json"  # two-card combos found in our lists (explore.check_combos)
RETIRED = ("retired", "archived")  # explore stages that no longer play (their games still count everywhere)
START, K = 1500.0, 32.0
BASICS = {"Plains", "Island", "Swamp", "Mountain", "Forest", "Wastes"}


# ---------- Forge ----------

def jar() -> Path:
    found = sorted(FORGE.glob(JAR_GLOB))
    if not found:
        raise SystemExit(f"Forge isn't built at {FORGE}: run python3 pipeline/sim.py setup")
    return found[-1]


def checkout_forge():
    """Put the Forge checkout on the commit in sim/forge-commit.txt. A fresh clone used to take whatever Forge was that
    day, so two shifts could play different versions and no game said which."""
    def git(*args, **kw):
        return subprocess.run(["git", *args], cwd=FORGE, env={**os.environ, "GIT_LFS_SKIP_SMUDGE": "1"}, **kw)

    FORGE.mkdir(parents=True, exist_ok=True)
    if not (FORGE / ".git").exists():
        git("init", "-q", check=True)
        git("remote", "add", "origin", "https://github.com/Card-Forge/forge", check=True)
    want = forge_commit()
    if git("rev-parse", "-q", "--verify", "HEAD", capture_output=True, text=True).stdout.strip() != want:
        git("fetch", "-q", "--depth", "1", "origin", want, check=True)
        if edits := git("diff", "HEAD", capture_output=True, text=True).stdout:  # our patches and hints, and maybe edits by hand
            CACHE.mkdir(parents=True, exist_ok=True)
            (CACHE / "forge-edits-before-move.patch").write_text(edits)
        git("checkout", "-q", "--force", "--detach", want, check=True)  # apply_patches puts our patches back
        (CACHE / "forge-names.txt").unlink(missing_ok=True)  # another Forge knows other cards


def setup():
    checkout_forge()
    built = apply_patches()  # the patch set the jar must be built from
    marker = BUILT
    if not list(FORGE.glob(JAR_GLOB)) or not marker.exists() or marker.read_text() != built:
        for old in FORGE.glob(JAR_GLOB):  # a jar from another Forge version has another name, and jar() takes the last one
            old.unlink()
        subprocess.run(["mvn", "-q", "-B", "-pl", "forge-gui-desktop", "-am", "package", "-DskipTests", "-Dcheckstyle.skip",
                        "-Dmaven.javadoc.skip=true"], cwd=FORGE, check=True)
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(built)  # only after a good build, so a failed one is retried next time
    compile_harness()
    print(f"Forge ready: {jar()}; AI hints for {', '.join(patch_ai()) or 'no cards'}")


def patch_ai() -> list[str]:
    """Add our AI hints (sim/ai-patches.json) to Forge's card files. Safe to repeat; returns the cards patched."""
    done = []
    old = FORGE / "forge-gui" / "res" / "cardsfolder" / "b" / "badgermole_cub.txt"  # a hint we dropped on Dec 22
    if old.exists() and "\nSVar:EnchantMe:Once" in (t := old.read_text(encoding="utf-8")):
        old.write_text(t.replace("\nSVar:EnchantMe:Once", ""), encoding="utf-8")
    for p in json.loads(AI_PATCHES.read_text())["patches"] if AI_PATCHES.exists() else []:
        f = FORGE / "forge-gui" / "res" / "cardsfolder" / p["file"]
        if not f.exists():
            print(f"AI hint skipped, Forge has no {p['file']}", file=sys.stderr)
            continue
        lines = f.read_text(encoding="utf-8").splitlines()
        want = [f"SVar:{k}:{v}" for k, v in p["svars"].items()]
        keep = [l for l in lines if not any(l.startswith(f"SVar:{k}:") for k in p["svars"])]
        at = next((i for i, l in enumerate(keep) if l.startswith("Oracle:")), len(keep))
        new = keep[:at] + want + keep[at:]
        if new != lines:
            f.write_text("\n".join(new) + "\n", encoding="utf-8")
        done.append(p["card"])
    return done


def edited_classes(forge: Path, out: Path) -> list[Path]:
    """Copies of the Forge AI classes that sim/ai-code-edits.json changes, with the edits made."""
    texts: dict[str, str] = {}
    for e in json.loads(AI_EDITS.read_text())["edits"] if AI_EDITS.exists() else []:
        text = texts.get(e["file"]) or (forge / e["file"]).read_text(encoding="utf-8").replace("\r\n", "\n")
        if text.count(e["old"]) != 1:
            raise SystemExit(f"Forge changed {e['file']}: an edit in sim/ai-code-edits.json no longer fits ({e['why']})")
        texts[e["file"]] = text.replace(e["old"], e["new"])
    paths = []
    for name, text in texts.items():
        p = out / Path(name).name
        out.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        paths.append(p)
    return paths


FORGE_COMMIT = ROOT / "sim" / "forge-commit.txt"
PATCHES = ROOT / "sim" / "forge-patches"
# Kept in the Forge folder, not in our cache: two checkouts of this repo can share one Forge, and both must see what it holds.
BUILT = FORGE / ".transmute" / "built"
APPLIED = FORGE / ".transmute" / "patches"  # copies of the patches now in the Forge checkout, so a changed one can be undone


def forge_commit() -> str:
    """The Forge commit we play on. Move it on purpose, in its own PR: it changes what every later game measures."""
    return FORGE_COMMIT.read_text().split()[0]


def patch_fingerprint() -> str:
    """The Forge commit, and names and hashes of our patches: the jar must be built from exactly this."""
    return "\n".join([f"forge:{forge_commit()}",
                      *(f"{p.name}:{hashlib.sha256(p.read_bytes()).hexdigest()}" for p in sorted(PATCHES.glob("*.patch")))])


def forge_build_id() -> str:
    """Short id of the Forge commit and patch set, stored on each game so ratings from different Forge builds can be told
    apart. Games before Dec 25 carry an id of the patches alone."""
    return hashlib.sha256(patch_fingerprint().encode()).hexdigest()[:12]


def ai_version() -> str:
    """Short id of how our AI plays: the contents of every hint, class and edit, and the harness. ai_hints only names
    them, and a rule can change under the same name."""
    h = hashlib.sha256()
    for f in [HARNESS, AI_PATCHES, AI_EDITS, *sorted(AI_CLASSES.rglob("*.java"))]:
        if f.exists():
            h.update(str(f.relative_to(ROOT)).encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()[:12]


def apply_patches() -> str:
    """Bring the Forge checkout in line with sim/forge-patches/*.patch (e.g. teaching its AI to cast Toxic Deluge):
    undo any patch applied earlier that has since changed or been deleted, then apply the current ones (skipping one
    already in). Returns the patch-set fingerprint, so setup rebuilds Forge unless the jar was built from this set."""
    def git(*args):
        return subprocess.run(["git", "apply", *map(str, args)], cwd=FORGE, capture_output=True, text=True)

    APPLIED.mkdir(parents=True, exist_ok=True)
    for old in sorted(APPLIED.glob("*.patch"), reverse=True):
        new = PATCHES / old.name
        if new.exists() and new.read_bytes() == old.read_bytes():
            continue
        if git("--reverse", "--check", old).returncode == 0:
            subprocess.run(["git", "apply", "--reverse", str(old)], cwd=FORGE, check=True)
            print(f"Undid the earlier {old.name} in Forge")
        old.unlink()
    for p in sorted(PATCHES.glob("*.patch")):
        if git("--reverse", "--check", p).returncode != 0:
            fits = git("--check", p)
            if fits.returncode != 0:
                raise SystemExit(f"Forge patch {p.name} doesn't apply to {FORGE}:\n{fits.stderr.strip()}\n"
                                 "Forge changed upstream or has other local edits: update the patch, or check out the "
                                 "Forge commit it was made for.")
            subprocess.run(["git", "apply", str(p)], cwd=FORGE, check=True)
            print(f"Applied {p.name} to Forge")
        shutil.copyfile(p, APPLIED / p.name)
    return patch_fingerprint()


def check_forge_build():
    """Refuse to play on a jar that wasn't built from the current patches: its games would be logged and rated."""
    marker = BUILT
    if not marker.exists() or marker.read_text() != patch_fingerprint():
        raise SystemExit("Forge wasn't built from the current sim/forge-commit.txt and sim/forge-patches: run python3 pipeline/sim.py setup")


def compile_harness() -> Path:
    """Compile the harness and our AI classes (they come ahead of Forge's jar on the classpath) into a folder named by
    a hash of every input: our sources, the AI edits, the Forge files they edit, and the jar (a Forge rebuild or
    patch). A changed input gets a new folder, built aside and moved into place whole, so a running batch keeps its own
    classes, two runs can compile at once, and no class from a removed edit or an older Forge lingers."""
    sources = [HARNESS, *sorted(AI_CLASSES.rglob("*.java"))]
    edits = json.loads(AI_EDITS.read_text())["edits"] if AI_EDITS.exists() else []
    inputs = [*sources, *([AI_EDITS] if AI_EDITS.exists() else []), *sorted({FORGE / e["file"] for e in edits}), jar()]
    h = hashlib.sha256()
    for f in inputs:
        h.update(str(f).encode() + b"\0" + (f.read_bytes() if f.suffix != ".jar" else str(f.stat().st_mtime_ns).encode()))
    root = CACHE / "classes"
    out = root / h.hexdigest()[:16]
    if (out / "TransmuteSim.class").exists():
        os.utime(out)  # in use: pruning goes by last use
        return out
    root.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".build-", dir=root))
    try:
        subprocess.run(["javac", "-nowarn", "-cp", str(jar()), "-d", str(tmp / "classes"),
                        *map(str, [*sources, *edited_classes(FORGE, tmp / "src")])], check=True)
        try:
            os.replace(tmp / "classes", out)  # atomic; if another run got there first, theirs is the same build
        except OSError:
            if not (out / "TransmuteSim.class").exists():
                raise
        os.utime(out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    # Old builds: keep the newest few (a long batch may still be reading one), drop the rest after two days.
    old = sorted((d for d in root.iterdir() if d.is_dir() and not d.name.startswith(".") and d != out and len(d.name) == 16),
                 key=lambda d: d.stat().st_mtime, reverse=True)
    for d in old[3:]:
        if time.time() - d.stat().st_mtime > 2 * 86400:
            shutil.rmtree(d, ignore_errors=True)
    return out


def forge_names() -> set[str]:
    """Every card name Forge can play, lowercased (cached; Forge's card folder holds ~35k scripts)."""
    cache = CACHE / "forge-names.txt"
    folder = FORGE / "forge-gui" / "res" / "cardsfolder"
    if not folder.is_dir():
        raise SystemExit(f"Forge isn't at {FORGE}: run python3 pipeline/sim.py setup, or set FORGE_HOME")
    if cache.exists() and cache.stat().st_mtime > folder.stat().st_mtime:
        return set(cache.read_text().splitlines())
    names = set()
    for p in folder.rglob("*.txt"):
        with open(p, encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                if line.startswith("Name:"):
                    names.add(line[5:].strip().lower())
                    break
    CACHE.mkdir(parents=True, exist_ok=True)
    cache.write_text("\n".join(sorted(names)))
    return names


# ---------- the pool ----------

def _built(path: Path) -> dict | None:
    """One of our saved decks: free builds and upgrades at any budget, so we can see whether an upgrade wins more than
    its base. Imported lists are people's own decks, not ours, and stay out."""
    d = json.loads(path.read_text())
    cmd = (d.get("commander") or {}).get("name")
    if not cmd or d.get("build") == "imported" or d.get("deck_type") == "import":
        return None
    main = []
    for c in d.get("cards") or []:
        # The second partner can be saved among the 99 (Joel + Abby): it's a commander, not a main-deck card.
        if c.get("role") == "commander" or c["name"] in cmd.split(" + "):
            continue
        main.append((int(c.get("qty") or 1), c["name"]))
    sys.path.insert(0, str(ROOT / "pipeline"))
    from naming import display_title, parent_of

    out = {"source": f"build:{path.stem}", "label": f"{display_title(d, path.stem)} (our build)", "commanders": cmd.split(" + "),
           "main": main}
    if parent := parent_of(d, path.stem):
        out["parent"] = parent  # an upgrade's base deck, so the report can show what the upgrade adds
    return out


def _precon(path: Path) -> dict | None:
    sys.path.insert(0, str(ROOT / "pipeline"))
    import cardbase
    import decklist
    cb = _precon.cb = getattr(_precon, "cb", None) or cardbase.load()
    lines, _ = decklist.parse(path.read_text())
    cards = [(q, decklist._lookup(cb, n)) for q, n, _ in lines]
    cards = [(q, c) for q, c in cards if c]
    if not cards:
        return None
    cmd = cards[0][1]  # precon exports put the face commander first
    main = [(q, c.name) for q, c in cards[1:]]
    return {"source": f"precon:{path.stem}", "label": f"{cmd.name} ({path.stem.replace('-', ' ')} precon)",
            "commanders": [cmd.name], "main": main}


FORGE_PRECONS = "forge-gui/res/quest/commanderprecons"
FIELD = DATA / "precons" / "forge-field.txt"  # the Forge precons in the field, one file name per line


def _forge(path: Path) -> dict | None:
    """A precon from Forge's own library (lines like '1 Sol Ring|C21|1')."""
    sec, cmds, main = None, [], []
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if line.startswith("["):
            sec = line.lower()
            continue
        m = re.match(r"(\d+)\s+([^|]+)", line)
        if m and sec in ("[commander]", "[main]"):
            (cmds if sec == "[commander]" else main).append((int(m.group(1)), m.group(2).strip()))
    if not cmds:
        return None
    title = re.sub(r"\s*\[.*", "", path.stem)
    year = (re.findall(r"\[(\d{4})\]", path.stem) or ["?"])[0]
    slug = re.sub(r"[^a-z0-9]+", "-", f"{title} {year}".lower()).strip("-")
    return {"source": f"forge:{slug}", "label": f"{' + '.join(n for _, n in cmds)} ({title} precon, {year})",
            "commanders": [n for _, n in cmds], "main": main, "file": path}


def precon_cards() -> Counter:
    """How many of Forge's Commander precons hold each card."""
    if not hasattr(precon_cards, "seen"):
        precon_cards.seen = Counter()
        for p in (FORGE / FORGE_PRECONS).glob("*.dck"):
            if d := _forge(p):
                precon_cards.seen.update({n for _, n in d["main"]} | set(d["commanders"]))
    return precon_cards.seen


def _cardbase():
    if not hasattr(_cardbase, "cb"):
        sys.path.insert(0, str(ROOT / "pipeline"))
        import cardbase
        _cardbase.cb = cardbase.load()
    return _cardbase.cb


def tags(d: dict) -> dict:
    """Bracket (from Game Changers) and a rough playstyle (from what the cards are), for varied pods and reports."""
    cb = _cardbase()
    def card(n):
        oid = cb.by_name.get(n.lower()) or cb.by_name.get(n.split(" // ")[0].lower())
        return cb.cards.get(oid) if oid else None
    cards = [(q, c) for q, n in d["main"] if (c := card(n))]
    cmd = [c for n in d["commanders"] if (c := card(n))]
    ci = "".join(x for x in "WUBRG" if any(x in c.ci for c in cmd)) or "C"
    count = lambda f: sum(q for q, c in cards if f(c))
    t = lambda c: c.type_line.lower()
    x = lambda c: (c.text or "").lower()
    creatures = count(lambda c: "creature" in t(c))
    spells = count(lambda c: "instant" in t(c) or "sorcery" in t(c))
    gc = count(lambda c: c.game_changer) + sum(c.game_changer for c in cmd)
    n = {
        "voltron": count(lambda c: "equipment" in t(c) or ("aura" in t(c) and "enchant creature" in x(c))),
        "control": count(lambda c: "counter target" in x(c) or "wipe" in c.roles),
        "artifacts": count(lambda c: "artifact" in t(c) and "ramp" not in c.roles),
        "enchantments": count(lambda c: "enchantment" in t(c)),
        "graveyard": count(lambda c: "from your graveyard" in x(c) or "mill" in x(c)),
        "tokens": count(lambda c: "create" in x(c) and "token" in x(c)),
    }
    big = count(lambda c: "creature" in t(c) and c.cmc >= 5)
    if n["voltron"] >= 14: style = "voltron"
    elif spells >= 28: style = "spellslinger"
    elif n["control"] >= 12 and creatures <= 22: style = "control"
    elif n["artifacts"] >= 24: style = "artifacts"
    elif n["enchantments"] >= 20: style = "enchantments"
    elif n["graveyard"] >= 16: style = "graveyard"
    elif n["tokens"] >= 18: style = "tokens"
    elif creatures >= 28 and big >= 10: style = "stompy"
    elif creatures >= 28: style = "creatures"
    else: style = "midrange"
    return {"bracket": "≤2" if gc == 0 else "3" if gc <= 3 else "4", "style": style, "ci": ci, "game_changers": gc}


HUMAN = DATA / "human"  # people's own decks: <person>/<deck>.txt plus <person>/decks.json (bracket, commanders)


def _human(path: Path, meta: dict) -> dict | None:
    cb = _cardbase()
    sys.path.insert(0, str(ROOT / "pipeline"))
    import decklist
    lines, _ = decklist.parse(path.read_text())
    cards = [(q, decklist._lookup(cb, n), n) for q, n, _ in lines]
    bad = [n for q, c, n in cards if not c]
    if bad:
        print(f"{path}: can't read {', '.join(bad)}", file=sys.stderr)
    cards = [(q, c) for q, c, _ in cards if c]
    k = int(meta.get("commanders", 1))
    if len(cards) <= k:
        return None
    who = path.parent.name
    cmds = [c.name for _, c in cards[:k]]
    main = [(q, c.name) for q, c in cards[k:]]
    label = f"{' + '.join(cmds)} ({meta.get('title') or who.title() + chr(39) + 's deck'})"
    size = sum(q for q, _ in main) + len(cmds)
    if size != 100:
        label += f" [{size} cards as pasted]"
    return {"source": f"human:{who}-{path.stem}", "label": label, "commanders": cmds, "main": main, "human": who,
            "bracket_stated": meta.get("bracket"), "asked": int(meta.get("games") or 0)}


def previous_builds(current_sources: set[str]) -> list[dict]:
    """The best older list of each of our builds that has since been rebuilt, by win rate (a few games count for little).
    A rebuild isn't always better: Maelstrom Wanderer's and Sygg's lists from Dec 22 beat the ones that replaced them. So
    the best older list stays in the pool, and can still prove its commander."""
    if not (SIMS / "decks").exists():
        return []
    games_of, wins = Counter(), Counter()
    for g in games(mc=True):
        games_of.update(g["seats"])
        if g["winner"] >= 0:
            wins[g["seats"][g["winner"]]] += 1
    best = {}
    for f in sorted((SIMS / "decks").glob("*@*.dck")):
        src = "build:" + f.stem.split("@")[0]
        if src in current_sources and games_of[f.stem]:
            best.setdefault(src, []).append(((wins[f.stem] + 2.5) / (games_of[f.stem] + 10), f))
    return [_previous(f, src) for src, fs in best.items() for _, f in sorted(fs, reverse=True, key=lambda x: x[0])]


def _previous(f: Path, src: str) -> dict:
    """An older build of ours, from the .dck file it played as."""
    sec, cmds, main = None, [], []
    for line in f.read_text().splitlines():
        if line.startswith("["):
            sec = line.lower()
            continue
        m = re.match(r"(\d+)\s+(.+)", line)
        if m and sec in ("[commander]", "[main]"):
            (cmds if sec == "[commander]" else main).append((int(m.group(1)), m.group(2).strip()))
    return {"source": src, "label": f"{' + '.join(n for _, n in cmds)} (our previous build)", "commanders":
            [n for _, n in cmds], "main": main, "previous": True, "fixed_id": f.stem}


def combos() -> dict[str, list]:
    """Deck id -> its two-card combos, for the lists of ours that explore.check_combos has looked at."""
    return json.loads(COMBOS.read_text()) if COMBOS.exists() else {}


def explore_stages() -> dict[str, str]:
    """Explore build slug -> its stage (trial, field, retired, archived), from explore.py's history."""
    if not EXPLORE_HISTORY.exists():
        return {}
    return {k: v.get("stage", "trial") for k, v in json.loads(EXPLORE_HISTORY.read_text()).get("decks", {}).items()}


def _explore(path: Path, stages: dict[str, str]) -> dict | None:
    """An explore build: built like ours (openbuild.py), from any card. Retired and archived (broken) ones stay in the pool, so their games keep counting in the
    ratings, card stats and reports, but never play again."""
    d = _built(path)
    if not d:
        return None
    d.pop("parent", None)
    d["source"] = f"explore:{path.stem}"
    d["label"] = d["label"].replace("(our build)", "(explore build)")
    d["explore"] = stages.get(path.stem, "trial")
    saved = json.loads(path.read_text())
    d["drawn"] = saved.get("rule") == openbuild.RULE  # from the fixed random order, under the north star's rule
    d["led"] = (saved.get("explore_pick") or {}).get("list") == "decks led"  # from the list by decks led (explore.LED), not the older one
    d["retry"] = (saved.get("explore_pick") or {}).get("retry") or 0  # 1, 2 ...: a rebuild of a commander we gave up on (explore.IMPROVED)
    if saved.get("kind") == "plain":
        d["control"] = True
        d["label"] = d["label"].replace("(explore build)", "(plain control)")
    return d


def deck_id(d: dict) -> str:
    """A deck's id: its file name plus a hash of its list, so a changed list is rated afresh."""
    sig = "\n".join(sorted(f"{q} {n}" for q, n in d["main"]) + d["commanders"])
    kind, stem = d["source"].split(":", 1)
    if kind == "explore":  # never the same id as a later site build of the same commander
        stem = f"explore-{stem}"
    return f"{stem}@{hashlib.sha1(sig.encode()).hexdigest()[:6]}"


def pool(field: bool = True) -> list[dict]:
    decks = [d for p in sorted((DATA / "decks").glob("*.json")) if (d := _built(p))]
    stages = explore_stages()
    decks += [d for p in sorted(EXPLORE_DECKS.glob("*.json")) if (d := _explore(p, stages))] if EXPLORE_DECKS.exists() else []
    decks += [d for p in sorted((DATA / "precons").glob("*.txt")) if p != FIELD and (d := _precon(p))]
    for meta_file in sorted(HUMAN.glob("*/decks.json")) if HUMAN.exists() else []:
        meta = json.loads(meta_file.read_text())
        for p in sorted(meta_file.parent.glob("*.txt")):
            if d := _human(p, meta.get(p.name, {})):
                decks.append(d)
    if field:
        decks += previous_builds({d["source"] for d in decks if d["source"].startswith("build:")})
    if field and FIELD.exists():
        for name in FIELD.read_text().splitlines():
            if not name.strip() or name.startswith("#"):
                continue
            path = FORGE / FORGE_PRECONS / name.strip()
            if not path.exists():
                print(f"Field precon missing from Forge, skipped: {name.strip()} (is Forge at the commit in sim/forge-commit.txt?)", file=sys.stderr)
                continue
            if d := _forge(path):
                decks.append(d)
    names, precons, known = forge_names(), precon_cards(), combos()
    for d in decks:  # whether a list of ours keeps to the precons' limits (openbuild.py): only those play, and count
        key = d.get("fixed_id") or deck_id(d)
        d["combos"] = known.get(key)
        d["within"] = strength.is_ours(key, {key: d}) and not d["combos"] and not openbuild.broken_limits(
            _cardbase(), [n for _, n in d["main"]] + d["commanders"], precons)
    decks.sort(key=lambda d: bool(d.get("previous")) and not d["within"])  # so the older list kept is one that can count
    for d in decks:
        if d.get("previous"):
            continue
        d["id"] = d.get("fixed_id") or deck_id(d)
        d["missing"] = [n for _, n in d["main"] + [(1, c) for c in d["commanders"]]
                        if n.lower() not in names and n.split(" // ")[0].lower() not in names]
        d["size"] = sum(q for q, _ in d["main"]) + len(d["commanders"])
        d["ours"] = d["source"].startswith("build:") and not d.get("previous")
    current = {d["id"] for d in decks if not d.get("previous")}
    kept: set[str] = set()  # the first (best) older list of each build that isn't its current one
    decks = [d for d in decks if not d.get("previous")
             or (d["fixed_id"] not in current and d["source"] not in kept and not kept.add(d["source"]))]
    for d in decks:
        if d.get("previous"):
            d["id"] = d["fixed_id"]
            d["missing"], d["size"], d["ours"] = [], sum(q for q, _ in d["main"]) + len(d["commanders"]), False
        d["tags"] = tags(d)
        if d.get("bracket_stated"):  # the owner's own estimate beats the Game Changer count
            d["tags"]["bracket"] = d["bracket_stated"]
    return decks


PRECONS_TOTAL = 24  # precons in the field, those in data/precons included (Dec 22), before the 24 drawn at random (Dec 24)
FIELD_CAP = 50  # the field is frozen at this many precons, those in data/precons included (Dec 24): each one added moves the bar


def pick_field(since: int, count: int | None, years: tuple[int, int] | None = None, add: int | None = None,
               drawn: bool = False):
    """Choose the Forge precons for the field: recent, complete, spread over playstyles and colours. By default, as many
    as bring the precons to PRECONS_TOTAL with those in data/precons. With years and add: keep the field and add `add` precons from
    those years. With drawn: take them in a fixed shuffled order, so the choice says nothing about strength, and leave out
    precons with a Game Changer, since none of ours may hold one (openbuild.py)."""
    if not add and FIELD.exists():
        raise SystemExit(f"The field is frozen (FIELD_CAP): a new pick would replace the precons in {FIELD.name} and move the bar")
    mine = [d for d in pool(field=False) if not d["ours"] and not d.get("human") and not d.get("explore")]
    have = {c for d in mine for c in d["commanders"]}
    kept = [l.strip() for l in FIELD.read_text().splitlines() if l.strip() and not l.startswith("#")] \
        if add and FIELD.exists() else []
    for name in kept:  # the field we keep: its commanders are taken
        if (FORGE / FORGE_PRECONS / name).exists() and (d := _forge(FORGE / FORGE_PRECONS / name)):
            have |= set(d["commanders"])
    if add:
        if len(mine) + len(kept) + add > FIELD_CAP:
            raise SystemExit(f"The field is frozen at {FIELD_CAP} precons and has {len(mine) + len(kept)}: more would move the bar (FIELD_CAP)")
        count = add
    elif count is None:
        count = max(0, PRECONS_TOTAL - len(mine))
    cands, names = [], forge_names()
    for p in sorted((FORGE / FORGE_PRECONS).glob("*.dck")):
        year = re.findall(r"\[(\d{4})\]", p.stem)
        d = _forge(p)
        if not year or not d or set(d["commanders"]) & have:
            continue
        if (years and not years[0] <= int(year[0]) <= years[1]) or (not years and int(year[0]) < since):
            continue
        if sum(q for q, _ in d["main"]) + len(d["commanders"]) != 100:
            continue
        if any(n.lower() not in names and n.split(" // ")[0].lower() not in names for _, n in d["main"]):
            continue  # a card Forge knows only by another name: the pool check would drop this deck
        d["tags"] = tags(d)
        if drawn and d["tags"]["game_changers"]:
            continue
        cands.append(d)
    rng = random.Random(f"field-{since}-{count}")
    rng.shuffle(cands)
    styles, colours, picked = Counter(), Counter(), []
    while cands and len(picked) < count:
        d = min(cands, key=lambda d: hashlib.sha1(d["file"].name.encode()).hexdigest()) if drawn else \
            min(cands, key=lambda d: (2 * styles[d["tags"]["style"]] + sum(colours[c] for c in d["tags"]["ci"]) / 3))
        cands.remove(d)
        picked.append(d)
        styles[d["tags"]["style"]] += 1
        for c in d["tags"]["ci"]:
            colours[c] += 1
    if add:
        head = [l for l in FIELD.read_text().splitlines() if l.startswith("#")] if FIELD.exists() else []
        head.append(f"# + {len(picked)} added by: python3 pipeline/sim.py pick-field --years {years[0]}-{years[1]} --add {add}{' --drawn' if drawn else ''}")
        FIELD.write_text("\n".join(head + kept + [d["file"].name for d in picked]) + "\n")
    else:
        FIELD.write_text(f"# Forge precons in the simulated-games field (python3 pipeline/sim.py pick-field --since {since} "
                         f"--count {count})\n" + "\n".join(d["file"].name for d in picked) + "\n")
    for d in picked:
        print(f"{d['tags']['style']:<13} {d['tags']['ci']:<6} {d['label']}")
    print(f"Styles: {dict(styles)}")


def forge_name(n: str) -> str:
    """Forge names split cards "Fire // Ice" but double-faced cards by their front face."""
    if not hasattr(forge_name, "names"):
        forge_name.names = forge_names()  # once per run: the list has ~35k names
    return n if n.lower() in forge_name.names else n.split(" // ")[0]


def write_dck(d: dict, folder: Path | None = None) -> Path:
    out = (folder or SIMS / "decks") / f"{d['id']}.dck"  # kept: an old build stays playable after it's rebuilt
    if not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        name = forge_name
        lines = ["[metadata]", f"Name={d['id']}", "[Commander]", *[f"1 {name(c)}" for c in d["commanders"]], "[Main]"]
        if d["source"].startswith("forge:"):
            name = lambda n: n  # Forge's own lists already use Forge's names
        lines += [f"{q} {name(n)}" for q, n in d["main"] if n not in d["missing"]]
        out.write_text("\n".join(lines) + "\n")
    return out


# ---------- games and ratings ----------

def games(mc: bool | None = None) -> list[dict]:
    """Logged games; with mc, only those played at that AI strength (ratings never mix the two)."""
    gs = [json.loads(x) for x in GAMES.read_text().splitlines() if x.strip()] if GAMES.exists() else []
    return gs if mc is None else [g for g in gs if bool(g.get("mc")) == mc]


def unseeded(gs: list[dict]) -> list[dict]:
    """Games with ordinary opening hands. Every game counts towards ratings, pods, play order and card stats (the owner,
    Dec 23: all stats count, a seeded hand counts as drawn); this split is kept for analysis."""
    return [g for g in gs if not g.get("hand")]


def cards_by_game() -> dict[str, dict]:
    """Game id -> seat -> the cards it saw and its opening hand."""
    out = {}
    for f in sorted(CARDS.glob("*.jsonl*")) if CARDS.exists() else []:
        with (gzip.open(f, "rt") if f.suffix == ".gz" else open(f)) as fh:
            for line in fh:
                row = json.loads(line)
                out[row["id"]] = row["seats"]
    return out


def focused(d: dict, focus: str | None) -> bool:
    """Whether --focus names this deck: part of its id, or several parts separated by commas (any one matches)."""
    return bool(focus) and any(t.strip() and t.strip().lower() in d["id"].lower() for t in focus.split(","))


def seed_hands(pods: list[list[dict]], share: float, gs: list[dict], rng: random.Random, focus: str | None) -> dict[int, dict]:
    """Pod index -> the opening hand one of its seats gets, for ~share of pods. Picks the least-played test each time,
    so arms fill evenly. Pods with no testable link are left alone."""
    import links
    played = Counter((h["enabler"], h["payoff"], h["arm"]) for g in gs if (h := g.get("hand")))
    options = {}
    for i, pod in enumerate(pods):
        opts = [(seat, t) for seat, d in enumerate(pod) if not focus or (focused(d, focus) and not d.get("previous"))
                for t in links.trials(d)]
        if opts:
            options[i] = opts
    out = {}
    for i in rng.sample(sorted(options), min(len(options), round(share * len(pods)))):
        choices = [(seat, t, arm) for seat, t in options[i] for arm in t["arms"]]
        seat, t, arm = min(choices, key=lambda c: played[(c[1]["enabler"], c[1]["payoff"], c[2])] + rng.random())
        played[(t["enabler"], t["payoff"], arm)] += 1
        have = t["arms"][arm]
        out[i] = {"seat": seat, "link": t["link"], "enabler": t["enabler"], "payoff": t["payoff"], "arm": arm,
                  "in": have, "out": [c for c in t["cards"] if c not in have]}
    return out


Q = math.log(10) / 400
RD_NEW, RD_REBUILD, RD_GROUP, RD_MIN = 300.0, 150.0, 200.0, 40.0
WEIGHT_4P = 1 / math.sqrt(3)  # a 4-player win is three pairwise wins, but correlated ones: count each at ~0.58


def _g(rd):
    return 1 / math.sqrt(1 + 3 * Q * Q * rd * rd / math.pi ** 2)


def ratings(gs: list[dict], tagged: dict[str, dict] | None = None, also: list[str] = ()) -> dict[str, dict]:
    """Glicko ratings (rating and uncertainty, RD), played game by game. A free-for-all win counts as the winner
    beating each other player; draws (time limit) count as games but rate nothing.

    A deck's first game starts it from a prior, not from scratch: the latest rating of the build it replaces (same
    commander file, different list) with RD 150; else the average of rated decks of its bracket and playstyle with
    RD 200; else 1500 with RD 300. Decks in `also` that haven't played get their prior (0 games), for scheduling."""
    tagged = tagged or {}
    r: dict[str, dict] = {}

    def prior(deck: str) -> dict:
        src = deck.split("@")[0]
        prev = [v for k, v in r.items() if k.split("@")[0] == src and v["games"]]
        if prev:
            base, rd, how = prev[-1]["rating"], max(prev[-1]["rd"], RD_REBUILD), f"previous build {prev[-1]['id']}"
        else:
            t = tagged.get(deck)
            peers = [v["rating"] for k, v in r.items() if t and k in tagged and v["games"] >= 10
                     and tagged[k]["bracket"] == t["bracket"] and tagged[k]["style"] == t["style"]]
            if len(peers) >= 2:
                base, rd, how = sum(peers) / len(peers), RD_GROUP, f"{len(peers)} rated {t.get('style')} decks"
            else:
                base, rd, how = START, RD_NEW, "no prior"
        return {"id": deck, "rating": base, "rd": rd, "prior": round(base), "prior_from": how, "games": 0, "wins": 0,
                "draws": 0, "win_rounds": []}

    for g in gs:
        seats = g["seats"]
        for s in seats:
            if s not in r:
                r[s] = prior(s)
            r[s]["games"] += 1
        if g["winner"] < 0:
            for s in seats:
                r[s]["draws"] += 1
            continue
        w = seats[g["winner"]]
        r[w]["wins"] += 1
        r[w]["win_rounds"].append(g.get("rounds") or rounds(g))
        wt = 1.0 if len(seats) == 2 else WEIGHT_4P
        pairs = {s: [] for s in seats}
        for s in seats:
            if s != w:
                pairs[w].append((s, 1.0))
                pairs[s].append((w, 0.0))
        new = {}
        for s, opp in pairs.items():
            me = r[s]
            d2inv, delta = 0.0, 0.0
            for o, score in opp:
                go = _g(r[o]["rd"])
                e = 1 / (1 + 10 ** (-go * (me["rating"] - r[o]["rating"]) / 400))
                d2inv += wt * Q * Q * go * go * e * (1 - e)
                delta += wt * go * (score - e)
            denom = 1 / me["rd"] ** 2 + d2inv
            new[s] = (me["rating"] + Q / denom * delta, max(RD_MIN, math.sqrt(1 / denom)))
        for s, (rt, rd) in new.items():
            r[s]["rating"], r[s]["rd"] = rt, rd
    for deck in also:
        if deck not in r:
            r[deck] = prior(deck)
    return r


def default_parallel() -> int:
    """One game per core, but no more JVMs than memory holds (each may grow to 3 GB)."""
    cpus = os.cpu_count() or 2
    try:
        kb = next(int(l.split()[1]) for l in open("/proc/meminfo") if l.startswith("MemTotal:"))
        return max(1, min(cpus, kb // (3 * 1024 * 1024)))
    except (OSError, StopIteration):
        return max(1, cpus // 2)


def rounds(g: dict) -> int:
    """Forge counts turns across all players; a player's own turn number is the round."""
    return (g["turns"] - 1) // max(1, len(g["seats"])) + 1


def play(queues: list[list[str]], meta: dict[str, dict], work: Path, classes: Path, timeout: int, mc: bool,
         hours: float | None, games_file: Path, errors_file: Path, cards_file: Path) -> list[str]:
    """Play queued games, one Forge process per queue, writing each result as its game ends. A queue line is a game for
    TransmuteSim (id|seed|log|decks...); meta holds what to record with it. Returns the games that never finished."""
    deadline = time.time() + hours * 3600 if hours else None
    lock = threading.Lock()
    done, procs, unfinished = [0], [], []
    cards_seen: dict[str, dict] = {}

    def record(path: Path, row: dict):
        with lock:
            with open(path, "a") as fh:
                fh.write(json.dumps(row) + "\n")

    def worker(w: int):
        todo = list(queues[w])
        stalls = 0
        while todo and not (deadline and time.time() > deadline):
            f = work / f"pods-{w}.txt"
            f.write_text("\n".join(todo) + "\n")
            cmd = ["java", "-Xmx3g", "-Djava.awt.headless=true", "-Dstdout.encoding=UTF-8", "-Dfile.encoding=UTF-8", "-cp", f"{classes}{os.pathsep}{jar()}", "TransmuteSim",
                   str(f), "--timeout", str(timeout)] + (["--mc"] if mc else [])
            p = subprocess.Popen(cmd, cwd=FORGE / "forge-gui", stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                 encoding="utf-8", errors="replace")
            procs.append(p)
            progressed = False
            for line in p.stdout:
                c = re.match(r"(SEEN|OPEN|EARLY) (\S+) (\d+) ?(.*)$", line.rstrip("\n"))
                if c and c.group(2) in meta:
                    cards_seen.setdefault(c.group(2), {}).setdefault(int(c.group(3)), {})[c.group(1).lower()] = \
                        [x for x in c.group(4).split(";") if x]
                    continue
                m = re.match(r"(RESULT|ERROR) (\S+) ?(.*)$", line.strip())
                if not m or m.group(2) not in meta:
                    continue
                gid = m.group(2)
                todo = [t for t in todo if not t.startswith(gid + "|")]
                progressed = True
                at = time.strftime("%Y-%m-%dT%H:%M:%S")
                if m.group(1) == "ERROR":
                    record(errors_file, {**meta[gid], "error": m.group(3), "at": at})
                    print(f"ERROR {gid}: {m.group(3)}", flush=True)
                    continue
                winner, turns, secs = (int(x) for x in m.group(3).split())
                g = {**meta[gid], "winner": winner, "turns": turns, "seconds": secs, "at": at}
                g["rounds"] = rounds(g)
                record(games_file, g)
                if gid in cards_seen:
                    record(cards_file, {"id": gid, "seats": cards_seen.pop(gid)})
                with lock:
                    done[0] += 1
                    who = g["seats"][winner] if winner >= 0 else "draw (time limit)"
                    print(f"[{done[0]}/{len(meta)}] {gid} round {g['rounds']}, {secs}s -> {who}", flush=True)
                if deadline and time.time() > deadline:
                    p.terminate()
                    break
            p.wait()
            stalls = 0 if progressed else stalls + 1
            if stalls >= 2:  # the JVM dies before finishing anything: don't loop forever
                print(f"worker {w}: Forge exited twice without a result (status {p.returncode}); giving up", flush=True)
                break
        for t in todo:  # games never finished: no result, and no half-written log
            gid = t.split("|", 1)[0]
            (ROOT / meta[gid]["log"]).unlink(missing_ok=True)
            with lock:
                unfinished.append(gid)

    threads = [threading.Thread(target=worker, args=(w,)) for w in range(len(queues))]
    try:
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    finally:  # Ctrl-C or a crash here must not leave JVMs playing
        for p in procs:
            if p.poll() is None:
                p.terminate()
    return unfinished


def run(n: int, parallel: int, mc: bool, focus: str | None, size: int, hours: float | None, timeout: int,
        seeded: float = 0.0, min_precons: int = 1):
    check_forge_build()
    build, ai = forge_build_id(), ai_version()
    classes = compile_harness()
    hints = patch_ai() + sorted(f.stem for f in AI_CLASSES.rglob("*.java"))
    everything = pool()
    decks = [d for d in everything if not d["missing"] and (d["size"] == 100 or (d.get("human") and 96 <= d["size"] <= 100))]
    decks = [d for d in decks if d.get("explore") not in RETIRED]
    if focus:
        # Every name must match a current build that can play: one that can't would otherwise just get no games.
        for t in [t.strip() for t in focus.split(",") if t.strip()]:
            hits = [d for d in everything if t.lower() in d["id"].lower() and not d.get("previous")]
            if not hits:
                raise SystemExit(f"--focus {t!r} matches no current deck in the pool")
            if all(d.get("explore") in RETIRED for d in hits):
                raise SystemExit(f"--focus {hits[0]['id']} is a {hits[0]['explore']} explore build: it doesn't play any more")
            if not any(d in decks for d in hits):
                d = hits[0]
                raise SystemExit(f"--focus {d['id']} can't play: {d['size']} cards"
                                 + (f", Forge lacks {', '.join(d['missing'])}" if d["missing"] else ""))
    if len(decks) < size:
        raise SystemExit(f"Only {len(decks)} playable decks in the pool")
    run_id = time.strftime("%Y%m%d-%H%M%S")
    (LOGS / run_id).mkdir(parents=True, exist_ok=False)  # never two runs in one folder
    rng = random.Random(f"{run_id}-{os.getpid()}")
    pods = sample_pods(decks, n, size, [d for d in decks if focused(d, focus) and not d.get("previous")], games(mc), rng,
                       min_precons, everything)
    hands = seed_hands(pods, seeded, games(mc), rng, focus) if seeded else {}
    if seeded:
        print(f"{len(hands)} of {len(pods)} games have a seeded hand", flush=True)
    work = CACHE / "runs" / run_id
    work.mkdir(parents=True, exist_ok=True)
    meta, queues, seeds = {}, [[] for _ in range(parallel)], set()
    for i, pod in enumerate(pods):
        w = i % parallel
        seed = rng.randrange(1, 2**31)
        while seed in seeds:
            seed = rng.randrange(1, 2**31)
        seeds.add(seed)
        gid = f"{run_id}-{w}-{len(queues[w]):03d}"
        log = LOGS / run_id / f"{gid}.log.gz"
        meta[gid] = {"id": gid, "run": run_id, "seed": seed, "seats": [d["id"] for d in pod],
                     "log": str(log.relative_to(ROOT)), "mc": mc, "order": "seats", "forge": build, "ai": ai, "ai_hints": hints}
        extra = []
        if h := hands.get(i):
            meta[gid]["hand"] = h
            extra = [f"hand={h['seat']}=" + ";".join(["+" + forge_name(c) for c in h["in"]] + ["-" + forge_name(c) for c in h["out"]])]
        queues[w].append("|".join([gid, str(seed), str(log), *[str(write_dck(d)) for d in pod], *extra]))
    CARDS.mkdir(parents=True, exist_ok=True)
    unfinished = play(queues, meta, work, classes, timeout, mc, hours, GAMES, SIMS / "errors.jsonl", CARDS / f"{run_id}.jsonl")
    raw = CARDS / f"{run_id}.jsonl"
    if raw.exists():  # compress the run's card file once it's complete
        with open(raw, "rb") as fi, gzip.open(CARDS / f"{run_id}.jsonl.gz", "wb") as fo:
            fo.write(fi.read())
        raw.unlink()
    if unfinished:
        print(f"{len(unfinished)} of {len(pods)} games didn't finish (time limit for the run, or Forge failing).", flush=True)
    report(mc)
    if mc:
        import links
        links.report(games(mc), cards_by_game(), None, {d["id"]: d["commanders"] for d in everything})
        print("Card links: data/sims/links.md")


# ---------- reading results ----------

def card_rows(gs: list[dict], decks: dict[str, dict], min_games: int = 30) -> list[dict]:
    """Per card, across every deck that runs it: win rate when seen (drawn or played), seen by the end of round 4, or in the
    opening hand, against the same deck's win rate without it. Seen-rates lean towards long games (more cards seen);
    round-4 and opening-hand rates don't, and round 4 has about three times the opening hand's sample."""
    by_id = {g["id"]: g for g in gs if g["winner"] >= 0}
    tally = defaultdict(lambda: defaultdict(lambda: [0] * 12))  # card -> deck -> [seen w,n, not w,n, open w,n, closed w,n, early w,n, late w,n]
    for f in sorted(CARDS.glob("*.jsonl*")) if CARDS.exists() else []:
        fh = gzip.open(f, "rt") if f.suffix == ".gz" else open(f)
        for line in fh:
            row = json.loads(line)
            g = by_id.get(row["id"])
            if not g:
                continue
            for seat, info in row["seats"].items():
                deck = decks.get(g["seats"][int(seat)])
                if not deck:
                    continue
                won = int(g["winner"] == int(seat))
                # Seeded games count fully, the chosen hand included: the owner (Dec 23) treats it as a hand the deck could
                # have drawn (tutors negligible). Games keep their "hand" tag in games.jsonl, so they can be split later.
                seen, opened = set(info.get("seen", [])), set(info.get("open", []))
                early = set(info["early"]) if "early" in info else None  # games before Dec 23 didn't record it
                for _, name in deck["main"]:
                    if name in BASICS:
                        continue
                    face = name.split(" // ")[0]
                    t = tally[name][deck["id"]]
                    i = 0 if (name in seen or face in seen) else 2
                    t[i] += won; t[i + 1] += 1
                    i = 4 if (name in opened or face in opened) else 6
                    t[i] += won; t[i + 1] += 1
                    if early is not None:
                        i = 8 if (name in early or face in early) else 10
                        t[i] += won; t[i + 1] += 1
    rows = []
    for name, per in tally.items():
        n_seen = sum(t[1] for t in per.values())
        if n_seen < min_games:
            continue
        def lift(a, b, se=False):
            num = den = var = 0.0
            used = 0  # games with the card, from decks that also have games without it: the only ones the lift rests on
            for t in per.values():
                if t[a + 1] and t[b + 1]:
                    used += t[a + 1]
                    w = min(t[a + 1], t[b + 1])
                    p, q = t[a] / t[a + 1], t[b] / t[b + 1]
                    num += w * (p - q)
                    den += w
                    # binomial variance of each side's win rate; a win rate of 0 or 1 counts as 25% so it isn't treated as certain
                    var += w * w * ((p * (1 - p) or 0.1875) / t[a + 1] + (q * (1 - q) or 0.1875) / t[b + 1])
            n = int(sum(t[a + 1] for t in per.values()))
            if se:
                return (num / den if den else None), n, (var ** 0.5 / den if den else None), used
            return (num / den if den else None), n
        seen_lift, _ = lift(0, 2)
        open_lift, n_open = lift(4, 6)
        early_lift, n_early, early_se, early_used = lift(8, 10, se=True)
        rows.append({"card": name, "decks": len(per), "seen": n_seen, "seen_lift": seen_lift, "open": n_open, "open_lift": open_lift,
                     "early": n_early, "early_lift": early_lift, "early_se": early_se,
                     "early_used": early_used})
    return rows


LADDER_BANDS = [(0, 15), (15, 20), (20, 25), (25, 30), (30, 40), (40, 101)]
LADDER_MIN_GAMES = 10  # decks with fewer games aren't placed on the ladder yet
LOW_BAND_MIN = 4  # fewer decks than this under 20% (all kinds together): the low end of the ladder is thin


def kind(d: dict) -> str:
    if d.get("explore"):
        return "explore"
    if d.get("human"):
        return "people's"
    if d.get("previous"):
        return "ours (previous)"
    return "ours" if d.get("ours") else "precons"


def ladder_counts(decks: dict[str, dict], r: dict[str, dict]) -> tuple[list[str], dict[str, Counter]]:
    """The ladder's band names, and per kind of deck how many decks sit in each band (by index)."""
    names = [f"<{LADDER_BANDS[0][1]}%"] + [f"{a}–{b}%" for a, b in LADDER_BANDS[1:-1]] + [f"{LADDER_BANDS[-1][0]}%+"]
    counts = defaultdict(Counter)
    for k, v in r.items():
        if k not in decks or v["games"] < LADDER_MIN_GAMES:
            continue
        wr = 100 * v["wins"] / v["games"]
        band = next(i for i, (a, b) in enumerate(LADDER_BANDS) if a <= wr < b)
        counts[kind(decks[k])][band] += 1
    return names, counts


def ladder(gs: list[dict], decks: dict[str, dict], r: dict[str, dict]) -> tuple[list[str], bool]:
    """The power ladder: how many decks of each kind sit in each win-rate band, so the field spans weak to strong
    (Dec 23: we want decks of varying power, like a precon that keeps winning ~18%). Returns the lines and
    whether the low bands are thin."""
    names, counts = ladder_counts(decks, r)
    low = sum(c[0] + c[1] for c in counts.values())
    thin = low < LOW_BAND_MIN
    lines = ["## Power ladder", "",
             f"Decks with {LADDER_MIN_GAMES}+ games in each win-rate band (a fair share is 25%), every game counted.", "",
             "| Kind | " + " | ".join(names) + " |", "|---" * (len(names) + 1) + "|"]
    for k in sorted(counts):
        lines.append(f"| {k} | " + " | ".join(str(counts[k][i] or "") for i in range(len(names))) + " |")
    if thin:
        lines += ["", f"Low bands thin: {low} deck(s) under 20%."]
    return lines, thin


def report(mc: bool = True) -> str:
    gs = games(mc)  # seeded-hand games count towards ratings too; card stats below leave them out
    decks = {d["id"]: d for d in pool()}
    r = ratings(gs, {k: d["tags"] for k, d in decks.items()})
    rows = sorted(r.items(), key=lambda kv: -kv[1]["rating"])
    played_by = "Forge's strong AI (-mc max)" if mc else "Forge's default AI"
    pct = lambda w, n: f"{100 * w / n:.0f}%" if n else "-"
    star = strength.north_star(gs, decks) if mc else None
    by_day = daily.rows(gs, decks, star) if star else []
    lines = [f"# Simulated games: ratings ({len(gs)} games with {played_by}, updated {time.strftime('%Y-%m-%d %H:%M')})", "",
             "Glicko ratings: ± is two standard deviations of uncertainty (it narrows as a deck plays). A 4-player win "
             "counts as beating each other player; a fair share of wins in a 4-player pod is 25%. A round is one turn for "
             "every player. New decks start from a prior (the build they replace, or similar decks), shown under Prior.",
             "", *([*strength.section(star), *strength.asked_section(star["asked"]), "", *daily.section(by_day), "", "## Ratings", ""] if star else []), "| Deck | Style | Bracket | Rating | Games | Win % | Median winning round | Draws | Prior |",
             "|---|---|---|---|---|---|---|---|---|"]
    for k, v in rows:
        d = decks.get(k, {})
        t = d.get("tags", {})
        wr = sorted(v["win_rounds"])
        med = wr[len(wr) // 2] if wr else "-"
        name = f"**{d['label']}**" if d.get("ours") else d.get("label", k)
        lines.append(f"| {name} `{k}` | {t.get('style', '?')} | {t.get('bracket', '?')} | {v['rating']:.0f} ± {2 * v['rd']:.0f} | "
                     f"{v['games']} | {pct(v['wins'], v['games'])} | {med} | {v['draws']} | {v['prior']} ({v['prior_from']}) |")
    # what an upgrade adds: its rating next to its base deck's (they never share a pod, so it's against the same field)
    by_source = {d["source"]: k for k, d in decks.items() if not d.get("previous")}
    lift = []
    for k, d in decks.items():
        base = by_source.get(f"build:{d['parent']}") if d.get("parent") and not d.get("previous") else None
        if base and k in r and base in r:
            lift.append((r[k]["rating"] - r[base]["rating"], k, base))
    if lift:
        lines += ["", "## Upgrades against their base", "",
                  "Each upgrade's rating minus its free base deck's. Both play the same field, so this is what the bought "
                  "cards add. Read it against the ± in the ratings table: a gap smaller than both uncertainties is noise.", "",
                  "| Upgrade | Base | Upgrade rating | Base rating | Lift |", "|---|---|---|---|---|"]
        for gap, k, base in sorted(lift, reverse=True):
            u, b = r[k], r[base]
            lines.append(f"| {decks[k]['label']} | {decks[base]['label']} | {u['rating']:.0f} ± {2 * u['rd']:.0f} ({u['games']}) | "
                         f"{b['rating']:.0f} ± {2 * b['rd']:.0f} ({b['games']}) | {gap:+.0f} |")
    lines += [""] + ladder(gs, decks, r)[0]
    try:  # new commanders on trial: what was tried, retired and studied
        import explore
        if sec := explore.section(r):
            lines += [""] + sec
    except Exception as e:  # noqa: BLE001  (the explore table must never cost the report)
        print(f"report: explore section skipped ({e})", file=sys.stderr)
    # our builds against each playstyle
    styles = sorted({d["tags"]["style"] for d in decks.values()})
    vs = defaultdict(lambda: [0, 0])
    for g in gs:
        if g["winner"] < 0:
            continue
        for i, s in enumerate(g["seats"]):
            if not decks.get(s, {}).get("ours"):
                continue
            for o in {decks[x]["tags"]["style"] for x in g["seats"] if x != s and x in decks}:
                vs[(s, o)][0] += int(g["winner"] == i)
                vs[(s, o)][1] += 1
    ours = [k for k, _ in rows if decks.get(k, {}).get("ours")]
    if ours:
        lines += ["", "## Our builds against each playstyle", "",
                  "Win % in games with at least one deck of that style at the table (games in brackets).", "",
                  "| Our build | " + " | ".join(styles) + " |", "|---" * (len(styles) + 1) + "|"]
        for k in ours:
            cells = [f"{pct(*vs[(k, st)])} ({vs[(k, st)][1]})" if vs[(k, st)][1] else "-" for st in styles]
            lines.append(f"| {decks[k]['label']} | " + " | ".join(cells) + " |")
    pairs = defaultdict(lambda: [0, 0, 0])  # (a, b) with a shared commander -> [games together, a wins, b wins]
    for g in gs:
        for i, a in enumerate(g["seats"]):
            for j, b in enumerate(g["seats"]):
                if a < b and a in decks and b in decks and set(decks[a]["commanders"]) & set(decks[b]["commanders"]):
                    t = pairs[(a, b)]
                    t[0] += 1
                    t[1] += int(g["winner"] == i)
                    t[2] += int(g["winner"] == j)
    if pairs:
        lines += ["", "## Same commander, head to head", "",
                  "Games where both decks sat at the same table, from before same-commander pods were dropped (a half-mirror "
                  "match says little). The other two seats are other decks, so it's common that neither won.", "", "| Deck | Deck | Games together | Wins | Wins |", "|---|---|---|---|---|"]
        for (a, b), (n, wa, wb) in sorted(pairs.items(), key=lambda kv: -kv[1][0]):
            lines.append(f"| {decks[a]['label']} | {decks[b]['label']} | {n} | {wa} | {wb} |")
    sc = seat_counts(gs)
    if sc:
        lines += ["", "## Play order", "",
                  "Games each deck played from each position in the turn order (1st goes first). Only games since the seat "
                  "order became the play order count; before that, Forge flipped for who went first. A fair share is 25% each.",
                  "", "| Deck | 1st | 2nd | 3rd | 4th | 1st share |", "|---|---|---|---|---|---|"]
        for k, c in sorted(sc.items(), key=lambda kv: (-sum(kv[1].values()), kv[0])):
            lines.append(f"| {decks.get(k, {}).get('label', k)} `{k}` | {' | '.join(str(c[i]) for i in range(4))} | {pct(c[0], sum(c.values()))} |")
    cards = card_rows(gs, decks)  # seeded games too; card_rows leaves the seeded seat out of the opening-hand column
    if cards:
        fmt = lambda x: "-" if x is None else f"{100 * x:+.0f}"
        best = sorted([c for c in cards if c["seen_lift"] is not None], key=lambda c: -c["seen_lift"])
        lines += ["", "## Cards", "",
                  "Win-rate lift in points: the deck's win rate when it saw the card minus when it didn't, averaged over the "
                  "decks that run it (ours, the precons and people's decks alike). Seen: it reached hand, stack or battlefield at any "
                  "point, which favours cards that come up in long games. By round 4: seen before its owner's 5th turn, which "
                  "mostly doesn't (only a deck knocked out before then misses some) and has about three times the opening hand's "
                  "sample (recorded from Dec 23). Opening hand: the hand kept after mulligans. Every game counts: explore builds and "
                  "seeded games too (a seeded hand counts as drawn). "
                  "Cards seen in 30+ games only; "
                  "treat small samples as noise (with 40 games, about ±7 points).", "",
                  "| Card | Decks | Games seen | Seen lift | By round 4 | Round-4 lift | Opening hand | Opening-hand lift |",
                  "|---|---|---|---|---|---|---|---|"]
        for c in best[:15] + ([{"card": "…"}] if len(best) > 30 else []) + best[-15:] if len(best) > 30 else best:
            if c["card"] == "…":
                lines.append("| … | | | | | | | |")
                continue
            lines.append(f"| {c['card']} | {c['decks']} | {c['seen']} | {fmt(c['seen_lift'])} | {c['early']} | {fmt(c['early_lift'])} "
                         f"| {c['open']} | {fmt(c['open_lift'])} |")
        early, med = card_ranking(cards)
        if len(early) >= 10:
            vs = lambda x: f"{100 * (x - med):+.1f}"
            lines += ["", f"### Ranked by round-4 lift (cards seen by round 4 in {RANKINGS_CARD_MIN_EARLY}+ games)", "",
                      "The ranking the power-rankings page uses. Round-4 lift against the median card's "
                      f"({100 * med:+.1f}), ± one standard error. Seen lift leans towards long games, which a deck that "
                      "lasts wins, so it is shown only for comparison.", "",
                      "| Card | Decks | By round 4 | Round-4 lift vs median | ± | Seen lift |", "|---|---|---|---|---|---|"]
            for c in early[:15] + early[-15:] if len(early) > 30 else early:
                se = f"{100 * c['early_se']:.1f}" if c.get("early_se") is not None else "-"
                lines.append(f"| {c['card']} | {c['decks']} | {c['early_used']} | {vs(c['early_lift'])} | {se} | {fmt(c['seen_lift'])} |")
        else:
            lines += ["", f"### Ranked by round-4 lift: only {len(early)} cards have {RANKINGS_CARD_MIN_EARLY}+ round-4 games so far, "
                      "too few to rank (round-4 sightings are recorded from Dec 23)."]
    if mc:
        try:  # the page's data must never cost us the report
            rankings(gs, decks, r, cards, star=star, by_day=by_day)
        except Exception as e:
            print(f"sim: could not write rankings.json: {e}", file=sys.stderr)
    recent = gs[-5:]
    if recent:
        lines += ["", "## Latest games (`python3 pipeline/sim.py show <id>`)", ""]
        for g in recent:
            who = g["seats"][g["winner"]] if g["winner"] >= 0 else "draw"
            lines.append(f"- `{g['id']}`: {', '.join(g['seats'])} -> **{who}** in round {g.get('rounds') or rounds(g)}")
    text = "\n".join(lines) + "\n"
    SIMS.mkdir(parents=True, exist_ok=True)
    (SIMS / ("latest.md" if mc else "latest-default-ai.md")).write_text(text)
    print(text)
    return text


RANKINGS = SIMS / "rankings.json"  # for the power-rankings page: decks by rating, cards by lift, the ladder
RANKINGS_MIN_GAMES = 5
RANKINGS_CARDS = 300
# Cards are ranked by round-4 lift, not seen lift: a 4-player loser is knocked out and stops drawing, so "seen" mostly means
# "the deck lasted", and nearly every card came out positive (median +8). By round 4 almost every deck is alive, so having the
# card then doesn't depend on how the game ended. Shown against the median card's round-4 lift, as 17lands grades on a curve,
# and only with 300+ round-4 games (about ±4 points of noise). The owner, Dec 29.
RANKINGS_CARD_MIN_EARLY = 300


def card_ranking(cards: list[dict], min_early: int = RANKINGS_CARD_MIN_EARLY) -> tuple[list[dict], float | None]:
    """Cards with min_early+ round-4 games, best round-4 lift first, and the median round-4 lift of every card that has one
    (the baseline the ranking is read against)."""
    lifts = sorted(c["early_lift"] for c in cards if c.get("early_lift") is not None)
    med = (lifts[len(lifts) // 2] if len(lifts) % 2 else (lifts[len(lifts) // 2 - 1] + lifts[len(lifts) // 2]) / 2) if lifts else None
    # gated on early_used, not early: a deck that always (or never) has the card by round 4 adds games but no evidence
    ranked = sorted([c for c in cards if c.get("early_lift") is not None and c.get("early_used", 0) >= min_early], key=lambda c: -c["early_lift"])
    return ranked, med
RANKING_KINDS = {"ours": "ours", "ours (previous)": "previous", "precons": "precon", "explore": "explore", "people's": "people"}


def rankings(gs: list[dict], decks: dict[str, dict], r: dict[str, dict], cards: list[dict], out: Path = RANKINGS,
             star: dict | None = None, by_day: list[dict] | None = None) -> dict:
    """The power rankings as compact JSON, from the same ratings, card rows and ladder the report shows. A deck's delta
    is its rating now minus before the last 24 hours of games (from its prior if it's newer than that). "north_star" is the
    count of commanders proven at precon level, with a row per commander (strength.north_star). "days" is the hit rate and Claude
    use, day by day (days.table)."""
    star = star or strength.north_star(gs, decks)
    last = max((g["at"] for g in gs), default=None)
    if last:
        cut = (datetime.fromisoformat(last) - timedelta(hours=24)).isoformat(timespec="seconds")
        before = ratings([g for g in gs if g["at"] <= cut], {k: d["tags"] for k, d in decks.items()})
    else:
        before = {}
    rows = []
    for k, v in sorted(r.items(), key=lambda kv: -kv[1]["rating"]):
        d = decks.get(k)
        if not d and "--finish@" in k and (f := SIMS / "decks" / f"{k}.dck").exists():  # an older version of one of our builds
            d = _previous(f, "build:" + k.split("@")[0])
            d["tags"] = tags(d)
        elif not d and (same := next((x for x in decks.values() if x["id"].split("@")[0] == k.split("@")[0]), None)):
            # an older version whose list wasn't kept: named after the current build of the same commander file
            d = {**same, "label": same["label"].replace("(our build)", "(our previous build)"), "previous": True}
        if not d or v["games"] < RANKINGS_MIN_GAMES:
            continue
        old = before[k]["rating"] if k in before else v["prior"]
        ci = d["tags"]["ci"]
        rows.append({"id": k, "name": d["label"], "commander": " + ".join(d["commanders"]), "colors": "" if ci == "C" else ci,
                     "kind": RANKING_KINDS[kind(d)], "control": bool(d.get("control")), "stage": d.get("explore") or "", "rating": round(v["rating"]),
                     "rd": round(v["rd"]), "games": v["games"], "wins": v["wins"],
                     "winpct": round(100 * v["wins"] / v["games"], 1), "delta": round(v["rating"] - old)})
    pts = lambda x: None if x is None else round(100 * x, 1)
    best, med = card_ranking(cards)
    best = best[:RANKINGS_CARDS]
    rel = lambda x: None if x is None or med is None else round(100 * (x - med), 1)
    names, counts = ladder_counts(decks, r)
    data = {"at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "games": len(gs), "decks": rows,
            "north_star": star, "days": by_day or daily.rows(gs, decks, star),
            "card_median": pts(med), "card_min_early": RANKINGS_CARD_MIN_EARLY,
            "cards": [{"name": c["card"], "decks": c["decks"], "seen": c["seen"], "lift": pts(c["seen_lift"]),
                       "r4": rel(c["early_lift"]), "r4se": pts(c.get("early_se")), "r4n": c["early_used"],
                       "r4lift": pts(c["early_lift"]), "openlift": pts(c["open_lift"])} for c in best],
            "bands": [{"label": n, **{v: counts[k][i] for k, v in RANKING_KINDS.items()}} for i, n in enumerate(names)]}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")
    return data


def show(gid: str):
    # Also the A/B tests (ab.py) and the playstyle tests (stylelab.py)
    tests = [json.loads(l) for f in [*(SIMS / "ab").glob("*/games.jsonl"), *SIMS.glob("playstyles/games.jsonl")] for l in f.read_text().splitlines()]
    g = next((x for x in games() + tests if x["id"] == gid), None)
    if not g:
        raise SystemExit(f"No game {gid}")
    if not (ROOT / g["log"]).exists():
        raise SystemExit(f"Game {gid}'s log was pruned (only ~1% of old games keep theirs). Result: "
                         f"{g['seats'][g['winner']] if g['winner'] >= 0 else 'draw'} won in round {g.get('rounds') or rounds(g)}.")
    L = gzip.open(ROOT / g["log"], "rt", encoding="utf-8", errors="ignore").read().splitlines()
    seat = {f"P{i}": s for i, s in enumerate(g["seats"])}
    starts, acts, cur = {}, defaultdict(list), None
    for l in L:
        m = re.match(r"T(\d+) START (P\d)-\S+ \| lands (\d+) \| hand: (.*)$", l)
        if m:
            starts[int(m.group(1))] = (m.group(2), int(m.group(3)), m.group(4))
        if not l.startswith("LOG "):
            continue
        l = l[4:]
        m = re.match(r"Turn: Turn (\d+)", l)
        if m:
            cur = int(m.group(1))
            continue
        m = re.match(r"Add To Stack: (P\d)\S* cast (.+?)(?: targeting.*)?$", l)
        if m and cur:
            acts[cur].append(("cast", m.group(1), re.sub(r" \(\d+\)", "", m.group(2))))
        m = re.match(r"Damage: (.+?) \(\d+\) deals (\d+) combat damage to (P\d)", l)
        if m and cur:
            acts[cur].append(("hit", m.group(3), f"{m.group(1)} {m.group(2)}"))
    print(f"Game {gid} (seed {g['seed']}, {'strong' if g.get('mc') else 'default'} AI)")
    for p, s in seat.items():
        print(f"  {p}: {s}")
    for t in sorted(starts):
        p, lands, hand = starts[t]
        casts = [x[2] for x in acts[t] if x[0] == "cast" and x[1] == p]
        hits = defaultdict(list)
        for x in acts[t]:
            if x[0] == "hit":
                hits[x[1]].append(x[2])
        line = f"R{(t - 1) // len(seat) + 1:<2} {p} {lands:>2} lands  {', '.join(casts) or '-'}"
        if hits:
            line += "   attacks " + "; ".join(f"{k}: {', '.join(v)}" for k, v in hits.items())
        print(line)
        print(f"          hand: {hand}")
    who = g["seats"][g["winner"]] if g["winner"] >= 0 else "draw"
    print(f"Winner: {who} in round {g.get('rounds') or rounds(g)}")


def kept(gid: str, share: float) -> bool:
    """The same ~share of games is kept every time prune runs: chosen by a hash of the game id, not at random."""
    return int(hashlib.sha1(gid.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF < share


def prune(keep_days: int, share: float, dry: bool = False):
    """Old logs thin to a sample: every game's result stays in games.jsonl; its log stays for keep_days, then only for
    ~share of games (and any game a daily note cites). Note: git history still holds pruned logs."""
    cutoff = time.strftime("%Y%m%d", time.gmtime(time.time() - keep_days * 86400))
    cited = set()
    for note in (SIMS / "notes").glob("*.md") if (SIMS / "notes").exists() else []:
        cited |= set(re.findall(r"\d{8}-\d{4,6}-\d+-\d{3}", note.read_text()))
    gone = 0
    for run_dir in sorted(LOGS.glob("*")) if LOGS.exists() else []:
        if run_dir.name[:8] >= cutoff:
            continue
        for f in run_dir.glob("*.log.gz"):
            gid = f.name[:-len(".log.gz")]
            if gid in cited or kept(gid, share):
                continue
            gone += 1
            if not dry:
                f.unlink()
        if not dry and not any(run_dir.iterdir()):
            run_dir.rmdir()
    print(f"{'Would remove' if dry else 'Removed'} {gone} logs older than {keep_days} days (kept ~{share:.0%} and cited games)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("setup")
    sub.add_parser("pool")
    r = sub.add_parser("run")
    r.add_argument("--games", type=int, default=100)
    r.add_argument("--parallel", type=int, default=default_parallel())
    r.add_argument("--mc", action="store_true", help="Forge's stronger AI (desktop strength); several times slower")
    r.add_argument("--focus", help="put this deck (part of its id) in every pod; with several (comma-separated), the one with the fewest games goes first")
    r.add_argument("--min-precons", type=int, default=1, help="at least this many precons in each pod")
    r.add_argument("--pod-size", type=int, default=4)
    r.add_argument("--hours", type=float, help="stop starting new games after this long")
    r.add_argument("--timeout", type=int, default=900, help="seconds before a game is called a draw")
    r.add_argument("--seeded", type=float, default=0.0, help="share of games where one seat's opening hand is set to test a link")
    pf = sub.add_parser("pick-field", help="choose the Forge precons in the field")
    pf.add_argument("--since", type=int, default=2022)
    pf.add_argument("--count", type=int, default=None, help="default: enough for 24 precons with those in data/precons")
    pf.add_argument("--years", help="e.g. 2023-2024: only precons from these years (with --add, for weaker decks)")
    pf.add_argument("--add", type=int, help="keep the field and add this many precons (use with --years)")
    pf.add_argument("--drawn", action="store_true", help="with --add: in a fixed shuffled order, not by style and colour")
    rp = sub.add_parser("report")
    rp.add_argument("--default-ai", action="store_true", help="rate the games played with Forge's default AI instead")
    rk = sub.add_parser("rankings", help="write the power rankings as JSON (report also writes them)")
    rk.add_argument("--out", type=Path, default=RANKINGS)
    s = sub.add_parser("show")
    s.add_argument("game")
    pr = sub.add_parser("prune")
    pr.add_argument("--keep-days", type=int, default=14)
    pr.add_argument("--share", type=float, default=0.01)
    pr.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    if a.cmd == "setup":
        setup()
    elif a.cmd == "pool":
        for d in pool():
            flag = f"  MISSING in Forge: {', '.join(d['missing'])}" if d["missing"] else ""
            t = d["tags"]
            print(f"{d['id']:<50} {d['size']:>3}  {t['style']:<12} B{t['bracket']:<3} {t['ci']:<6} {d['label']}{flag}")
    elif a.cmd == "run":
        run(a.games, a.parallel, a.mc, a.focus, a.pod_size, a.hours, a.timeout, a.seeded, a.min_precons)
    elif a.cmd == "report":
        report(not a.default_ai)
    elif a.cmd == "rankings":
        gs = games(True)
        decks = {d["id"]: d for d in pool()}
        r = ratings(gs, {k: d["tags"] for k, d in decks.items()})
        data = rankings(gs, decks, r, card_rows(gs, decks), a.out)
        print(f"{a.out}: {len(data['decks'])} decks, {len(data['cards'])} cards, {data['games']} games")
    elif a.cmd == "pick-field":
        years = tuple(int(x) for x in a.years.split("-")) if a.years else None
        if years and len(years) == 1:
            years = (years[0], years[0])
        if a.add and not years:
            raise SystemExit("--add goes with --years (e.g. --years 2023-2024 --add 4)")
        pick_field(a.since, a.count, years, a.add, a.drawn)
    elif a.cmd == "prune":
        prune(a.keep_days, a.share, a.dry_run)
    elif a.cmd == "show":
        show(a.game)


if __name__ == "__main__":
    main()
