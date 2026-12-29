# Test plan

**Project:** Tally — habit tracker
**Last verified:** 2026-11-30, full suite green

Run the suite:

```bash
python manage.py test
```

298 tests, ~25 seconds on SQLite, all committed.

---

## 1 · The MVP slice

The smallest thing a real person can do end to end, with nothing imagined:

> Sign up and verify → add a habit from the library → commit to it this
> morning → tap it done → see the streak move.

That is the flow to screen-record. Everything in §2 below that sits
outside this slice is built and working, but it is **not** what the slice
rests on, and the triage in §4 treats it accordingly.

Requirements come from [docs/02-prd.md §07](02-prd.md). Phase-level
acceptance criteria were written per build phase.

**Where the tests came from.** `apps/habits/test_logging_criteria.py` was
written from the Phase E acceptance criteria *before*
reading the implementation — each criterion is quoted in the docstring of
the test that checks it (`test_E1_…`, `test_E4_…`, `test_S1_…`). That file
is the model. The older `apps/habits/tests.py` grew alongside the code and
is, honestly, more implementation-shaped; §5 shows where that cost us.

---

## 2 · Coverage map

Legend: **Covered** = a test asserts the promise. **Partial** = covered at
the seam, not end to end. **Not covered** = deliberate, see §4.

### R1 · Log in, and the app remembers you — **Covered** · in slice

| Acceptance criterion | Test |
|---|---|
| Email is the identifier, normalized | `accounts.UserModelTests.test_email_is_lowercased_and_required` |
| Passwords hashed with Argon2 | `accounts.UserModelTests.test_password_is_hashed_with_argon2` |
| Sign-up creates user + profile | `accounts.SignUpViewTests.test_sign_up_creates_user_and_profile` |
| Duplicate email rejected | `accounts.SignUpViewTests.test_sign_up_rejects_duplicate_email` |
| Weak password rejected | `accounts.SignUpViewTests.test_sign_up_rejects_short_password` |
| Verification token flips `email_verified_at` | `accounts.EmailVerificationTests.test_valid_token_flips_verified_at` |
| Tampered token rejected | `accounts.EmailVerificationTests.test_tampered_token_rejected` |
| Unverified users cannot reach app views | `accounts.EmailVerificationTests.test_verified_email_required_decorator_blocks_unverified` |
| Session survives; Today requires sign-in | `habits.test_logging_criteria.TodayViewCriteria.test_E3_requires_sign_in` |

### R2 · Preset habit templates — **Covered** · in slice

| Acceptance criterion | Test |
|---|---|
| Library seeds the full template set | `habits.SeedTemplatesTests.test_seed_creates_all_templates` |
| Re-seeding is safe | `habits.SeedTemplatesTests.test_seed_is_idempotent` |
| Admin edits survive a re-seed | `habits.SeedTemplatesTests.test_seed_preserves_admin_edits_by_default` |
| `--force` overrides admin edits | `habits.SeedTemplatesTests.test_seed_force_overwrites_admin_edits` |
| Retired templates disappear | `habits.SeedTemplatesTests.test_seed_deletes_retired_slugs` |
| Search by name / description | `habits.LibrarySearchTests.test_search_by_name_returns_subset`, `…test_search_by_description_returns_subset` |
| HTMX search returns a partial, not a page | `habits.LibrarySearchTests.test_htmx_request_returns_partial_only` |
| **Empty state:** no matches | `habits.LibrarySearchTests.test_no_matches_shows_empty_state` |
| Library is gated on sign-in and verification | `habits.LibraryAccessTests.test_anonymous_user_redirected_to_sign_in`, `…test_unverified_user_redirected_to_verification_sent` |

### R3 · Prompt for what to track, and let them change it later — **Covered** · in slice

| Acceptance criterion | Test |
|---|---|
| Blank form renders | `habits.HabitNewViewTests.test_get_blank_form` |
| Template prefills the form | `habits.HabitNewViewTests.test_get_with_template_prefills_form` |
| Creating from a template links it | `habits.HabitNewViewTests.test_post_from_template_links_template` |
| Create from scratch | `habits.HabitNewViewTests.test_post_creates_tracker` |
| **Validation:** blank name rejected | `habits.HabitNewViewTests.test_blank_name_rejected` |
| **Validation:** zero target rejected | `habits.HabitNewViewTests.test_zero_target_rejected` |
| **Validation:** missing cadence rejected | `habits.HabitNewViewTests.test_missing_cadence_rejected` |
| Target / unit / reminder editable later | `habits.HabitEditViewTests.test_can_change_target`, `…test_can_change_unit`, `…test_can_add_reminder_time` |
| Editing does not destroy history | `habits.HabitEditViewTests.test_edit_does_not_reset_created_at` |
| Archive keeps history, hides from Today | `habits.HabitArchiveViewTests.test_post_sets_archived_at`, `…test_archived_tracker_hidden_from_today` |
| **Edge:** bad template slug still renders | `habits.HabitNewViewTests.test_get_with_bad_template_slug_still_renders_blank` |
| **Edge:** archiving twice | `habits.HabitArchiveViewTests.test_already_archived_shows_error` |

### R4 · Save user input, synced across devices — **Covered**, except offline · in slice

This is the core of the slice and the most heavily tested requirement.

| Acceptance criterion | Test |
|---|---|
| One entry per tracker per day (DB constraint) | `test_logging_criteria.EntryModelCriteria.test_E1_one_entry_per_tracker_per_day` |
| Different trackers may share a day | `…EntryModelCriteria.test_E1_same_day_different_trackers_allowed` |
| One tap writes an entry | `…UpsertEntryCriteria.test_E2_creates_entry_for_tracker_and_date` |
| A tap defaults to the target | `…UpsertEntryCriteria.test_E2_default_value_is_the_target` |
| Tapping twice updates, never duplicates | `…UpsertEntryCriteria.test_E2_second_call_updates_not_duplicates`, `…TapToLogCriteria.test_E4_tapping_twice_never_creates_two_entries` |
| Tap returns the swapped row, no reload | `…TapToLogCriteria.test_E4_tap_returns_updated_row_partial` |
| Data round-trips to the database | `…TapToLogCriteria.test_D_entry_round_trips_to_database` |
| Three taps log three habits | `…TapToLogCriteria.test_S1_three_taps_log_three_habits` |
| "Today" is the user's local day | `…TapToLogCriteria.test_E5_today_is_the_users_local_day_not_the_servers` |
| Today joins rows to today's entries | `…TodayViewCriteria.test_E3_rows_are_joined_to_todays_entries` |
| **Edge:** yesterday's entry ≠ done today | `…TodayViewCriteria.test_E3_yesterdays_entry_does_not_mark_today_done` |
| **Empty state:** no habits yet | `…TodayViewCriteria.test_E7_empty_state_when_no_trackers` |
| **Negative:** anonymous tap writes nothing | `…TapToLogCriteria.test_E4_anonymous_tap_is_bounced_and_writes_nothing` |
| Offline queue | **Partial** — see §4 |

**Streak math** (pure functions, no DB):

| Acceptance criterion | Test |
|---|---|
| Empty history | `…StreakCriteria.test_E5_empty` |
| Single day | `…StreakCriteria.test_E5_single` |
| Consecutive run | `…StreakCriteria.test_E5_consecutive_run` |
| **Edge:** broken by one missed day | `…StreakCriteria.test_E5_broken_by_one_missed_day` |
| **Edge:** un-logged today doesn't break a live streak | `…StreakCriteria.test_E5_unlogged_today_does_not_break_a_live_streak` |
| **Edge:** stale streak reads zero | `…StreakCriteria.test_E5_stale_streak_is_zero` |
| **Edge:** DST boundary | `…StreakCriteria.test_E5_dst_boundary_does_not_split_a_streak` |
| Cadence skips off-days | `…StreakCriteria.test_E5_weekdays_cadence_skips_the_weekend` |
| Armed-day model matches legacy behavior | `habits.StreakMathBackwardCompatTests` |

**Authorization** — the rule I care most about, proved with two seeded users:

| Acceptance criterion | Test |
|---|---|
| Today shows only your habits | `habits.CrossUserIsolationTests.test_today_shows_only_signed_in_users_trackers` |
| Cannot read another user's edit page | `…test_alice_cannot_GET_bobs_edit_page` |
| Cannot write another user's habit | `…test_alice_cannot_POST_to_bobs_edit_endpoint` |
| Cannot archive another user's habit | `…test_alice_cannot_POST_archive_on_bobs_tracker` |
| Cannot log against another user's habit | `…test_alice_cannot_log_entry_on_bobs_tracker` |
| Service layer refuses a foreign tracker | `test_logging_criteria.UpsertEntryCriteria.test_E2_refuses_someone_elses_tracker` |
| Foreign tracker 404s and writes nothing | `…CrossUserEntryAuthzCriteria.test_E9_post_to_other_users_tracker_is_404_and_writes_nothing` |
| **Edge:** nonexistent tracker 404s | `…CrossUserEntryAuthzCriteria.test_E9_nonexistent_tracker_is_404` |
| **Edge:** archived tracker cannot be logged | `…CrossUserEntryAuthzCriteria.test_E9_archived_tracker_cannot_be_logged` |
| Other users' entries never reach Stats | `…StatsCriteria.test_E6_stats_ignores_other_users_entries` |
| PWA manifest can't leak another user's habit | `habits.CrossUserPwaIsolationTests` |
| Push subscriptions scope to the signed-in user | `push.CrossUserSubscriptionIsolationTests` |
| Calendar connections scope to their owner | `calendars.CrossUserCalendarIsolationTests` |

### R5 · Reminder notifications — **Partial** · outside slice

| Acceptance criterion | Test |
|---|---|
| Subscribe stores a subscription | `push.SubscribeViewTests.test_subscribe_creates_row` |
| Re-subscribing same endpoint is idempotent | `…test_subscribe_is_idempotent_per_endpoint` |
| **Negative:** missing fields rejected | `…test_subscribe_rejects_missing_fields` |
| **Negative:** malformed JSON rejected | `…test_subscribe_rejects_bad_json` |
| **Negative:** anonymous subscribe rejected | `…test_subscribe_requires_login` |
| Reminder fires in the right time bucket | `push.SendRemindersTests.test_dry_run_reports_matched_trackers` |
| Already-logged habits are not nagged | `push.SendRemindersTests.test_already_logged_today_skipped` |
| Morning push respects the user's set time | `push.MorningPushCommandTests.test_fires_at_configured_morning_time` |
| **Edge:** silent outside the bucket | `…test_does_not_fire_outside_bucket` |
| **Edge:** skipped if already picked | `…test_skips_user_who_already_picked_today` |
| **Edge:** respects notifications-off | `…test_skips_user_with_notifications_disabled` |
| 4 PM nag fires / stays silent correctly | `push.AfternoonNagCommandTests` |
| **Edge:** dead subscription (HTTP 410) is deleted | `push.SendPushServiceTests.test_410_response_deletes_subscription` |
| **Negative:** missing VAPID keys raise cleanly | `…test_missing_keys_raises_push_disabled` |
| Actual delivery to a device | **Not covered** — see §4 |

### R6 · Streak notifications — **Partial** · outside slice

| Acceptance criterion | Test |
|---|---|
| Milestone hook fires on a qualifying write | `push.StreakMilestoneTests.test_milestone_hook_called_after_upsert` |
| Correct milestone thresholds / real delivery | **Not covered** — see §4 and §6 |

### R7 · PWA home-screen install — **Partial** · outside slice

| Acceptance criterion | Test |
|---|---|
| Manifest is valid JSON with the right MIME | `habits.ManifestViewTests.test_base_manifest_is_valid_json_with_pwa_mime` |
| Per-habit manifest overrides name + start URL | `…test_manifest_with_tracker_slug_overrides_name_and_start_url` |
| Manifest lists 192/512 PNGs + a maskable icon, all files exist | `…test_manifest_lists_png_icons_android_can_install` |
| iOS home-screen icon is a 180px PNG, not SVG | `…test_apple_touch_icon_is_a_png_ios_will_use` |
| **Negative:** another user's slug falls back | `…test_manifest_with_other_users_slug_falls_back_to_base` |
| **Negative:** anonymous falls back | `…test_manifest_unauthenticated_with_tracker_falls_back_to_base` |
| Service worker is root-scoped with JS MIME | `habits.ServiceWorkerViewTests` |
| Offline page renders | `habits.OfflineViewTests.test_offline_page_renders` |
| Install walkthrough covers both platforms | `habits.PwaInstallWalkthroughTests.test_renders_both_platforms` |
| Per-habit focus page is owner-only | `habits.TrackerFocusViewTests.test_404_for_other_users_slug` |
| A real install on a real phone | **Not covered** — see §4 |

### R8 · Connect calendars — **Partial** · outside slice

| Acceptance criterion | Test |
|---|---|
| OAuth tokens encrypted at rest | `calendars.FernetCryptoTests` |
| ICS feed serves a valid subscription | `calendars.IcsFeedTests` |
| Expired tokens refresh | `calendars.TokenRefreshTests` |
| Sync is debounced | `calendars.DebouncedSyncTests` |
| One event per habit | `calendars.SyncUserTests` |
| Unconfigured provider degrades gracefully | `calendars.SettingsPageTests` |
| A real Google / Microsoft round trip | **Not covered** — see §4 |

---

## 3 · Negative, empty, and edge cases

Collected here because every feature needs an empty state and an error state.

**Empty states:** no habits yet on Today (`test_E7_empty_state_when_no_trackers`);
no library search matches (`test_no_matches_shows_empty_state`); Stats with no
data (`test_E6_stats_with_no_data_renders`); empty streak history (`test_E5_empty`).

**Negative / rejection:** anonymous tap writes nothing; foreign tracker 404s;
archived tracker refuses writes; duplicate email; short password; tampered
verification token; blank name; zero target; missing cadence; malformed push
JSON; missing push fields; unauthenticated subscribe; the removed timezone
endpoint can't move a user off Eastern
(`accounts.EasternTimezoneTests.test_timezone_endpoint_is_gone`);
GET on a POST-only endpoint (`learn` and `habits` `…test_get_rejected`).

**Edges:** DST boundary inside a streak; un-logged today not breaking a live
streak; yesterday's entry not satisfying today; double-tap idempotency;
time-bucket boundaries for all three cron commands; dead push subscription
(HTTP 410); re-seeding templates over admin edits.

---

## 4 · What I chose not to cover, and why

Triage, not apology. Each line is a deliberate call.

**1 · Real Web Push delivery to a device.** Covered to the seam: subscription
storage, bucket matching, skip logic, and 410 cleanup are all tested, with
`pywebpush` mocked. Delivery itself depends on Apple's and Google's push
services, a real browser grant, and HTTPS — none reproducible in a test
runner. *Verified by hand instead* on a real iPhone during Phase G.

**2 · Real PWA installation.** Everything the browser *reads* to decide
installability is tested (manifest validity, MIME type, per-habit overrides,
root-scoped service worker). The install itself is an OS-level action with no
test hook. *Verified by hand* on iOS and Android during Phase F.

**3 · Live OAuth against Google / Microsoft.** Token encryption, refresh,
debounce, and sync are tested against mocked provider responses. Driving a
real consent screen would require live credentials in CI and a human clicking
"Allow" — and would make the suite fail whenever a provider has an outage.

**4 · The offline write queue.** This is the weakest spot I am knowingly
shipping. The test (`test_E8_service_worker_served_from_origin_root_and_knows_the_entries_endpoint`)
proves the service worker is served correctly and references the entries
endpoint — it does **not** prove a failed POST is queued and replayed.
Doing so needs a browser automation harness driving a real service worker
with the network cut. Out of budget; flagged honestly here rather than
papered over.

**5 · Service worker cache-invalidation behavior.** Same reason — needs a
real browser.

**6 · Visual / CSS regression.** No snapshot testing. The design is verified
against `tally-demo.html` by eye. A broken layout is embarrassing but visible
and quickly fixable; a broken authz rule is neither, which is where the
testing effort went instead.

**7 · Load and concurrency.** Single-user-scale project. Not relevant to the
MVP slice.

**8 · Django's own framework behavior.** No tests that ORM saves work or that
`login_required` redirects. Testing the framework is not testing my app.

---

## 5 · Proving the suite actually fails

Mutations on covered paths, suite run, reverted.
All four were run on 2026-11-30 against the full 296-test suite.

| # | Mutation | Result | Tests that caught it |
|---|---|---|---|
| 1 | `TrackerManager.for_user` → `self.all()` (drop the owner filter) | 🔴 **4 failures** | `test_alice_cannot_GET_bobs_edit_page`, `…POST_to_bobs_edit_endpoint`, `…GET_bobs_archive_confirmation`, `…POST_archive_on_bobs_tracker` |
| 2 | `TrackerManager.active_for_user` → drop `user=user` | 🔴 **4 failures** | `test_E9_post_to_other_users_tracker_is_404_and_writes_nothing`, `test_E2_refuses_someone_elses_tracker`, `test_alice_cannot_log_entry_on_bobs_tracker`, `test_today_shows_only_signed_in_users_trackers` |
| 3 | `upsert_entry`: hit test `>=` → `>` | 🟡 **1 failure** | `ConditionObligationFlowTests.test_logging_target_resolves_open_obligation` only |
| 4 | `current_streak`: remove the un-logged-today grace step | 🔴 **3 failures** | `test_E5_unlogged_today_does_not_break_a_live_streak`, `test_un_logged_today_does_not_break_current_streak`, `test_current_streak_counts_grace_dates_as_hits` |
| 5 | `prod.py`: remove the required `SECRET_KEY`, letting base.py's committed fallback through | 🔴 **2 failures** | `test_prod_refuses_to_boot_without_a_secret_key`, `test_prod_never_uses_the_committed_dev_fallback` |

All five reverted; suite re-verified green (299 tests, `OK`).

Mutations 1–4 were run on 2026-11-30; mutation 5 was added on 2026-12-01
with the security fix in issue #48.

**Mutation 1 vs 2 taught me something.** They look like the same rule but are
two different filters, and mutating one left the other's tests green. The
authz rule has two independent enforcement points, and the suite only proves
that because both are separately exercised.

**Mutation 3 is the real finding, and it is a weakness.** Changing the hit
comparison from `>=` to `>` means a tap that lands *exactly* on the target no
longer counts as a hit — which is the single most common case in the app,
since one tap defaults the value to exactly the target. That should have
failed loudly. It was caught by exactly one test, and that test is about
conditional-habit obligations, not about logging. **None of the AC-derived
logging criteria tests assert the boundary.** The core semantic is protected
by accident rather than on purpose. Logged as a follow-up in §6.

---

## 6 · Known gaps and follow-ups

1. **Add a boundary test for `value == target`** asserting that an
   exactly-on-target tap counts as a hit, arms the day, and advances the
   streak. This is the gap mutation 3 exposed and the highest-value test I
   could add next. *(One test, maybe ten lines.)*
2. **`test_E4_tapping_twice_never_creates_two_entries` is a weak test.** It
   asserts `assertLessEqual(Entry.objects.filter(tracker=t).count(), 1)`,
   which is satisfied by **zero** entries — so it passes even if logging is
   completely broken. It should assert the exact count is 1. Caught in the
   D11 writeup (`Claude outputs/d11-log.md` §2) by reading rather than by
   running, which is a reminder that mutation testing finds *some* weak
   tests and reading finds others. My four mutations did not catch this one.
3. **Offline queue is untested behavior** (§4.4). Either build a browser
   harness or stop claiming "writes queue offline" in the PRD. My preference
   is to narrow the claim.
4. **R6 thresholds are untested.** The milestone *hook* is proven to fire,
   but nothing asserts that 7/21/50/100 are the days it fires on.
5. **Settings tests are easy to write vacuously.** The first version of
   `apps/common/tests.py` passed under its own mutation twice over: once
   because `config.settings.base` stayed cached in `sys.modules`, and again
   because a missing `DATABASE_URL` raised the same `ImproperlyConfigured`
   the test was asserting, so it passed for the wrong reason. Both are fixed
   and documented in the test's own docstrings. Any future settings test
   should be mutation-checked before it is trusted.
6. **`apps/habits/tests.py` is implementation-shaped.** It grew alongside the
   code rather than from criteria. It is valuable regression cover, but
   mutation 3 is the kind of thing it will keep missing. New work should
   follow the `test_logging_criteria.py` pattern instead.
