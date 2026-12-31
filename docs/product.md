# Product notes

**One line:** name a commander or a playstyle. Transmute shows how close your collection already is to a fun deck, builds it for free, or makes it as good as it can be for up to $100.

## The problem

1. **Collections sit idle.** Players own thousands of cards and play a few hundred.
2. **Too many commanders, too little signal.** Tools show what is popular. None says how much effort a given deck would take from the cards you already have.
3. **AI doesn't know the cards well enough.** Left alone it calls Opt "card draw", because it technically draws a card.

## The bets

- **Claude judges, code decides.** Claude writes the plan and rates how cards fit. Python owns legality, counts and the final list.
- **Two modes, no knobs.** A free build from cards you own, and an upgrade of up to $100. Each buy names the card it replaces and why.
- **Notes become lessons.** Say why a card is wrong, and the next build knows.
- **Measured, not vibes.** Nothing ships as "better" on taste alone. See [evals.md](evals.md).

## What good looks like

- **For players:** decks that get built and played.
- **For the lab in 2026:** the number of commanders whose deck is 90% sure to be as strong as the middle precon.
- **Launch bar:** upgrades play at precon level or above, shown in games. The public demo stays off until then.
- **Guardrails:** always a legal 100 cards with at least 36 lands, one-line readouts, every change undoable, and the player's call wins.

## What it won't do

- Tournament-level (cEDH) decks.
- Accounts, sign-ups or support.
- Replace Moxfield as the place your decks live. Export is the hand-off.

## Known risks

- The optimizer grades its own homework. Blind ratings and games are the outside check, and one of them already failed the score.
- Games between AIs aren't games between people.
- State is files, not a database. That is right for a playgroup and wrong for a crowd.
