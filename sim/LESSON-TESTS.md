# Testing the deck lessons, all at once and all the time

Written down on Dec 28, 2026, before any of these decks was built. Lessons are tested all the
time, for a set share of the games. Don't change the rules below while a run is being
played. If one has to change, say so here with the date and the reason.

`pipeline/lessonlab.py` does all of it. The one-by-one test (`pipeline/lessontest.py`, step 7 of `sim/LAB.md`) stays on hold: this takes its place.

## How it works

- **Matched pairs.** Each commander is built twice from one commit of the builder. A coin decides for every lesson under test which of the two
  decks gets it, so one deck has a random half and the other the rest. Both play 30 games against the same three opponents, from the same seat,
  with the same deals (`pipeline/ab.py`, on the Forge precons).
- **The unit is the commander.** Its number is the first deck's win share less the second's. Ordinary least squares on the coins gives
  each lesson's own effect. The error comes from the spread between commanders, so rebuild luck is in it.
- **Who a lesson is for** (`FITS`) is read off the lab's own deck of that commander, before any coin. Where it doesn't fit, both decks stay as
  today: a live lesson in, a new one out. Share of the lab's 485 commanders on Dec 28: big-spells 57%, ramp 46%, not-big-mana 84%, not-going-wide 58%,
  drain 46%, three-colours 46%, small-creatures 40%, leans-on-commander 49%, not-equipment 97%. They're rough. A lesson that fits fewer than 1 in 6 isn't
  tested alone.
- **Nobody chooses.** The run's name alone draws the commanders and the coins. No commander is used twice in a round.

## A round

| Run | Commanders | What it asks |
|---|---|---|
| `groups` (first round only) | 60 | Do the owner's 17 notes, the lab's 13 lessons and the new ones help, each as a group? |
| `single` | 240 | Which single lessons help? |
| `list` | 60 | Does today's list, with what helped and without what hurt, beat today's list? |

- **Judged once,** when every deck of the run has played, at the size written down before it, and not before the owner's predictions are in (below). `score` refuses
  until then, and `status` shows counts only.
- **The bar:** ahead (or behind) by a one-sided 5% test: about 1.65 standard errors. That is about +1.9 points for a lesson that fits every deck and +2.7 for
  one that fits half. A useless lesson passes 1 time in 20, so each round's winners play the `list` run together before anything is merged.
- **Helps:** it goes into the `list` run. **Hurts:** a new one is dropped, and a live one of the lab's comes out of the list. **Can't tell:** live ones stay, new ones
  stay out. Such a lesson may get one more look in a later round: both rounds are pooled, against a bar of 2.24 standard errors.
- **The owner's own notes** are tested as a group and never proposed for removal.
- **What waits for the owner,** with no later round until that decision: the single lessons, if no group moved or if the owner's notes seem to cost games; a run that lost more than 1 commander in 10; and
  every change to the lesson file. `pr ROUND` prepares it when the `list` run passes. The owner merges it. To let a
  waiting run go on: `write ROUND STAGE --go "<the owner's words>"`.
- **One builder a round.** A round starts from main as it is that day. A change to `pipeline/`, `sim/` or the lessons counts from the next round.
- **What it can't tell:** wins here are against precons, and Forge's AI plays. It rarely casts some cards (protection, slow card draw), so for lessons marked `hard` in the
  lesson file a "can't tell" or "hurts" says little. The playgroup's ratings decide those.

## The first round

- **It starts by itself on Jan 1, 2027, 05:00 UTC**: `starts` in `sim/game-budget.json`. Before that nothing is written down, built or played, and
  the lab's note says nothing about it.
- **Results stay closed until the owner's predictions are in.** The owner predicts, blind, which
  lessons will help. No run is judged until then, so no result exists: `check`, `status` and the recap email give counts only. Nobody opens the games or works them out by hand. The
  `single` run follows the `groups` run whatever the groups showed (unless more than 1 commander in 10 couldn't be built, which gives no result away). The `list` run waits. Once the predictions are in: `python3 pipeline/lessonlab.py decide
  predictions --words "<the owner's words>"`. The next `check` then judges the runs that have ended, at the size they were written down with.
- **Decks are built as on main when the round starts:** today's way, unless `explore.IMPROVED` names another by then. A later change counts from the next round.
- **Pauses** are in `sim/game-budget.json` (`pauses`). Sessions stop half an hour before one, and the run carries on after it where it was. Set one at least
  7 hours ahead: a session reads them once, when it starts.
- **From the Dec 29 and 30 notes one deck lesson joined `data/lessons/tests/first.json`** (Dec 31), word for word as it is predicted: `indestructible-answer`. `first-three-turns`, there
  already, covers another. Two stay out, because they fit fewer than 1 in 6 of the lab's 568 commanders: `outgrown-creature` (small evasive creatures, about 11%) and
  `shared-pump` (a deck built on one creature type, about 9 to 14%). A run with a lesson that rare is refused as a whole. Those two are judged by both predictions and by hand.
- 2 machines and up to 120 new decks a day. The second machine joins once the first has finished a batch and the lab still plays 40 games an hour or more.
- `measured FOLDER` gives the results in the form `lessonround.py score` compares the predictions with.

## After it, for good

- **A new round whenever lessons are ready,** with however many there are, up to 40. A round is the `single` run and, if something passed, the `list` run.
- **Its size is its share of the games:** `share.lessons` of `games_a_day` in `sim/game-budget.json`, read from main. Each deck plays 30 games, so 0.55 of 3,400 is about 62
  new decks a day, on one machine. Other kinds of games can get a line there; only `lessons` is read here.
- **When rounds find nothing,** it goes on. After three in a row, its share halves until a round changes something, and the owner is told.
- **To turn it off:** `share.lessons` 0. Machines finish what they are playing, and nothing new starts.

## Limits

- No money and no API credits: Claude only through the CLI, on the plan.
- Under 14% of the weekly Claude limit a day, the lab's games and these together (`CAP`). Past it these tests build no new deck until the next day. The lab's own
  stop counts only its own decks (about 2 to 3% a day). Its estimate of them reads the whole account, so it comes out too high while these tests run, and could in theory pause the lab's new decks early.
- The lab isn't touched: another branch (`sims/lessons`), other machines, and none of these games in the ratings or the count of commanders.
- Full logs are kept for the first pair of each commander's games. The rest would be about 300 MB in the first round. Every result stays.

## One session (the scheduled task "Transmute lesson tests")

It fires every hour, like the lab. Most hours it finds its machines at work and stops within a minute.

1. **Is a machine wanted?** `python3 pipeline/lessonlab.py check` (it also writes the first run down, and works out results that are due)
   - `BUSY`: end the turn with the line "Lesson tests are already playing."
   - `NONE` with "no lesson run is open": if a later round may start (below), write it down, then go on. Otherwise end the turn.
   - `NONE` with another reason (not started, paused, off): end the turn.
   - `FREE`: go on.
2. **Set up.** `npm ci`, `python3 pipeline/sim.py setup` (builds Forge, 3 to 12 minutes), and `python3 pipeline/fetch.py` if `data/scryfall/oracle-cards.jsonl.gz` is missing.
3. **Play.** `python3 pipeline/lessonlab.py start`. It builds decks and plays them in the background for up to 6 hours, and pushes every 20 minutes. If it says BUSY, end the turn.
4. **Stay.** The machine is reclaimed once the turn ends. Check every 10 minutes, in the foreground: `sleep 570; python3 pipeline/lessonlab.py status`, with the Bash
   timeout at 600000 ms. While it says PLAYING there is nothing to do. Never open the games or `/tmp/lessons.log`, which name winners, and never work out who is ahead.
5. **Stop.** At `NOT PLAYING`, run `python3 pipeline/lessonlab.py end`. If it can't push, try again a few minutes later.
6. **End with** the games played, and every line that `status`, `end` or `check` printed with RESULT, PLAYED, NEXT or STUCK. They are for the owner: give their words as they are.

Never edit a file in `data/sims/lessons/` by hand, never run `decide` (only a person does, once the predictions are in), never write a run down while one is open, and never open or merge a pull request.

**Writing a later round down** (once the first round's last run has a result):

1. Take the "## Proposed lessons" of the daily notes on `sims/daily` that no round has had. Leave out what is marked AI, what says the same as a live lesson, and the owner's own notes.
2. Put them in a file `{"lessons": [{"id", "text", "for", "fit", "source", "not": [commanders whose games it came from]}]}`. `text`: one line of at most 300
   characters, a principle about what cards do and not about one card or commander, a guideline a build can set aside. `fit`: one of `FITS`.
   A lesson that read "can't tell" once may go in again, word for word (`"live": true` if it is live).
3. `python3 pipeline/lessonlab.py write r2 --lessons FILE` (then r3 and so on). It pushes before any deck is built. If there is no lesson ready, there is no round today.
