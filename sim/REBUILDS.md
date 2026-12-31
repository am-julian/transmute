# Rebuilding commanders we gave up on

Decided Dec 25, 2026: commanders that failed are built again as the lab learns more. Every extra try is also another chance
to pass by luck, so a commander gets one only when something about how we build has been shown to be better.

It is off until `IMPROVED` in `pipeline/explore.py` names an improvement. Adding one is a pull request that the owner approves.

## What counts as a proven improvement

1. **The three ways (Dec 31):** more card draw or big creatures counts if `split.py score` says "it wins more" against today: its whole
   97.5% interval is above zero, with 20 decks or more a way, and its lists really differ (`sim/SPLIT.md`). If both do, the one with the
   larger gap.
2. **Later:** a change that passes its own lesson test, by the bar written down before that test started (`pipeline/lessontest.py`).

A lead that isn't clear counts as nothing. If neither way clearly wins on Dec 31, `IMPROVED` stays empty and nobody is rebuilt until
a later test passes. No extra games are added to make a close result clear, and "it looked a bit better" is not a reason.

Its `from` day comes after Dec 31: while the three ways are being compared, nothing goes live.

## Who, when and how many

- **Who:** commanders the lab picked and gave up on (`strength.status`), each once per improvement. Not those that were
  already built the winning way in the comparison: for them nothing has changed. The closest to the bar go first.
- **How many:** `RETRIES`, 10 a day on top of the 40 new commanders, one after every four (from Jan 1, 2027: on top of 15, one after each; `sim/game-budget.json`). Not in their place: simulated over a week, 10 rebuilds in
  place of 10 new commanders cost the count about 24 of 370, since a new one passes more often; on top of the 40 they add a few.
- **How:** from its `from` day on, every new deck is built with it and with the improvements before it, from a fresh plan, the rebuilds
  too (a second winning way takes the place of the first). Only a commander that already got one of the three ways and has to be built again (a failed build, a combo) keeps that way.
- **What uses up a try:** a new list, also an invalid one or one with the same cards as before. A build that fails is tried again on
  another day, up to three.

## How it stays honest

- **It starts afresh** (Dec 25), from the same guess as any new commander. These commanders are among the
  most popular in Magic, so what failed is our deck, not the commander. Our lists for one commander did come out about 80% alike in
  strength, but most were built much the same way, so that can't tell the two apart.
- **Lucky passes are for later, and for all decks:** the plan is to raise the bar from 90% to 95% in a later wave (`strength.PROVEN`; not changed
  yet). Simulated, about 8% of the first tries that pass are wrong. For rebuilds it is 6 to 11% if the improvement is worth
  about 7 points of win rate, and 12 to 24% if it does nothing.
  That is why it has to be proven first.
- **The new list takes over.** The old one keeps its games in the log and no longer speaks for the commander. It stops playing, unless it
  still has games to go in its comparison with a plain deck.
- **It is shown apart.** The report says how many of the count are first tries and how many rebuilds, and marks each rebuilt commander.
- **The hit rate is about first tries only.** A rebuilt commander stays "given up" there, whatever the rebuild does.
