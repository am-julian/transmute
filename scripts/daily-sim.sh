#!/usr/bin/env bash
# The daily simulated-games batch: builds Forge if needed, plays mixed 4-player pods with Forge's strong AI,
# logs every game under data/sims/, and writes the ratings to data/sims/latest.md.
#   Plays for SIM_HOURS (default 7) hours, or until SIM_GAMES games today (default: no cap), SIM_PARALLEL games at once
#   (default: CPUs), SIM_SEEDED (default 0) share of games that test a card link with a seeded opening hand: off while the
#   games go to proving commanders at precon level (pipeline/strength.py), since a chosen hand says less about the deck.
#   SIM_CHUNK (default 20) games per sim.py run: after each, data/sims is committed and pushed to SIM_PUSH_BRANCH
#   (default: sims/daily when that branch is checked out; set it empty to not push).
#   Explore (pipeline/explore.py): beside each chunk of games, one new commander is built, up to SIM_EXPLORE a day (default
#   40; 0 turns it off; explore.PUSH names a day with more of both). It plays from the next chunk on (pipeline/pods.py picks who plays). After each chunk the weak new
#   ones are studied (a Claude call each, at most 4 a day) and the Explore section of today's note is rewritten.
#   From Jan 1, 2027 (pipeline/budget.py) sim/game-budget.json says how many new commanders a day in place of the 40, and some chunks are playstyle
#   tests (pipeline/stylelab.py, sim/PLAYSTYLES.md), whose decks are built beside the games too. Until then neither changes anything.
# Resumable: games already played today count towards SIM_GAMES, so after a restart run this script again
# (the hours limit restarts with it). Explore counts the day's builds, so a restart doesn't add any.
# Results are written as each game ends, so a restart loses only games in progress
# and whatever wasn't pushed yet.
set -euo pipefail
cd "$(dirname "$0")/.."
unset ANTHROPIC_API_KEY
export TRANSMUTE_USAGE=lab  # and log what they use (pipeline/usage.py): past 14% of the weekly limit in a day, no more new builds (but usage.LIFTED)
export TRANSMUTE_NO_API=1  # explore builds and studies ask Claude through the CLI (the plan), never the API (Dec 24)
[ -f data/scryfall/oracle-cards.jsonl.gz ] || python3 pipeline/fetch.py
python3 pipeline/sim.py setup

# sim.py writes "at" in local time, so count today in local time too.
played_today() {
  python3 - <<'PY'
import json, time
from pathlib import Path
today = time.strftime("%Y-%m-%d")
print(sum(1 for f in ("games.jsonl", "playstyles/games.jsonl") if (p := Path("data/sims") / f).exists()
          for l in p.open() if l.strip() and json.loads(l).get("at", "").startswith(today)))
PY
}

push() {
  [ -n "${SIM_PUSH_BRANCH:-}" ] || return 0
  if [ "$SIM_PUSH_BRANCH" = sims/daily ]; then
    python3 pipeline/shift.py sync "Sims: $(played_today) games today" && return 0  # keeps both sides' results if someone else pushed first
  else
    git add -A data/sims && git commit -q -m "Sims: $(played_today) games today" -- data/sims || true
    for i in 1 2 3 4; do git push -q origin "HEAD:$SIM_PUSH_BRANCH" && return 0; sleep $(( i * 5 )); done
  fi
  echo "daily-sim: push to $SIM_PUSH_BRANCH failed (another run pushing there?)" >&2
}

[ -z "${SIM_PUSH_BRANCH+x}" ] && [ "$(git rev-parse --abbrev-ref HEAD 2>/dev/null)" = "sims/daily" ] && SIM_PUSH_BRANCH=sims/daily
target=${SIM_GAMES:-1000000}
chunk=${SIM_CHUNK:-20}
deadline=$(( $(date +%s) + $(python3 -c "print(int(float('${SIM_HOURS:-7}') * 3600))") ))
explore=${SIM_EXPLORE:-40}

empty=0
rest=0  # turns the lab still gets, after a playstyle turn that recorded no game
while :; do
  before=$(played_today)
  left=$(( target - before ))
  [ "$left" -le 0 ] && { echo "daily-sim: $before games today, target $target reached"; break; }
  secs=$(( deadline - $(date +%s) ))
  [ "$secs" -le 60 ] && { echo "daily-sim: out of time after $before games today"; break; }
  n=$(( left < chunk ? left : chunk ))
  build="" style=""
  if [ "$explore" -gt 0 ] && [ "$secs" -gt 1800 ]; then  # not at the very end: a build can take several minutes
    nice -n 5 python3 pipeline/explore.py build --n "$explore" --now 1 & build=$!  # nice: the games come first, they have a time limit
    nice -n 5 python3 pipeline/stylelab.py build --now 1 & style=$!
  fi
  turn=lab
  if [ "$rest" -gt 0 ]; then rest=$(( rest - 1 )); else turn=$(python3 pipeline/stylelab.py turn) || turn=lab; fi
  hours=$(python3 -c "print($secs / 3600)")
  if [ "$turn" = playstyles ]; then
    python3 pipeline/stylelab.py play --games "$n" --hours "$hours" ${SIM_PARALLEL:+--parallel "$SIM_PARALLEL"} || {
      rest=5
      echo "daily-sim: no playstyle game was recorded; the lab's own games have the next $rest turns" >&2
    }
  else
    python3 pipeline/sim.py run --mc --games "$n" --hours "$hours" \
      --seeded "${SIM_SEEDED:-0}" ${SIM_PARALLEL:+--parallel "$SIM_PARALLEL"} || echo "daily-sim: a run failed" >&2
  fi
  if [ "$explore" -gt 0 ]; then
    [ -z "$build" ] || wait "$build" || echo "daily-sim: explore build failed; going on with the builds we have" >&2
    [ -z "$style" ] || wait "$style" || echo "daily-sim: playstyle build failed; going on" >&2
    python3 pipeline/explore.py settle --note >/dev/null || true  # after the build: both write explore's history
  fi
  push
  [ "$turn" = lab ] || continue  # the check below is about the lab's own games
  if [ "$(played_today)" -le "$before" ]; then
    empty=$(( empty + 1 ))
    [ "$empty" -ge 2 ] && { echo "daily-sim: two runs in a row recorded no games; stopping (see data/sims/errors.jsonl)" >&2; break; }
  else
    empty=0
  fi
done
python3 pipeline/sim.py prune
push
