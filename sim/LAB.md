# One shift of the sim lab

A scheduled Claude Code session fires every hour, reads this file and follows it, so the way the lab runs changes through pull requests. `pipeline/shift.py` does the fragile parts: claiming the results branch (`sims/daily`), starting and stopping the games, and pushing.

## 1. Is a shift playing?

`python3 pipeline/shift.py check`. **BUSY:** stop. **FREE:** go on. **HANDOVER:** set up first (step 3), then wait for the running shift to end.

## 2. Take the shift

`python3 pipeline/shift.py take` claims the next 6 hours. If it says LOST, go back to step 1.

## 3. Set up

`npm ci`, then `python3 pipeline/sim.py setup` (builds Forge, 3 to 12 minutes).

## 4. Play

`python3 pipeline/shift.py play` plays in chunks of 20 games, on every core, and pushes after each. Beside each chunk it builds a new commander, up to the day's number. The games go where they can settle most commanders (`pipeline/pods.py`, `pipeline/strength.py`). Never build, pick or judge a deck by hand.

Each push includes `data/sims/`, with a copy of every deck in `data/decks/` that has played. So run the lab in a private copy: here git ignores that folder. At the end of the copy's `.gitignore`, add the lines `# This is a private copy` (`pipeline/collection_check.py` then lets your own files into git) and `!/data/sims/`. If it is also your live site, `fly.toml` there sets `OWNER_ID`.

Check every 10 minutes with `python3 pipeline/shift.py status`, and do what it says. `python3 pipeline/shift.py feeds <folder>` writes the data for a rankings page.

**Guardrail:** the games may use at most 14% of the weekly Claude limit in a day (`pipeline/usage.py`). Past that, new builds stop until the next day and the games go on.

## 5. Once a day, while it plays

1. **Read** a few losses of new builds: `python3 pipeline/sim.py show <id>`. Was it the deck, or did Forge's AI misplay?
2. **Write** the day's note in `data/sims/notes/`: the batch, the losses read, and proposed lessons, each citing its games. Don't open the blind predictions, and don't compare the ways of building (`sim/SPLIT.md`), before their date.
3. **Recap:** `python3 pipeline/recap.py` writes a short email, with a link to your rankings page if `RANKINGS_PAGE` holds its address. It sends nothing itself.

## 6. End the shift

`python3 pipeline/lessontest.py stop`, then `python3 pipeline/shift.py end`.

## 7. Lesson tests

`python3 pipeline/lessontest.py next` says whether a test of proposed lessons is due. It writes the test down before its first game, plays it on half the cores, and checks every condition of `sim/LESSONS.md`. Never play, judge or change a test by hand. The number of tests allowed (`ALLOWED`) is a person's decision, and it is 0 while `sim/LESSON-TESTS.md` takes its place.
