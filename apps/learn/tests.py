"""Phase Q — Learn tab 'apply to habit' flow tests."""
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.habits.models import Tracker

User = get_user_model()


def _make_verified_user(email="learner@example.com", password="correcthorse77"):
    u = User.objects.create_user(
        email=email, password=password,
        email_verified_at=timezone.now(),
    )
    from apps.accounts.preferences import set_pref
    set_pref(u, "onboarded_r2", True)
    return u


class LessonPageRendersApplyCTA(TestCase):
    """The picker shows on every apply-flow lesson, with the user's own habits."""

    def setUp(self):
        self.user = _make_verified_user()
        self.client.force_login(self.user)
        self.tracker = Tracker.objects.create(
            user=self.user, name="Drink water", target=8, unit="cups",
        )

    def test_cta_renders_with_users_active_trackers(self):
        response = self.client.get(reverse("learn:lesson", args=["make-it-easy"]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Apply to one of your habits")
        self.assertContains(response, self.tracker.name)
        self.assertContains(response, f'value="{self.tracker.slug}"')

    def test_cta_hidden_on_breaking_bad_habits(self):
        """Lesson 7's apply flow is deferred — no CTA."""
        response = self.client.get(reverse("learn:lesson", args=["breaking-bad-habits"]))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Apply to one of your habits")

    def test_cta_shows_empty_state_when_no_trackers(self):
        self.tracker.delete()
        response = self.client.get(reverse("learn:lesson", args=["small-habits"]))
        self.assertContains(response, "Apply to one of your habits")
        self.assertContains(response, "don't have any active habits yet")

    def test_cta_does_not_include_other_users_trackers(self):
        other = _make_verified_user(email="other@example.com")
        Tracker.objects.create(user=other, name="Other secret habit", target=1, unit="x")
        response = self.client.get(reverse("learn:lesson", args=["make-it-easy"]))
        self.assertNotContains(response, "Other secret habit")


class ApplyRedirectView(TestCase):
    def setUp(self):
        self.user = _make_verified_user()
        self.client.force_login(self.user)
        self.tracker = Tracker.objects.create(
            user=self.user, name="Read", target=10, unit="pages",
        )

    def test_post_redirects_to_focus_with_lesson_query(self):
        response = self.client.post(
            reverse("learn:apply", args=["make-it-easy"]),
            {"tracker": self.tracker.slug},
        )
        self.assertEqual(response.status_code, 302)
        expected = reverse("habits:focus_detail", args=[self.tracker.slug])
        self.assertEqual(response["Location"], f"{expected}?lesson=make-it-easy")

    def test_unknown_lesson_404s(self):
        response = self.client.post(
            reverse("learn:apply", args=["not-a-lesson"]),
            {"tracker": self.tracker.slug},
        )
        self.assertEqual(response.status_code, 404)

    def test_deferred_lesson_404s(self):
        response = self.client.post(
            reverse("learn:apply", args=["breaking-bad-habits"]),
            {"tracker": self.tracker.slug},
        )
        self.assertEqual(response.status_code, 404)

    def test_other_users_tracker_slug_404s(self):
        other = _make_verified_user(email="other@example.com")
        other_tracker = Tracker.objects.create(
            user=other, name="Theirs", target=1, unit="x",
        )
        response = self.client.post(
            reverse("learn:apply", args=["make-it-easy"]),
            {"tracker": other_tracker.slug},
        )
        self.assertEqual(response.status_code, 404)

    def test_get_rejected(self):
        response = self.client.get(reverse("learn:apply", args=["make-it-easy"]))
        self.assertEqual(response.status_code, 405)

    def test_unauth_redirects_to_login(self):
        self.client.logout()
        response = self.client.post(
            reverse("learn:apply", args=["make-it-easy"]),
            {"tracker": self.tracker.slug},
        )
        self.assertEqual(response.status_code, 302)
