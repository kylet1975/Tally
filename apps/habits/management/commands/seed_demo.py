"""
Create a ready-to-use demo account for trying Tally locally.

    python manage.py seed_demo

Signs in as demo@tally.local / tallydemo123 — already email-verified, past
the morning-time onboarding, with three daily habits and about two weeks of
history (including gaps) so streaks, completion rates, and the focus page
have something to show. Today is left unlogged so the first tap is yours.

Idempotent: re-running resets the demo user's password and rebuilds its
habits from scratch. Refuses to run when DEBUG is off so a known password
never lands on the production database.
"""
from datetime import datetime, time, timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.accounts.preferences import set_pref
from apps.habits.models import Entry, HabitTemplate, Tracker
from apps.habits.services.time import user_timezone, user_today

DEMO_EMAIL = "demo@tally.local"
DEMO_PASSWORD = "tallydemo123"

# (template slug, days ago missed, days ago partial, usual log hours)
DEMO_HABITS = [
    ("water", {4, 9}, {7}, (9, 13, 20)),
    ("read", {2, 3, 11}, set(), (21, 22)),
    ("workout", {1, 6, 8, 13}, set(), (7, 18)),
]
HISTORY_DAYS = 14


class Command(BaseCommand):
    help = "Create a verified demo user with sample habits (local/dev only)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--force", action="store_true",
            help="Run even with DEBUG off. Don't use this on production.",
        )

    def handle(self, *args, **options):
        if not settings.DEBUG and not options["force"]:
            raise CommandError(
                "seed_demo creates an account with a published password; "
                "refusing to run with DEBUG off. Pass --force if you mean it."
            )

        # The library has to exist before habits can be built from it.
        call_command("seed_templates", stdout=self.stdout)

        User = get_user_model()
        user, created = User.objects.get_or_create(email=DEMO_EMAIL)
        user.is_active = True
        user.email_verified_at = user.email_verified_at or timezone.now()
        user.set_password(DEMO_PASSWORD)
        user.save()
        set_pref(user, "onboarded_r2", True)

        # Rebuild from scratch so re-runs land on the same known state.
        Tracker.objects.filter(user=user).delete()

        # The user's today, not the server's: TIME_ZONE is UTC, so in the
        # evening Eastern "yesterday" in UTC is the user's today.
        today = user_today(user)
        tz = user_timezone(user)
        for slug, missed, partial, hours in DEMO_HABITS:
            tpl = HabitTemplate.objects.get(slug=slug)
            tracker = Tracker.objects.create(
                user=user,
                template=tpl,
                name=tpl.name,
                unit=tpl.default_unit,
                target=tpl.default_target,
                cadence=Tracker.DAILY,
            )
            for days_ago in range(1, HISTORY_DAYS + 1):
                if days_ago in missed:
                    continue
                value = tracker.target
                if days_ago in partial:
                    value = max(1, tracker.target // 2)
                day = today - timedelta(days=days_ago)
                entry = Entry.objects.create(tracker=tracker, entry_date=day, value=value)
                # logged_at is auto_now_add; backdate it so the focus page's
                # hour-of-day histogram shows a real spread, not one spike.
                hour = hours[days_ago % len(hours)]
                Entry.objects.filter(pk=entry.pk).update(
                    logged_at=datetime.combine(day, time(hour, 15), tzinfo=tz),
                )

        self.stdout.write(self.style.SUCCESS(
            f"seed_demo: {'created' if created else 'reset'} {DEMO_EMAIL} "
            f"(password: {DEMO_PASSWORD}) with {len(DEMO_HABITS)} habits."
        ))
