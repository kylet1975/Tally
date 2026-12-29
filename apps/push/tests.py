from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.habits.models import Entry, Tracker
from apps.push.models import PushSubscription
from apps.push.services import PushDisabled, send_push

User = get_user_model()


def _make_verified_user(email="k@example.com"):
    u = User.objects.create_user(
        email=email, password="correcthorse77",
        email_verified_at=timezone.now(),
    )
    from apps.accounts.preferences import set_pref
    set_pref(u, "onboarded_r2", True)
    return u


def _fake_subscription():
    return {
        "endpoint": "https://fcm.googleapis.com/fcm/send/abc",
        "keys": {"p256dh": "Q" * 80, "auth": "A" * 20},
    }


# ---------------------------------------------------------------------------
# /push/subscribe/
# ---------------------------------------------------------------------------

class SubscribeViewTests(TestCase):
    def setUp(self):
        self.user = _make_verified_user()
        self.client.force_login(self.user)

    def test_subscribe_creates_row(self):
        response = self.client.post(
            reverse("push:subscribe"),
            data=_fake_subscription(),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 204)
        self.assertEqual(PushSubscription.objects.count(), 1)
        sub = PushSubscription.objects.get()
        self.assertEqual(sub.user, self.user)
        self.assertTrue(sub.endpoint.startswith("https://"))

    def test_subscribe_is_idempotent_per_endpoint(self):
        self.client.post(reverse("push:subscribe"), data=_fake_subscription(),
                         content_type="application/json")
        self.client.post(reverse("push:subscribe"), data=_fake_subscription(),
                         content_type="application/json")
        self.assertEqual(PushSubscription.objects.filter(user=self.user).count(), 1)

    def test_subscribe_rejects_missing_fields(self):
        response = self.client.post(
            reverse("push:subscribe"),
            data={"endpoint": "https://x.example/"},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(PushSubscription.objects.count(), 0)

    def test_subscribe_rejects_bad_json(self):
        response = self.client.post(
            reverse("push:subscribe"),
            data="not json",
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)

    def test_subscribe_requires_login(self):
        self.client.logout()
        response = self.client.post(
            reverse("push:subscribe"),
            data=_fake_subscription(),
            content_type="application/json",
        )
        # verified_email_required bounces to sign-in for anon.
        self.assertEqual(response.status_code, 302)
        self.assertEqual(PushSubscription.objects.count(), 0)


class CrossUserSubscriptionIsolationTests(TestCase):
    """Alice posting a sub while signed in never attaches it to Bob."""

    def test_sub_always_scopes_to_signed_in_user(self):
        alice = _make_verified_user(email="alice@example.com")
        bob = _make_verified_user(email="bob@example.com")
        self.client.force_login(alice)
        self.client.post(
            reverse("push:subscribe"),
            data=_fake_subscription(),
            content_type="application/json",
        )
        self.assertEqual(PushSubscription.objects.filter(user=alice).count(), 1)
        self.assertEqual(PushSubscription.objects.filter(user=bob).count(), 0)


# ---------------------------------------------------------------------------
# send_push service: 404/410 cleanup + disabled graceful no-op
# ---------------------------------------------------------------------------

class SendPushServiceTests(TestCase):
    def setUp(self):
        self.user = _make_verified_user()
        self.sub = PushSubscription.objects.create(
            user=self.user,
            endpoint="https://fcm.googleapis.com/fcm/send/abc",
            p256dh="Q" * 80,
            auth="A" * 20,
        )

    @override_settings(VAPID_PUBLIC_KEY="pub", VAPID_PRIVATE_KEY="priv",
                       VAPID_SUBJECT="mailto:test@example.com")
    @patch("apps.push.services.webpush", create=True)
    def test_successful_send_returns_true(self, mock_webpush):
        from apps.push import services
        # Patch the lazy import by placing it in the module so send_push
        # finds it without touching the real pywebpush package.
        services.webpush = mock_webpush
        mock_webpush.return_value = None
        # The function imports webpush inside send_push; monkeypatch it there.
        with patch("pywebpush.webpush", mock_webpush):
            result = send_push(self.sub, {"title": "x", "body": "y"})
        self.assertTrue(result)

    @override_settings(VAPID_PUBLIC_KEY="pub", VAPID_PRIVATE_KEY="priv",
                       VAPID_SUBJECT="mailto:test@example.com")
    def test_410_response_deletes_subscription(self):
        from pywebpush import WebPushException

        class FakeResponse:
            status_code = 410

        with patch("pywebpush.webpush",
                   side_effect=WebPushException("gone", response=FakeResponse())):
            result = send_push(self.sub, {"title": "x"})
        self.assertFalse(result)
        self.assertFalse(PushSubscription.objects.filter(pk=self.sub.pk).exists())

    @override_settings(VAPID_PUBLIC_KEY="", VAPID_PRIVATE_KEY="")
    def test_missing_keys_raises_push_disabled(self):
        with self.assertRaises(PushDisabled):
            send_push(self.sub, {"title": "x"})


# ---------------------------------------------------------------------------
# send_reminders management command
# ---------------------------------------------------------------------------

class SendRemindersTests(TestCase):
    def setUp(self):
        self.user = _make_verified_user()
        PushSubscription.objects.create(
            user=self.user,
            endpoint="https://fcm.googleapis.com/fcm/send/abc",
            p256dh="Q" * 80,
            auth="A" * 20,
        )

    def _user_now(self):
        # Reminders bucket on the user's wall clock, not the server's UTC one.
        from zoneinfo import ZoneInfo
        return timezone.localtime(timezone=ZoneInfo(self.user.profile.timezone))

    def _tracker(self, reminder_time, **kwargs):
        return Tracker.objects.create(
            user=self.user,
            name=kwargs.pop("name", "Water"),
            unit="cups",
            target=8,
            cadence=kwargs.pop("cadence", "daily"),
            reminder_time=reminder_time,
        )

    @override_settings(VAPID_PUBLIC_KEY="pub", VAPID_PRIVATE_KEY="priv",
                       VAPID_SUBJECT="mailto:test@example.com")
    def test_dry_run_reports_matched_trackers(self):
        from django.core.management import call_command
        import io
        from datetime import time as time_cls

        now_local = self._user_now()
        matching = self._tracker(
            time_cls(now_local.hour, (now_local.minute // 5) * 5)
        )
        # Different time bucket — should be skipped.
        self._tracker(
            time_cls((now_local.hour + 3) % 24, 0), name="Later",
        )

        out = io.StringIO()
        call_command("send_reminders", "--dry-run", stdout=out)
        output = out.getvalue()
        self.assertIn("Water", output)
        self.assertNotIn("Later", output)

    def test_already_logged_today_skipped(self):
        from django.core.management import call_command
        import io
        from datetime import time as time_cls

        now_local = self._user_now()
        t = self._tracker(
            time_cls(now_local.hour, (now_local.minute // 5) * 5)
        )
        Entry.objects.create(
            tracker=t,
            entry_date=now_local.date(),
            value=t.target,
        )

        out = io.StringIO()
        call_command("send_reminders", "--dry-run", stdout=out)
        self.assertNotIn("Water", out.getvalue())


# ---------------------------------------------------------------------------
# Milestone push on entry write
# ---------------------------------------------------------------------------

class StreakMilestoneTests(TestCase):
    def setUp(self):
        self.user = _make_verified_user()
        self.tracker = Tracker.objects.create(
            user=self.user, name="Read", unit="pages", target=10, cadence="daily",
        )

    @override_settings(VAPID_PUBLIC_KEY="pub", VAPID_PRIVATE_KEY="priv",
                       VAPID_SUBJECT="mailto:test@example.com")
    @patch("apps.habits.services.logging._maybe_push_milestone")
    def test_milestone_hook_called_after_upsert(self, mock_hook):
        from apps.habits.services.logging import upsert_entry
        from datetime import date as date_cls
        upsert_entry(self.user, self.tracker.id, date_cls(2026, 11, 4))
        self.assertTrue(mock_hook.called)


# ---------------------------------------------------------------------------
# Phase R.3 — morning push + afternoon nag
# ---------------------------------------------------------------------------

class MorningPushCommandTests(TestCase):
    """Tests for `morning_push` management command. Uses --now override
    so we don't depend on wall-clock time."""

    def setUp(self):
        from datetime import time as _time
        self.user = _make_verified_user()
        PushSubscription.objects.create(
            user=self.user,
            endpoint="https://fcm.googleapis.com/fcm/send/abc",
            p256dh="Q" * 80,
            auth="A" * 20,
        )
        self.user.profile.morning_push_time = _time(7, 30)
        self.user.profile.save()
        self.user.profile.timezone = "UTC"
        self.user.profile.save()
        Tracker.objects.create(
            user=self.user, name="Water", unit="cups", target=8, cadence="daily",
        )

    def _run(self, hour: int, minute: int, dry_run: bool = True) -> str:
        from django.core.management import call_command
        import io
        now_iso = f"2026-11-12T{hour:02d}:{minute:02d}:00+00:00"
        out = io.StringIO()
        call_command("morning_push", "--now", now_iso, *(["--dry-run"] if dry_run else []), stdout=out)
        return out.getvalue()

    def test_fires_at_configured_morning_time(self):
        output = self._run(7, 30)
        self.assertIn(self.user.email, output)

    def test_does_not_fire_outside_bucket(self):
        output = self._run(9, 0)
        self.assertNotIn(self.user.email, output)

    def test_skips_user_who_already_picked_today(self):
        from apps.habits.models import ArmedDay
        from datetime import date as _d
        tracker = Tracker.objects.filter(user=self.user).first()
        ArmedDay.objects.create(
            tracker=tracker, armed_date=_d(2026, 11, 12), is_disarmed=False,
        )
        output = self._run(7, 30)
        self.assertNotIn(self.user.email, output)

    def test_skips_user_with_4plus_auto_armed_today(self):
        # Make 4 more trackers all auto-arming on Thursday Nov 12.
        for i in range(4):
            Tracker.objects.create(
                user=self.user, name=f"Habit{i}", unit="x", target=1,
                cadence="daily",
            )
        output = self._run(7, 30)
        self.assertNotIn(self.user.email, output)

    def test_skips_user_with_notifications_disabled(self):
        from apps.accounts.preferences import set_pref
        set_pref(self.user, "notifications.daily_reminders", False)
        output = self._run(7, 30)
        self.assertNotIn(self.user.email, output)


class AfternoonNagCommandTests(TestCase):
    def setUp(self):
        self.user = _make_verified_user()
        PushSubscription.objects.create(
            user=self.user,
            endpoint="https://fcm.googleapis.com/fcm/send/abc",
            p256dh="Q" * 80,
            auth="A" * 20,
        )
        self.user.profile.timezone = "UTC"
        self.user.profile.save()
        Tracker.objects.create(
            user=self.user, name="Water", unit="cups", target=8, cadence="daily",
        )

    def _run(self, hour: int, minute: int) -> str:
        from django.core.management import call_command
        import io
        now_iso = f"2026-11-12T{hour:02d}:{minute:02d}:00+00:00"
        out = io.StringIO()
        call_command("afternoon_nag", "--now", now_iso, "--dry-run", stdout=out)
        return out.getvalue()

    def test_fires_at_local_4pm_bucket(self):
        output = self._run(16, 0)
        self.assertIn(self.user.email, output)

    def test_does_not_fire_outside_bucket(self):
        output = self._run(15, 55)
        self.assertNotIn(self.user.email, output)
        output2 = self._run(16, 5)
        self.assertNotIn(self.user.email, output2)

    def test_skips_when_user_already_picked(self):
        from apps.habits.models import ArmedDay
        from datetime import date as _d
        tracker = Tracker.objects.filter(user=self.user).first()
        ArmedDay.objects.create(
            tracker=tracker, armed_date=_d(2026, 11, 12), is_disarmed=True,
        )
        # Even a disarm row counts as "they've interacted today" → skip.
        output = self._run(16, 0)
        self.assertNotIn(self.user.email, output)
