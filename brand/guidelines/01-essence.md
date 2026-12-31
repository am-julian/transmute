## 1 · Brand essence and archetype

**Transmute** is a deckbuilding site for enfranchised Magic: The Gathering players with large collections. Mission: to be the best deckbuilding site on the planet.

**The pain.** Players own thousands of cards that sit idle in binders and boxes.

**The promise.** Transmute finds the decks already hiding inside a player's collection and shows the smallest change that brings them to life — turning idle cards into fun commanders and playstyles, as easily as possible.

**The offer.** Every deck is presented two ways: a **free build**, complete and playable from cards already owned, or an **upgrade** that improves it with a few bought cards, for up to $100.

|  |  |
| --- | --- |
| Name | **Transmute** — a verb, because the product is a transformation: idle cardboard becomes a played deck. |
| Tagline | **The cards you have are the deck you want.** |
| Secondary line | **The deck was in there all along.** For onboarding, once decks have been found. |
| Archetype | **Magician.** Transmute doesn't sell you cards; it reveals what you already have. |
| Voice | Calm, precise, quietly wondrous. An alchemist, not a salesman. Wonder, not wit. |
| Signature moment | The reveal: a sparse card that cross-fades into midnight as a percentage resolves. |

**Distinct by design.** Moxfield, Archidekt, ManaBox and EDHREC are dense, utilitarian and card-art-forward. Transmute is sparse, calm and typographic: a lab, not a library. Transmute's own design never borrows Wizards of the Coast trade dress — no mana symbols, card frames, set symbols, parchment or fantasy ornament in its logo, buttons, navigation, backgrounds or marketing. Its magic comes from restraint, one violet glow, and a number that feels revealed rather than reported.

**Card content is the exception.** Card images and mana symbols are information players build with, so the product shows them, unaltered, wherever cards appear: deck-list rows, card lists, hover previews and card detail. They stay content, never decoration. Rules: section 7, Card content.

**Building from this folder**
- Start from `tokens.json` / `tokens.css`: semantic colour tokens switch between the `daylight` (default) and `midnight` themes.
- Load `components/bundle.css` for the `tm-` component classes shown in the previews; the fonts ship in `fonts/`.
- Logos are outlined SVGs in `assets/Logos` — never re-typeset the wordmark.
