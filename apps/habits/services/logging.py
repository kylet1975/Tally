"""
The single write path for an `Entry`. Every call site goes through here so
there's one place that enforces "the tracker belongs to the signed-in user"
and one place to add future hooks (streak milestones, calendar sync).
"""
from __future__ import annotations

import logging
from datetime import date as date_cls

from django.conf import settings
from django.db import transaction

from apps.accounts.preferences import get_pref
from apps.habits.models import Entry, HabitCondition, Tracker
from apps.habits.services import arming as arming_service
from apps.habits.services import conditions as conditions_service
from apps.habits.services.streak_inputs import streak_inputs
from apps.habits.services.streaks import current_streak

log = logging.getLogger(__name__)


class TrackerNotOwned(Exception):
    """Raised when a caller tries to log against a tracker they don't own."""


@transaction.atomic
def upsert_entry(user, tracker_id: int, date: date_cls, value: int | None = None) -> Entry:
    """
    Create or update today's entry for one of the user's trackers. If
    `value` is None we default to the tracker's target — the "one tap means
    done" semantic. Returns the Entry.

    Raises TrackerNotOwned if the tracker isn't the user's; views translate
    that to a 404.
    """
    try:
        tracker = Tracker.objects.active_for_user(user).get(pk=tracker_id)
    except Tracker.DoesNotExist as exc:
        raise TrackerNotOwned() from exc

    effective_value = tracker.target if value is None else value
    entry, _created = Entry.objects.update_or_create(
        tracker=tracker,
        entry_date=date,
        defaults={"value": effective_value},
    )

    # Phase M.2 — condition hooks. Only fire when this write counts as a hit.
    reward_unlocked: HabitCondition | None = None
    if effective_value >= tracker.target:
        # Phase R.1 — retroactive arm. If the user is logging a habit that
        # isn't armed yet (because they missed the morning review, or the
        # habit has no auto_arm_days pattern), arm it now so this day
        # counts for the streak. We don't ever punish a user for logging.
        arming_service.arm_retroactively_on_log(tracker, date)

        conditions_service.resolve_obligations_for_target(tracker, date)
        reward_unlocked = conditions_service.reward_condition_for_source(tracker)

    # Attach for the view to pick up (HTMX swap renders the toast).
    entry._reward_unlocked = reward_unlocked  # type: ignore[attr-defined]

    _maybe_push_milestone(user, tracker, date)
    return entry


@transaction.atomic
def save_entry_note(user, entry_id: int, note: str) -> Entry:
    """
    Attach / update / clear the free-text note on one of the user's entries.
    Authz: the entry's tracker must belong to `user`. Raises TrackerNotOwned
    if it doesn't — views translate that to 404. Note is trimmed and capped
    at the model's max_length.
    """
    try:
        entry = Entry.objects.select_related("tracker").get(
            pk=entry_id,
            tracker__user=user,
        )
    except Entry.DoesNotExist as exc:
        raise TrackerNotOwned() from exc

    trimmed = (note or "").strip()[:500]
    entry.note = trimmed
    entry.save(update_fields=["note"])
    return entry


@transaction.atomic
def remove_entry(user, tracker_id: int, date: date_cls) -> bool:
    """
    Undo today's log. Returns True if a row was deleted, False if none
    existed. Same authz contract as upsert_entry.
    """
    try:
        tracker = Tracker.objects.active_for_user(user).get(pk=tracker_id)
    except Tracker.DoesNotExist as exc:
        raise TrackerNotOwned() from exc

    deleted, _ = Entry.objects.filter(tracker=tracker, entry_date=date).delete()
    return deleted > 0


def _maybe_push_milestone(user, tracker: Tracker, today: date_cls) -> None:
    """
    After an entry is saved, check whether the user's current streak on this
    tracker lands exactly on a milestone (7/21/50/100). If so, send a push.

    Checks exactly once per day: we only fire if today's value cleared the
    target, otherwise an undo-then-redo loop could double-trigger. The push
    itself is idempotent-safe on the browser side (same tag).
    """
    thresholds = set(getattr(settings, "STREAK_MILESTONES", (7, 21, 50, 100)))
    if not get_pref(user, "notifications.streak_milestones", True):
        return

    # Only worth computing if today's entry actually counts as a hit.
    today_hit = Entry.objects.filter(
        tracker=tracker, entry_date=today, value__gte=tracker.target
    ).exists()
    if not today_hit:
        return

    hits, grace_dates, armed_dates = streak_inputs(tracker)
    streak = current_streak(
        hits, tracker.cadence, today,
        grace_dates=grace_dates, armed_dates=armed_dates,
    )
    if streak not in thresholds:
        return

    # Lazy import so circular deps don't bite at startup.
    from apps.push.services import PushDisabled, send_to_user

    payload = {
        "title": f"🔥 {streak}-day streak!",
        "body": f"You just hit {streak} days of {tracker.name}. Nice work.",
        "url": "/stats/",
    }
    try:
        send_to_user(user, payload)
    except PushDisabled:
        log.info("Milestone push skipped — VAPID keys not configured.")
