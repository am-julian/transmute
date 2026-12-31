# 7 · UI components

Everything calm, flat, and precise: hairlines instead of shadows, one primary action per view, numbers in mono.

| Component | Spec | Card |
| --- | --- | --- |
| **Primary button** | Deep Violet fill (`action`), white text (`on-action`), 44px, `radius-md`, Manrope 600 | Button |
| **Quiet secondary button** | Transparent, `border-strong` edge, `ink` text; `surface-alt` on hover | Button |
| **Readiness percentage** | JetBrains Mono 500 at three sizes — 120 / 64 / 20 | Readiness |
| **Progress ring or bar** | Arcane Violet on a `surface-alt` track; complete = mint fill + check + "Ready" | Progress |
| **Deck-list row** | Ring · commander + playstyle · readiness · cards to upgrade · upgrade price | Deck-list row |
| **Collection chip** | 32px pill; selected = `violet-tint`; owned = `mint-tint` with dot | Collection chip |
| **Card content** | Mana cost beside the card name; 30×42 card thumbnail in rows | Deck-list row, Reveal card |
| **Mono price line** | Label in Manrope, amount in JetBrains Mono, hairline above | Price line |
| **Empty state** | "No collection imported yet" + one sentence + one primary action | Empty state |
| **Confirmation toast** | Mint check, "Transmuted. Ghalta is ready to brew.", one link | Toast |

## Rules
- At most one primary button per view; everything else is quiet.
- Cards at rest are flat — `hairline` borders, no shadow. Only floating elements (toasts, menus) take `lift`.
- Readiness is always the mono number first; rings and bars only repeat it.
- Prices: exact to the cent in lists, whole dollars in sentences. An upgrade never exceeds $100.
- Hover and press: `duration-ui` colour changes only. No scale, no bounce.
- Component classes are in `components/bundle.css` under the `tm-` prefix.

## Card content
Transmute's own design never borrows Wizards of the Coast trade dress, but **the cards themselves are shown as they are** — players build by sight.
- **Where:** card images and mana symbols appear only as card information: deck-list rows, card lists (including the missing-cards list), hover previews and card detail. Never in the logo, buttons, navigation, page backgrounds, empty states or marketing graphics.
- **Mana symbols:** the official symbols, unaltered, at 16px directly after the card name (`tm-cost`). They never stand in for Transmute's violet or mint, and are never recoloured or used as icons.
- **Card images:** shown whole and unaltered in a neutral frame — `surface-alt` ground, `hairline` edge; `radius-sm` on thumbnails (30×42 in rows, `tm-thumb`), `radius-md` on larger images. No glow, tilt or foil effects.
- **The reveal card stays sparse:** no card images or mana symbols in the sparse state; the expanded state may show the missing cards' mana costs and, at most, the commander's art crop.
- **Source and credit:** images and symbols come from a licensed source such as Scryfall, under Wizards of the Coast's Fan Content Policy, with the required credit in the footer.
- The pips and thumbnails in these previews are neutral placeholders; production renders the real symbols and images.
