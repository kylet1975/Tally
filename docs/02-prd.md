# PRD

# Tally

**Product Requirements Document · Draft**
Working title: *Tally*
Author: `Kyle Tasker` · Last updated: `10/06/2026`

> **A habit tracker you'll actually open.** One screen a day, one tap per habit, honest counts, small enough to use for real.

Illustrative sketch of the core interaction:

```
Tuesday · October 7
  ✓ Drink water      6 / 8 cups     🔥 12
  ○ Move 20 minutes                 🔥  4
  ○ Read 10 pages                   🔥 21
  ○ Meditate 5 min                  🔥  2
```

The clickable demo of every screen is **[tally-demo.html](../tally-demo.html)** at the project root — read it alongside this doc.

---

## Contents

- [01 · The pitch, in one sentence](#01--the-pitch-in-one-sentence)
- [02 · Who it's for — specifically](#02--who-its-for--specifically)
- [03 · The job it does](#03--the-job-it-does)
- [04 · What people do instead today](#04--what-people-do-instead-today)
- [05 · Your biggest unknown](#05--your-biggest-unknown)
- [06 · Open questions](#06--open-questions)
- [07 · Requirements](#07--requirements)
- [08 · Non-goals](#08--non-goals)

---

## 01 · The pitch, in one sentence

Tally is a tiny habit tracker you'll actually open — one tap per habit from your phone's home screen, with honest counts and minimal gamification.

---

## 02 · Who it's for — specifically

Anyone who's tried a habit app, lapsed after a week, and wants something small enough to use for real. Concretely, the person I picture opening Tally is a **student or early-career person on their phone before class or on the bus**, tracking two to five habits a day in under thirty seconds.

A secondary user is someone **recovering from a bigger habit app** — they already know what they want to track; they just need a surface that doesn't demand setup or attention of its own.

---

## 03 · The job it does

| | |
|---|---|
| **When** | I'm about to start the day (or wind it down), |
| **I want to** | log the handful of habits I'm trying to keep, |
| **so I** | can see honestly whether I'm doing them, without the app getting in my way. |

The **Today** screen is the way in: open the app (or the home-screen icon), see the day's habits, tap once per habit, close the app. If you want more — add a habit, see your streaks, change a reminder — those live one tap away but never block Today.

---

## 04 · What people do instead today

- **Notes app or paper.** Fast, but no reminders, no streaks, no sync across devices.
- **A big habit app** (Streaks, Habitify, Notion templates). Powerful, but most people quit because the surface area is too big — too many screens, too much setup, too many graphs to earn.
- **Nothing.** The most common case. People give up on tracking entirely because every tool asks for more effort than the habit itself.

None of these gives you the one thing a habit tracker actually needs: *to disappear*. That's the gap Tally is trying to fit into.

---

## 05 · Your biggest unknown

**Is "one tap, honest counts, no gamification" sticky enough?** Big habit apps use streaks-as-points, badges, and social features to keep people coming back. I'm choosing not to build those — the bet is that the right surface area + fast logging + a plain streak counter is enough. If I'm wrong, Tally gets used for two weeks and abandoned like everything else.

The way I'll find out: use it myself for a few weeks, measure whether I keep opening it, and talk to the two users in `docs/research/` after they've tried it.

---

## 06 · Open questions

Things still unresolved — the roadblocks this project is actively working through.

- **How much streak = too much streak?**
  A plain counter (🔥 12) seems fine, but at what number should the app actually celebrate? Milestones at 7/21/50/100 are a guess, not a tested number. `undecided`

- **What does the empty state do on day zero?**
  New user, no habits, no entries. Push them into the library? Prompt a one-liner "What's one thing you want to do daily"? `open`

- **Reminders vs. notification fatigue.**
  If every habit nudges, the user mutes everything. Default to no reminders and let the user opt in? Or default to one summary nudge per day? `open risk`

- **Calendar integration — nice-to-have or necessary?**
  Writing habits into Outlook/Google/Apple is in requirements (#8), but the usability win is unproven. Could be cut from v1. `unvalidated`

---

## 07 · Requirements

The eight requirements driving the build. Each one is a user-visible promise, and each one is represented in the clickable demo.

1. **Log in, and the app remembers you.** Email + password via Django's built-in auth (Argon2 password hashing, signed session cookie). Session survives reloads. First-run shows the welcome screen; returning users land on Today.
2. **Preset habit templates.** A seeded library: drink water, workout, get outside, stretch, sleep by 11pm, take medication, read 10 pages, study, learn something new, practice, meditate 5 min, gratitude, journal one line. Each template has a suggested target and unit that the user can change in the habit form — templates are starting points, not caps. The user can also build a custom habit from scratch.
3. **Prompt the user for what they want to track, and let them change it later.** A habit form ("outline") covering name, why, target + unit, cadence, reminder time. Validation on name and target. The same form opens for editing any existing tracker — users can change the target (how many pages, how long outside, how many minutes stretching), the unit, the cadence, or the reminder time at any point, without losing their streak history.
4. **Save user input, synced across devices.** Trackers and daily entries persist in Postgres (Railway). Entries are logged with one tap; writes are optimistic and queue offline.
5. **Reminder notifications.** Push at each habit's scheduled time via Web Push. Permission ask deferred until after the user has logged at least one habit.
6. **Streak notifications.** Push at milestones (7, 21, 50, 100 consecutive days). Computed from entries at write time.
7. **PWA home-screen install.** Manifest, service worker, offline shell. Also: installable **per-tracker URLs** so a single habit can live on the home screen as its own icon.
8. **Connect calendars.** Outlook and Google via OAuth; Apple via a per-user ICS subscription URL. One recurring free-busy event per habit.

Empty state and error state are required for every screen that touches these — see the "Behind this screen" panels in the demo and the per-screen notes in [docs/design/ui-notes.md](design/ui-notes.md).

---

## 08 · Non-goals

Things Tally deliberately will **not** do, so the surface stays small:

- No shareable streak graphics.
- No social features — no friends, no feeds, no leaderboards.
- No AI "coach" that nags or writes habits for you.
- No desktop-first UX — the web app works on desktop, but every design decision is made for the phone first.

---

*Tally — Product Requirements Document.*
