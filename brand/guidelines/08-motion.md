# 8 · Motion and the reveal moment

**One magical moment. Everything else is minimal and functional.**

## The reveal
Tapping **Transmute**:

| Time | What happens | Token |
| --- | --- | --- |
| 0ms | The button fades out; layout stays anchored | `duration-ui` |
| 0–720ms | The card surface cross-fades from daylight lab to midnight | `duration-reveal`, `ease-calm` |
| 0–900ms | A soft violet glow blooms as the percentage resolves from soft to sharp | `duration-resolve`, `glow-reveal` |
| 650ms+ | Details fade in below, 60ms stagger, 4px rise | `duration-details` |

It must feel like a reveal, not a jarring theme flip: **surfaces cross-fade, layout stays anchored, no bouncing, no confetti.** The card never scales, slides or resizes before the details arrive; the percentage never counts up like a slot machine.

## Everything else
- `duration-ui` (160ms) colour and opacity changes on hover, press and focus.
- `ease-calm` — `cubic-bezier(0.2, 0, 0, 1)` — for every transition; decelerating, never overshooting.
- `ease-exit` for things that leave: toasts, collapsing details.
- **Reduced motion:** with `prefers-reduced-motion`, the theme and details change instantly, with no blur and no stagger.

Press **Transmute** on the **The reveal moment** card to see it; Replay resets.
