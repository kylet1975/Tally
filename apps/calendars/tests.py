from datetime import datetime, time, timedelta, timezone
from unittest.mock import patch

from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone as dj_timezone

from apps.habits.models import Tracker

from . import crypto, services
from .models import CalendarConnection, CalendarEventRef
from .providers.ics import (
    build_ics_body,
    make_subscribe_token,
    read_subscribe_token,
)

User = get_user_model()

TEST_FERNET_KEY = Fernet.generate_key().decode()


def _make_verified_user(email="k@example.com"):
    u = User.objects.create_user(
        email=email, password="correcthorse77",
        email_verified_at=dj_timezone.now(),
    )
    from apps.accounts.preferences import set_pref
    set_pref(u, "onboarded_r2", True)
    return u


def _make_tracker(user, **kw):
    kw.setdefault("name", "Read")
    kw.setdefault("unit", "pages")
    kw.setdefault("target", 10)
    kw.setdefault("cadence", "daily")
    return Tracker.objects.create(user=user, **kw)


# ---------------------------------------------------------------------------
# Fernet roundtrip + disabled behavior
# ---------------------------------------------------------------------------

class FernetCryptoTests(TestCase):
    @override_settings(CALENDAR_ENCRYPTION_KEY=TEST_FERNET_KEY)
    def test_encrypt_decrypt_roundtrip(self):
        ct = crypto.encrypt("some-secret-token")
        self.assertIsInstance(ct, bytes)
        self.assertNotIn(b"some-secret-token", ct)
        self.assertEqual(crypto.decrypt(ct), "some-secret-token")

    @override_settings(CALENDAR_ENCRYPTION_KEY="")
    def test_missing_key_raises_disabled(self):
        with self.assertRaises(crypto.CalendarCryptoDisabled):
            crypto.encrypt("x")


# ---------------------------------------------------------------------------
# ICS feed: signed token + body contents
# ---------------------------------------------------------------------------

class IcsFeedTests(TestCase):
    def setUp(self):
        self.user = _make_verified_user()
        _make_tracker(self.user, name="Read", reminder_time=time(21, 0))
        _make_tracker(self.user, name="Workout",
                      cadence="weekdays", reminder_time=time(6, 30))
        _make_tracker(self.user, name="No reminder", reminder_time=None)

    def test_valid_token_serves_calendar_mime(self):
        token = make_subscribe_token(self.user)
        url = reverse("calendars:ics_feed", kwargs={"user_id": self.user.pk})
        response = self.client.get(url, {"token": token})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Type"].startswith("text/calendar"))

    def test_invalid_token_404(self):
        url = reverse("calendars:ics_feed", kwargs={"user_id": self.user.pk})
        response = self.client.get(url, {"token": "garbage"})
        self.assertEqual(response.status_code, 404)

    def test_token_bound_to_specific_user(self):
        alice = self.user
        bob = _make_verified_user(email="bob@example.com")
        alice_token = make_subscribe_token(alice)
        # Alice's token can't be used to fetch Bob's feed.
        url = reverse("calendars:ics_feed", kwargs={"user_id": bob.pk})
        response = self.client.get(url, {"token": alice_token})
        self.assertEqual(response.status_code, 404)

    def test_token_helper_validation(self):
        token = make_subscribe_token(self.user)
        self.assertTrue(read_subscribe_token(token, self.user.pk))
        self.assertFalse(read_subscribe_token(token, self.user.pk + 1))
        self.assertFalse(read_subscribe_token("not-a-token", self.user.pk))

    def test_body_includes_trackers_with_reminders(self):
        body = build_ics_body(self.user)
        self.assertIn("BEGIN:VCALENDAR", body)
        self.assertIn("SUMMARY:Tally · Read", body)
        self.assertIn("SUMMARY:Tally · Workout", body)
        self.assertNotIn("No reminder", body)
        self.assertIn("RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR", body)
        self.assertIn("RRULE:FREQ=DAILY", body)


# ---------------------------------------------------------------------------
# Debounce signals + sync service
# ---------------------------------------------------------------------------

class DebouncedSyncTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = _make_verified_user()

    def test_tracker_save_marks_user_dirty(self):
        _make_tracker(self.user, reminder_time=time(9, 0))
        self.assertTrue(services.is_dirty(self.user.pk))

    def test_multiple_saves_only_set_one_flag(self):
        t = _make_tracker(self.user, reminder_time=time(9, 0))
        services.clear_dirty(self.user.pk)
        t.target = 15
        t.save()
        t.target = 20
        t.save()
        # Dirty flag set once; sync_user runs once when the cron fires.
        self.assertTrue(services.is_dirty(self.user.pk))


class SyncUserTests(TestCase):
    """Reconcile logic — exercised through a mocked provider so no network."""

    def setUp(self):
        cache.clear()
        self.user = _make_verified_user()
        self.tracker = _make_tracker(self.user, reminder_time=time(9, 0))

    @override_settings(CALENDAR_ENCRYPTION_KEY=TEST_FERNET_KEY)
    def _make_connection(self, provider_key):
        payload = {
            "access_token": "test-at",
            "refresh_token": "test-rt",
            "expires_at": datetime.now(tz=timezone.utc) + timedelta(hours=1),
            "account_email": "me@example.com",
        }
        conn = CalendarConnection.objects.create(
            user=self.user, provider=provider_key, account_email="me@example.com"
        )
        services.save_token(conn, payload)
        return conn

    @override_settings(CALENDAR_ENCRYPTION_KEY=TEST_FERNET_KEY)
    def test_sync_creates_event_for_new_tracker(self):
        conn = self._make_connection(CalendarConnection.OUTLOOK)

        with patch("apps.calendars.providers.outlook.OutlookProvider.create_event",
                   return_value="remote-event-id-1") as mock_create:
            report = services.sync_user(self.user)

        self.assertEqual(mock_create.call_count, 1)
        self.assertEqual(report[conn.pk]["created"], 1)
        self.assertTrue(
            CalendarEventRef.objects.filter(
                tracker=self.tracker, connection=conn,
                provider_event_id="remote-event-id-1",
            ).exists()
        )

    @override_settings(CALENDAR_ENCRYPTION_KEY=TEST_FERNET_KEY)
    def test_sync_updates_existing_event(self):
        conn = self._make_connection(CalendarConnection.OUTLOOK)
        CalendarEventRef.objects.create(
            tracker=self.tracker, connection=conn,
            provider_event_id="existing-id",
        )
        with patch("apps.calendars.providers.outlook.OutlookProvider.update_event") as mock_up:
            report = services.sync_user(self.user)
        mock_up.assert_called_once()
        self.assertEqual(report[conn.pk]["updated"], 1)

    @override_settings(CALENDAR_ENCRYPTION_KEY=TEST_FERNET_KEY)
    def test_sync_deletes_event_when_tracker_archived(self):
        conn = self._make_connection(CalendarConnection.OUTLOOK)
        CalendarEventRef.objects.create(
            tracker=self.tracker, connection=conn,
            provider_event_id="stale-id",
        )
        self.tracker.archived_at = dj_timezone.now()
        self.tracker.save()

        with patch("apps.calendars.providers.outlook.OutlookProvider.delete_event") as mock_del:
            report = services.sync_user(self.user)
        mock_del.assert_called_once()
        self.assertEqual(report[conn.pk]["deleted"], 1)
        self.assertFalse(CalendarEventRef.objects.filter(connection=conn).exists())

    @override_settings(CALENDAR_ENCRYPTION_KEY=TEST_FERNET_KEY)
    def test_apple_ics_sync_is_noop(self):
        conn = CalendarConnection.objects.create(
            user=self.user, provider=CalendarConnection.APPLE_ICS,
        )
        report = services.sync_user(self.user)
        self.assertEqual(report[conn.pk]["created"], 0)
        self.assertEqual(report[conn.pk]["updated"], 0)


# ---------------------------------------------------------------------------
# Token refresh
# ---------------------------------------------------------------------------

class TokenRefreshTests(TestCase):
    @override_settings(CALENDAR_ENCRYPTION_KEY=TEST_FERNET_KEY)
    def test_expired_token_refreshes_before_returning(self):
        user = _make_verified_user()
        conn = CalendarConnection.objects.create(
            user=user, provider=CalendarConnection.GOOGLE,
            account_email="me@example.com",
        )
        services.save_token(conn, {
            "access_token": "old-at",
            "refresh_token": "rt-123",
            "expires_at": datetime.now(tz=timezone.utc) - timedelta(minutes=1),
            "account_email": "me@example.com",
        })
        conn.refresh_from_db()

        refreshed_payload = {
            "access_token": "new-at",
            "refresh_token": "rt-123",
            "expires_at": datetime.now(tz=timezone.utc) + timedelta(hours=1),
            "account_email": "me@example.com",
        }
        with patch("apps.calendars.providers.google.GoogleProvider.refresh_token",
                   return_value=refreshed_payload):
            token = services.get_valid_access_token(conn)
        self.assertEqual(token, "new-at")

    @override_settings(CALENDAR_ENCRYPTION_KEY=TEST_FERNET_KEY)
    def test_refresh_failure_returns_none(self):
        user = _make_verified_user()
        conn = CalendarConnection.objects.create(
            user=user, provider=CalendarConnection.GOOGLE,
        )
        services.save_token(conn, {
            "access_token": "old-at",
            "refresh_token": "rt-123",
            "expires_at": datetime.now(tz=timezone.utc) - timedelta(minutes=1),
            "account_email": "me@example.com",
        })
        with patch("apps.calendars.providers.google.GoogleProvider.refresh_token",
                   side_effect=RuntimeError("provider down")):
            token = services.get_valid_access_token(conn)
        self.assertIsNone(token)


# ---------------------------------------------------------------------------
# Settings page + OAuth flow guards
# ---------------------------------------------------------------------------

class SettingsPageTests(TestCase):
    def test_requires_verified_user(self):
        response = self.client.get(reverse("calendars:settings"))
        self.assertEqual(response.status_code, 302)

    def test_renders_all_providers(self):
        user = _make_verified_user()
        self.client.force_login(user)
        response = self.client.get(reverse("calendars:settings"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Outlook")
        self.assertContains(response, "Google Calendar")
        self.assertContains(response, "Apple (ICS)")

    @override_settings(OUTLOOK_CLIENT_ID="", OUTLOOK_CLIENT_SECRET="")
    def test_unconfigured_provider_shown_as_not_configured(self):
        user = _make_verified_user()
        self.client.force_login(user)
        response = self.client.get(reverse("calendars:settings"))
        self.assertContains(response, "Not configured on this environment")


class ConnectFlowTests(TestCase):
    def setUp(self):
        self.user = _make_verified_user()
        self.client.force_login(self.user)

    @override_settings(OUTLOOK_CLIENT_ID="", OUTLOOK_CLIENT_SECRET="")
    def test_connect_rejects_when_provider_not_configured(self):
        response = self.client.post(reverse("calendars:connect",
                                            kwargs={"provider_key": "outlook"}))
        self.assertRedirects(response, reverse("calendars:settings"))
        self.assertEqual(CalendarConnection.objects.count(), 0)

    def test_connect_rejects_unknown_provider(self):
        response = self.client.post(reverse("calendars:connect",
                                            kwargs={"provider_key": "nonsense"}))
        self.assertEqual(response.status_code, 404)

    def test_apple_ics_setup_creates_connection(self):
        response = self.client.post(reverse("calendars:connect",
                                            kwargs={"provider_key": "apple-ics"}))
        self.assertRedirects(response, reverse("calendars:settings"))
        self.assertTrue(
            CalendarConnection.objects.filter(
                user=self.user, provider=CalendarConnection.APPLE_ICS
            ).exists()
        )


# ---------------------------------------------------------------------------
# Cross-user authz
# ---------------------------------------------------------------------------

class CrossUserCalendarIsolationTests(TestCase):
    def setUp(self):
        self.alice = _make_verified_user(email="alice@example.com")
        self.bob = _make_verified_user(email="bob@example.com")
        self.bob_conn = CalendarConnection.objects.create(
            user=self.bob, provider=CalendarConnection.APPLE_ICS,
        )

    def test_alice_cannot_disconnect_bobs_connection(self):
        self.client.force_login(self.alice)
        response = self.client.post(reverse(
            "calendars:disconnect", kwargs={"provider_key": "apple-ics"},
        ))
        self.assertEqual(response.status_code, 404)
        self.assertTrue(CalendarConnection.objects.filter(pk=self.bob_conn.pk).exists())

    def test_alice_cannot_fetch_bobs_ics_feed(self):
        alice_token = make_subscribe_token(self.alice)
        url = reverse("calendars:ics_feed", kwargs={"user_id": self.bob.pk})
        # Alice's signed token doesn't authorize Bob's feed.
        response = self.client.get(url, {"token": alice_token})
        self.assertEqual(response.status_code, 404)
