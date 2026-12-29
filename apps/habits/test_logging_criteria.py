"""
Phase E (Logging + Today + stats) tests, written from the acceptance criteria
-- NOT from reading the implementation. One test per criterion;
the criterion each one checks is quoted in its docstring.

Criteria (Phase E):
  E1  `Entry` model + unique (tracker, entry_date)
  E2  `upsert_entry(user, tracker_id, date)` -- the one function that writes an entry
  E3  `TodayView` server-renders today's rows (joined to today's entries)
  E4  Tap-to-log: POST /habits/<id>/entries/ returns the updated row (HTMX swap)
  E5  streaks pure function: empty, single, broken-by-one, DST, midnight TZ
  E6  `StatsView` shows the longest streak
  E7  Empty state (no trackers yet) on Today
  E8  Offline state: service worker queues failed POSTs
  E9  Authz: user A cannot write entries against user B's trackers
  S1  "I open Today, tap three habits ... close the app"
  S3  "I open Stats and see which habit is my longest streak"
  D   "Done when entries round-trip through Postgres ..."
"""
import re
from datetime import date, datetime, timedelta, timezone as dt_timezone
from unittest import mock

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.preferences import set_pref
from apps.habits.models import Entry, Tracker
from apps.habits.services import logging as logging_service
from apps.habits.services.streaks import current_streak, longest_streak
from apps.habits.services.time import user_today

User = get_user_model()
HX = {"HTTP_HX_REQUEST": "true"}


def make_user(email="a@example.com"):
    u = User.objects.create_user(
        email=email, password="correcthorse77", email_verified_at=timezone.now()
    )
    set_pref(u, "onboarded_r2", True)  # skip the morning-time onboarding redirect
    return u


def make_tracker(user, name="Drink water", target=8, unit="cups", **extra):
    return Tracker.objects.create(user=user, name=name, target=target, unit=unit, **extra)


def row_html(page_html, tracker_id):
    """The slice of the Today page belonging to one habit row."""
    start = page_html.index(f'id="habit-row-{tracker_id}"')
    nxt = page_html.find('id="habit-row-', start + 10)
    return page_html[start: nxt if nxt != -1 else len(page_html)]


class EntryModelCriteria(TestCase):
    def test_E1_one_entry_per_tracker_per_day(self):
        """E1: unique (tracker, entry_date)."""
        u = make_user()
        t = make_tracker(u)
        d = user_today(u)
        Entry.objects.create(tracker=t, entry_date=d, value=1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Entry.objects.create(tracker=t, entry_date=d, value=2)

    def test_E1_same_day_different_trackers_allowed(self):
        """E1: uniqueness is per tracker, not global per date."""
        u = make_user()
        d = user_today(u)
        Entry.objects.create(tracker=make_tracker(u, "A"), entry_date=d, value=1)
        Entry.objects.create(tracker=make_tracker(u, "B"), entry_date=d, value=1)
        self.assertEqual(Entry.objects.count(), 2)


class UpsertEntryCriteria(TestCase):
    def setUp(self):
        self.u = make_user()
        self.t = make_tracker(self.u, target=8)
        self.today = user_today(self.u)

    def test_E2_creates_entry_for_tracker_and_date(self):
        """E2: upsert_entry(user, tracker_id, date) writes the entry."""
        e = logging_service.upsert_entry(self.u, self.t.id, self.today)
        self.assertEqual((e.tracker_id, e.entry_date), (self.t.id, self.today))
        self.assertEqual(Entry.objects.count(), 1)

    def test_E2_default_value_is_the_target(self):
        """E2/S1: one tap means done -> value defaults to the target."""
        e = logging_service.upsert_entry(self.u, self.t.id, self.today)
        self.assertEqual(e.value, 8)

    def test_E2_second_call_updates_not_duplicates(self):
        """E1+E2: calling twice for the same day keeps a single, updated row."""
        logging_service.upsert_entry(self.u, self.t.id, self.today, value=3)
        logging_service.upsert_entry(self.u, self.t.id, self.today, value=5)
        self.assertEqual(Entry.objects.count(), 1)
        self.assertEqual(Entry.objects.get().value, 5)

    def test_E2_refuses_someone_elses_tracker(self):
        """E9: cannot write entries against another user's tracker."""
        other = make_user("b@example.com")
        with self.assertRaises(logging_service.TrackerNotOwned):
            logging_service.upsert_entry(other, self.t.id, self.today)
        self.assertEqual(Entry.objects.count(), 0)


class TapToLogCriteria(TestCase):
    def setUp(self):
        self.u = make_user()
        self.client.force_login(self.u)
        self.today = user_today(self.u)

    def url(self, t):
        return reverse("habits:log_entry", args=[t.id])

    def test_E4_tap_returns_updated_row_partial(self):
        """E4: POST /habits/<id>/entries/ returns the updated row for HTMX."""
        t = make_tracker(self.u, "Read", target=10, unit="pages")
        r = self.client.post(self.url(t), **HX)
        self.assertEqual(r.status_code, 200)
        body = r.content.decode()
        self.assertIn("Read", body)
        self.assertIn(f'id="habit-row-{t.id}"', body)
        self.assertIn("is-done", body)
        self.assertNotIn("<html", body.lower())  # a fragment, not a full page

    def test_D_entry_round_trips_to_database(self):
        """Done-when: entries round-trip (tap -> stored with target value, today)."""
        t = make_tracker(self.u, target=8)
        self.client.post(self.url(t), **HX)
        e = Entry.objects.get(tracker=t)
        self.assertEqual((e.entry_date, e.value), (self.today, 8))

    def test_S1_three_taps_log_three_habits(self):
        """S1: tap three habits -> three entries for today."""
        ts = [make_tracker(self.u, n) for n in ("Water", "Read", "Stretch")]
        for t in ts:
            self.assertEqual(self.client.post(self.url(t), **HX).status_code, 200)
        self.assertEqual(
            set(Entry.objects.filter(entry_date=self.today).values_list("tracker_id", flat=True)),
            {t.id for t in ts},
        )

    def test_E4_tapping_twice_never_creates_two_entries(self):
        """E1+E4: double-tap (flaky network retry) can't duplicate the day."""
        t = make_tracker(self.u)
        self.client.post(self.url(t), **HX)
        self.client.post(self.url(t), **HX)
        self.assertLessEqual(Entry.objects.filter(tracker=t).count(), 1)

    def test_E4_anonymous_tap_is_bounced_and_writes_nothing(self):
        """E4/E9: signed-out requests cannot write entries."""
        t = make_tracker(self.u)
        self.client.logout()
        r = self.client.post(self.url(t), **HX)
        self.assertIn(r.status_code, (302, 401, 403))
        self.assertEqual(Entry.objects.count(), 0)

    def test_E5_today_is_the_users_local_day_not_the_servers(self):
        """E5 (midnight TZ): 20:00 UTC Nov 16 is already Nov 17 in Tokyo."""
        self.u.profile.timezone = "Asia/Tokyo"
        self.u.profile.save()
        t = make_tracker(self.u)
        fake_now = datetime(2026, 11, 16, 20, 0, tzinfo=dt_timezone.utc)
        with mock.patch("django.utils.timezone.now", return_value=fake_now):
            self.client.post(self.url(t), **HX)
        self.assertEqual(Entry.objects.get(tracker=t).entry_date, date(2026, 11, 17))


class TodayViewCriteria(TestCase):
    def setUp(self):
        self.u = make_user()
        self.client.force_login(self.u)

    def test_E3_today_lists_each_active_habit(self):
        """E3: Today server-renders a row per habit."""
        a, b = make_tracker(self.u, "Water"), make_tracker(self.u, "Read")
        html = self.client.get(reverse("habits:today")).content.decode()
        self.assertIn(f'id="habit-row-{a.id}"', html)
        self.assertIn(f'id="habit-row-{b.id}"', html)

    def test_E3_rows_are_joined_to_todays_entries(self):
        """E3: the logged habit shows done; the unlogged one does not."""
        done, todo = make_tracker(self.u, "Water"), make_tracker(self.u, "Read")
        Entry.objects.create(tracker=done, entry_date=user_today(self.u), value=done.target)
        html = self.client.get(reverse("habits:today")).content.decode()
        self.assertIn("is-done", row_html(html, done.id))
        self.assertNotIn("is-done", row_html(html, todo.id))

    def test_E3_yesterdays_entry_does_not_mark_today_done(self):
        """E3: join is on *today's* entries only."""
        t = make_tracker(self.u)
        Entry.objects.create(tracker=t, entry_date=user_today(self.u) - timedelta(days=1), value=t.target)
        html = self.client.get(reverse("habits:today")).content.decode()
        self.assertNotIn("is-done", row_html(html, t.id))

    def test_E3_other_users_habits_never_appear(self):
        """E9: Today is scoped to the signed-in user."""
        other = make_tracker(make_user("b@example.com"), "Secret habit")
        html = self.client.get(reverse("habits:today")).content.decode()
        self.assertNotIn("Secret habit", html)
        self.assertNotIn(f'id="habit-row-{other.id}"', html)

    def test_E7_empty_state_when_no_trackers(self):
        """E7: no trackers -> a page, not a crash, with the empty-state."""
        r = self.client.get(reverse("habits:today"))
        self.assertEqual(r.status_code, 200)
        self.assertIn("empty-state", r.content.decode())

    def test_E3_requires_sign_in(self):
        """Story B: anons are bounced from Today."""
        self.client.logout()
        self.assertEqual(self.client.get(reverse("habits:today")).status_code, 302)


class CrossUserEntryAuthzCriteria(TestCase):
    """E9: 'user A cannot write entries against user B's trackers' -- non-negotiable."""

    def setUp(self):
        self.a, self.b = make_user("a@example.com"), make_user("b@example.com")
        self.bt = make_tracker(self.b, "B's habit")
        self.client.force_login(self.a)

    def test_E9_post_to_other_users_tracker_is_404_and_writes_nothing(self):
        r = self.client.post(reverse("habits:log_entry", args=[self.bt.id]), **HX)
        self.assertIn(r.status_code, (403, 404))
        self.assertEqual(Entry.objects.count(), 0)

    def test_E9_nonexistent_tracker_is_404(self):
        r = self.client.post(reverse("habits:log_entry", args=[999999]), **HX)
        self.assertEqual(r.status_code, 404)

    def test_E9_archived_tracker_cannot_be_logged(self):
        mine = make_tracker(self.a, "Old", archived_at=timezone.now())
        r = self.client.post(reverse("habits:log_entry", args=[mine.id]), **HX)
        self.assertIn(r.status_code, (403, 404))
        self.assertEqual(Entry.objects.count(), 0)


class StreakCriteria(TestCase):
    """E5: pure function, 'empty, single, broken-by-one, DST, midnight TZ'."""

    TODAY = date(2026, 11, 16)  # a Monday

    def days(self, *offsets):
        return [self.TODAY - timedelta(days=o) for o in offsets]

    def test_E5_empty(self):
        self.assertEqual(current_streak([], "daily", self.TODAY), 0)
        self.assertEqual(longest_streak([], "daily"), 0)

    def test_E5_single(self):
        self.assertEqual(current_streak(self.days(0), "daily", self.TODAY), 1)
        self.assertEqual(longest_streak(self.days(0), "daily"), 1)

    def test_E5_consecutive_run(self):
        hits = self.days(0, 1, 2, 3, 4)
        self.assertEqual(current_streak(hits, "daily", self.TODAY), 5)
        self.assertEqual(longest_streak(hits, "daily"), 5)

    def test_E5_broken_by_one_missed_day(self):
        hits = self.days(0, 1, 3, 4, 5)  # day 2 missed
        self.assertEqual(current_streak(hits, "daily", self.TODAY), 2)
        self.assertEqual(longest_streak(hits, "daily"), 3)

    def test_E5_unlogged_today_does_not_break_a_live_streak(self):
        hits = self.days(1, 2, 3)
        self.assertEqual(current_streak(hits, "daily", self.TODAY), 3)

    def test_E5_stale_streak_is_zero(self):
        self.assertEqual(current_streak(self.days(3, 4, 5), "daily", self.TODAY), 0)

    def test_E5_dst_boundary_does_not_split_a_streak(self):
        """US clocks fell back on 2026-11-01; five calendar days still = 5."""
        hits = [date(2026, 10, 30), date(2026, 10, 31), date(2026, 11, 1),
                date(2026, 11, 2), date(2026, 11, 3)]
        self.assertEqual(longest_streak(hits, "daily"), 5)
        self.assertEqual(current_streak(hits, "daily", date(2026, 11, 3)), 5)

    def test_E5_weekdays_cadence_skips_the_weekend(self):
        """Fri 13th + Mon 16th is an unbroken weekday streak."""
        hits = [date(2026, 11, 13), date(2026, 11, 16)]
        self.assertEqual(current_streak(hits, "weekdays", self.TODAY), 2)


class StatsCriteria(TestCase):
    def setUp(self):
        self.u = make_user()
        self.client.force_login(self.u)
        self.today = user_today(self.u)

    def log_run(self, tracker, n):
        for i in range(n):
            Entry.objects.create(
                tracker=tracker,
                entry_date=self.today - timedelta(days=i + 1),
                value=tracker.target,
            )

    def test_S3_stats_shows_longest_streak_value(self):
        """S3: Stats shows the longest streak (best habit's run)."""
        self.log_run(make_tracker(self.u, "Reading"), 6)
        self.log_run(make_tracker(self.u, "Water"), 2)
        html = self.client.get(reverse("habits:stats")).content.decode()
        m = re.search(r"🔥\s*(\d+)\s*</div>\s*<div class=\"stat__label\">Longest streak", html)
        self.assertIsNotNone(m, "Longest streak tile not found")
        self.assertEqual(m.group(1), "6")

    def test_S3_stats_names_the_habit(self):
        """S3: ... and tells you *which* habit it is."""
        self.log_run(make_tracker(self.u, "Reading"), 6)
        self.log_run(make_tracker(self.u, "Water"), 2)
        html = self.client.get(reverse("habits:stats")).content.decode()
        self.assertIn("Reading", html)

    def test_E6_stats_with_no_data_renders(self):
        r = self.client.get(reverse("habits:stats"))
        self.assertEqual(r.status_code, 200)

    def test_E6_stats_ignores_other_users_entries(self):
        other = make_user("b@example.com")
        self.log_run(make_tracker(other, "Not mine"), 9)
        html = self.client.get(reverse("habits:stats")).content.decode()
        self.assertNotIn("Not mine", html)


class OfflineQueueCriteria(TestCase):
    def test_E8_service_worker_served_from_origin_root_and_knows_the_entries_endpoint(self):
        """E8: the SW is the thing that queues failed POSTs to /habits/<id>/entries/.
        A Django test can only check the file is served and mentions the endpoint;
        it cannot prove the queue-and-replay behaviour (needs a real browser)."""
        r = self.client.get("/sw.js")
        self.assertEqual(r.status_code, 200)
        self.assertIn("javascript", r["Content-Type"])
        body = r.content.decode()
        self.assertIn("entries", body)
        self.assertRegex(body.lower(), r"sync|queue")
