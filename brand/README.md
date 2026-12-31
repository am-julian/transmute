# Brand: Transmute

The brand guidelines for the app, exported from the Transmute design system (a Claude artifact). The app uses them through `src/app/transmute.css` (a copy of `tokens.css` + `components.css`, fonts served from `public/fonts/`, logos from `public/brand/`); re-copy after changing anything here.

**The cards you have are the deck you want.**

## At a glance

- **Name:** Transmute. A verb, because the product turns idle cards into a played deck.
- **Archetype:** the magician. It reveals what you already own; it doesn't sell you cards.
- **Voice:** calm, precise, quietly wondrous. Wonder, not wit. No exclamation marks, no emoji.
- **Look:** sparse, calm and typographic, "a lab, not a library". No Wizards of the Coast trade dress in the chrome. Card images and mana symbols appear only as content.
- **Color:** daylight lab by default (Vellum `#F6F5FB`, Ink Midnight `#14161F`). Deep Violet `#5B4BD6` means action; Alchemist Mint `#7FD1B9` means readiness. The Midnight theme is reserved for the reveal.
- **Type:** Unbounded for headings, Manrope for body, JetBrains Mono for every number. The readiness percentage is always mono.
- **Signature moment:** the reveal. A sparse card cross-fades into midnight as the percentage resolves.

## What's here

| Path | What |
|---|---|
| `guidelines/01-essence.md` … `11-core-flex.md` | The brand book, a section per file |
| `tokens.css` | CSS custom properties; `data-theme="daylight"` (default) or `"midnight"` |
| `tokens.json` · `tokens.md` | The same tokens, for tools and for reading |
| `components.css` | `tm-` component classes (button, chip, deck row, readiness, reveal card…) |
| `fonts/` | Unbounded, Manrope and JetBrains Mono variable fonts (SIL Open Font License) |
| `logos/` | Outlined SVG lockups, wordmarks and marks. Use these; never re-typeset the wordmark |

## Where the app stands

Done in the first UX pass: the Transmute name and lockup, daylight lab theme and fonts, "Upgrade" and "Free build" in place of Finish and Free, deck-list rows with readiness rings, the reveal card (midnight cross-fade on a fresh reveal), the "Transmuted." toast, official mana symbols, and the Fan Content credit in the footer.

Deck page as a story (second pass): it opens on **the fantasy** (the moment the deck is built to have) on a midnight panel with its payoffs as card images, then "To get there, the deck needs N things" (the enablers), then the support staples, and then the full decklist grouped by card type. The fantasy is a new brand word (see `guidelines/05-voice.md`).

Not yet:
- **Catalyst** (the one owned, rarely-played card that makes a deck yours): needs a pipeline score.
- **Missing-cards list on the reveal card:** needs the upgrade's buy list at readout time; the card shows plan steps instead.
- **Idle-cards side panel** on the collection screen.
- The pipeline still names the upgrade mode `finish` internally (deck slugs end in `--finish`), so saved decks keep working.
- Exploration pages (`/archetypes`, `/find`, `/build`, `/shells`) only got the theme, not a redesign.
