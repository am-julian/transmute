# Playstyle tests: did we make it work?

Written down on Dec 28, 2026, before any of these decks was built or played. They start on Jan 1, 2027, at 05:00 UTC
(`pipeline/budget.py`). If a rule has to change after the first game, say so here with the date and the reason.

## The question

Can Transmute take a commander whose deck already works and make it work again as something else? Each one gets
three more decks: two playstyles that Claude picks and a third drawn at random. The bar isn't "the best version of this deck". It is
"we made that work". So:

- **It worked** when we are 90% sure the deck is at or above the middle precon, the same bar as for every commander (`strength.py`).
- Losing to the deck we already had is normal, and no reason to call a playstyle a failure. The report shows both numbers.
- The playstyle that was drawn at random comes first in what the owner sees: it is the one nobody would have picked.

## Which commanders, which playstyles

- **Commanders:** those whose deck counts today, the ones that lead the most decks first. Each gets its three decks once.
- **Two that Claude picks:** it ranks six of the 21 playstyles the site offers (`playstyle.CATALOG`), knowing the commander and the deck
  that works. The first two that pass the checks below are built.
- **One that is drawn:** the 21 are put in order by a hash of `playstyles-1`, the commander and the playstyle, and the first that passes
  is built. Nobody can steer it, and `python3 pipeline/stylelab.py draw "<commander>"` shows the order. Never change the set's name to get
  another draw.
- **Left out:** combo (Forge's AI hardly ever finds one, and our limits allow no two-card combos) and companions (the builder can't keep
  to a companion's condition yet).

## Is it really another deck?

1. **Before building:** the new game plan asks for certain cards. If the working deck, or another of the three, already holds half of
   them, the playstyle is out and the next one is tried.
2. **After building,** the list has to:
   - share less than a third of its nonland cards with the working deck and with each of its sisters (Dec 28). Measured on the
     lab's decks: two builds of one commander share 44% (the middle of 14 pairs, from 33 to 70%), two commanders in the same colours 15%
     (4,249 pairs), and two different commanders built on the same creature type 18%, but at most 57% (150 pairs);
   - hold 80% of the cards its own plan asks for;
   - be recognised: a fresh Claude that sees only the nonland cards, not the commander or the plan, names the playstyle first or second.
3. **One rebuild,** with what was wrong. If it still fails, the playstyle is out, with the reason and the numbers in the report. Three
   playstyles are tried for a slot; after that it stays empty.

The third may be strict for a commander whose new deck keeps its creature type (The Ur-Dragon, Edgar Markov). If more than half of the
first eight commanders' playstyles go out on that line alone, tell the owner, who sets it.

Everything else is as for any new commander: any card, the precons' limits, no Game Changers, no two-card combos. The builder is today's,
or the way that a decision of the owner's has made the builder's own by the time a commander starts (`explore.IMPROVED`). A commander's three
decks are all built the same way.

## The games

- Up to three playstyle decks and at least one precon a table, seated by `pods.py` like the lab's own: 15 games first, then the decks that
  are closest to being proven. A deck stops when it counts, when it is under 10%, or after 400 games. Three decks of one commander never
  share a table.
- They are judged together with all the lab's games, so the precons are the same yardstick.
- About a fifth of all our games, and 15 decks a day (`sim/game-budget.json`): that is 5 commanders a day.
- The decks and games live in `data/sims/playstyles/`. They are not in the count of commanders, the ratings, the rankings page or the
  site, and lesson tests don't use them.
- Claude's share: the lab's 14% a day covers these builds too. Past it no new deck of any kind is built until the next day.
- A deck that Forge fails on 6 times without finishing a game stops playing and says so in the report. A playstyle whose build fails on 3
  days, while others work, is left out. Claude being out of reach never uses one up: the slot waits for the next day.
- Everything is saved after each step, so a pause (a shift that ends) costs only the games in progress.

## What may be concluded

"This commander works as this playstyle", for each deck that counts. How often a kind of playstyle works is only a hint until about 30
decks of it are done: there are 21 of them. These results aren't blind and may be shown as they come. They say nothing about the lessons
under test: never put the two side by side.
