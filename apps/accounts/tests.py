"""
Phase B tests. The last test here — `test_cross_user_isolation` — is the
single most important test in the project. Phase D+ will extend it to assert
that user A cannot read user B's trackers, entries, push subs, or calendar
connections.
"""
from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .tokens import make_email_verify_token, read_email_verify_token

User = get_user_model()


class UserModelTests(TestCase):
    def test_email_is_lowercased_and_required(self):
        u = User.objects.create_user(email="Kyle@EXAMPLE.com", password="correcthorse77")
        self.assertEqual(u.email, "kyle@example.com")

        with self.assertRaises(ValueError):
            User.objects.create_user(email="", password="x")

    def test_password_is_hashed_with_argon2(self):
        u = User.objects.create_user(email="k@example.com", password="correcthorse77")
        self.assertTrue(u.password.startswith("argon2$"))
        self.assertTrue(u.check_password("correcthorse77"))

    def test_profile_is_created_automatically(self):
        u = User.objects.create_user(email="k@example.com", password="correcthorse77")
        self.assertTrue(hasattr(u, "profile"))
        self.assertEqual(u.profile.timezone, "America/New_York")


class SignUpViewTests(TestCase):
    def test_sign_up_creates_user_and_profile(self):
        response = self.client.post(reverse("accounts:sign_up"), {
            "email": "new@example.com",
            "password": "correcthorse77",
        })
        self.assertEqual(response.status_code, 302)
        u = User.objects.get(email="new@example.com")
        self.assertFalse(u.is_email_verified)
        self.assertTrue(hasattr(u, "profile"))

    def test_sign_up_rejects_duplicate_email(self):
        User.objects.create_user(email="taken@example.com", password="correcthorse77")
        response = self.client.post(reverse("accounts:sign_up"), {
            "email": "taken@example.com",
            "password": "correcthorse77",
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "already exists")

    def test_sign_up_rejects_short_password(self):
        response = self.client.post(reverse("accounts:sign_up"), {
            "email": "new@example.com",
            "password": "short",
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.filter(email="new@example.com").exists())


class EmailVerificationTests(TestCase):
    def test_valid_token_flips_verified_at(self):
        u = User.objects.create_user(email="k@example.com", password="correcthorse77")
        token = make_email_verify_token(u)
        self.assertIsNone(u.email_verified_at)

        self.client.force_login(u)
        response = self.client.get(reverse("accounts:verify_email", args=[token]))
        self.assertEqual(response.status_code, 302)
        u.refresh_from_db()
        self.assertTrue(u.is_email_verified)

    def test_tampered_token_rejected(self):
        self.assertIsNone(read_email_verify_token("totally-not-a-signed-token"))

    def test_verified_email_required_decorator_blocks_unverified(self):
        u = User.objects.create_user(email="k@example.com", password="correcthorse77")
        self.client.force_login(u)
        response = self.client.get(reverse("habits:today"))
        self.assertRedirects(response, reverse("accounts:verification_sent"))


class VerificationEmailFailureTests(TestCase):
    """A failed send (provider down, daily quota hit) must not strand the account."""

    def setUp(self):
        cache.clear()  # rate-limit counters live in the cache

    def test_sign_up_survives_email_failure(self):
        with mock.patch("apps.accounts.views.send_mail", side_effect=Exception("quota")):
            response = self.client.post(reverse("accounts:sign_up"), {
                "email": "new@example.com",
                "password": "correcthorse77",
            }, follow=True)
        self.assertRedirects(response, reverse("accounts:verification_sent"))
        self.assertContains(response, "couldn&#x27;t send the verification email")
        self.assertTrue(User.objects.filter(email="new@example.com").exists())

    def test_resend_sends_a_new_link(self):
        u = User.objects.create_user(email="k@example.com", password="correcthorse77")
        self.client.force_login(u)
        response = self.client.post(reverse("accounts:resend_verification"), follow=True)
        self.assertRedirects(response, reverse("accounts:verification_sent"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["k@example.com"])
        self.assertContains(response, "Sent a new link")

    def test_resend_is_rate_limited(self):
        u = User.objects.create_user(email="k@example.com", password="correcthorse77")
        self.client.force_login(u)
        for _ in range(4):
            response = self.client.post(reverse("accounts:resend_verification"), follow=True)
        self.assertEqual(len(mail.outbox), 3)
        self.assertContains(response, "Wait a few minutes")

    def test_resend_reports_email_failure(self):
        u = User.objects.create_user(email="k@example.com", password="correcthorse77")
        self.client.force_login(u)
        with mock.patch("apps.accounts.views.send_mail", side_effect=Exception("down")):
            response = self.client.post(reverse("accounts:resend_verification"), follow=True)
        self.assertContains(response, "couldn&#x27;t send the email")

    def test_resend_skips_verified_users(self):
        u = User.objects.create_user(email="k@example.com", password="correcthorse77")
        u.email_verified_at = timezone.now()
        u.save()
        self.client.force_login(u)
        self.client.post(reverse("accounts:resend_verification"))
        self.assertEqual(len(mail.outbox), 0)

    def test_resend_requires_sign_in(self):
        response = self.client.post(reverse("accounts:resend_verification"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(mail.outbox), 0)


class CrossUserIsolationTests(TestCase):
    """
    The one test that must stay green forever. Phase D+ will add assertions
    that user A cannot read user B's trackers, entries, push subs, or
    calendar connections. For now, Phase B just proves that logging in as A
    does not expose B's identity.
    """
    def setUp(self):
        self.alice = User.objects.create_user(
            email="alice@example.com", password="correcthorse77",
            email_verified_at=timezone.now(),
        )
        self.bob = User.objects.create_user(
            email="bob@example.com", password="correcthorse88",
            email_verified_at=timezone.now(),
        )

    def test_alice_sees_her_own_email_on_settings(self):
        # Phase L moved "Signed in as" from Today to the Settings tab.
        self.client.force_login(self.alice)
        response = self.client.get(reverse("accounts:settings"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "alice@example.com")
        self.assertNotContains(response, "bob@example.com")


class SettingsHubTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            email="s@example.com", password="correcthorse77",
            email_verified_at=timezone.now(),
        )
        from apps.accounts.preferences import set_pref
        set_pref(self.user, "onboarded_r2", True)
        self.client.force_login(self.user)

    def test_settings_page_lists_every_sub_surface(self):
        response = self.client.get(reverse("accounts:settings"))
        self.assertEqual(response.status_code, 200)
        # Stats moved to the Analytics tab in L.2 — no longer on Settings.
        self.assertContains(response, "Habit library")
        self.assertContains(response, "Notifications")
        self.assertContains(response, "Calendars")
        self.assertContains(response, "Add to home screen")
        self.assertContains(response, "Sign out")
        self.assertContains(response, "s@example.com")

    def test_tab_bar_present_on_settings_and_today(self):
        for name in ("habits:today", "accounts:settings"):
            response = self.client.get(reverse(name))
            self.assertContains(response, 'class="tab-bar"', msg_prefix=f"{name} missing tab bar")


class EasternTimezoneTests(TestCase):
    """Every account is on Eastern time, and nothing can move it off."""

    def setUp(self):
        self.user = User.objects.create_user(
            email="tz@example.com", password="correcthorse77",
            email_verified_at=timezone.now(),
        )
        from apps.accounts.preferences import set_pref
        set_pref(self.user, "onboarded_r2", True)

    def test_migration_moves_existing_profiles_to_eastern(self):
        import importlib
        from django.apps import apps as django_apps
        migration = importlib.import_module(
            "apps.accounts.migrations.0003_profile_timezone_eastern"
        )
        self.user.profile.timezone = "Asia/Tokyo"
        self.user.profile.save()

        migration.move_everyone_to_eastern(django_apps, None)

        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.timezone, "America/New_York")

    def test_timezone_endpoint_is_gone(self):
        self.client.force_login(self.user)
        response = self.client.post("/timezone/", {"timezone": "Asia/Tokyo"})
        self.assertEqual(response.status_code, 404)
        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.timezone, "America/New_York")

    def test_pages_do_not_ship_the_browser_detect_script(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("accounts:settings"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "resolvedOptions().timeZone")
        self.assertNotContains(response, 'name="stored-timezone"')
