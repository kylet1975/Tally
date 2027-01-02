# UI Notes

The look is **Night Glass**: frosted glass surfaces over a soft ambient glow, large titles, and a floating tab bar, in the spirit of modern iOS. The clickable mockup at `design/ui-explorations/06-night-glass.html` is the visual spec. The palette lives in `static/css/tokens.css` and the components in `static/css/components.css`. This file records the rules behind the look, so new screens match instead of drifting.

`tally-demo.html` at the repo root is the original (pre-Night Glass) demo. It still documents screen content and copy, but not the visual style.

---

## Design values

1. **Today is one tap.** Logging a habit never takes more than tapping its check. No modals, no confirmations.
2. **Honest, limited gamification.** Numbers, rings and heatmaps, not points and badges. Streaks are a single counter + a milestone push — nothing more. The Today progress ring counts habits done; it never awards anything.
3. **Phone first.** The desktop layout is the phone layout (max 420px) with air around it.
4. **Empty before full.** Every screen is designed empty first; the full version is a decoration on top of that.

---

## Color

Dark is the primary look: deep indigo (`#0b0d1a`) with a luminous teal accent (`#5eead4`, with `#032a25` text on it). Light mode is a cool off-white (`#eef0f7`) with a deeper teal (`#0d7d72`, white text on it) so the accent still passes contrast on white.

- **Aurora.** `body::before` paints three blurred radial glows (violet, teal, blue) fixed behind the page. It's what the glass blurs, so only `<html>` paints the base color — a `body` background would cover it.
- **Glass.** Cards, lists and inputs are translucent (`--glass`) with `backdrop-filter: var(--glass-blur)`, a 1px `--glass-border` and a top inner highlight (`--glass-edge`). The shared rule at the top of `components.css` applies the material; components only set their own radius and padding. Bars that need more legibility (tab bar, collapsed header) use `--glass-strong`.
- **Text on glass** uses `--ink` / `--ink-soft` / `--muted` only. Don't put accent-colored body text on glass.
- **Streaks** use `--streak` / `--streak-soft` (amber), **errors** `--danger` / `--danger-soft`, the **heatmap** `--heat-0` to `--heat-4`.

All colors are named variables on `:root`, redefined for dark under `@media (prefers-color-scheme: dark)` guarded by `:root:not([data-theme="light"])`, and again under `:root[data-theme="dark"]`, so a per-session override still wins. Older names (`--surface`, `--rule`, `--warn`, …) are kept as aliases of the Night Glass tokens; prefer the new names in new code.

---

## Typography

- **Inter** from Google Fonts (400–800), falling back to the system stack (`-apple-system`, Segoe UI, Roboto…). If the font fails to load, the app still renders in the system face. It's loaded in `templates/base.html`; there is no CSP, so if one is added later it must allow `fonts.googleapis.com` and `fonts.gstatic.com`.
- Large titles are 34px, bold, with tight tracking (`-0.03em`); they shrink to 20px when the header collapses. Page titles are 30px.
- Body text is 15–16px. **Form inputs are always 16px** so iOS doesn't zoom on focus.
- Section labels are 12.5px, semibold, uppercase, muted (iOS grouped-list style).
- Numbers (streaks, stats, list values) use tabular figures.

---

## Component inventory

| Component | Where it appears | Notes |
|---|---|---|
| Large-title header (`.app-header-lg`) | Today, Analytics, Learn, Settings | Teal tally mark + title. Sticky; collapses into a frosted bar on scroll (`glass.js` sets `body.is-scrolled`). |
| Header add button (`.app-header-lg__action`) | Today | Round teal "+" that opens the library. Replaces the old floating action button, which covered the last habit row. |
| Sub-screen header (`.appheader`) | Library, forms, focus, detail pages | Back link on the left (44px tall), title centered. |
| Progress ring (`.progress-ring`) | Today | "N of M done" ring. `glass.js` re-derives it after every HTMX row swap. |
| Habit list + row (`.habit-list`, `.habit-row--r4`) | Today | The list is one glass pane; rows are transparent with inset hairline dividers. Check circle is 44px; done fills it teal and strikes the name through. |
| Grouped list (`.list-group`, `.list-group__row`) | Settings, analytics, focus | Inset dividers, chevron (`.chev`) for navigation, `.list-group__value` for a right-aligned value. Don't use `.chev` for values. |
| Glass card | Library templates, stats tiles, Learn cards, provider cards, toggle rows | Gets the shared glass rule; radius `--radius` (18px). |
| Primary button (`.btn.btn-primary`) | Everywhere | Teal with a top sheen and soft glow, 52px tall, full width by default. |
| Secondary button (`.btn`) | "I already have an account", etc. | Glass. |
| Ghost button (`.btn.btn-ghost`) | "Cancel", "New here?" | Accent text, no fill until hover. |
| Tab bar (`.tab-bar`) | Main tabs | Floating frosted pill, 12px off the screen edges; active tab is accent text on `--accent-soft`. Pages with it add `.has-tab-bar` for bottom padding. |
| Form field (`.field`) | Forms, auth | Label above a glass input; `.field-row` splits two side by side (columns are `minmax(0, 1fr)` so inputs can't overflow). |
| Switch / toggle (`.switch`, `.toggle`) | Settings, Today arm switch | iOS size (51×31), white knob, teal when on. |
| Chip (`.chip`) / day chip (`.day-chip`) | Library filters, cadence picker | Quiet fill; selected is solid teal. |
| Stat tile (`.stat`) | Analytics | Big tabular value + small label. |
| Heatmap (`.heatmap`) | Analytics | Levels `l1`–`l4` map to `--heat-1`…`--heat-4`; a full day glows faintly. |

---

## Empty and error states

Required on every screen that touches a backend. Pattern:

- **Empty state** is written like a human talking to the user ("No habits yet — pick one from the library"), never like a system message ("No records found").
- **Error state** is specific when we can be specific ("Wrong password") and reassuring when we can't ("We lost connection. Your tap is saved and will sync."). Never red walls; errors use `--danger` text on `--danger-soft`.

See the "Behind this screen" panels in `tally-demo.html` for the original copy per screen.

---

## Motion

Small, quick and functional. These are the transitions in use:

1. The habit check fills when tapped, and the Today progress ring animates to its new value (~.3s).
2. Switches slide their knob (~.2s, slight overshoot).
3. Buttons and tab items press in slightly on tap (`scale(.985)`).
4. The large-title header shrinks and frosts when the page scrolls (~.2s).
5. Color, background and border changes on hover, selection and theme change (~.15s).

No page transitions, no bounces beyond the switch knob, no looping or ambient animation (the aurora is static in the app). Everything is turned off under `prefers-reduced-motion: reduce` (a global rule at the end of `components.css`). If a bigger motion feels earned later (e.g., a brief celebration on hitting a milestone), add it with a proposal in `docs/decisions/`.

---

## Accessibility

- Minimum tap target 44×44 on mobile: habit checks are 44px, buttons 52px, list rows 52px, the header add button has a 46px hit area.
- Color is never the only signal: a done habit gets a filled check *and* a struck-through name; selected chips change fill and weight.
- Focus states are a 2px accent outline. Inputs show it in place of their border.
- Text contrast is checked on glass in both themes; the light-mode accent is darker (`#0d7d72`) specifically so white-on-teal and teal-on-white pass.
- Streak chips use text (`🔥 12`) with an `aria-label` ("12 day streak"); no icon-only badges. The progress count is an `aria-live` region.
- Dark mode follows the system preference and stays overridable per session.
