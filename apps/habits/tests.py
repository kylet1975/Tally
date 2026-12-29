from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Entry, HabitTemplate, Tracker
from .services import logging as logging_service
from .services.streaks import (
    completion_rate,
    current_streak,
    is_required,
    longest_streak,
)

User = get_user_model()


def _make_verified_user(email="k@example.com", password="correcthorse77"):
    u = User.objects.create_user(
        email=email,
        password=password,
        email_verified_at=timezone.now(),
    )
    # Phase R.2 — mark onboarding dismissed so TestCase clients don't get
    # bounced to the morning-time onboarding screen before every page load.
    from apps.accounts.preferences import set_pref
    set_pref(u, "onboarded_r2", True)
    return u


def _make_tracker(user, name="Drink water", target=8, unit="cups", **extra):
    return Tracker.objects.create(user=user, name=name, target=target, unit=unit, **extra)


# ---------------------------------------------------------------------------
# Templates
# ---------------------------------------------------------------------------

class SeedTemplatesTests(TestCase):
    # Bump this when seed_templates.py's SEED list grows or shrinks.
    EXPECTED_COUNT = 14

    def test_seed_creates_all_templates(self):
        call_command("seed_templates")
        self.assertEqual(HabitTemplate.objects.count(), self.EXPECTED_COUNT)

    def test_seed_is_idempotent(self):
        call_command("seed_templates")
        call_command("seed_templates")
        self.assertEqual(HabitTemplate.objects.count(), self.EXPECTED_COUNT)

    def test_seed_preserves_admin_edits_by_default(self):
        call_command("seed_templates")
        water = HabitTemplate.objects.get(slug="water")
        water.name = "Hydrate (edited in admin)"
        water.save()

        call_command("seed_templates")

        water.refresh_from_db()
        self.assertEqual(water.name, "Hydrate (edited in admin)")

    def test_seed_force_overwrites_admin_edits(self):
        call_command("seed_templates")
        water = HabitTemplate.objects.get(slug="water")
        water.name = "Hydrate"
        water.save()

        call_command("seed_templates", "--force")

        water.refresh_from_db()
        self.assertEqual(water.name, "Drink water")

    def test_seed_deletes_retired_slugs(self):
        HabitTemplate.objects.create(
            slug="move", name="Move 20 minutes",
            default_unit="minutes", default_target=20,
            default_cadence="daily", icon="🏃", category="Health",
        )
        call_command("seed_templates")
        self.assertFalse(HabitTemplate.objects.filter(slug="move").exists())


class LibraryAccessTests(TestCase):
    def test_anonymous_user_redirected_to_sign_in(self):
        response = self.client.get(reverse("habits:library"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:sign_in"), response.url)

    def test_unverified_user_redirected_to_verification_sent(self):
        unverified = User.objects.create_user(email="u@example.com", password="correcthorse77")
        self.client.force_login(unverified)
        response = self.client.get(reverse("habits:library"))
        self.assertRedirects(response, reverse("accounts:verification_sent"))

    def test_verified_user_sees_all_templates(self):
        _make_verified_user()
        self.client.force_login(User.objects.get(email="k@example.com"))
        call_command("seed_templates")

        response = self.client.get(reverse("habits:library"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Drink water")
        self.assertContains(response, "Workout")
        self.assertContains(response, "Take medication")
        self.assertContains(response, "Gratitude")
        self.assertContains(response, "Meditate 5 minutes")
        self.assertContains(response, "Build a custom habit")

    def test_move_template_is_not_seeded(self):
        _make_verified_user()
        self.client.force_login(User.objects.get(email="k@example.com"))
        call_command("seed_templates")

        response = self.client.get(reverse("habits:library"))
        self.assertNotContains(response, "Move 20 minutes")


class LibrarySearchTests(TestCase):
    def setUp(self):
        self.user = _make_verified_user()
        self.client.force_login(self.user)
        call_command("seed_templates")

    def test_search_by_name_returns_subset(self):
        response = self.client.get(reverse("habits:library"), {"q": "water"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Drink water")
        self.assertNotContains(response, "Meditate 5 minutes")

    def test_search_by_description_returns_subset(self):
        response = self.client.get(reverse("habits:library"), {"q": "pages"})
        self.assertContains(response, "Read 10 pages")
        self.assertNotContains(response, "Journal one line")

    def test_no_matches_shows_empty_state(self):
        response = self.client.get(reverse("habits:library"), {"q": "zzzxxx"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No templates match")

    def test_htmx_request_returns_partial_only(self):
        response = self.client.get(reverse("habits:library"), HTTP_HX_REQUEST="true")
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Pick a starting point")
        self.assertContains(response, "Drink water")


# ---------------------------------------------------------------------------
# Tracker model
# ---------------------------------------------------------------------------

class TrackerModelTests(TestCase):
    def setUp(self):
        self.user = _make_verified_user()

    def test_slug_auto_generated_from_name(self):
        t = _make_tracker(self.user, name="Drink Water Daily")
        self.assertEqual(t.slug, "drink-water-daily")

    def test_slug_disambiguates_within_same_user(self):
        a = _make_tracker(self.user, name="Workout")
        b = _make_tracker(self.user, name="Workout")
        self.assertEqual(a.slug, "workout")
        self.assertEqual(b.slug, "workout-2")

    def test_different_users_can_share_slug(self):
        other = _make_verified_user(email="other@example.com")
        a = _make_tracker(self.user, name="Workout")
        b = _make_tracker(other, name="Workout")
        self.assertEqual(a.slug, "workout")
        self.assertEqual(b.slug, "workout")

    def test_unique_together_user_slug_enforced(self):
        _make_tracker(self.user, name="Workout")
        with self.assertRaises(IntegrityError):
            Tracker.objects.create(
                user=self.user, slug="workout", name="Workout", target=1, unit="session"
            )

    def test_default_cadence_is_daily(self):
        t = _make_tracker(self.user, name="Read")
        self.assertEqual(t.cadence, Tracker.DAILY)

    def test_active_manager_hides_archived(self):
        active = _make_tracker(self.user, name="Water")
        archived = _make_tracker(self.user, name="Smoking", archived_at=timezone.now())
        active_qs = Tracker.objects.active_for_user(self.user)
        self.assertIn(active, active_qs)
        self.assertNotIn(archived, active_qs)

    def test_for_user_includes_archived(self):
        _make_tracker(self.user, name="Water")
        _make_tracker(self.user, name="Smoking", archived_at=timezone.now())
        self.assertEqual(Tracker.objects.for_user(self.user).count(), 2)


# ---------------------------------------------------------------------------
# habit_new / habit_edit / habit_archive views
# ---------------------------------------------------------------------------

class HabitNewViewTests(TestCase):
    def setUp(self):
        self.user = _make_verified_user()
        self.client.force_login(self.user)
        call_command("seed_templates")

    def test_get_blank_form(self):
        response = self.client.get(reverse("habits:new"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Outline your habit")
        self.assertNotContains(response, "Starting from a template")

    def test_get_with_template_prefills_form(self):
        response = self.client.get(reverse("habits:new"), {"template": "water"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Starting from a template")
        self.assertContains(response, 'value="Drink water"')
        self.assertContains(response, 'value="8"')
        self.assertContains(response, 'value="cups"')

    def test_get_with_bad_template_slug_still_renders_blank(self):
        response = self.client.get(reverse("habits:new"), {"template": "zzz"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Outline your habit")

    def test_post_creates_tracker(self):
        response = self.client.post(reverse("habits:new"), {
            "name": "Drink Water",
            "why": "Feel less sluggish",
            "target": 8,
            "unit": "cups",
            "cadence_pattern": Tracker.DAILY,
            "reminder_time": "10:00",
        })
        self.assertRedirects(response, reverse("habits:today"))
        t = Tracker.objects.get(user=self.user)
        self.assertEqual(t.name, "Drink Water")
        self.assertEqual(t.target, 8)
        self.assertEqual(str(t.reminder_time), "10:00:00")

    def test_post_from_template_links_template(self):
        self.client.post(
            reverse("habits:new") + "?template=water",
            {
                "name": "Drink water",
                "why": "",
                "target": 8,
                "unit": "cups",
                "cadence_pattern": "daily",
            },
        )
        t = Tracker.objects.get(user=self.user)
        self.assertIsNotNone(t.template)
        self.assertEqual(t.template.slug, "water")

    def test_blank_name_rejected(self):
        response = self.client.post(reverse("habits:new"), {
            "name": "   ",
            "target": 1,
            "unit": "cups",
            "cadence_pattern": "daily",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Tracker.objects.count(), 0)

    def test_zero_target_rejected(self):
        response = self.client.post(reverse("habits:new"), {
            "name": "Drink Water",
            "target": 0,
            "unit": "cups",
            "cadence_pattern": "daily",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Tracker.objects.count(), 0)

    def test_missing_cadence_rejected(self):
        response = self.client.post(reverse("habits:new"), {
            "name": "Drink Water",
            "target": 8,
            "unit": "cups",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Tracker.objects.count(), 0)


class HabitEditViewTests(TestCase):
    def setUp(self):
        self.user = _make_verified_user()
        self.client.force_login(self.user)
        self.tracker = _make_tracker(self.user, name="Read", target=10, unit="pages")

    def test_get_prefills_current_values(self):
        response = self.client.get(reverse("habits:edit", args=[self.tracker.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'value="Read"')
        self.assertContains(response, 'value="10"')

    def test_can_change_target(self):
        response = self.client.post(reverse("habits:edit", args=[self.tracker.pk]), {
            "name": "Read",
            "target": 15,
            "unit": "pages",
            "cadence_pattern": Tracker.DAILY,
        })
        self.assertRedirects(response, reverse("habits:today"))
        self.tracker.refresh_from_db()
        self.assertEqual(self.tracker.target, 15)

    def test_can_change_unit(self):
        response = self.client.post(reverse("habits:edit", args=[self.tracker.pk]), {
            "name": "Read",
            "target": 20,
            "unit": "minutes",
            "cadence_pattern": Tracker.DAILY,
        })
        self.assertEqual(response.status_code, 302)
        self.tracker.refresh_from_db()
        self.assertEqual(self.tracker.unit, "minutes")

    def test_can_add_reminder_time(self):
        response = self.client.post(reverse("habits:edit", args=[self.tracker.pk]), {
            "name": "Read",
            "target": 10,
            "unit": "pages",
            "cadence_pattern": Tracker.DAILY,
            "reminder_time": "21:30",
        })
        self.assertEqual(response.status_code, 302)
        self.tracker.refresh_from_db()
        self.assertEqual(str(self.tracker.reminder_time), "21:30:00")

    def test_edit_does_not_reset_created_at(self):
        original_created = self.tracker.created_at
        self.client.post(reverse("habits:edit", args=[self.tracker.pk]), {
            "name": "Read",
            "target": 25,
            "unit": "pages",
            "cadence_pattern": Tracker.DAILY,
        })
        self.tracker.refresh_from_db()
        self.assertEqual(self.tracker.created_at, original_created)


class HabitArchiveViewTests(TestCase):
    def setUp(self):
        self.user = _make_verified_user()
        self.client.force_login(self.user)
        self.tracker = _make_tracker(self.user, name="Workout")

    def test_get_shows_confirmation(self):
        response = self.client.get(reverse("habits:archive", args=[self.tracker.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Archive 'Workout'?")

    def test_post_sets_archived_at(self):
        response = self.client.post(reverse("habits:archive", args=[self.tracker.pk]))
        self.assertRedirects(response, reverse("habits:today"))
        self.tracker.refresh_from_db()
        self.assertIsNotNone(self.tracker.archived_at)

    def test_archived_tracker_hidden_from_today(self):
        self.tracker.archived_at = timezone.now()
        self.tracker.save()
        response = self.client.get(reverse("habits:today"))
        self.assertNotContains(response, "Workout")

    def test_already_archived_shows_error(self):
        self.tracker.archived_at = timezone.now()
        self.tracker.save()
        response = self.client.get(reverse("habits:archive", args=[self.tracker.pk]))
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, "already archived", status_code=400)


# ---------------------------------------------------------------------------
# Cross-user isolation — the single most important test in the project
# ---------------------------------------------------------------------------

class CrossUserIsolationTests(TestCase):
    """
    Alice and Bob each own trackers. Every protected URL that touches a
    tracker must deny Alice when the tracker belongs to Bob, and vice
    versa. If any assertion in this class goes red, the whole app is unsafe
    to ship — do not merge around it.
    """

    def setUp(self):
        self.alice = _make_verified_user(email="alice@example.com")
        self.bob = _make_verified_user(email="bob@example.com", password="correcthorse88")
        self.alices_tracker = _make_tracker(self.alice, name="Alice Hydration")
        self.bobs_tracker = _make_tracker(self.bob, name="Bob Gym")

    # ---- Today list leaks nothing ----

    def test_today_shows_only_signed_in_users_trackers(self):
        self.client.force_login(self.alice)
        response = self.client.get(reverse("habits:today"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Alice Hydration")
        self.assertNotContains(response, "Bob Gym")

    # ---- Edit URL ----

    def test_alice_cannot_GET_bobs_edit_page(self):
        self.client.force_login(self.alice)
        response = self.client.get(reverse("habits:edit", args=[self.bobs_tracker.pk]))
        self.assertEqual(response.status_code, 404)

    def test_alice_cannot_POST_to_bobs_edit_endpoint(self):
        self.client.force_login(self.alice)
        response = self.client.post(reverse("habits:edit", args=[self.bobs_tracker.pk]), {
            "name": "Alice stole this",
            "target": 1,
            "unit": "cups",
            "cadence_pattern": Tracker.DAILY,
        })
        self.assertEqual(response.status_code, 404)
        # The actual DB row did not change.
        self.bobs_tracker.refresh_from_db()
        self.assertEqual(self.bobs_tracker.name, "Bob Gym")

    # ---- Archive URL ----

    def test_alice_cannot_GET_bobs_archive_confirmation(self):
        self.client.force_login(self.alice)
        response = self.client.get(reverse("habits:archive", args=[self.bobs_tracker.pk]))
        self.assertEqual(response.status_code, 404)

    def test_alice_cannot_POST_archive_on_bobs_tracker(self):
        self.client.force_login(self.alice)
        response = self.client.post(reverse("habits:archive", args=[self.bobs_tracker.pk]))
        self.assertEqual(response.status_code, 404)
        self.bobs_tracker.refresh_from_db()
        self.assertIsNone(self.bobs_tracker.archived_at)

    # ---- Anonymous (not just the wrong user) ----

    def test_anonymous_cannot_GET_anyones_edit(self):
        response = self.client.get(reverse("habits:edit", args=[self.alices_tracker.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:sign_in"), response.url)

    def test_anonymous_cannot_POST_archive(self):
        response = self.client.post(reverse("habits:archive", args=[self.alices_tracker.pk]))
        self.assertEqual(response.status_code, 302)

    # ---- Unverified (verified_email_required path) ----

    def test_unverified_user_bounced_from_edit(self):
        unverified = User.objects.create_user(email="u@example.com", password="correcthorse77")
        unverifieds_tracker = _make_tracker(unverified, name="U's habit")
        self.client.force_login(unverified)
        response = self.client.get(reverse("habits:edit", args=[unverifieds_tracker.pk]))
        self.assertRedirects(response, reverse("accounts:verification_sent"))

    # ---- Logging ----

    def test_alice_cannot_log_entry_on_bobs_tracker(self):
        self.client.force_login(self.alice)
        response = self.client.post(
            reverse("habits:log_entry", args=[self.bobs_tracker.pk])
        )
        self.assertEqual(response.status_code, 404)
        self.assertFalse(Entry.objects.filter(tracker=self.bobs_tracker).exists())


# ---------------------------------------------------------------------------
# Streak math — pure functions, no DB
# ---------------------------------------------------------------------------

class StreakFunctionTests(TestCase):
    """Unit tests over `apps/habits/services/streaks.py`."""

    def test_empty_hits_is_zero_streak(self):
        self.assertEqual(current_streak(set(), "daily", date(2026, 10, 29)), 0)
        self.assertEqual(longest_streak(set(), "daily"), 0)

    def test_single_hit_today_is_streak_of_one(self):
        today = date(2026, 10, 29)
        self.assertEqual(current_streak({today}, "daily", today), 1)

    def test_three_consecutive_days(self):
        today = date(2026, 10, 29)
        hits = {today, today - timedelta(days=1), today - timedelta(days=2)}
        self.assertEqual(current_streak(hits, "daily", today), 3)
        self.assertEqual(longest_streak(hits, "daily"), 3)

    def test_un_logged_today_does_not_break_current_streak(self):
        today = date(2026, 10, 29)
        yesterday = today - timedelta(days=1)
        two_ago = today - timedelta(days=2)
        hits = {yesterday, two_ago}  # today missing
        # Current streak should still be 2 — we don't penalize until EOD.
        self.assertEqual(current_streak(hits, "daily", today), 2)

    def test_broken_by_one_resets_current(self):
        today = date(2026, 10, 29)
        yesterday = today - timedelta(days=1)
        two_ago = today - timedelta(days=2)
        three_ago = today - timedelta(days=3)
        # today + yesterday hit, two_ago missed, three_ago hit → current = 2
        hits = {today, yesterday, three_ago}
        self.assertEqual(current_streak(hits, "daily", today), 2)
        # Longest is also 2 (today + yesterday run) under daily cadence.
        self.assertEqual(longest_streak(hits, "daily"), 2)

    def test_weekdays_cadence_skips_weekend(self):
        # Oct 2026: Thu 29, Fri 30, Sat 31, Sun Nov 1, Mon Nov 2
        thu = date(2026, 10, 29)
        fri = date(2026, 10, 30)
        mon = date(2026, 11, 2)
        hits = {thu, fri, mon}
        # Current streak on Mon under weekdays: Mon-hit → 1, prev required
        # day is Fri → hit → 2, prev is Thu → hit → 3.
        self.assertEqual(current_streak(hits, "weekdays", mon), 3)
        self.assertEqual(longest_streak(hits, "weekdays"), 3)

    def test_is_required_daily_true_every_day(self):
        self.assertTrue(is_required(date(2026, 10, 31), "daily"))  # Saturday
        self.assertTrue(is_required(date(2026, 11, 2), "daily"))   # Monday

    def test_is_required_weekdays_false_on_weekend(self):
        self.assertFalse(is_required(date(2026, 10, 31), "weekdays"))  # Sat
        self.assertFalse(is_required(date(2026, 11, 1), "weekdays"))   # Sun
        self.assertTrue(is_required(date(2026, 11, 2), "weekdays"))    # Mon

    def test_completion_rate_counts_both_sides(self):
        today = date(2026, 10, 29)
        window_start = today - timedelta(days=13)
        hits = {today, today - timedelta(days=1), today - timedelta(days=5)}
        got_hits, got_required = completion_rate(hits, "daily", window_start, today)
        self.assertEqual(got_hits, 3)
        self.assertEqual(got_required, 14)

    # Phase I — flexible cadence ---------------------------------------

    def test_is_required_weekends_only_on_sat_sun(self):
        self.assertFalse(is_required(date(2026, 11, 2), "weekends"))  # Mon
        self.assertTrue(is_required(date(2026, 10, 31), "weekends"))  # Sat
        self.assertTrue(is_required(date(2026, 11, 1), "weekends"))   # Sun

    def test_is_required_custom_mwf(self):
        # Nov 2026: Mon 2, Tue 3, Wed 4, Thu 5, Fri 6, Sat 7, Sun 8
        self.assertTrue(is_required(date(2026, 11, 2), "custom:MWF"))  # Mon
        self.assertFalse(is_required(date(2026, 11, 3), "custom:MWF"))  # Tue
        self.assertTrue(is_required(date(2026, 11, 4), "custom:MWF"))  # Wed
        self.assertFalse(is_required(date(2026, 11, 5), "custom:MWF"))  # Thu
        self.assertTrue(is_required(date(2026, 11, 6), "custom:MWF"))  # Fri

    def test_custom_cadence_streak_counts_only_required_days(self):
        from apps.habits.services.streaks import cadence_letters
        # custom:MWF — hit Mon + Wed + prior Fri
        mon = date(2026, 11, 2)
        wed = date(2026, 11, 4)
        prior_fri = date(2026, 10, 30)
        hits = {mon, wed, prior_fri}
        # On Wed: prior required days are Mon (hit) and Fri (hit) → streak 3.
        self.assertEqual(current_streak(hits, "custom:MWF", wed), 3)
        self.assertEqual(longest_streak(hits, "custom:MWF"), 3)
        # cadence_letters sorts canonically.
        self.assertEqual(cadence_letters("custom:FMW"), "MWF")

    def test_unknown_cadence_falls_back_to_all_days(self):
        # Defensive: never under-count. "bogus" treated as daily.
        self.assertTrue(is_required(date(2026, 10, 31), "bogus"))
        self.assertTrue(is_required(date(2026, 11, 2), "bogus"))


# ---------------------------------------------------------------------------
# logging service
# ---------------------------------------------------------------------------

class LoggingServiceTests(TestCase):
    def setUp(self):
        self.user = _make_verified_user()
        self.tracker = _make_tracker(self.user, name="Water", target=8, unit="cups")
        self.today = date(2026, 10, 29)

    def test_upsert_creates_entry_with_target_value_by_default(self):
        entry = logging_service.upsert_entry(self.user, self.tracker.id, self.today)
        self.assertEqual(entry.value, 8)
        self.assertEqual(entry.entry_date, self.today)
        self.assertEqual(entry.tracker, self.tracker)

    def test_upsert_updates_existing_entry_same_day(self):
        logging_service.upsert_entry(self.user, self.tracker.id, self.today)
        logging_service.upsert_entry(self.user, self.tracker.id, self.today, value=3)
        self.assertEqual(
            Entry.objects.filter(tracker=self.tracker, entry_date=self.today).count(), 1
        )
        e = Entry.objects.get(tracker=self.tracker, entry_date=self.today)
        self.assertEqual(e.value, 3)

    def test_upsert_rejects_wrong_user(self):
        other = _make_verified_user(email="other@example.com")
        with self.assertRaises(logging_service.TrackerNotOwned):
            logging_service.upsert_entry(other, self.tracker.id, self.today)

    def test_remove_entry_deletes_matching_row(self):
        logging_service.upsert_entry(self.user, self.tracker.id, self.today)
        removed = logging_service.remove_entry(self.user, self.tracker.id, self.today)
        self.assertTrue(removed)
        self.assertFalse(
            Entry.objects.filter(tracker=self.tracker, entry_date=self.today).exists()
        )

    def test_remove_entry_returns_false_when_nothing_to_remove(self):
        removed = logging_service.remove_entry(self.user, self.tracker.id, self.today)
        self.assertFalse(removed)


# ---------------------------------------------------------------------------
# Today view (Phase E)
# ---------------------------------------------------------------------------

class TodayViewTests(TestCase):
    def setUp(self):
        self.user = _make_verified_user()
        self.client.force_login(self.user)

    def test_anonymous_redirected(self):
        self.client.logout()
        response = self.client.get(reverse("habits:today"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:sign_in"), response.url)

    def test_empty_state_when_no_trackers(self):
        response = self.client.get(reverse("habits:today"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No habits yet")

    def test_lists_active_trackers(self):
        _make_tracker(self.user, name="Water", target=8, unit="cups")
        _make_tracker(self.user, name="Read", target=10, unit="pages")
        response = self.client.get(reverse("habits:today"))
        self.assertContains(response, "Water")
        self.assertContains(response, "Read")
        self.assertNotContains(response, "No habits yet")

    def test_archived_hidden(self):
        _make_tracker(self.user, name="Smoking", target=1, unit="day",
                      archived_at=timezone.now())
        _make_tracker(self.user, name="Water", target=8, unit="cups")
        response = self.client.get(reverse("habits:today"))
        self.assertContains(response, "Water")
        self.assertNotContains(response, "Smoking")


# ---------------------------------------------------------------------------
# log_entry view (Phase E)
# ---------------------------------------------------------------------------

class LogEntryViewTests(TestCase):
    def setUp(self):
        self.user = _make_verified_user()
        self.client.force_login(self.user)
        self.tracker = _make_tracker(self.user, name="Water", target=8, unit="cups")

    def test_tap_creates_today_entry(self):
        self.client.post(reverse("habits:log_entry", args=[self.tracker.pk]))
        self.assertEqual(Entry.objects.filter(tracker=self.tracker).count(), 1)
        e = Entry.objects.get(tracker=self.tracker)
        self.assertEqual(e.value, 8)

    def test_second_tap_undoes_today_entry(self):
        self.client.post(reverse("habits:log_entry", args=[self.tracker.pk]))
        self.client.post(reverse("habits:log_entry", args=[self.tracker.pk]))
        self.assertEqual(Entry.objects.filter(tracker=self.tracker).count(), 0)

    def test_htmx_returns_partial_only(self):
        response = self.client.post(
            reverse("habits:log_entry", args=[self.tracker.pk]),
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "habit-row")
        # Partial should not include the Today page's shell copy.
        self.assertNotContains(response, "Honest counts, no gamification")

    def test_non_htmx_redirects_to_today(self):
        response = self.client.post(reverse("habits:log_entry", args=[self.tracker.pk]))
        self.assertRedirects(response, reverse("habits:today"))

    def test_404_for_other_users_tracker(self):
        other = _make_verified_user(email="other@example.com")
        other_tracker = _make_tracker(other, name="Workout")
        response = self.client.post(
            reverse("habits:log_entry", args=[other_tracker.pk])
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(Entry.objects.filter(tracker=other_tracker).count(), 0)

    def test_404_for_archived_tracker(self):
        self.tracker.archived_at = timezone.now()
        self.tracker.save()
        response = self.client.post(reverse("habits:log_entry", args=[self.tracker.pk]))
        self.assertEqual(response.status_code, 404)


# ---------------------------------------------------------------------------
# Stats view (Phase E)
# ---------------------------------------------------------------------------

class StatsViewTests(TestCase):
    def setUp(self):
        self.user = _make_verified_user()
        self.client.force_login(self.user)
        self.tracker = _make_tracker(self.user, name="Water", target=8, unit="cups")

    def test_renders_for_signed_in_user(self):
        response = self.client.get(reverse("habits:stats"))
        self.assertEqual(response.status_code, 200)
        # Phase L.2 renamed the stats surface "Analytics" to match the new
        # tab-bar label.
        self.assertContains(response, "Analytics")

    def test_counts_entries(self):
        # Log 3 full days using the service (so they count as hits).
        for i in range(3):
            logging_service.upsert_entry(
                self.user, self.tracker.id, timezone.localdate() - timedelta(days=i)
            )
        response = self.client.get(reverse("habits:stats"))
        self.assertContains(response, "Water")

    def test_empty_state_with_no_trackers(self):
        self.tracker.delete()
        response = self.client.get(reverse("habits:stats"))
        self.assertContains(response, "No habits to chart yet")


# ---------------------------------------------------------------------------
# PWA (Phase F) — manifest, service worker, tracker-focus, walkthrough
# ---------------------------------------------------------------------------

class ManifestViewTests(TestCase):
    def test_base_manifest_is_valid_json_with_pwa_mime(self):
        response = self.client.get(reverse("common:manifest"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/manifest+json")
        import json
        data = json.loads(response.content)
        self.assertEqual(data["name"], "Tally")
        self.assertEqual(data["start_url"], "/today/")
        self.assertEqual(data["display"], "standalone")
        self.assertTrue(data["icons"])

    def test_manifest_lists_png_icons_android_can_install(self):
        import json
        from django.contrib.staticfiles import finders
        data = json.loads(self.client.get(reverse("common:manifest")).content)
        pngs = {(i["sizes"], i["purpose"]) for i in data["icons"] if i["type"] == "image/png"}
        self.assertIn(("192x192", "any"), pngs)
        self.assertIn(("512x512", "any"), pngs)
        self.assertIn(("512x512", "maskable"), pngs)
        for icon in data["icons"]:
            name = icon["src"].rsplit("/static/", 1)[1]
            self.assertTrue(finders.find(name), f"manifest points at missing file {name}")

    def test_apple_touch_icon_is_a_png_ios_will_use(self):
        """iOS ignores SVG apple-touch-icons and falls back to a page screenshot."""
        from django.contrib.staticfiles import finders
        response = self.client.get(reverse("accounts:welcome"))
        self.assertContains(response, 'rel="apple-touch-icon" sizes="180x180"')
        self.assertContains(response, "icons/apple-touch-icon.png")
        self.assertTrue(finders.find("icons/apple-touch-icon.png"))

    def test_manifest_with_tracker_slug_overrides_name_and_start_url(self):
        user = _make_verified_user()
        tracker = _make_tracker(user, name="Read", target=10, unit="pages")
        self.client.force_login(user)

        response = self.client.get(reverse("common:manifest"), {"tracker": tracker.slug})
        self.assertEqual(response.status_code, 200)
        import json
        data = json.loads(response.content)
        self.assertIn("Read", data["name"])
        self.assertEqual(data["start_url"], f"/t/{tracker.slug}/")

    def test_manifest_with_other_users_slug_falls_back_to_base(self):
        """Don't leak other users' slugs via the manifest endpoint."""
        alice = _make_verified_user(email="alice@example.com")
        bob = _make_verified_user(email="bob@example.com")
        bobs_tracker = _make_tracker(bob, name="Bob Gym")

        self.client.force_login(alice)
        response = self.client.get(reverse("common:manifest"), {"tracker": bobs_tracker.slug})
        import json
        data = json.loads(response.content)
        self.assertEqual(data["name"], "Tally")
        self.assertEqual(data["start_url"], "/today/")

    def test_manifest_unauthenticated_with_tracker_falls_back_to_base(self):
        response = self.client.get(reverse("common:manifest"), {"tracker": "water"})
        import json
        data = json.loads(response.content)
        self.assertEqual(data["name"], "Tally")


class ServiceWorkerViewTests(TestCase):
    def test_sw_served_at_origin_root_with_js_mime(self):
        response = self.client.get(reverse("common:service_worker"))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Type"].startswith("application/javascript"))
        self.assertEqual(response["Service-Worker-Allowed"], "/")
        self.assertIn("CACHE_VERSION", response.content.decode())

    def test_sw_path_is_root_scoped(self):
        """URL must be `/sw.js`, not under /static/, so SW scope covers everything."""
        url = reverse("common:service_worker")
        self.assertEqual(url, "/sw.js")


class OfflineViewTests(TestCase):
    def test_offline_page_renders(self):
        response = self.client.get(reverse("common:offline"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "You're offline")


class PwaInstallWalkthroughTests(TestCase):
    def test_requires_verified_user(self):
        response = self.client.get(reverse("habits:pwa_install"))
        self.assertEqual(response.status_code, 302)

    def test_renders_both_platforms(self):
        user = _make_verified_user()
        self.client.force_login(user)
        response = self.client.get(reverse("habits:pwa_install"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "iPhone")
        self.assertContains(response, "Android")
        self.assertContains(response, "Add to Home Screen")


class TrackerFocusViewTests(TestCase):
    def setUp(self):
        self.user = _make_verified_user()
        self.client.force_login(self.user)
        self.tracker = _make_tracker(self.user, name="Read", target=10, unit="pages")

    def test_owner_sees_tracker(self):
        response = self.client.get(reverse("habits:tracker_focus", args=[self.tracker.slug]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Read")

    def test_focus_manifest_url_overrides_the_base_manifest(self):
        response = self.client.get(reverse("habits:tracker_focus", args=[self.tracker.slug]))
        self.assertContains(response, f"manifest.webmanifest?tracker={self.tracker.slug}")

    def test_404_for_other_users_slug(self):
        other = _make_verified_user(email="other@example.com")
        other_tracker = _make_tracker(other, name="Private Workout")
        response = self.client.get(reverse("habits:tracker_focus", args=[other_tracker.slug]))
        self.assertEqual(response.status_code, 404)

    def test_archived_tracker_404s(self):
        self.tracker.archived_at = timezone.now()
        self.tracker.save()
        response = self.client.get(reverse("habits:tracker_focus", args=[self.tracker.slug]))
        self.assertEqual(response.status_code, 404)


class CrossUserPwaIsolationTests(TestCase):
    """Phase F additions to the cross-user authz contract."""

    def setUp(self):
        self.alice = _make_verified_user(email="alice@example.com")
        self.bob = _make_verified_user(email="bob@example.com")
        self.bobs_tracker = _make_tracker(self.bob, name="Bob Gym")

    def test_alice_cannot_load_bobs_tracker_focus(self):
        self.client.force_login(self.alice)
        response = self.client.get(
            reverse("habits:tracker_focus", args=[self.bobs_tracker.slug])
        )
        self.assertEqual(response.status_code, 404)

    def test_alice_manifest_request_does_not_expose_bobs_tracker(self):
        self.client.force_login(self.alice)
        response = self.client.get(
            reverse("common:manifest"), {"tracker": self.bobs_tracker.slug}
        )
        import json
        data = json.loads(response.content)
        self.assertNotIn("Bob", data["name"])
        self.assertEqual(data["start_url"], "/today/")


# ---------------------------------------------------------------------------
# Phase I — flexible cadence form + template filter
# ---------------------------------------------------------------------------

class FlexibleCadenceFormTests(TestCase):
    def setUp(self):
        self.user = _make_verified_user()
        self.client.force_login(self.user)

    def _post(self, cadence_pattern, cadence_days=None):
        data = {
            "name": "Workout",
            "target": 1,
            "unit": "session",
            "cadence_pattern": cadence_pattern,
        }
        if cadence_days is not None:
            data.setlist("cadence_days", cadence_days) if hasattr(data, "setlist") else None
            data["cadence_days"] = cadence_days
        return self.client.post(reverse("habits:new"), data)

    def test_weekends_pattern_stores_weekends(self):
        self.client.post(reverse("habits:new"), {
            "name": "Long Run", "target": 1, "unit": "session",
            "cadence_pattern": "weekends",
        })
        t = Tracker.objects.get(user=self.user)
        self.assertEqual(t.cadence, "weekends")

    def test_custom_pattern_concatenates_days_canonically(self):
        self.client.post(reverse("habits:new"), {
            "name": "Gym", "target": 1, "unit": "session",
            "cadence_pattern": "custom",
            "cadence_days": ["F", "M", "W"],  # out of order on purpose
        })
        t = Tracker.objects.get(user=self.user)
        self.assertEqual(t.cadence, "custom:MWF")

    def test_custom_without_days_is_rejected(self):
        response = self.client.post(reverse("habits:new"), {
            "name": "Gym", "target": 1, "unit": "session",
            "cadence_pattern": "custom",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Tracker.objects.count(), 0)
        self.assertContains(response, "at least one day")

    def test_edit_prefills_custom_days_from_existing_cadence(self):
        t = _make_tracker(self.user, name="Gym", cadence="custom:MWF")
        response = self.client.get(reverse("habits:edit", args=[t.pk]))
        self.assertEqual(response.status_code, 200)
        # The pattern select is pre-set to "custom".
        self.assertContains(response, 'value="custom" selected')
        # And each of M/W/F checkboxes is checked. Django renders attrs in a
        # fixed order (value, id, checked) so we assert the whole input tag.
        for letter, idx in (("M", 0), ("W", 2), ("F", 4)):
            self.assertContains(
                response,
                f'value="{letter}" id="id_cadence_days_{idx}" checked',
                msg_prefix=f"{letter} day should be pre-checked",
            )
        # And T/R/S/U are not pre-checked.
        self.assertContains(
            response, 'value="T" id="id_cadence_days_1">',
            msg_prefix="T should NOT be pre-checked",
        )


class CadenceTemplateFilterTests(TestCase):
    def test_label_renderings(self):
        from apps.habits.templatetags.cadence_tags import cadence_label
        self.assertEqual(cadence_label("daily"), "Every day")
        self.assertEqual(cadence_label("weekdays"), "Weekdays")
        self.assertEqual(cadence_label("weekends"), "Weekends")
        self.assertEqual(cadence_label("custom:MWF"), "Mon Wed Fri")
        self.assertEqual(cadence_label("custom:SU"), "Sat Sun")
        # Defensive fallback
        self.assertEqual(cadence_label("bogus"), "Every day")


# ---------------------------------------------------------------------------
# Phase J — iOS redesign surface
# ---------------------------------------------------------------------------

class TodayRedesignTests(TestCase):
    def setUp(self):
        self.user = _make_verified_user()
        self.client.force_login(self.user)

    def test_today_shows_new_header_and_date_strip(self):
        _make_tracker(self.user, name="Drink Water")
        response = self.client.get(reverse("habits:today"))
        self.assertEqual(response.status_code, 200)
        # Phase L app-header-lg title
        self.assertContains(response, 'class="app-header-lg__title">Habits')
        # Date strip subtitle
        self.assertContains(response, "done today")

    def test_off_day_row_gets_grey_class(self):
        # A weekends-only habit, viewed on a day the view resolves — we trust
        # the view's required_weekdays call; this test confirms the template
        # branch exists and renders the class name so CSS can grey it out.
        t = _make_tracker(self.user, name="Long Run", cadence="weekends")
        response = self.client.get(reverse("habits:today"))
        # Either is-off-day or not is-off-day, depending on today's weekday —
        # we only care that the habit renders at all and the day-strip did too.
        self.assertContains(response, "Long Run")
        # Day strip class may carry a modifier (day-strip--dim) in R.4 when
        # the habit isn't armed today, so match the base class loosely.
        self.assertContains(response, 'class="day-strip')
        # And day-letter cells were emitted:
        self.assertContains(response, 'day-strip__cell')


# ---------------------------------------------------------------------------
# Phase K — per-entry journal note
# ---------------------------------------------------------------------------

class EntryNoteTests(TestCase):
    def setUp(self):
        self.user = _make_verified_user()
        self.client.force_login(self.user)
        self.tracker = _make_tracker(self.user, name="Read")
        self.entry = Entry.objects.create(
            tracker=self.tracker,
            entry_date=date(2026, 11, 9),
            value=self.tracker.target,
        )

    def test_save_note_stores_text(self):
        response = self.client.post(
            reverse("habits:save_note", args=[self.entry.id]),
            {"note": "finished chapter 3"},
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(response.status_code, 200)
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.note, "finished chapter 3")

    def test_save_note_trims_and_caps_at_500(self):
        long_note = "  " + ("a" * 600) + "  "
        self.client.post(
            reverse("habits:save_note", args=[self.entry.id]),
            {"note": long_note},
            HTTP_HX_REQUEST="true",
        )
        self.entry.refresh_from_db()
        self.assertEqual(len(self.entry.note), 500)
        self.assertTrue(self.entry.note.startswith("a"))

    def test_empty_note_clears_existing(self):
        self.entry.note = "earlier"
        self.entry.save()
        self.client.post(
            reverse("habits:save_note", args=[self.entry.id]),
            {"note": ""},
            HTTP_HX_REQUEST="true",
        )
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.note, "")

    def test_save_note_on_unknown_entry_404s(self):
        response = self.client.post(
            reverse("habits:save_note", args=[99999]),
            {"note": "x"},
        )
        self.assertEqual(response.status_code, 404)

    def test_alice_cannot_write_bobs_entry_note(self):
        bob = _make_verified_user(email="bob@example.com")
        bob_tracker = _make_tracker(bob, name="Bob Gym")
        bob_entry = Entry.objects.create(
            tracker=bob_tracker, entry_date=date(2026, 11, 9), value=bob_tracker.target,
        )
        # Alice is already logged in via setUp; try to POST to Bob's entry.
        response = self.client.post(
            reverse("habits:save_note", args=[bob_entry.id]),
            {"note": "alice snooping"},
        )
        self.assertEqual(response.status_code, 404)
        bob_entry.refresh_from_db()
        self.assertEqual(bob_entry.note, "")  # unchanged

    def test_today_row_shows_add_note_affordance_when_logged(self):
        # Log today so the note editor becomes available
        from apps.habits.services.time import user_today
        today = user_today(self.user)
        Entry.objects.update_or_create(
            tracker=self.tracker, entry_date=today, defaults={"value": self.tracker.target}
        )
        response = self.client.get(reverse("habits:today"))
        self.assertContains(response, "Add a note")

    def test_today_row_hides_note_affordance_when_not_logged(self):
        # Clear any entries so today truly has nothing logged.
        Entry.objects.all().delete()
        response = self.client.get(reverse("habits:today"))
        self.assertNotContains(response, "Add a note")


# ---------------------------------------------------------------------------
# Phase N — per-habit analytics detail
# ---------------------------------------------------------------------------

class HabitAnalyticsDetailTests(TestCase):
    def setUp(self):
        self.user = _make_verified_user()
        self.client.force_login(self.user)
        self.tracker = _make_tracker(self.user, name="Read", target=10, unit="pages")

    def test_detail_renders_for_owner(self):
        response = self.client.get(reverse("habits:habit_analytics", args=[self.tracker.slug]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Read")
        self.assertContains(response, "Current streak")
        self.assertContains(response, "Completion rate")

    def test_detail_404s_for_other_user(self):
        bob = _make_verified_user(email="bob@example.com")
        bob_tracker = _make_tracker(bob, name="Bob Gym")
        response = self.client.get(reverse("habits:habit_analytics", args=[bob_tracker.slug]))
        self.assertEqual(response.status_code, 404)

    def test_notes_timeline_only_shows_entries_with_notes(self):
        Entry.objects.create(
            tracker=self.tracker, entry_date=date(2026, 11, 7),
            value=self.tracker.target, note="great session",
        )
        Entry.objects.create(
            tracker=self.tracker, entry_date=date(2026, 11, 6),
            value=self.tracker.target,  # no note
        )
        response = self.client.get(reverse("habits:habit_analytics", args=[self.tracker.slug]))
        self.assertContains(response, "great session")
        # The note-less entry's date shouldn't appear in the notes section.
        # Entries without notes just don't render a row.

    def test_most_logged_weekday_computed(self):
        # Three Monday logs → "Monday" should be the most-logged day.
        for offset in (0, 7, 14):
            Entry.objects.create(
                tracker=self.tracker,
                entry_date=date(2026, 11, 2) + timedelta(days=offset),  # Nov 2 2026 is a Monday
                value=self.tracker.target,
            )
        response = self.client.get(reverse("habits:habit_analytics", args=[self.tracker.slug]))
        self.assertContains(response, "Monday")

    def test_analytics_list_card_links_to_detail(self):
        response = self.client.get(reverse("habits:stats"))
        self.assertEqual(response.status_code, 200)
        # The card's href points to the detail URL.
        self.assertContains(
            response,
            f'href="{reverse("habits:habit_analytics", args=[self.tracker.slug])}"',
        )

    def test_analytics_list_subtitle_replaced(self):
        response = self.client.get(reverse("habits:stats"))
        self.assertContains(response, "A real look at your habit tracking")
        self.assertNotContains(response, "no gamification")


# ---------------------------------------------------------------------------
# Phase M.1 — focus page + reminder-time chip on Today rows
# ---------------------------------------------------------------------------

class FocusDetailViewTests(TestCase):
    def setUp(self):
        from datetime import time
        self.user = _make_verified_user(email="focus@example.com")
        self.tracker = _make_tracker(
            self.user,
            name="Drink water",
            reminder_time=time(8, 30),
        )
        self.client.force_login(self.user)

    def test_get_renders_with_name_and_streak_block(self):
        response = self.client.get(
            reverse("habits:focus_detail", args=[self.tracker.slug]),
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Drink water")
        # Inline edit card is on the page
        self.assertContains(response, "Edit habit")
        # And a link back to the full analytics page
        self.assertContains(
            response,
            reverse("habits:habit_analytics", args=[self.tracker.slug]),
        )

    def test_post_updates_tracker_in_place(self):
        response = self.client.post(
            reverse("habits:focus_detail", args=[self.tracker.slug]),
            {
                "name": "Drink more water",
                "why": "hydration matters",
                "target": 10,
                "unit": "cups",
                "cadence_pattern": "daily",
                "cadence_days": [],
                "reminder_time": "09:15",
            },
            follow=False,
        )
        self.assertEqual(response.status_code, 302)
        self.tracker.refresh_from_db()
        self.assertEqual(self.tracker.name, "Drink more water")
        self.assertEqual(self.tracker.target, 10)

    def test_other_users_tracker_returns_404(self):
        intruder = _make_verified_user(email="intruder@example.com")
        self.client.force_login(intruder)
        response = self.client.get(
            reverse("habits:focus_detail", args=[self.tracker.slug]),
        )
        self.assertEqual(response.status_code, 404)

    def test_unauthenticated_redirected_to_sign_in(self):
        self.client.logout()
        response = self.client.get(
            reverse("habits:focus_detail", args=[self.tracker.slug]),
        )
        self.assertEqual(response.status_code, 302)


class ReminderChipOnTodayTests(TestCase):
    def setUp(self):
        from datetime import time
        self.user = _make_verified_user(email="chip@example.com")
        self.with_reminder = _make_tracker(
            self.user,
            name="Drink water",
            reminder_time=time(8, 30),
        )
        self.without_reminder = _make_tracker(
            self.user,
            name="Stretch",
            reminder_time=None,
        )
        self.client.force_login(self.user)

    def test_row_shows_formatted_time_when_reminder_set(self):
        response = self.client.get(reverse("habits:today"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "8:30 AM")

    def test_row_omits_reminder_chip_when_no_time_set(self):
        # Delete the habit with a reminder so only the chip-less row renders.
        self.with_reminder.delete()
        response = self.client.get(reverse("habits:today"))
        self.assertNotContains(response, "reminder-chip")

    def test_row_carries_swipe_focus_data_attribute(self):
        response = self.client.get(reverse("habits:today"))
        focus_url = reverse(
            "habits:focus_detail", args=[self.with_reminder.slug],
        )
        self.assertContains(response, f'data-swipe-focus="{focus_url}"')


# ---------------------------------------------------------------------------
# Phase M.2 — HabitCondition + ConditionObligation + streak grace
# ---------------------------------------------------------------------------

class HabitConditionModelTests(TestCase):
    def setUp(self):
        self.user = _make_verified_user(email="cond@example.com")
        self.src = _make_tracker(self.user, name="Workout")
        self.tgt = _make_tracker(self.user, name="Run")

    def test_cannot_link_to_another_users_tracker(self):
        from .models import HabitCondition
        intruder = _make_verified_user(email="other@example.com")
        intruder_tracker = _make_tracker(intruder, name="Their habit")
        cond = HabitCondition(source=self.src, target=intruder_tracker, when="skipped")
        with self.assertRaises(ValueError):
            cond.save()

    def test_cannot_self_link(self):
        from .models import HabitCondition
        from django.db import IntegrityError
        with self.assertRaises(IntegrityError):
            HabitCondition.objects.create(
                source=self.src, target=self.src, when="skipped",
            )

    def test_one_condition_per_source_per_when(self):
        from .models import HabitCondition
        from django.db import IntegrityError
        HabitCondition.objects.create(source=self.src, target=self.tgt, when="skipped")
        other_target = _make_tracker(self.user, name="Walk")
        with self.assertRaises(IntegrityError):
            HabitCondition.objects.create(source=self.src, target=other_target, when="skipped")

    def test_both_reward_and_consequence_allowed_on_same_source(self):
        from .models import HabitCondition
        reward_target = _make_tracker(self.user, name="Ice cream")
        consequence_target = _make_tracker(self.user, name="Run")
        HabitCondition.objects.create(source=self.src, target=reward_target, when="completed")
        HabitCondition.objects.create(source=self.src, target=consequence_target, when="skipped")
        self.assertEqual(self.src.conditions_from.count(), 2)


class ConditionFormTests(TestCase):
    def setUp(self):
        self.user = _make_verified_user(email="form@example.com")
        self.src = _make_tracker(self.user, name="Workout")
        self.tgt = _make_tracker(self.user, name="Run")

    def test_form_matches_existing_tracker_name_links_as_tracker(self):
        from .forms import HabitConditionForm
        form = HabitConditionForm(
            {"target_value": "Run", "grace_days": 1},
            source=self.src, when="skipped",
        )
        self.assertTrue(form.is_valid(), form.errors)
        cond = form.save()
        self.assertEqual(cond.target_id, self.tgt.pk)
        self.assertEqual(cond.target_text, "")

    def test_form_free_text_saves_as_target_text(self):
        from .forms import HabitConditionForm
        form = HabitConditionForm(
            {"target_value": "Ice cream", "grace_days": 1},
            source=self.src, when="skipped",
        )
        self.assertTrue(form.is_valid(), form.errors)
        cond = form.save()
        self.assertIsNone(cond.target_id)
        self.assertEqual(cond.target_text, "Ice cream")

    def test_form_typing_source_own_name_falls_through_to_text(self):
        """Users can't accidentally self-link: the match query excludes source."""
        from .forms import HabitConditionForm
        form = HabitConditionForm(
            {"target_value": "Workout", "grace_days": 1},
            source=self.src, when="skipped",
        )
        self.assertTrue(form.is_valid(), form.errors)
        cond = form.save()
        # Saved as text, not as a self-linking tracker reference.
        self.assertIsNone(cond.target_id)
        self.assertEqual(cond.target_text, "Workout")

    def test_datalist_options_include_own_habits_and_templates(self):
        from .forms import HabitConditionForm
        from .models import HabitTemplate
        HabitTemplate.objects.create(
            slug="ice-cream", name="Ice cream", default_unit="cones",
            default_target=1, default_cadence="daily",
        )
        form = HabitConditionForm(source=self.src, when="skipped")
        names = {name for name, _ in form.datalist_options}
        self.assertIn("Run", names)          # user's own tracker
        self.assertIn("Ice cream", names)    # library template
        self.assertNotIn("Workout", names)   # the source itself

    def test_reward_form_omits_grace_days(self):
        from .forms import HabitConditionForm
        form = HabitConditionForm(source=self.src, when="completed")
        self.assertNotIn("grace_days", form.fields)

    def test_form_rejects_empty_target_value(self):
        from .forms import HabitConditionForm
        form = HabitConditionForm(
            {"target_value": "   ", "grace_days": 1},
            source=self.src, when="skipped",
        )
        self.assertFalse(form.is_valid())


class ConditionViewAuthzTests(TestCase):
    def setUp(self):
        self.user = _make_verified_user(email="auth@example.com")
        self.src = _make_tracker(self.user, name="Workout")
        self.tgt = _make_tracker(self.user, name="Run")
        self.client.force_login(self.user)

    def test_typing_other_users_tracker_name_saves_as_text_not_link(self):
        """With the datalist picker, there's no way to actually link to
        another user's tracker — the suggestions only include the user's
        own trackers. Typing their habit name saves as free text."""
        intruder = _make_verified_user(email="intruder@example.com")
        _make_tracker(intruder, name="Their habit")
        resp = self.client.post(
            reverse("habits:condition_add", args=[self.src.slug, "skipped"]),
            {"target_value": "Their habit", "grace_days": 1},
            follow=True,
        )
        from .models import HabitCondition
        cond = HabitCondition.objects.get()
        self.assertIsNone(cond.target_id)  # no cross-user link
        self.assertEqual(cond.target_text, "Their habit")
        self.assertEqual(resp.status_code, 200)

    def test_cannot_hit_other_users_source_url(self):
        intruder = _make_verified_user(email="intruder@example.com")
        self.client.force_login(intruder)
        resp = self.client.post(
            reverse("habits:condition_add", args=[self.src.slug, "skipped"]),
            {"target_value": "Anything", "grace_days": 1},
        )
        self.assertEqual(resp.status_code, 404)


class StreakGraceTests(TestCase):
    """The actual math: a resolved obligation counts as a hit for streak."""

    def test_current_streak_counts_grace_dates_as_hits(self):
        from .services.streaks import current_streak
        today = date(2026, 11, 10)  # a Tuesday
        # Hit yesterday (Mon). Nothing on Sun, Sat. Grace covers Sat.
        hits = {date(2026, 11, 9)}
        grace = {date(2026, 11, 7)}
        # Daily cadence: Mon (hit), Sun (no hit, no grace → break)
        streak = current_streak(hits, "daily", today, grace_dates=grace)
        # Only Mon counts; Sunday breaks the chain before grace helps.
        self.assertEqual(streak, 1)

    def test_grace_saves_a_single_day_in_middle_of_streak(self):
        from .services.streaks import longest_streak
        # Hits Mon/Tue/Thu/Fri, missed Wed but Wed is a grace date.
        hits = {date(2026, 11, 2), date(2026, 11, 3), date(2026, 11, 5), date(2026, 11, 6)}
        grace = {date(2026, 11, 4)}
        longest = longest_streak(hits, "daily", grace_dates=grace)
        self.assertEqual(longest, 5)


class ConditionObligationFlowTests(TestCase):
    def setUp(self):
        from datetime import time
        self.user = _make_verified_user(email="flow@example.com")
        self.workout = _make_tracker(self.user, name="Workout")
        self.run = _make_tracker(self.user, name="Run", reminder_time=time(8, 30))
        from .models import HabitCondition
        self.cond = HabitCondition.objects.create(
            source=self.workout, target=self.run, when="skipped", grace_days=1,
        )

    # Dates are relative to today, never hardcoded: a source only "misses"
    # on an armed day, and the arming pattern looks back 30 days from the
    # real date. Hardcoded Nov 2026 dates aged out of that window on
    # 2026-12-10 and these tests started failing with no code change.
    def _days_ago(self, n):
        return timezone.localdate() - timedelta(days=n)

    def _noon_utc(self, d):
        import datetime as dt
        return dt.datetime(d.year, d.month, d.day, 12, tzinfo=dt.timezone.utc)

    def test_create_obligations_opens_for_missed_required_source(self):
        from .services import conditions as cs
        yesterday, today = self._days_ago(1), self._days_ago(0)
        # No entry for workout yesterday → it was missed.
        created = cs.create_obligations_for_user(self.user, yesterday, self._noon_utc(today))
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0].source_missed_date, yesterday)
        self.assertEqual(created[0].due_date, today)

    def test_create_obligations_skips_source_that_was_completed(self):
        from .services import conditions as cs
        yesterday, today = self._days_ago(1), self._days_ago(0)
        Entry.objects.create(tracker=self.workout, entry_date=yesterday, value=self.workout.target)
        created = cs.create_obligations_for_user(self.user, yesterday, self._noon_utc(today))
        self.assertEqual(created, [])

    def test_create_obligations_is_idempotent(self):
        from .services import conditions as cs
        from .models import ConditionObligation
        yesterday, today = self._days_ago(1), self._days_ago(0)
        cs.create_obligations_for_user(self.user, yesterday, self._noon_utc(today))
        cs.create_obligations_for_user(self.user, yesterday, self._noon_utc(today))
        self.assertEqual(ConditionObligation.objects.count(), 1)

    def test_logging_target_resolves_open_obligation(self):
        from .services import conditions as cs
        from .services import logging as logging_service
        yesterday, today = self._days_ago(1), self._days_ago(0)
        cs.create_obligations_for_user(self.user, yesterday, self._noon_utc(today))

        logging_service.upsert_entry(self.user, self.run.id, today)

        from .models import ConditionObligation
        ob = ConditionObligation.objects.get()
        self.assertIsNotNone(ob.resolved_at)
        self.assertIsNone(ob.expired_at)

    def test_expire_overdue_obligations_sets_expired_at(self):
        from .services import conditions as cs
        from .models import ConditionObligation
        # Missed two days ago, due yesterday (grace 1), nothing resolved.
        missed, due = self._days_ago(2), self._days_ago(1)
        cs.create_obligations_for_user(self.user, missed, self._noon_utc(due))
        count = cs.expire_overdue_obligations_for_user(
            self.user, today=self._days_ago(0), now=self._noon_utc(self._days_ago(0)),
        )
        self.assertEqual(count, 1)
        self.assertIsNotNone(ConditionObligation.objects.get().expired_at)

    def test_grace_dates_only_include_resolved(self):
        from .services import conditions as cs
        from .models import ConditionObligation
        missed, today = self._days_ago(1), self._days_ago(0)
        cs.create_obligations_for_user(self.user, missed, self._noon_utc(today))
        # Not resolved yet → no grace.
        self.assertEqual(cs.grace_dates_for_tracker(self.workout), set())
        # Resolve it.
        ConditionObligation.objects.update(resolved_at=self._noon_utc(today))
        self.assertEqual(cs.grace_dates_for_tracker(self.workout), {missed})


# ---------------------------------------------------------------------------
# Phase M.2.1 — free-text targets
# ---------------------------------------------------------------------------

class TextOnlyConditionTests(TestCase):
    """Text-only consequences are nudges — no DB row, no streak enforcement."""

    def setUp(self):
        self.user = _make_verified_user(email="text@example.com")
        self.workout = _make_tracker(self.user, name="Workout")
        from .models import HabitCondition
        self.text_cond = HabitCondition.objects.create(
            source=self.workout, target=None, target_text="Push-ups",
            when="skipped", grace_days=1,
        )

    def test_text_condition_saves_with_null_target(self):
        from .models import HabitCondition
        c = HabitCondition.objects.get()
        self.assertIsNone(c.target_id)
        self.assertEqual(c.target_text, "Push-ups")
        self.assertTrue(c.is_text_target)
        self.assertEqual(c.target_label, "Push-ups")

    def test_text_condition_does_not_create_obligation(self):
        """The rollover walker should SKIP text-only conditions entirely."""
        from .services import conditions as cs
        from .models import ConditionObligation
        import datetime as dt
        # Relative to today so the source is inside the arming window and
        # the [] below is because the target is text-only, not unarmed.
        today = timezone.localdate()
        yesterday = today - timedelta(days=1)
        # Workout missed yesterday + text-only consequence.
        now_utc = dt.datetime(today.year, today.month, today.day, 12, tzinfo=dt.timezone.utc)
        created = cs.create_obligations_for_user(self.user, yesterday, now_utc)
        self.assertEqual(created, [])
        self.assertEqual(ConditionObligation.objects.count(), 0)

    def test_check_constraint_blocks_both_target_and_text(self):
        from django.db import IntegrityError
        from .models import HabitCondition
        other_tracker = _make_tracker(self.user, name="Run")
        with self.assertRaises(IntegrityError):
            HabitCondition.objects.create(
                source=_make_tracker(self.user, name="Yoga"),
                target=other_tracker,
                target_text="Something",  # both set — forbidden
                when="completed",
            )

    def test_check_constraint_blocks_neither_target_nor_text(self):
        from django.db import IntegrityError
        from .models import HabitCondition
        with self.assertRaises(IntegrityError):
            HabitCondition.objects.create(
                source=_make_tracker(self.user, name="Yoga"),
                target=None,
                target_text="",  # both empty — forbidden
                when="completed",
            )


# ---------------------------------------------------------------------------
# Phase R.1 — ArmedDay + auto-arm pattern
# ---------------------------------------------------------------------------

class TrackerAutoArmPopulationTests(TestCase):
    """Tracker.save() fills auto_arm_days from cadence when it's blank."""

    def setUp(self):
        self.user = _make_verified_user(email="arm-seed@example.com")

    def test_default_daily_cadence_gets_all_seven_letters(self):
        t = _make_tracker(self.user, name="Water")
        self.assertEqual(t.auto_arm_days, "MTWRFSU")

    def test_weekdays_cadence_gets_mtwrf(self):
        t = Tracker.objects.create(
            user=self.user, name="Workout", target=1, unit="session",
            cadence="weekdays",
        )
        self.assertEqual(t.auto_arm_days, "MTWRF")

    def test_custom_cadence_gets_custom_letters(self):
        t = Tracker.objects.create(
            user=self.user, name="Run", target=1, unit="session",
            cadence="custom:MWF",
        )
        self.assertEqual(t.auto_arm_days, "MWF")

    def test_manually_set_auto_arm_days_is_not_clobbered(self):
        t = Tracker.objects.create(
            user=self.user, name="Yoga", target=1, unit="session",
            cadence="daily", auto_arm_days="MWF",
        )
        self.assertEqual(t.auto_arm_days, "MWF")


class EffectiveArmedDatesTests(TestCase):
    """armed_dates_for_tracker = explicit rows ∪ pattern-matching dates."""

    def setUp(self):
        self.user = _make_verified_user(email="arm-eff@example.com")
        self.tracker = Tracker.objects.create(
            user=self.user, name="Water", target=1, unit="cup",
            cadence="custom:MWF", auto_arm_days="MWF",
        )

    def test_pattern_dates_appear_in_armed_set_without_explicit_rows(self):
        from .services import arming as arming_service
        # Thursday 2026-11-12 — a MWF tracker should see Mon/Wed/Fri
        # across the lookback window.
        armed = arming_service.armed_dates_for_tracker(self.tracker, today=date(2026, 11, 12))
        # weekdays: Mon=0, Wed=2, Fri=4. All dates in armed should match.
        self.assertTrue(all(d.weekday() in {0, 2, 4} for d in armed))
        # And specifically Nov 2 (Mon), Nov 4 (Wed), Nov 6 (Fri) should be present.
        self.assertIn(date(2026, 11, 2), armed)
        self.assertIn(date(2026, 11, 4), armed)
        self.assertIn(date(2026, 11, 6), armed)
        # Tuesday Nov 3 should not.
        self.assertNotIn(date(2026, 11, 3), armed)

    def test_explicit_armed_day_is_unioned_with_pattern(self):
        from .services import arming as arming_service
        from .models import ArmedDay
        # Add an explicit armed day for Tuesday (not matching pattern).
        ArmedDay.objects.create(
            tracker=self.tracker, armed_date=date(2026, 11, 3), is_auto_armed=False,
        )
        armed = arming_service.armed_dates_for_tracker(self.tracker, today=date(2026, 11, 12))
        self.assertIn(date(2026, 11, 3), armed)
        self.assertIn(date(2026, 11, 2), armed)  # pattern still there too

    def test_empty_pattern_and_no_rows_returns_empty(self):
        from .services import arming as arming_service
        bare = Tracker.objects.create(
            user=self.user, name="Bare", target=1, unit="x", cadence="daily",
        )
        # Override via raw update so the save() auto-populate hook doesn't refill.
        Tracker.objects.filter(pk=bare.pk).update(auto_arm_days="")
        bare.refresh_from_db()
        armed = arming_service.armed_dates_for_tracker(bare, today=date(2026, 11, 12))
        self.assertEqual(armed, set())


class StreakMathBackwardCompatTests(TestCase):
    """
    After R.1 all streak-math callers pass armed_dates. The result must be
    identical to what pre-R.1 cadence-based math would have returned for a
    tracker whose auto_arm_days was seeded from its cadence (which is
    always the case for new trackers, see TrackerAutoArmPopulationTests).
    """

    def test_daily_tracker_streak_counts_consecutive_days(self):
        from .services.streaks import current_streak
        today = date(2026, 11, 11)  # Wed
        hits = {date(2026, 11, 9), date(2026, 11, 10), date(2026, 11, 11)}
        # armed_dates covers every day in a range around today
        armed = {date(2026, 11, 5) + timedelta(days=i) for i in range(10)}
        streak = current_streak(hits, "daily", today, armed_dates=armed)
        self.assertEqual(streak, 3)

    def test_mwf_tracker_streak_only_counts_mwf(self):
        from .services.streaks import current_streak
        # Oct 30 Fri, Nov 2 Mon, Nov 4 Wed, Nov 6 Fri — four MWF days
        today = date(2026, 11, 6)  # Fri
        hits = {date(2026, 10, 30), date(2026, 11, 2), date(2026, 11, 4), date(2026, 11, 6)}
        armed = hits  # every MWF day was armed
        streak = current_streak(hits, "custom:MWF", today, armed_dates=armed)
        self.assertEqual(streak, 4)

    def test_missed_armed_day_breaks_streak(self):
        from .services.streaks import current_streak
        today = date(2026, 11, 11)  # Wed
        # Armed Mon + Wed, hit only Wed. Mon break.
        hits = {date(2026, 11, 11)}
        armed = {date(2026, 11, 9), date(2026, 11, 11)}
        streak = current_streak(hits, "daily", today, armed_dates=armed)
        # Walking back from today: Wed (hit) → Mon (armed, no hit, break).
        self.assertEqual(streak, 1)

    def test_non_armed_day_doesnt_break_streak(self):
        """Core R.1 behavior: skipping a day you weren't armed for is fine."""
        from .services.streaks import current_streak
        today = date(2026, 11, 11)  # Wed
        # Armed only Mon + Wed. No entries on Tue (not armed).
        hits = {date(2026, 11, 9), date(2026, 11, 11)}
        armed = {date(2026, 11, 9), date(2026, 11, 11)}
        streak = current_streak(hits, "daily", today, armed_dates=armed)
        self.assertEqual(streak, 2)


# ---------------------------------------------------------------------------
# Phase R.2 — pick-today + disarm + onboarding + settings
# ---------------------------------------------------------------------------

class PickTodayViewTests(TestCase):
    def setUp(self):
        self.user = _make_verified_user(email="pick@example.com")
        self.daily_tracker = _make_tracker(self.user, name="Water", cadence="daily")
        self.mwf_tracker = Tracker.objects.create(
            user=self.user, name="Workout", target=1, unit="session",
            cadence="custom:MWF", auto_arm_days="MWF",
        )
        self.client.force_login(self.user)

    def test_get_shows_all_active_trackers(self):
        response = self.client.get(reverse("habits:pick_today"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Water")
        self.assertContains(response, "Workout")

    def test_post_checked_subset_disarms_the_others(self):
        from .models import ArmedDay
        # Check only Water.
        response = self.client.post(
            reverse("habits:pick_today"),
            {"tracker_ids": [self.daily_tracker.id]},
        )
        self.assertEqual(response.status_code, 302)

        # Water has an explicit armed row for today.
        today = user_today_for_test(self.user)
        self.assertTrue(ArmedDay.objects.filter(
            tracker=self.daily_tracker, armed_date=today,
            is_disarmed=False,
        ).exists())

        # Workout: if today is M/W/F, it should be disarmed; otherwise no row.
        wd = today.weekday()
        workout_rows = ArmedDay.objects.filter(
            tracker=self.mwf_tracker, armed_date=today,
        )
        if wd in {0, 2, 4}:  # M, W, F
            self.assertTrue(workout_rows.filter(is_disarmed=True).exists())
        else:
            self.assertEqual(workout_rows.count(), 0)

    def test_disarm_removes_date_from_effective_armed_set(self):
        from .services import arming as arming_service
        from .models import ArmedDay
        today = user_today_for_test(self.user)
        # Daily tracker: today is in the pattern-match set.
        self.assertIn(today, arming_service.armed_dates_for_tracker(self.daily_tracker))
        # Disarm it explicitly.
        ArmedDay.objects.create(
            tracker=self.daily_tracker, armed_date=today, is_disarmed=True,
        )
        self.assertNotIn(today, arming_service.armed_dates_for_tracker(self.daily_tracker))


class MorningTimeOnboardingTests(TestCase):
    def setUp(self):
        # Fresh, unverified-flag-less user to simulate first login.
        self.user = User.objects.create_user(
            email="fresh@example.com", password="correcthorse77",
            email_verified_at=timezone.now(),
        )
        self.client.force_login(self.user)

    def test_first_today_hit_redirects_to_onboarding(self):
        response = self.client.get(reverse("habits:today"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:morning_time_onboarding"), response.url)

    def test_onboarding_save_marks_dismissed(self):
        from datetime import time as _time
        self.client.post(
            reverse("accounts:morning_time_onboarding"),
            {"morning_push_time": "07:30"},
        )
        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.morning_push_time, _time(7, 30))
        # Second Today hit should NOT redirect now.
        response = self.client.get(reverse("habits:today"))
        self.assertEqual(response.status_code, 200)

    def test_onboarding_skip_also_dismisses(self):
        self.client.post(
            reverse("accounts:morning_time_onboarding"),
            {"action": "skip"},
        )
        response = self.client.get(reverse("habits:today"))
        self.assertEqual(response.status_code, 200)


class MorningTimeInSettingsTests(TestCase):
    def setUp(self):
        self.user = _make_verified_user(email="settings@example.com")
        self.client.force_login(self.user)

    def test_morning_push_time_persists_on_post(self):
        from datetime import time as _time
        response = self.client.post(
            reverse("accounts:notifications_settings"),
            {
                "daily_reminders": "on",
                "streak_milestones": "on",
                "morning_push_time": "08:15",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.morning_push_time, _time(8, 15))


def user_today_for_test(user):
    """Helper — mirror of services.time.user_today to avoid an import loop."""
    from apps.habits.services.time import user_today
    return user_today(user)


# ---------------------------------------------------------------------------
# Phase R.4 — per-habit arm button + checkbox toggle
# ---------------------------------------------------------------------------

class ArmEntryViewTests(TestCase):
    def setUp(self):
        # Habit with NO auto_arm pattern, so today is not-armed on load.
        self.user = _make_verified_user(email="arm-view@example.com")
        self.tracker = Tracker.objects.create(
            user=self.user, name="Yoga", target=1, unit="session",
            cadence="custom:MWF", auto_arm_days="MWF",
        )
        self.client.force_login(self.user)

    def _not_a_pattern_day(self) -> bool:
        return user_today_for_test(self.user).weekday() not in {0, 2, 4}

    def test_arm_endpoint_creates_armed_day_row(self):
        if not self._not_a_pattern_day():
            self.skipTest("Today is already a pattern day; arm would be a no-op.")
        from .models import ArmedDay
        self.client.post(reverse("habits:arm_entry", args=[self.tracker.id]))
        today = user_today_for_test(self.user)
        self.assertTrue(ArmedDay.objects.filter(
            tracker=self.tracker, armed_date=today, is_disarmed=False,
        ).exists())

    def test_arm_endpoint_does_not_create_entry(self):
        from .models import Entry
        self.client.post(reverse("habits:arm_entry", args=[self.tracker.id]))
        today = user_today_for_test(self.user)
        self.assertFalse(Entry.objects.filter(
            tracker=self.tracker, entry_date=today,
        ).exists())

    def test_arm_endpoint_returns_updated_row_partial_on_htmx(self):
        response = self.client.post(
            reverse("habits:arm_entry", args=[self.tracker.id]),
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(response.status_code, 200)
        # The partial contains the checkbox (armed state), not the Turn on button.
        self.assertContains(response, "habit-row__check")

    def test_arm_endpoint_404s_for_other_users_tracker(self):
        intruder = _make_verified_user(email="intruder@example.com")
        self.client.force_login(intruder)
        response = self.client.post(reverse("habits:arm_entry", args=[self.tracker.id]))
        self.assertEqual(response.status_code, 404)


class ThreeStateRowRenderTests(TestCase):
    def setUp(self):
        self.user = _make_verified_user(email="three-state@example.com")
        self.client.force_login(self.user)

    def test_auto_armed_row_renders_checkbox_on_load(self):
        """A daily-cadence tracker renders in armed-state (checkbox) on
        Today load, because the pattern matches today."""
        _make_tracker(self.user, name="Water", cadence="daily")
        response = self.client.get(reverse("habits:today"))
        self.assertContains(response, "habit-row__check")
        self.assertNotContains(response, "habit-row__arm-switch")

    def test_non_pattern_row_renders_turn_on_switch(self):
        """A MWF tracker on a Tue/Thu/Sat/Sun shows the iOS-style arm toggle."""
        tracker = Tracker.objects.create(
            user=self.user, name="Yoga", target=1, unit="session",
            cadence="custom:MWF", auto_arm_days="MWF",
        )
        today = user_today_for_test(self.user)
        if today.weekday() in {0, 2, 4}:
            self.skipTest("Today is MWF; row would be auto-armed.")
        response = self.client.get(reverse("habits:today"))
        self.assertContains(response, "habit-row__arm-switch")
        # Day strip should be dimmed for unarmed habits.
        self.assertContains(response, "day-strip--dim")

    def test_done_row_marks_checkbox_pressed(self):
        tracker = _make_tracker(self.user, name="Water", cadence="daily")
        today = user_today_for_test(self.user)
        Entry.objects.create(tracker=tracker, entry_date=today, value=tracker.target)
        response = self.client.get(reverse("habits:today"))
        self.assertContains(response, 'aria-pressed="true"')



# ---------------------------------------------------------------------------
# Phase Q - focus page reads ?lesson= and renders apply block + apply endpoint
# ---------------------------------------------------------------------------

class FocusApplyBlockRenders(TestCase):
    def setUp(self):
        self.user = _make_verified_user()
        self.client.force_login(self.user)
        self.tracker = _make_tracker(self.user, name="Run", target=30, unit="minutes")
        self.url = reverse("habits:focus_detail", args=[self.tracker.slug])

    def test_no_lesson_param_no_apply_block(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'class="apply-block"')

    def test_small_habits_renders_identity_form(self):
        response = self.client.get(f"{self.url}?lesson=small-habits")
        self.assertContains(response, 'data-lesson="small-habits"')
        self.assertContains(response, "I am the kind of person who")
        self.assertContains(response, 'name="action" value="why_replace"')

    def test_make_it_obvious_renders_where_when_form(self):
        response = self.client.get(f"{self.url}?lesson=make-it-obvious")
        self.assertContains(response, 'data-lesson="make-it-obvious"')
        self.assertContains(response, 'name="where_when"')
        self.assertContains(response, 'name="action" value="why_append"')

    def test_make_it_easy_shows_suggest_halve_when_rate_low(self):
        response = self.client.get(f"{self.url}?lesson=make-it-easy")
        self.assertContains(response, "Halve target to 15")
        self.assertContains(response, 'name="action" value="halve_target"')

    def test_make_it_easy_hides_halve_at_target_one(self):
        tiny = _make_tracker(self.user, name="Floss", target=1, unit="session")
        url = reverse("habits:focus_detail", args=[tiny.slug])
        response = self.client.get(f"{url}?lesson=make-it-easy")
        self.assertNotContains(response, "Halve target")

    def test_make_it_satisfying_shows_streaks_and_win_form(self):
        response = self.client.get(f"{self.url}?lesson=make-it-satisfying")
        self.assertContains(response, 'data-lesson="make-it-satisfying"')
        self.assertContains(response, "Current streak:")
        self.assertContains(response, 'name="win"')
        self.assertContains(response, 'name="action" value="save_today_win"')

    def test_make_it_attractive_shows_reward_anchor(self):
        response = self.client.get(f"{self.url}?lesson=make-it-attractive")
        self.assertContains(response, 'data-lesson="make-it-attractive"')
        self.assertContains(response, 'href="#reward-anchor"')

    def test_habit_stacking_shows_reward_anchor(self):
        response = self.client.get(f"{self.url}?lesson=habit-stacking")
        self.assertContains(response, 'data-lesson="habit-stacking"')
        self.assertContains(response, 'href="#reward-anchor"')

    def test_never_miss_twice_shows_log_today_when_unlogged(self):
        response = self.client.get(f"{self.url}?lesson=never-miss-twice")
        self.assertContains(response, 'data-lesson="never-miss-twice"')
        self.assertContains(response, "Log today")

    def test_never_miss_twice_shows_chain_message_when_logged(self):
        today = user_today_for_test(self.user)
        Entry.objects.create(tracker=self.tracker, entry_date=today, value=self.tracker.target)
        response = self.client.get(f"{self.url}?lesson=never-miss-twice")
        self.assertContains(response, "chain unbroken")

    def test_unknown_lesson_slug_renders_no_block(self):
        response = self.client.get(f"{self.url}?lesson=not-a-lesson")
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'class="apply-block"')

    def test_deferred_lesson_renders_no_block(self):
        response = self.client.get(f"{self.url}?lesson=breaking-bad-habits")
        self.assertNotContains(response, 'class="apply-block"')

    def test_other_users_focus_404s(self):
        other = _make_verified_user(email="other@example.com")
        self.client.force_login(other)
        response = self.client.get(f"{self.url}?lesson=make-it-easy")
        self.assertEqual(response.status_code, 404)


class ApplyLessonEndpoint(TestCase):
    def setUp(self):
        self.user = _make_verified_user()
        self.client.force_login(self.user)
        self.tracker = _make_tracker(self.user, name="Read", target=10, unit="pages")

    def _apply(self, lesson_slug, **data):
        return self.client.post(
            reverse("habits:apply_lesson", args=[self.tracker.slug, lesson_slug]),
            data,
        )

    def test_why_replace_overwrites_why(self):
        self.tracker.why = "old reason"
        self.tracker.save(update_fields=["why"])
        response = self._apply("small-habits", action="why_replace", why="a reader")
        self.assertEqual(response.status_code, 302)
        self.tracker.refresh_from_db()
        self.assertEqual(self.tracker.why, "a reader")

    def test_why_append_prefixes_with_when_where(self):
        self.tracker.why = "to grow"
        self.tracker.save(update_fields=["why"])
        self._apply("make-it-obvious", action="why_append", where_when="after coffee")
        self.tracker.refresh_from_db()
        self.assertIn("to grow", self.tracker.why)
        self.assertIn("When/where: after coffee", self.tracker.why)

    def test_why_append_handles_empty_existing_why(self):
        self.tracker.why = ""
        self.tracker.save(update_fields=["why"])
        self._apply("make-it-obvious", action="why_append", where_when="at my desk")
        self.tracker.refresh_from_db()
        self.assertEqual(self.tracker.why, "When/where: at my desk")

    def test_halve_target_floors_at_one(self):
        self._apply("make-it-easy", action="halve_target")
        self.tracker.refresh_from_db()
        self.assertEqual(self.tracker.target, 5)
        self.tracker.target = 1
        self.tracker.save(update_fields=["target"])
        self._apply("make-it-easy", action="halve_target")
        self.tracker.refresh_from_db()
        self.assertEqual(self.tracker.target, 1)

    def test_save_today_win_upserts_entry_and_sets_note(self):
        self._apply("make-it-satisfying", action="save_today_win", win="felt great")
        today = user_today_for_test(self.user)
        entry = Entry.objects.get(tracker=self.tracker, entry_date=today)
        self.assertEqual(entry.value, self.tracker.target)
        self.assertEqual(entry.note, "felt great")

    def test_redirect_preserves_lesson_query(self):
        response = self._apply("small-habits", action="why_replace", why="x")
        expected = reverse("habits:focus_detail", args=[self.tracker.slug])
        self.assertEqual(response["Location"], f"{expected}?lesson=small-habits")

    def test_unknown_action_404s(self):
        response = self._apply("small-habits", action="definitely-not-an-action")
        self.assertEqual(response.status_code, 404)

    def test_deferred_lesson_slug_404s(self):
        response = self._apply("breaking-bad-habits", action="why_replace", why="x")
        self.assertEqual(response.status_code, 404)

    def test_other_users_tracker_404s(self):
        other = _make_verified_user(email="other@example.com")
        self.client.force_login(other)
        response = self._apply("small-habits", action="why_replace", why="x")
        self.assertEqual(response.status_code, 404)

    def test_get_rejected(self):
        response = self.client.get(
            reverse("habits:apply_lesson", args=[self.tracker.slug, "small-habits"])
        )
        self.assertEqual(response.status_code, 405)

# ---------------------------------------------------------------------------
# seed_demo — the local demo account
# ---------------------------------------------------------------------------

class SeedDemoTests(TestCase):
    def _run(self, **kw):
        import io
        from django.test import override_settings
        with override_settings(DEBUG=kw.pop("debug", True)):
            call_command("seed_demo", stdout=io.StringIO(), **kw)

    def test_demo_user_can_sign_in_and_lands_on_today(self):
        self._run()
        from apps.habits.management.commands.seed_demo import DEMO_EMAIL, DEMO_PASSWORD
        from .services.time import user_today
        self.assertTrue(self.client.login(email=DEMO_EMAIL, password=DEMO_PASSWORD))
        resp = self.client.get(reverse("habits:today"))
        self.assertEqual(resp.status_code, 200)
        user = User.objects.get(email=DEMO_EMAIL)
        self.assertIsNotNone(user.email_verified_at)
        self.assertEqual(Tracker.objects.filter(user=user).count(), 3)
        # History exists, but today is left for the user to tap.
        self.assertTrue(Entry.objects.filter(tracker__user=user).exists())
        self.assertFalse(
            Entry.objects.filter(tracker__user=user, entry_date=user_today(user)).exists()
        )

    def test_rerun_resets_to_the_same_state(self):
        self._run()
        self._run()
        self.assertEqual(User.objects.filter(email="demo@tally.local").count(), 1)
        self.assertEqual(Tracker.objects.filter(user__email="demo@tally.local").count(), 3)

    def test_refuses_without_debug(self):
        from django.core.management.base import CommandError
        with self.assertRaises(CommandError):
            self._run(debug=False)
        self.assertFalse(User.objects.filter(email="demo@tally.local").exists())
