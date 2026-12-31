# 6 · The reveal card

The signature component. **Sparse by default, details one tap away.**

> **As built since Dec 30, 2026**: one state, no details to open, always in midnight. The
> commander stands in front of two cards of the deck. Beside them: the name, the plan in a line, the estimated bracket and
> why, what it was built with, and one button, Reveal. The percentage and the expanded state below are no longer used.

## Sparse state — shows only
1. Eyebrow — **TRANSMUTATION READY** (`eyebrow`, `action`)
2. Commander name — **Ghalta, Primal Hunger** (Unbounded 500)
3. A large **88%** in JetBrains Mono (`readiness-xl`)
4. One quiet line — **Three cards from stomping** (`body-lg`, `ink-muted`)
5. One calm button — **Transmute** (primary): the name, used as the verb it is

Generous negative space: `space-12` above and below the percentage, `space-8` card padding, `radius-xl`. **The percentage should feel revealed, not reported** — no label, no ring, no chart beside it.

## Expanded state — after one tap
- **3 cards to upgrade · $24**
- **Free build tonight, or upgrade for $24**
- **14 of 22 theme cards owned**
- The missing-cards list, each with its mana cost and a mono price
- **Catalyst: Pathbreaker Ibex — rarely played with Ghalta, already in your binder.** (on `violet-tint`)

## The Catalyst
The one card from the player's own binder that makes the deck theirs — scored as distinctive or pricier-than-average but rarely played with that commander, so ubiquitous staples never qualify. There is at most one Catalyst per deck, it is always owned, and it is always phrased "Catalyst: <card> — rarely played with <commander>, already in your binder."

## Themes
- Sparse and expanded live in **daylight lab** on browsing screens.
- On reveal the card crosses into **midnight**: Slate surface, Silver ink, Arcane Violet eyebrow and button, `glow-reveal` in place of the hairline border.

See the **Reveal card** card: sparse and expanded side by side in the light theme, plus the sparse state in the midnight reveal theme.
