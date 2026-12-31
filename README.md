# Transmute

[![test](https://github.com/am-julian/transmute/actions/workflows/test.yml/badge.svg)](https://github.com/am-julian/transmute/actions/workflows/test.yml)

**The cards you have are the deck you want.** Transmute builds decks for Commander, the 100-card, four-player format of Magic: The Gathering. Name a commander, and it writes a game plan, builds a legal deck from cards you own, and shows what up to $100 of new cards would add.

**Try it: [transmute.amjulian.com](https://transmute.amjulian.com)**, no sign-in needed. It builds from a sample collection.

![A finished build on the site: Talrand, Sky Summoner, with a one-line game plan and an estimated bracket of 2 out of 5](docs/images/talrand.png)

This is a side project. By day I lead product, and [amjulian.com](https://amjulian.com) has that work. Transmute is where I build with AI and test whether it works.

An AI helps build every deck, so the real question is whether they are any good. This repo is mostly about answering that: **12,141 simulated games, with the misses reported next to the wins.**

I set the goals, the rules and the pass marks. Claude Code wrote most of the code. The reasoning is in [docs/decisions.md](docs/decisions.md) and [docs/product.md](docs/product.md).

## How it works

1. **Claude writes the plan.** It reads the commander once and says how the deck wins, as 3 to 6 steps that code can check.
2. **Python picks the cards.** Legality, counts, mana and scores come from code and Scryfall's card data, never from a model's memory.
3. **A lab plays the decks.** Each one plays four-player games in [Forge](https://github.com/Card-Forge/forge), an open-source rules engine, against decks Wizards sells ready to play ("precons").

The lab is also why I contribute to [phase](https://github.com/phase-rs/phase), an open-source Magic engine in Rust. I want it as the lab's second engine, so I've started fixing what my decks need there ([first pull request](https://github.com/phase-rs/phase/pull/13113)).

## The evals

Snapshot of December 31, 2026, 13:18 UTC. The lab was still playing. An even share of wins is 25%. Ranges are 95% unless noted. Methods, sources and limits: [docs/evals.md](docs/evals.md).

| Question | Test | Result | What it can't tell you |
|---|---|---|---|
| Are the decks as good as a precon? | 598 commanders, against 50 fixed precons | **205 are, at 90% confidence.** 72 fell short and 321 are still being tested. Best guess for the true number: about 278 | Forge's AI plays every seat, not people |
| Does 90% confidence hold up? | 93 commanders that passed and played on, judged only by the later games | **Yes:** about 93% were as good as a precon (86 to 99%, a 90% range) | 115 more stopped playing when they passed |
| Do they beat a simple baseline? | 20 commanders, each also built from just the most-played cards | **Yes: ours won 29% of games, theirs 8%** (gap 21 points, 16 to 27). 7 of ours reached the bar, 0 of theirs | Only 20 commanders |
| Is the test itself fair? | 299 pairs of games with the same deck on both sides | **Yes:** a 1.3-point gap, where luck alone allows ±6.5 | Smaller biases could hide inside that range |
| Does the AI judge agree with a person? | 44 card choices I labelled without seeing its answers | **38 of 44 (86%, range 73 to 94%)** | One person, one set of cards |
| Does my deck score predict wins? | 50 precons, the 30% of the score that needs no plan | **No.** Correlation 0.08 (-0.20 to 0.35) | Our own 571 decks all score 96 to 100, too alike to test the rest |
| Can Claude tell a strong deck before it plays? | 571 new decks, each rated before its first game | **It ranks them well:** among the 264 rated decks the games have settled, the strong one was rated higher 88% of the time (83 to 92%). **Its percentages are too high:** it said 69% on average, and about half are good enough. That half is a best estimate for all 571, undecided ones included | Whether it judges the list, or just knows which commanders are good |
| Does building differently win more? | Three ways, about 180 new decks each: as today, more card draw, bigger creatures | **No clear winner:** 25.1%, 24.3% and 26.3% of games won | Gaps under about 5 points. The AI also plays card draw badly |
| Do people and the score agree? | Blind ratings of my own decks | **Not on upgrades:** 0.11 and 0.09 on two sets of 5. On 12 free decks: 0.54 | One rater, tiny samples |

**What the misses changed.** The score still picks cards within one deck, where it helps. It no longer appears on any page, because it isn't a power level. The pages show an estimated bracket (Wizards' own 1 to 5 scale) instead.

The deck ratings and the three ways had their rules written down before the first game, with December 31 as the end.

Next, from January 2027: which deckbuilding lessons help, with each commander built twice from opposite random halves of the list ([sim/LESSON-TESTS.md](sim/LESSON-TESTS.md)).

## Run it

You need Python 3.11+, Node 22.6+, and the [Claude Code](https://claude.com/claude-code) CLI signed in, for new game plans. To use an API key instead, run `pip install -r requirements.txt` and set `ANTHROPIC_API_KEY`.

```bash
npm ci
npm run dev     # downloads Scryfall's card data first, then serves http://127.0.0.1:43123
npm test        # offline checks: no Claude calls
```

It starts with a sample collection: six precons plus about 1,500 inexpensive staples, not a real player's list. Upload your own ManaBox CSV on the Collection page. Git ignores it and the decks you build from it. A note you type on a deck can change a shipped file in `data/plans/` or `data/lessons/`, so check `git status` before you commit.

To play games, `python3 pipeline/sim.py setup` builds Forge in about 10 minutes.

## Where things are

| Folder | What's in it |
|---|---|
| `src/` | The Next.js site |
| `pipeline/` | The builder, the evals and the lab, in Python |
| `sim/` | The lab's rules, each written before its test, and changes to Forge's AI |
| `docs/` | Evals, decisions, product notes and a [full guide](docs/guide.md) |

This is a clean copy of a private repo, so its history starts here. My own card list, other people's ratings and the raw game logs aren't in it.

## License

Copyright (C) 2026 Julian Atehortua

- **The code:** [GNU Affero General Public License, version 3](LICENSE) (AGPL-3.0-only). You can use, change and share it. If you share a changed version, or run one as a site, you have to offer its code under the same license. It comes without any warranty.
- **The changes to Forge in `sim/`:** GPL-3.0, like Forge itself, not AGPL. [sim/NOTICE.md](sim/NOTICE.md) lists the files.
- **Not mine to license:** card names, card text and precon lists (Wizards of the Coast), and the fonts (SIL Open Font License).

## Credits

- Card data and images: [Scryfall](https://scryfall.com). Combos: [Commander Spellbook](https://commanderspellbook.com). Transmute isn't endorsed by either.
- The lab picks commanders by how many players lead a deck with them, from [Playgroup.gg](https://playgroup.gg/commanders) ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)).
- Games run on [Forge](https://github.com/Card-Forge/forge) (GPL-3.0). See [sim/NOTICE.md](sim/NOTICE.md).
- Fonts: Unbounded, Manrope and JetBrains Mono (SIL Open Font License).

Transmute is unofficial Fan Content permitted under the [Fan Content Policy](https://company.wizards.com/en/legal/fancontentpolicy). Not approved/endorsed by Wizards. Portions of the materials used are property of Wizards of the Coast. ©Wizards of the Coast LLC.
