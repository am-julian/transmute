# 3 · Color — light and dark themes

**Violet signals action and wonder; mint signals readiness and completion.** Never swap them, and never use either as decoration.

## Daylight lab — the default
Used for browsing, deck lists, and long sessions.

| Swatch | Hex | Role | Token |
| --- | --- | --- | --- |
| Background Vellum | `#F6F5FB` | Page ground | `background` |
| Surface White | `#FFFFFF` | Cards, panels, rows | `surface` |
| Surface-alt Mist | `#ECEBF5` | Stripes, chips, tracks | `surface-alt` |
| Ink Midnight | `#14161F` | All text | `ink` |
| Deep Violet | `#5B4BD6` | Text, links, and buttons | `violet-deep` · `action` |
| Arcane Violet | `#8B7CF0` | Fills and glows only — never text on pale backgrounds | `violet-arcane` |
| Alchemist Mint | `#7FD1B9` | Fills and highlights only | `mint` |
| Deep Mint | `#1F8A6E` | Text | `mint-deep` |

## Midnight — reserved
Used for the reveal moment and an optional full dark mode.

| Swatch | Hex | Role | Token |
| --- | --- | --- | --- |
| Background Midnight | `#14161F` | Reveal ground | `background` |
| Surface Slate | `#1F2333` | The card in a reveal | `surface` |
| Ink Silver | `#E8EAF2` | All text | `ink` |
| Accent Arcane Violet | `#8B7CF0` | Action, rings, glow | `action` · `violet-arcane` |
| Secondary Alchemist Mint | `#7FD1B9` | Readiness, completion | `mint` |

## Rules
- Build with semantic tokens (`background`, `surface`, `surface-alt`, `ink`, `ink-muted`, `action`, `on-action`, `focus`, `mint`); they switch with `data-theme`. Use palette constants (`vellum`, `midnight`, `silver`…) only for logos and fixed art.
- Daylight is the default for every screen. Midnight appears only for the reveal, or when the player opts into dark mode.
- `action` is Deep Violet with white text in daylight, Arcane Violet with Midnight text in midnight (`on-action`).
- Mint is a fill (`mint`, `mint-tint`) or a large/iconic mark (`mint-deep`). For small mint text use `mint-deep-text` — see section 9.
- `glow` / `glow-reveal` belong to the reveal moment only.

**Derived for implementation (flex):** `ink-muted` (#5A5D70 / #A3A8BD), `hairline`, `border-strong`, `violet-tint`, `mint-tint`, and the midnight value of `surface-alt` (#2A2F43) fill gaps the brief leaves open; each passes the contrast its usage note names.

See the **Palette** card for labelled swatches of both themes.
