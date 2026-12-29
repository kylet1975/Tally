"""
Phase R.3 — afternoon nag.

Railway cron hits this every 5 minutes. At each user's local 16:00–16:04
bucket, if they still haven't picked today's habits (no ArmedDay row of
any kind exists for today) AND they have active trackers AND haven't
disabled daily reminders, push "Pick today's habits."

The cadence is the same as `morning_push` but the trigger is a fixed
4 PM local wall-clock, not a user setting. Keeps the implementation and
the user mental model simple: the morning time is the one you set.
"""
from __future__ import annotations

from datetime import date as date_cls

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.accounts.preferences import get_pref
from apps.habits.models import ArmedDay, Tracker
from apps.habits.services.time import user_timezone
from apps.push.services import PushDisabled, send_to_user

User = get_user_model()

AFTERNOON_HOUR = 16


class Command(BaseCommand):
    help = "Send the afternoon 'you haven't picked today' nag at local 16:00."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report what would be pushed without calling pywebpush.",
        )
        parser.add_argument(
            "--now",
            dest="now_iso",
            help="Override the current UTC time (ISO 8601) for testing.",
        )

    def handle(self, *args, dry_run: bool = False, now_iso: str | None = None, **options):
        if now_iso:
            from datetime import datetime as _dt
            now_utc = _dt.fromisoformat(now_iso)
            if now_utc.tzinfo is None:
                import datetime as _dtm
                now_utc = now_utc.replace(tzinfo=_dtm.timezone.utc)
        else:
            now_utc = timezone.now()
        candidates = (
            User.objects
            .filter(push_subscriptions__isnull=False)
            .distinct()
        )

        sent_total = 0
        pushed: list[str] = []

        for user in candidates:
            if not get_pref(user, "notifications.daily_reminders", True):
                continue

            tz = user_timezone(user)
            local_now = now_utc.astimezone(tz)
            bucket_floor_min = (local_now.minute // 5) * 5

            if local_now.hour != AFTERNOON_HOUR:
                continue
            if bucket_floor_min != 0:
                continue  # fires exactly once in the 16:00–16:04 bucket

            today: date_cls = local_now.date()

            if not Tracker.objects.active_for_user(user).exists():
                continue
            if ArmedDay.objects.filter(
                tracker__user=user, armed_date=today,
            ).exists():
                continue  # user already committed today

            payload = {
                "title": "Still got time",
                "body": "Pick today's habits before the day gets away from you.",
                "url": "/today/",
                "tag": f"afternoon-{user.id}-{today.isoformat()}",
            }

            if dry_run:
                pushed.append(f"{user.email} → afternoon nag")
                continue

            try:
                sent_total += send_to_user(user, payload)
            except PushDisabled:
                self.stdout.write(self.style.WARNING(
                    "VAPID keys not set — skipping push dispatch."
                ))
                return

        if dry_run:
            for line in pushed:
                self.stdout.write(line)
            self.stdout.write(self.style.SUCCESS(
                f"[dry-run] would push {len(pushed)} afternoon nags."
            ))
        else:
            self.stdout.write(self.style.SUCCESS(
                f"afternoon_nag: {sent_total} pushes delivered."
            ))
