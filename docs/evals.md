# The evals, one by one

Snapshot: the lab's report of December 31, 2026, 00:03 UTC (11,478 games with Forge's strong AI, played since December 22). Ranges are 95% unless noted. A fair share of wins in a four-player game is 25%.

## 1. Are the decks as good as a precon?

- **Method:** each deck plays four-player games with at least one precon at the table. All games are fitted together, with who sat at the table taken into account ([pipeline/strength.py](../pipeline/strength.py)). A commander counts when its best list has a 90% chance or better of being at least as strong as the middle one of 50 precons. That set of 50 is frozen. Lists stay within the precons' own limits: no Game Changers, no two-card combos.
- **Result:** 192 of 566 commanders count. Adding up every deck's own chance gives about 261. Another 71 were given up on, 249 look weaker so far and still play, and 54 are too close to call.
- **A flattering number to avoid:** of the 262 picked commanders whose testing is finished, 191 passed (73%). Strong decks finish sooner, so that share is too high as a forecast.
- **Limits:** at a 90% bar some passes are luck. In simulation about 8% of first-try passes were wrong. Forge's AI plays every seat, and it plays some cards badly.
- **Data:** [results/commanders-2026-12-31.csv](results/commanders-2026-12-31.csv), one row per commander.

## 2. Do they beat a simple baseline?

- **Method:** for 20 commanders the lab also builds a deck of simply the most-played cards that are legal, within the same limits.
- **Result:** ours won 28.7% of their games and the plain decks 7.7%, a gap of 21 points (16 to 27). Ours were ahead for all 20 commanders. Seven of ours count, and none of the plain ones.
- **How it's worked out:** the average of each commander's own win rate, so no commander weighs more for playing more: 1,415 games for ours, 1,200 for the plain decks. The two didn't face the same opponents. The lab's model, which allows for that, agrees: +1.17 ± 0.24 in strength, where 0.2 is about 4 points of win rate.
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
- **What changed:** the score came off every page. It still picks cards inside one deck. There it points the right way: for 7 commanders, the higher-scored upgrade won 27% of its games and the free deck 19%, a gap of about 2.6 standard errors.

## 6. Do people and the score agree?

- **Method:** blind rounds. The rater sees the deck and not its score, and rates the plan, the cards and how it runs (December).
- **Result:** on 12 free decks the correlation was 0.54. After changes made from those ratings it was 1.00 on 5 decks, which is fitting and not proof. On upgrades it was 0.11 and 0.09, 5 decks each: they all scored 98 to 100, so the score couldn't tell them apart.
- **Limits:** one rater, me. This is the weakest part of the evals. More raters come next.

## 7. Why do decks lose?

- **Method:** Claude read 490 games turn by turn, and a second reader checked 60 of them (December 24).
- **Result:** the readers put a third each on the deck (32%), the AI's play (32%) and luck (35%). They agreed well overall (average kappa 0.75), and on the single main cause in 62%.
- **Limits:** both readers are Claude, so they can share a blind spot. It is a judgement, not a measurement.

## Due December 31, 2026

> **Results go here.** Both tests were written down before their first game, with this date as the end.
>
> - **Three ways to build** ([sim/SPLIT.md](../sim/SPLIT.md)): new commanders split three ways by a fixed rule. The unit is the deck. It can see a gap of 6 to 7 points four times in five.
> - **Blind predictions** ([pipeline/predict.py](../pipeline/predict.py)): Claude's chance for each new deck, given before its first game.

## Rules I hold the lab to

1. The test, its size and its pass mark are written down before the first game.
2. A result is read once, at that size. No extra games to make a close call clear.
3. The deck or the commander is the unit, not the game.
4. A fixed rule picks what gets tested, never how strong it looks.
5. A miss is reported next to the wins.
