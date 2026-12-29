"""
Signal handlers that mark a user "dirty" whenever one of their trackers
changes. The actual calendar sync runs on a schedule (via
`sync_pending_calendars`) so bursts of edits only produce one calendar
write per user.
"""
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from apps.habits.models import Tracker

from . import services


@receiver(post_save, sender=Tracker)
def _mark_dirty_on_save(sender, instance: Tracker, **kwargs):
    services.mark_dirty(instance.user_id)


@receiver(post_delete, sender=Tracker)
def _mark_dirty_on_delete(sender, instance: Tracker, **kwargs):
    services.mark_dirty(instance.user_id)
