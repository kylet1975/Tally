"""
Railway cron hits this every 5 minutes (see `railway.toml`). For each user
with push subscriptions, compute their local time, find active trackers
whose `reminder_time` falls in the current 5-minute bucket AND whose cadence
applies today, skip those the user already logged, and dispatch one push
per remaining tracker per subscription.

Dead subscriptions are pruned inside `apps.push.services.send_push`.
"""
from __future__ import annotations

from datetime import date as date_cls

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone

from datetime import timedelta

from apps.accounts.preferences import get_pref
from apps.habits.models import Entry, HabitCondition, Tracker
from apps.habits.services import arming as arming_service
from apps.habits.services import conditions as conditions_service
from apps.habits.services.streaks import is_required
from apps.habits.services.time import user_timezone
from apps.push.services import PushDisabled, send_to_user

# Fallback push time for consequence obligations where the target habit has
# no reminder_time of its own. Chosen as local 9:00 so the user has all day
# to clear the obligation.
OBLIGATION_FALLBACK_HOUR = 9

User = get_user_model()


class Command(BaseCommand):
    help = "Dispatch daily reminder push for the current 5-minute bucket."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report what would be sent without calling pywebpush.",
        )

    def handle(self, *args, dry_run: bool = False, **options):
        now_utc = timezone.now()
        # Any user with a subscription may be eligible — for a normal
        # reminder (reminder_time set) OR for a consequence obligation.
        candidates = (
            User.objects
            .filter(push_subscriptions__isnull=False)
            .distinct()
        )

        sent_total = 0
        pushed_trackers: list[str] = []
        pushed_obligations: list[str] = []

        for user in candidates:
            if not get_pref(user, "notifications.daily_reminders", True):
                continue

            tz = user_timezone(user)
            local_now = now_utc.astimezone(tz)
            bucket_floor_min = (local_now.minute // 5) * 5
            today: date_cls = local_now.date()

            trackers = user.trackers.filter(
                reminder_time__isnull=False,
                archived_at__isnull=True,
            )
            for t in trackers:
                rt = t.reminder_time
                if rt.hour != local_now.hour:
                    continue
                if not (bucket_floor_min <= rt.minute < bucket_floor_min + 5):
                    continue
                # Phase R.1 — only push for armed trackers. Uses the
                # effective arm set (explicit ArmedDay rows OR auto_arm
                # pattern match). Phase R.2's morning-review will add
                # explicit rows that can override the pattern.
                if not arming_service.is_armed(t, today):
                    continue
                if Entry.objects.filter(
                    tracker=t, entry_date=today, value__gte=t.target
                ).exists():
                    continue

                payload = {
                    "title": f"⏰ {t.name}",
                    "body": f"Time to log {t.target} {t.unit}.",
                    "url": f"/t/{t.slug}/",
                }

                if dry_run:
                    pushed_trackers.append(f"{user.email} → {t.name}")
                    continue

                try:
                    sent_total += send_to_user(user, payload)
                except PushDisabled:
                    self.stdout.write(self.style.WARNING(
                        "VAPID keys not set — skipping push dispatch."
                    ))
                    return

            # Text-only consequence nudge branch (Phase M.2.1). For each
            # source with a text-only skipped condition: if the source was
            # required yesterday and not completed, and we're in the source's
            # reminder_time bucket on the day after, fire a nudge. No DB
            # row is created — this is pure UI reminder.
            yesterday = today - timedelta(days=1)
            text_conditions = HabitCondition.objects.filter(
                source__user=user,
                source__archived_at__isnull=True,
                source__reminder_time__isnull=False,
                target__isnull=True,
                when=HabitCondition.SKIPPED,
            ).exclude(target_text="").select_related("source")
            for cond in text_conditions:
                src = cond.source
                srt = src.reminder_time
                if srt.hour != local_now.hour:
                    continue
                if not (bucket_floor_min <= srt.minute < bucket_floor_min + 5):
                    continue
                if not is_required(yesterday, src.cadence):
                    continue
                was_hit = Entry.objects.filter(
                    tracker=src, entry_date=yesterday, value__gte=src.target,
                ).exists()
                if was_hit:
                    continue

                payload = {
                    "title": f"⚠️ {src.name} owed",
                    "body": f"You skipped {src.name}. Reminder: your consequence was {cond.target_text}.",
                    "url": f"/t/{src.slug}/focus/",
                    "tag": f"nudge-{cond.id}-{yesterday.isoformat()}",
                }
                if dry_run:
                    pushed_obligations.append(
                        f"{user.email} → text-nudge: {src.name} → {cond.target_text}"
                    )
                    continue
                try:
                    sent_total += send_to_user(user, payload)
                except PushDisabled:
                    self.stdout.write(self.style.WARNING(
                        "VAPID keys not set — skipping push dispatch."
                    ))
                    return

            # Obligation branch: consequence obligations due today.
            # Fires at the target's reminder_time bucket, or 9 AM local if
            # the target has no reminder_time set.
            for ob in conditions_service.open_obligations_due_today(user, today):
                target = ob.condition.target
                source = ob.condition.source
                rt = target.reminder_time
                if rt is not None:
                    if rt.hour != local_now.hour:
                        continue
                    if not (bucket_floor_min <= rt.minute < bucket_floor_min + 5):
                        continue
                else:
                    if local_now.hour != OBLIGATION_FALLBACK_HOUR or bucket_floor_min != 0:
                        continue

                payload = {
                    "title": f"⚠️ {source.name} owed",
                    "body": (
                        f"You skipped {source.name}. Log {target.name} today "
                        f"or the streak goes."
                    ),
                    "url": f"/t/{target.slug}/focus/",
                    "tag": f"obligation-{ob.id}",
                }

                if dry_run:
                    pushed_obligations.append(
                        f"{user.email} → owed: {target.name} (missed {source.name})"
                    )
                    continue

                try:
                    sent_total += send_to_user(user, payload)
                except PushDisabled:
                    self.stdout.write(self.style.WARNING(
                        "VAPID keys not set — skipping push dispatch."
                    ))
                    return

        if dry_run:
            for line in pushed_trackers + pushed_obligations:
                self.stdout.write(line)
            self.stdout.write(self.style.SUCCESS(
                f"[dry-run] would push {len(pushed_trackers)} reminders + "
                f"{len(pushed_obligations)} obligation nudges."
            ))
        else:
            self.stdout.write(self.style.SUCCESS(
                f"send_reminders: {sent_total} pushes delivered."
            ))
