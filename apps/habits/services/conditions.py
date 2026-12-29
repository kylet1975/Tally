"""
Phase M.2 — carrot / stick condition resolution.

Pure-ish service functions that coordinate HabitCondition + ConditionObligation
state changes. Called from:
- `services.logging.upsert_entry` when a tracker is logged (resolve any open
  obligations where this tracker is the target)
- `management.commands.daily_rollover` at each user's local midnight bucket
  (open new obligations for yesterday's missed sources, expire obligations
  whose due_date has passed)
- `services.streaks` (indirectly, via grace_dates fed in by callers who have
  looked up the user's resolved obligations)
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Iterable

from django.db.models import Q
from django.utils import timezone

from ..models import ArmedDay, ConditionObligation, Entry, HabitCondition, Tracker
from . import arming as arming_service


def grace_dates_for_tracker(tracker: Tracker) -> set[date]:
    """
    For a given SOURCE tracker, return the set of `source_missed_date` values
    whose obligations were resolved in time. These are the days a streak
    walker should treat as hits.
    """
    return set(
        ConditionObligation.objects
        .filter(
            condition__source=tracker,
            condition__when=HabitCondition.SKIPPED,
            resolved_at__isnull=False,
        )
        .values_list("source_missed_date", flat=True)
    )


def resolve_obligations_for_target(tracker: Tracker, on_date: date) -> int:
    """
    Called when a tracker has just been logged (value >= target) on `on_date`.
    Mark any open obligations where this tracker is the target AND due_date
    >= on_date as resolved. Returns the number resolved.

    Edge: if the user logs the target BEFORE the obligation was created (e.g.
    they log the backup habit before midnight rolls over on the primary),
    that's fine — the rollover will see a tracker entry for the required
    window and not create the obligation at all, so there's nothing to
    resolve here.
    """
    open_now = ConditionObligation.objects.filter(
        condition__target=tracker,
        condition__when=HabitCondition.SKIPPED,
        resolved_at__isnull=True,
        expired_at__isnull=True,
        due_date__gte=on_date,
    )
    count = open_now.update(resolved_at=timezone.now())
    return count


def create_obligations_for_user(user, yesterday: date, now) -> list[ConditionObligation]:
    """
    Called by `daily_rollover` at a user's local midnight bucket. For each
    SKIPPED condition whose source was required yesterday and not completed,
    create (idempotently) a ConditionObligation due on yesterday + grace_days.

    Returns the list of newly-created obligations (not those already present).
    """
    created: list[ConditionObligation] = []

    # Text-only consequences (no target tracker) have no obligation to
    # create — they fire a nudge push via send_reminders instead.
    sources_with_consequence = HabitCondition.objects.filter(
        source__user=user,
        source__archived_at__isnull=True,
        target__isnull=False,
        target__archived_at__isnull=True,
        when=HabitCondition.SKIPPED,
    ).select_related("source", "target")

    for cond in sources_with_consequence:
        # Phase R.1: a source only "misses" if it was armed yesterday.
        # Cadence-not-armed days don't carry commitment, so there's
        # nothing to owe. Uses the effective arm set (explicit ∪ pattern).
        if not arming_service.is_armed(cond.source, yesterday):
            continue
        # Was the source hit yesterday?
        hit = Entry.objects.filter(
            tracker=cond.source,
            entry_date=yesterday,
            value__gte=cond.source.target,
        ).exists()
        if hit:
            continue

        obligation, was_created = ConditionObligation.objects.get_or_create(
            condition=cond,
            source_missed_date=yesterday,
            defaults={"due_date": yesterday + timedelta(days=cond.grace_days)},
        )
        if was_created:
            created.append(obligation)

    return created


def expire_overdue_obligations_for_user(user, today: date, now) -> int:
    """
    Called at a user's local midnight bucket. Mark `expired_at` on any
    obligations whose due_date is strictly before today and that are still
    open (not resolved, not already expired). Returns the number expired.
    """
    return ConditionObligation.objects.filter(
        condition__source__user=user,
        resolved_at__isnull=True,
        expired_at__isnull=True,
        due_date__lt=today,
    ).update(expired_at=now)


def open_obligations_due_today(user, today: date):
    """
    For `send_reminders` — the obligations the user needs to resolve today to
    save the streak on the source habit. Each row has a `.condition.target`
    we can nag about.
    """
    return (
        ConditionObligation.objects
        .filter(
            condition__source__user=user,
            resolved_at__isnull=True,
            expired_at__isnull=True,
            due_date=today,
        )
        .select_related("condition__source", "condition__target")
    )


def reward_condition_for_source(tracker: Tracker) -> HabitCondition | None:
    """The reward (when=completed) condition attached to this source, or None."""
    return HabitCondition.objects.filter(
        source=tracker, when=HabitCondition.COMPLETED,
    ).select_related("target").first()
