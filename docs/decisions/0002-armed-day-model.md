# ADR 0002 — Armed-day model: commit-then-enforce replaces cadence-enforces

**Status:** Draft — awaiting review
**Date:** 2026-11-11
**Decider:** Kyle Tasker

---

## Context

Through Phase M.2.1 Tally's behavior model has been *cadence-enforced*: a habit's `cadence` field defines which weekdays are "required," and the streak breaks when a required day isn't logged. This punishes bad days whether or not the user ever committed to that day — life gets in the way, streak dies, user feels like they failed, uses the app less.

The new behavior model is *commit-then-enforce*:

1. Each morning (at a user-set time), Tally pushes "Pick today's habits."
2. The user confirms or edits a list of habits they commit to today — those become **armed** for the day.
3. Only armed habits count against the streak. Only armed-and-missed habits trigger carrot/stick consequences at end-of-day rollover.
4. If the user never picks for a day, nothing is at stake and nothing is lost.
5. For users who want strict behavior ("I always work out Mon/Wed/Fri regardless of mood"), each tracker has an **auto-arm pattern** — if today matches, that habit is pre-armed with no action required.
6. Retroactive just-do-it: logging a non-armed habit silently arms it for today, so a user can still get credit for logging in the evening without the morning ritual.

This is a product pivot from "tracker that enforces a schedule" to "daily commitment tool with an optional schedule template."

## Options considered

### Data model options

1. **Repurpose `Tracker.cadence` as the armed pattern + add an `ArmedDay(tracker, date)` row per committed day.** Cadence string stays in use; its meaning shifts from "required" to "suggested auto-arm template."
2. **Add a separate `Tracker.auto_arm_days` CharField alongside `cadence`.** Cadence becomes a purely informational "suggested rhythm" label; auto-arm is the enforced thing.
3. **Compute armed state on the fly from `Entry` rows and a per-user `morning_commit_log` table.** No `ArmedDay` model — "armed" = "there's a commit record for this date." Harder to query, no schema cost.

### Streak math options

A. **`current_streak` + `longest_streak` take an `armed_dates` kwarg** (walk backward over armed dates instead of over required-by-cadence dates). Mirrors the `grace_dates` kwarg we added in M.2 — minimal API shock.

B. **Replace the walk entirely with a SQL-backed `ArmedDay` + `Entry` join.** Faster at scale but obscures the logic; we'd lose the pure-function tests.

### Sub-phasing

- **R as one phase** — all of it ships in a single commit.
- **R.1 (schema + migration + new math) → R.2 (pick-today UI + onboarding) → R.3 (morning push + 4 PM nag + cron).** Each reviewable and testable on its own.

## Decision

- **Option 2 for the data model.** New `Tracker.auto_arm_days` CharField (same letter format as `cadence`: e.g. `"MWRF"`, `""`). `Tracker.cadence` is retired as enforcement — it survives only as a display label (e.g. the day-letter strip on the Today row keeps showing suggested days) and may be deleted in a future phase once nothing reads it. New `ArmedDay(tracker, armed_date, is_auto_armed)` model — one row per committed day. New `User.morning_push_time TimeField` with a sensible default (9 AM local).
- **Option A for streak math.** Add `armed_dates` kwarg to `current_streak`, `longest_streak`, `completion_rate`. The walk now iterates armed dates (strictly subset of calendar dates) and counts a day as a hit if it's armed AND has an Entry at or above target.
- **Sub-phase as R.1 → R.2 → R.3.** Each ships as its own issue with its own commit so the schema change can roll out invisibly before any UI change.

## Streak math walkthroughs

For a daily cadence with auto_arm_days = "MWF", starting 2026-11-01 (Sun):

| Date | Day | Auto-armed? | Picked by user? | Entry? | Armed row? | Counts? |
|---|---|---|---|---|---|---|
| Nov 2 Mon | M | yes | n/a | 1 ≥ target | yes (auto) | hit |
| Nov 3 Tue | T | no  | no (slept through push) | no | no | not required |
| Nov 4 Wed | W | yes | n/a | no | yes (auto) | **miss → streak break** |
| Nov 5 Thu | R | no  | yes (added manually) | 1 ≥ target | yes (manual) | hit |
| Nov 6 Fri | F | yes | n/a | 1 ≥ target | yes (auto) | hit |
| Nov 7 Sat | S | no  | no | no | no | not required |

Streak as of Nov 7 = 2 (Thu + Fri). Wed was armed-and-missed = streak break. Tue and Sat never armed = no impact.

**Retroactive arming:** If on Tue at 10 PM the user logs the habit, `upsert_entry` creates an ArmedDay row for Tue (is_auto_armed=False) *and* the Entry row. Tue now counts as a hit retroactively.

**Grace from M.2 still works:** Wed's auto-armed miss triggers a ConditionObligation if the source has a skipped-condition. If the target gets logged within grace days, Wed is added to the tracker's `grace_dates` and the streak repair logic from M.2 applies.

## Implementation phasing

- **Phase R.1 — Schema + math (no UI change).**
  - New fields: `Tracker.auto_arm_days`, `User.morning_push_time`.
  - New model: `ArmedDay(tracker, armed_date, is_auto_armed)`.
  - Data migration: for every existing Tracker, copy its `cadence` into `auto_arm_days` (interpreting "daily" → "MTWRFSU", etc.). For every historical Entry whose value >= target, insert an ArmedDay row for its date. This preserves every existing streak exactly.
  - Streak math rewrite: `is_required(date, cadence)` stays available for the day-strip UI, but all streak callers switch to `is_armed(tracker, date)` (reads ArmedDay rows).
  - New service: `services/arming.py` with `arm_today_automatically(user)`, `arm_for_date(tracker, date, is_auto)`, `is_armed(tracker, date)`.
  - **Today view implicitly auto-arms**: on GET, for each tracker with `auto_arm_days` matching today, create the ArmedDay row if not already present. This replaces the "cadence applies today" behavior with zero user-visible change.
  - `upsert_entry` silently arms when logging a non-armed habit.
  - `daily_rollover` walks armed-and-missed, not required-and-missed.
  - Tests: streak backward-compat (existing tests should pass unchanged after the data migration seeds historical ArmedDays), retroactive-log behavior, auto-arm triggers on first Today load of the day.
  - **Zero UI change, zero new pushes.** This phase is an invisible refactor that must leave every existing user's streak numbers identical.

- **Phase R.2 — Pick-today UI + onboarding morning-time selector.**
  - New view + template: `/today/pick/` (the morning review screen). Listed trackers with auto-armed ones pre-checked. User can add/remove. Submit persists ArmedDay rows for today.
  - New row in Settings → Notifications: "Morning planning time" TimeField editable.
  - First-session onboarding step (post-email-verification): ask for morning time before dropping user into Today.
  - Today screen gains a subtle "Review today's habits" link if the user has habits with no ArmedDay for today yet.

- **Phase R.3 — Morning push + 4 PM nag cron.**
  - New management command `morning_push` — bucket-matched to each user's `morning_push_time`. Pushes "Pick today's habits" with a tap-through to `/today/pick/`.
  - New management command `afternoon_nag` — runs at local 16:00 bucket. If user has NO armed habits for today and has at least one tracker, pushes "Pick today's habits."
  - Both crons registered in `railway.toml` at `*/5 * * * *` with user-local bucket-matching inside the command.
  - Tests: morning push fires exactly once per user at their morning_push_time; nag fires exactly once at 4 PM if nothing armed; neither fires if the user has already picked.

## Open questions

1. **Does `cadence` eventually get deleted, or stay as the suggested-rhythm label?** Leaning stay — the day-letter strip on the Today row looks better with a reference pattern to compare armed-days against.
2. **What's the push payload for the morning planning push — bare "Pick today's habits" or list the habit names ("Pick: workout, read, water")?** Payload size limits say keep it short; I'd default to bare + show names only in the opened view.
3. **Should the morning push be *skippable* for users who always auto-arm everything?** If a user's trackers all have `auto_arm_days` set, they don't need to pick — the morning push would be noise. R.3 should check: if every active tracker has auto-arm matching today, skip the push.

## Risks

- **Migration bug on seeded data.** The one-time data migration converts every historical Entry into an ArmedDay. If this is wrong, every user's streak numbers shift. Mitigation: write the migration as a transaction, test it against a Postgres dump of prod before deploying, keep a backup.
- **Silent auto-arming on page load has surprising invariants.** If a user opens Today at 11:50 PM, we auto-arm. At midnight the day rolls over and nothing is armed yet. That's fine but worth documenting.
- **Streak numbers may still shift for edge users.** If a user had a tracker with `cadence="weekdays"` but was religiously logging on weekends too, their "longest streak" was underselling them; now it might change. Need to flag this in the release notes.
