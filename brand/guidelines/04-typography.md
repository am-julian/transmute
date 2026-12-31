# 4 · Typography

Three Google fonts, strict roles. No substitutes, no overlaps.

| Family | Weights | Role | Never |
| --- | --- | --- | --- |
| **Unbounded** | 500 / 700 | Wordmark and headings only | Body text — it is wide |
| **Manrope** | 400 / 600 | All body text, deck lists, long reading | Numbers that matter |
| **JetBrains Mono** | 500 | Every number — percentages, prices, card counts, dates | Headings or the display face |

**The readiness percentage is always JetBrains Mono.** Its narrower, technical look against the geometric wordmark is intentional and non-negotiable.

## Scale

| Style | Family | Size / line | Weight | Use |
| --- | --- | --- | --- | --- |
| `wordmark` | Unbounded | 40 / 44, +0.06em | 700 | Wordmark only (prefer the SVG) |
| `display` | Unbounded | 56 / 60 | 700 | Homepage headline |
| `h1` | Unbounded | 36 / 44 | 700 | Page titles |
| `h2` | Unbounded | 26 / 34 | 500 | Section titles, commander names |
| `h3` | Unbounded | 18 / 26 | 500 | Panel titles — the smallest Unbounded size |
| `body-lg` | Manrope | 18 / 28 | 400 | Quiet lines, onboarding |
| `body` | Manrope | 16 / 24 | 400 | Default text, deck lists |
| `body-strong` | Manrope | 16 / 24 | 600 | Card names, emphasis, button labels |
| `body-sm` | Manrope | 14 / 20 | 400 | Metadata, captions |
| `eyebrow` | Manrope | 12 / 16, +0.14em, caps | 600 | Labels such as TRANSMUTATION READY |
| `readiness-xl` | JetBrains Mono | 120 / 1 | 500 | The revealed percentage |
| `readiness-lg` | JetBrains Mono | 64 / 1 | 500 | Deck headers |
| `readiness-sm` | JetBrains Mono | 20 / 24 | 500 | Rows, chips |
| `price` | JetBrains Mono | 16 / 24 | 500 | Every price |
| `count` | JetBrains Mono | 14 / 20 | 500 | Card counts |
| `data-xs` | JetBrains Mono | 12 / 16 | 500 | Dates, tiny figures |

## Rules
- Numbers inside sentences are mono too: "**3** cards to upgrade · **$24**" wraps each figure in `.tm-mono`.
- Use tabular figures for all mono numbers so columns align.
- Sentence case everywhere except `eyebrow`.
- Font files ship in `fonts/` (variable woff2); the same families are on Google Fonts.

See the **Type scale** card.
