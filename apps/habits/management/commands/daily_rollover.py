"""
Phase M.2 — daily rollover cron.

Railway cron hits this every 5 minutes. For each user whose local time has
*just* crossed midnight within the current 5-minute bucket, process the
previous day:
1. Expire any ConditionObligations whose due_date has passed without
   resolution. This triggers the streak break for the source habit.
2. Create new ConditionObligations for each skipped-condition source
   that was required yesterday but not completed.

The 5-minute bucket matches send_reminders' pattern so timezone handling
stays consistent across the two crons.
"""
from __future__ import annotations

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.habits.services import conditions as conditions_service
from apps.habits.services.time import user_timezone

User = get_user_model()


class Command(BaseCommand):
    help = "End-of-day rollover: expire overdue obligations, open new ones for yesterday's misses."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report what would happen without writing to the DB.",
        )
        parser.add_argument(
            "--user",
            dest="user_email",
            help="Run against one user (by email) regardless of their local time. For testing.",
        )

    def handle(self, *args, dry_run: bool = False, user_email: str | None = None, **options):
        now_utc = timezone.now()
        created_total = 0
        expired_total = 0

        candidates = User.objects.filter(trackers__isnull=False).distinct()
        if user_email:
            candidates = candidates.filter(email=user_email)

        for user in candidates:
            tz = user_timezone(user)
            local_now = now_utc.astimezone(tz)

            # Only run for users in the midnight 5-minute bucket, unless --user override.
            if not user_email and not (local_now.hour == 0 and local_now.minute < 5):
                continue

            today = local_now.date()
            yesterday = today - timedelta(days=1)

            # Step 1: expire anything overdue.
            expired = conditions_service.expire_overdue_obligations_for_user(
                user, today, now_utc,
            ) if not dry_run else 0

            # Step 2: open new obligations for yesterday's missed required sources.
            created = conditions_service.create_obligations_for_user(
                user, yesterday, now_utc,
            ) if not dry_run else []

            if dry_run:
                self.stdout.write(
                    f"[dry-run] {user.email}: would expire overdue and open obligations for "
                    f"{yesterday} based on misses."
                )
                continue

            created_total += len(created)
            expired_total += expired

            if created or expired:
                self.stdout.write(
                    f"{user.email}: +{len(created)} opened, {expired} expired."
                )

        self.stdout.write(self.style.SUCCESS(
            f"daily_rollover: {created_total} obligations opened, "
            f"{expired_total} expired."
        ))
