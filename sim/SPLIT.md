# Three ways to build: what we test, and when it stops

Written down on Dec 25, 2026, before the first of these decks was built or played. Don't change the rules below once games have been
played. If one of them has to change, say so here with the date and the reason.

## The question

Our new decks lose to precons more often than we want. A study of 490 games gave two readings, and the owner and the lab don't agree
on which one matters. So every new commander picked from Dec 25 to Dec 31 is built one of three ways, a third each:

| Way | The one idea | What changes (`pipeline/split.py`, `WAYS`) |
|---|---|---|
| As today | none | nothing |
| More card draw | We run out of cards, not mana (the owner) | 4 more card draw, first the kind that stays in play or sits on a creature; 3 fewer ramp cards, and ramp past the first 10 costs score; a lower curve; three lessons that say so |
| Big creatures | A big creature drawn early won more games than anything else we play | about 7 creatures at 5+ mana that can win a fight; room for them on the curve; fewer cards that do nothing without a creature; two lessons that say so, and without the one that allows at most 8 cards at 5+ mana |

These are guidelines, not caps: a plan can set a lesson aside, and a card that is worth more than its price still gets in. Three
smaller findings of the study (creatures over spells that do the same job, cheap creatures that reward attacking, damage to each
opponent) are in neither new way, so each of them stays one clear idea.

Everything else is the same for all three: the precons' limits, no Game Changers, the combo check, the games, and what counts towards
the north star. All three get a fresh game plan and fresh card ratings, also for the few commanders that have a saved plan, so "as
today" means today's builder and lessons. The plain control decks don't change. The blind predictions see only a list's cards, never its way.

## Who gets which

A fixed rule (`split.assign`): the way that so far has the fewest commanders like this one, counted over its colours, the number of its
colours, its playstyle, the day, and all of them. It knows nothing about strength. A commander keeps its way when its deck is rebuilt
or a failed build is tried again. Decks built on Dec 25 before this change have no way and aren't compared.

## What is compared

- **The unit is the deck, not the game.** Each deck is one number: its share of wins over its first 15 games (every list gets those,
  however well it does; a draw is not a win). More games of a strong deck don't weigh more.
- **Which decks:** those built one of the three ways, with 15 games played before Dec 31 (UTC), that Forge can play and that hold no
  two-card combo. The rest are listed by way and reason, failed builds too. If one way loses many more decks than the others, say so
  with the result.
- **Two comparisons:** more card draw against today, and big creatures against today, as a difference in average win share with a 97.5%
  interval (Welch; 5% for the two together).
- **What we say:** a way wins more if its whole interval is above zero, less if it is all below. Otherwise we can't tell them apart, and
  the interval says how big a gap may still be there. A way with fewer than 20 decks gets no verdict.
- **What it can see:** with about 85 decks each, a gap of 6 to 7 points of win rate shows 4 times in 5. A gap of 3 mostly doesn't.
- **First, whether it was a test at all:** the report shows what the lists of each way hold. If the draw decks don't hold more draw and
  less ramp than today's (medians of the decks that count), or the big ones no more big creatures, there is no verdict on that way.

Also reported, but not decisive: how many of each way reach the bar (90% sure of being at the middle precon or above; this line needs
Forge and the card data, the rest doesn't), and card draw against big creatures.

## When it stops

- **Dec 28:** one first look, `python3 pipeline/split.py score --interim`. It decides nothing: no way is stopped, dropped or favoured on it.
- **Dec 31:** `python3 pipeline/split.py score`. That is the end, whatever it says. No more decks are added to make a close result clear.
- Nobody compares the ways in between. `python3 pipeline/split.py status` shows counts and what the lists hold, not how they do.
- From Jan 1 on new decks are built as today, until the owner has decided. Nothing here becomes a standing lesson or a setting by itself.
