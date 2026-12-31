# 9 · Accessibility rules

1. **All text meets WCAG AA contrast in both themes** — 4.5:1 for body text, 3:1 for text 24px+ or bold 19px+ and for meaningful marks.
2. **Deep Violet and Deep Mint are the text-safe variants.** Arcane Violet and Alchemist Mint are fills — never text on pale backgrounds.
3. **Readiness is never conveyed by colour alone** — always paired with the mono percentage; completion also says "Ready".
4. **Focus states are visible in Deep Violet**: a solid 2px `focus` outline with a 2px offset on every interactive element.

## Verified pairs

| Pair | Ratio | Result |
| --- | --- | --- |
| Midnight on Vellum / White / Mist | 16.6 / 18.0 / 15.3 | AA |
| Deep Violet on Vellum / White / Mist | 5.66 / 6.14 / 5.19 | AA |
| White on Deep Violet (primary button) | 6.14 | AA |
| `ink-muted` #5A5D70 on Vellum / Mist | 5.99 / 5.49 | AA |
| Silver on Midnight / Slate | 15.0 / 13.0 | AA |
| Arcane Violet on Midnight / Slate | 5.36 / 4.63 | AA |
| Midnight on Arcane Violet (midnight button) | 5.36 | AA |
| Alchemist Mint on Midnight / Slate | 10.1 / 8.7 | AA |
| `ink-muted` #A3A8BD on Midnight / Slate | 7.6 / 6.6 | AA |
| Arcane Violet on Vellum | 3.11 | Fill only — as specified |
| **Deep Mint #1F8A6E on White / Vellum / Mist** | **4.27 / 3.94 / 3.61** | **Large text only — fails AA for body text** |
| Deep Violet on Midnight | 2.94 | Not used — focus becomes Arcane Violet in midnight |

## Two flagged gaps
- **Deep Mint is below 4.5:1 for small text.** The brief's hex is kept exact as `mint-deep` for icons, ring strokes and text 24px+/bold 19px+. For mint text at body sizes use **`mint-deep-text` #18735B** (5.8:1 on white, 5.3:1 on Vellum, 4.9:1 on Mist) — a darker step of the same hue, allowed because the exact mint hue is flex.
- **Deep Violet focus fails on Midnight (2.94:1).** In the midnight theme the `focus` token is Arcane Violet (5.36:1); daylight keeps Deep Violet.

See the **Focus and contrast** card.
