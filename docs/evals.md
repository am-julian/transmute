# The evals, one by one

Snapshot: the lab's report of December 31, 2026, 13:18 UTC (12,141 games with Forge's strong AI, played since December 22). The lab was still playing, so later counts will differ a little. Ranges are 95% unless noted. A fair share of wins in a four-player game is 25%.

## 1. Are the decks as good as a precon?

- **Method:** each deck plays four-player games with at least one precon at the table. All games are fitted together, with who sat at the table taken into account ([pipeline/strength.py](../pipeline/strength.py)). A commander counts when its best list has a 90% chance or better of being at least as strong as the middle one of 50 precons. That set of 50 is frozen. Lists stay within the precons' own limits: no Game Changers, no two-card combos.
- **Result:** 205 of 598 commanders count. Adding up every deck's own chance gives about 278. Another 72 were given up on. The other 321 are still open: 254 look weaker so far, 64 are too close to call, and 3 have barely played or are nearly there.
- **A flattering number to avoid:** of the 276 picked commanders whose testing is finished, 204 passed (74%). Strong decks finish sooner, so that share is too high as a forecast.
- **Does 90% hold up?** 208 decks reached 90%, and 93 of them played on. Judged only by those later games, about 93% were as good as the middle precon (86 to 99%, a 90% range). Below the bar the percents run a bit low: decks the lab gave 49% after 15 games were nearer 54%.
- **Limits:** some passes are luck, probably 8 to 12 of the 205. The other 115 stopped playing when they passed, so nothing checks them. Forge's AI plays every seat, and it plays some cards badly.
- **Data:** [results/commanders-2026-12-31.csv](results/commanders-2026-12-31.csv), one row per commander.

## 2. Do they beat a simple baseline?

- **Method:** for 20 commanders the lab also builds a deck of simply the most-played cards that are legal, within the same limits.
- **Result:** ours won 28.7% of their games and the plain decks 7.7%, a gap of 21 points (16 to 27). Ours were ahead for all 20 commanders. Seven of ours count, and none of the plain ones.
- **How it's worked out:** the average of each commander's own win rate, so no commander weighs more for playing more: 1,416 games for ours, 1,200 for the plain decks. The two didn't face the same opponents. The lab's model, which allows for that, agrees: +1.17 ± 0.24 in strength, where 0.2 is about 4 points of win rate.
- **Limits:** 20 commanders. It shows that planning beats popularity, not which part of the planning helps.

## 3. Is the test itself fair?

- **Method:** six decks each played against an exact copy of themselves, with the same seat, opponents and deals ([pipeline/ab.py](../pipeline/ab.py)). Any gap is noise.
- **Result:** 299 pairs. One side won 22%, the other 20%: a gap of 1.3 points. Luck alone allows ±6.5. Playing in pairs helps, since the two games of a pair correlate at 0.43.
- **Limits:** one more pair was left out because Forge failed on it. The pass mark for a deckbuilding lesson was 7 points for this reason.
- **Data:** [results/same-deck-check-2026-12-25.csv](results/same-deck-check-2026-12-25.csv).

## 4. Does the AI judge agree with a person?

- **Method:** Claude Opus reads each card and says whether it does its job in the deck, three votes a card. I labelled 50 cards without seeing its answers (December 22).
- **Result:** I was unsure on 6. On the other 44 we agreed on 38 (86%, Wilson range 73 to 94%). It was too strict 4 times and too lenient twice.
- **How steady it is:** three repeat runs of the same setup over ten decks gave 53, 56 and 57 misplaced cards, and 5 of 10 decks passing each time. Another setup, run twice, gave 91 and 72, so a small change in that count means nothing.
- **Limits:** one person, one set. Run it yourself: `python3 pipeline/judgecheck.py`.

## 5. Does the deck score predict wins? No.

- **Method:** the score says how close a list is to the best one the builder can make for that commander. I compared it with real results for 50 precons, 198 or 199 games each (December 28, 8,534 games).
- **Result:** the staples and mana parts together correlate at 0.08 (-0.20 to 0.35). Picking the stronger of two precons that way is right 52% of the time, a coin flip. Mana alone points the wrong way (-0.32, -0.55 to -0.04).
- **Limits:** the plan part, 70% of the score, exists for only 6 of the 50, which is too few to say anything (0.37, -0.63 to 0.91). So this is a failed check of 30% of the score and an open question on the rest.
- **On our own decks:** no link either. All 571 decks from section 8 score 96 to 100, and among them the score and the wins correlate at 0.00 (±0.08).
- **What changed:** the score came off every page. It still picks cards inside one deck. There it points the right way: for 7 commanders, the higher-scored upgrade won 27% of its games and the free deck 19%, a gap of about 2.6 standard errors.

## 6. Do people and the score agree?

- **Method:** blind rounds. The rater sees the deck and not its score, and rates the plan, the cards and how it runs (December).
- **Result:** on 12 free decks the correlation was 0.54. After changes made from those ratings it was 1.00 on 5 decks, which is fitting and not proof. On upgrades it was 0.11 and 0.09, 5 decks each: they all scored 98 to 100, so the score couldn't tell them apart.
- **Limits:** one rater, me. This is the weakest part of the evals. More raters come next.

## 7. Why do decks lose?

- **Method:** Claude read 490 games turn by turn, and a second reader checked 60 of them (December 24).
- **Result:** the readers put a third each on the deck (32%), the AI's play (32%) and luck (35%). They agreed well overall (average kappa 0.75), and on the single main cause in 62%.
- **Limits:** both readers are Claude, so they can share a blind spot. It is a judgement, not a measurement.

## 8. Can Claude tell a strong deck before it plays?

- **Method:** Claude saw each new deck's list before its first game, with no results or notes, and gave the chance that it's as strong as the middle precon ([pipeline/predict.py](../pipeline/predict.py)). The rules were written before the first rating, with December 31 as the end. 574 decks were rated and 571 had enough games to score.
- **Result, order:** the games have settled 264 of the 571, 199 strong and 65 weak. Of a strong one and a weak one, Claude had rated the strong one higher 88% of the time (83 to 92%). A coin flip gets 50%.
- **Result, percentages:** too high. Claude said 69% on average, and about 50% are there. Because of that, its chances fit a deck's games only 1.04 times as well as always saying 50% (1.01 to 1.06, a 90% range).
- **What the 50% is:** the one share that best fits the games of all 571 decks, undecided ones included. It isn't the share of settled decks that passed (199 of 264, or 75%), because most of the undecided ones look weaker so far. Averaging the chances in the data file gives 47%, because each of those starts from the lab's own guess of 43% for a new deck.
- **What it's good for:** spotting weak decks early. Of the 50 rated under 50%, only 2 have passed. It can't pass a deck without games.
- **Why 264 here and 277 in section 1:** section 1 counts commanders, 205 that passed and 72 given up on. Of those 277, 11 have no rating from before their first game. Ghalta passed with a different list from the one Claude rated. Skullbriar was given up on because it reached the lab's limit of 400 games undecided, at 71%.
- **Limits:** it may know which commanders are good and not be judging the list. A fairer test has it pick between two drafts for the same commander.
- **Data:** [results/predictions-2026-12-31.csv](results/predictions-2026-12-31.csv), one row per deck.

## 9. Does building differently win more? No clear winner.

- **Method:** every new commander from December 25 was built one of three ways, by a fixed rule that never looks at strength. [sim/SPLIT.md](../sim/SPLIT.md) was written first, with December 31 as the end. Each deck counts its first 15 games.

| Way | Decks | Games won | Against today (97.5% range) |
|---|---|---|---|
| As today | 181 | 25.1% | |
| More card draw, less ramp | 180 | 24.3% | -0.8 points (-4.6 to +3.1) |
| Bigger creatures | 181 | 26.3% | +1.2 points (-2.5 to +5.0) |

- **Limits:** a real gap under about 5 points could be missed. The bigger-creature decks got 5 big creatures where the plan was 7, so that test was milder than planned. Forge's AI plays card draw badly, so more draw may do more for people than it did here.
- **Changes from the plan:** 542 decks counted where about 255 were expected, because 300 extra commanders joined on December 26. 32 decks built on the last day had too few games and were left out.

## Next: which lessons help?

From January 2027, each commander is built twice from opposite random halves of the lesson list ([sim/LESSON-TESTS.md](../sim/LESSON-TESTS.md)). Claude and I each predicted, blind, how likely 7 of the lessons are to win more games. We ranked them alike, but I averaged 73% and Claude 21%. No game has tested one yet, so nobody is ahead.

## Rules I hold the lab to

1. The test, its size and its pass mark are written down before the first game.
2. A result is read once, at that size. No extra games to make a close call clear.
3. The deck or the commander is the unit, not the game.
4. A fixed rule picks what gets tested, never how strong it looks.
5. A miss is reported next to the wins.
