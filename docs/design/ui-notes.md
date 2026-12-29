# UI Notes

The clickable demo (`tally-demo.html` at the repo root) is the visual spec. This file captures the small set of rules behind what the demo looks like, so the Django build matches it instead of drifting.

---

## Design values

1. **Today is one tap.** Logging a habit must never require more than tapping its row. No modals, no confirmations.
2. **Honest, limited gamified.** Numbers and heatmaps, not points and badges. Streaks are a single counter + a milestone push — nothing more.
3. **Phone first.** The desktop layout is just the phone layout with air around it.
4. **Empty before full.** Every screen is designed empty first; the full version is a decoration on top of that.

---

## Color

Light mode is a warm off-white (`#fbfaf7`) with a muted green accent (`#2f5d50`). Dark mode is near-black (`#14161a`) with a softer green (`#7bc0a8`). Named CSS variables on `:root`, redefined under `@media (prefers-color-scheme: dark)` guarded by `:root:not([data-theme="light"])` so the user override still wins.

The full token list lives at the top of `tally-demo.html`. The Django app will mirror those tokens in `static/css/tokens.css`, included from `templates/base.html`.

---

## Typography

- System sans-serif stack. No web fonts in v1 — one less thing to cache.
- 15px body on mobile, 17px on desktop reading surfaces (PRD page).
- Numeric headings (streak count, stat tiles) are tabular and aligned.

---

## Component inventory

Each has a corresponding block in the demo so the implementation can match pixel-for-pixel.

| Component | Where it appears | Notes |
|---|---|---|
| Phone frame | demo stage | Demo-only; not shipped. |
| Status bar | top of each screen | Demo-only; the real app uses the OS bar. |
| App header (`.appheader`) | sub-screens | Back button on the left, title centered. |
| Screen title + sub | top of each screen inner | 24px title, 13px muted sub. |
| Habit row (`.habit-row`) | Today | 3 parts: check circle, title/sub, streak pill. `.done` strikes through + fills the circle. |
| Template card (`.template`) | Library | Icon tile + name + one-line description. |
| Form field (`.field`) | Habit form, auth | Label above input; `.field-row` splits two side by side. |
| Primary button (`.btn.btn-primary`) | Everywhere | Green fill, full width by default. |
| Ghost button (`.btn.btn-ghost`) | "Cancel", "New here?" | Accent text, no border. |
| FAB (`+`) | Today | Floating, bottom-right above the tab bar. |
| Tab bar | Today, Library, Stats, Settings | Four tabs, bottom of the phone. |
| Stat tile (`.stat`) | Dashboard | Big value + small label. |
| Heatmap (`.heatmap`) | Dashboard | 14 cells; levels `l1`–`l4` map to fraction-of-target. |
| Notification card (`.notif`) | Today, Notifications inbox, Dashboard | Small icon tile + title + body + time. |
| Toggle (`.toggle`) | Settings | iOS-style pill; `.on` state is accent-filled. |
| Chip (`.chip`) | Library | Horizontal-scroll row; one active. |

---

## Empty and error states

Required on every screen that touches a backend. Pattern:

- **Empty state** is written like a human talking to the user ("No habits yet — pick one from the library"), never like a system message ("No records found").
- **Error state** is specific when we can be specific ("Wrong password") and reassuring when we can't ("We lost connection. Your tap is saved and will sync."). Never red walls.

See the "Behind this screen" panels in the demo for the exact copy per screen.

---

## Motion

Minimal. Only two animations in v1:

1. The check circle on a habit row fills when tapped (`transition: background-color .15s`).
2. The theme toggle fades (`color` and `background` transitions on tokens, no explicit JS animation).

No page transitions, no bounces, no spring physics. If a motion feels earned later (e.g., a brief celebrate on hitting a milestone), add it with a proposal in `docs/decisions/`.

---

## Accessibility

- Minimum tap target 44×44 on mobile. Habit rows are 60+ tall for that reason.
- Color is never the only signal: the check circle also changes shape (empty vs filled) when done.
- Focus states are a 2px accent outline with 1px offset.
- Streak pills use text (`🔥 12`) that works with screen readers; no icon-only badges.
- Dark mode respects system preference and remains overridable per-session.
