"""
The three inputs every streak calculation needs for one tracker, fetched in
one place instead of being re-assembled by hand in each view and service.
"""
from __future__ import annotations

from apps.habits.models import Entry, Tracker
from apps.habits.services import arming as arming_service
from apps.habits.services import conditions as conditions_service


def streak_inputs(tracker: Tracker) -> tuple[set, set, set]:
    """(hit_dates, grace_dates, armed_dates) for `tracker`."""
    hit_dates = set(
        Entry.objects
        .filter(tracker=tracker, value__gte=tracker.target)
        .values_list("entry_date", flat=True)
    )
    grace_dates = conditions_service.grace_dates_for_tracker(tracker)
    armed_dates = arming_service.armed_dates_for_tracker(tracker)
    return hit_dates, grace_dates, armed_dates
