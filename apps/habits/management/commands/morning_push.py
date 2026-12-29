"""
Phase R.3 — morning planning push.

Railway cron hits this every 5 minutes. For each user with at least one
push subscription + `notifications.daily_reminders` enabled, the command
checks whether now matches the user's `profile.morning_push_time` in
their local timezone (5-minute bucket). If so, decides whether to send:

- Skip when 4 or more of the user's active trackers auto-arm today —
  they've opted into autopilot; a planning push would be noise.
- Skip when the user has already created any ArmedDay row for today
  (they've been through the pick-today flow, armed or disarmed).

Otherwise push "Pick today's habits" with a link into /today/pick/.
"""
from __future__ import annotations

from datetime import date as date_cls

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.accounts.preferences import get_pref
from apps.habits.models import ArmedDay, Tracker
from apps.habits.services import arming as arming_service
from apps.habits.services.time import user_timezone
from apps.push.services import PushDisabled, send_to_user

User = get_user_model()

# If this many or more of the user's trackers auto-arm today, we skip the
# morning push — they're on autopilot and a nudge would be spam.
AUTO_ARMED_SKIP_THRESHOLD = 4


class Command(BaseCommand):
    help = "Send the morning 'pick today's habits' push to users whose morning_push_time matches this 5-min bucket."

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
            .filter(profile__isnull=False)
            .distinct()
            .select_related("profile")
        )

        sent_total = 0
        pushed: list[str] = []

        for user in candidates:
            if not get_pref(user, "notifications.daily_reminders", True):
                continue

            profile = user.profile
            tz = user_timezone(user)
            local_now = now_utc.astimezone(tz)
            bucket_floor_min = (local_now.minute // 5) * 5
            target = profile.morning_push_time

            # Bucket-match the morning time.
            if target.hour != local_now.hour:
                continue
            if not (bucket_floor_min <= target.minute < bucket_floor_min + 5):
                continue

            today: date_cls = local_now.date()

            # Skip if the user already committed today (any ArmedDay row).
            if ArmedDay.objects.filter(
                tracker__user=user, armed_date=today,
            ).exists():
                continue

            # Skip when the user is heavily autopiloted.
            auto_armed_today = sum(
                1 for t in Tracker.objects.active_for_user(user)
                if arming_service.is_pattern_day(t, today)
            )
            if auto_armed_today >= AUTO_ARMED_SKIP_THRESHOLD:
                continue

            # Skip if the user has no active trackers at all — nothing to pick.
            if not Tracker.objects.active_for_user(user).exists():
                continue

            payload = {
                "title": "Pick today's habits",
                "body": "Tap to plan your day.",
                "url": "/today/",
                "tag": f"morning-{user.id}-{today.isoformat()}",
            }

            if dry_run:
                pushed.append(f"{user.email} → morning push")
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
                f"[dry-run] would push {len(pushed)} morning nudges."
            ))
        else:
            self.stdout.write(self.style.SUCCESS(
                f"morning_push: {sent_total} pushes delivered."
            ))
