"""
Railway cron fires this every 5 minutes. Finds users whose trackers have
changed in the last few minutes (via the "dirty" cache marker written by
`apps.calendars.signals`) and flushes each one's connections to the real
providers.
"""
from __future__ import annotations

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from apps.calendars import services

User = get_user_model()


class Command(BaseCommand):
    help = "Flush debounced calendar syncs for all dirty users."

    def handle(self, *args, **options):
        # We scan every user who has at least one connection — cheap and
        # guaranteed correct even if the dirty flag got evicted from cache.
        qs = User.objects.filter(calendar_connections__isnull=False).distinct()
        total = 0
        for user in qs:
            if not services.is_dirty(user.pk):
                continue
            report = services.sync_user(user)
            services.clear_dirty(user.pk)
            total += 1
            for conn_id, stats in report.items():
                self.stdout.write(
                    f"user {user.email} / conn {conn_id} → {stats}"
                )
        self.stdout.write(self.style.SUCCESS(
            f"sync_pending_calendars: {total} user(s) flushed."
        ))
