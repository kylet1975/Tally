"""
Phase R.1 — arming service.

The streak math treats "armed days" as the required-day set for a tracker.
A date is armed when EITHER:

1. An explicit `ArmedDay` row exists for (tracker, date) — this is how
   the historical-hit backfill, the pick-today review (Phase R.2), and
   retroactive-log-arming all record commitment, OR
2. The tracker's `auto_arm_days` pattern covers that date's weekday and
   the date is within the tracker's "active window" (from its earliest
   historical hit or today-30 if newer, through today).

The second clause is what makes R.1 invisible to existing users: every
day a tracker's cadence used to flag as "required" is still counted
as "armed," without the migration having to backfill a row per past day
per tracker. Phase R.2's morning review will inject explicit ArmedDay
rows (or, eventually, negative rows) to override the pattern.

The service keeps three write-paths:
- `ensure_auto_armed_for_today` — reserved for Phase R.2; a no-op in
  R.1 (the pattern already covers today).
- `arm_for_date` — low-level get-or-create for explicit rows.
- `arm_retroactively_on_log` — reserved for Phase R.2; a no-op in R.1
  (the pattern already covers any day the user logs on).
"""
from __future__ import annotations

from datetime import date as date_cls, timedelta
from typing import Iterable

from apps.habits.models import ArmedDay, Entry, Tracker


_LETTER_TO_WEEKDAY = {"M": 0, "T": 1, "W": 2, "R": 3, "F": 4, "S": 5, "U": 6}

# How far back to walk for pattern-matching armed dates when the tracker
# has no historical entries to anchor from. 30 days is enough for every
# streak-display surface Tally currently renders.
_PATTERN_LOOKBACK_DAYS = 30


def _pattern_weekdays(auto_arm_days: str) -> set[int]:
    if not auto_arm_days:
        return set()
    return {
        _LETTER_TO_WEEKDAY[c]
        for c in auto_arm_days if c in _LETTER_TO_WEEKDAY
    }


def is_pattern_day(tracker: Tracker, day: date_cls) -> bool:
    """Does `tracker.auto_arm_days` cover `day`'s weekday?"""
    return day.weekday() in _pattern_weekdays(tracker.auto_arm_days)


def _pattern_dates(auto_arm_days: str, start: date_cls, end: date_cls) -> set[date_cls]:
    wanted = _pattern_weekdays(auto_arm_days)
    if not wanted:
        return set()
    out: set[date_cls] = set()
    cursor = start
    while cursor <= end:
        if cursor.weekday() in wanted:
            out.add(cursor)
        cursor += timedelta(days=1)
    return out


def ensure_auto_armed_for_today(user, today: date_cls) -> int:
    """
    Reserved for Phase R.2. In R.1 the pattern-matching clause in
    `armed_dates_for_tracker` makes explicit row creation unnecessary.
    No-op for now; wire this up in R.2 when the morning-review flow
    starts recording explicit commitments.
    """
    return 0


def arm_for_date(tracker: Tracker, armed_date: date_cls, is_auto: bool = False) -> ArmedDay:
    """Low-level: get-or-create one explicit ArmedDay row."""
    row, _ = ArmedDay.objects.get_or_create(
        tracker=tracker,
        armed_date=armed_date,
        defaults={"is_auto_armed": is_auto},
    )
    return row


def arm_retroactively_on_log(tracker: Tracker, log_date: date_cls) -> bool:
    """
    Reserved for Phase R.2 (which will let users opt-out of auto-arm
    days — at which point a late log needs to re-arm the day to count).
    In R.1 the pattern clause covers any day the user logs on, so there's
    no state change needed. Kept as a named entry point so R.2 can wire
    it in without touching callers.
    """
    return False


def is_armed(tracker: Tracker, armed_date: date_cls) -> bool:
    if armed_date in armed_dates_for_tracker(tracker):
        return True
    return False


def _tracker_window(tracker: Tracker, today: date_cls) -> tuple[date_cls, date_cls]:
    """
    [start, end] for pattern-matching. Start is the tracker's earliest
    entry date or today - _PATTERN_LOOKBACK_DAYS, whichever is older. End
    is today.
    """
    earliest = (
        Entry.objects
        .filter(tracker=tracker)
        .order_by("entry_date")
        .values_list("entry_date", flat=True)
        .first()
    )
    fallback = today - timedelta(days=_PATTERN_LOOKBACK_DAYS)
    start = earliest if earliest is not None and earliest < fallback else fallback
    return start, today


def armed_dates_for_tracker(
    tracker: Tracker,
    today: date_cls | None = None,
) -> set[date_cls]:
    """
    Effective armed set:
      (explicit armed rows ∪ pattern-matching dates) − explicit disarm rows.

    Phase R.2: when the user unchecks a pattern-armed day in the morning
    review, we persist a row with is_disarmed=True. Those dates fall out
    of the effective set.
    """
    from django.utils import timezone as _tz
    today = today or _tz.localdate()

    armed_rows = set(
        ArmedDay.objects
        .filter(tracker=tracker, is_disarmed=False)
        .values_list("armed_date", flat=True)
    )
    disarmed_rows = set(
        ArmedDay.objects
        .filter(tracker=tracker, is_disarmed=True)
        .values_list("armed_date", flat=True)
    )
    start, end = _tracker_window(tracker, today)
    pattern = _pattern_dates(tracker.auto_arm_days, start, end)
    return (armed_rows | pattern) - disarmed_rows


def armed_dates_for_trackers(
    tracker_ids: Iterable[int],
    today: date_cls | None = None,
) -> dict[int, set[date_cls]]:
    """
    Bulk variant for list views (Today, Stats). One ArmedDay query +
    pattern computation per tracker in Python. Returns
    {tracker_id: effective_armed_set}.
    """
    from django.utils import timezone as _tz
    today = today or _tz.localdate()

    ids = list(tracker_ids)
    if not ids:
        return {}

    armed_by: dict[int, set[date_cls]] = {}
    disarmed_by: dict[int, set[date_cls]] = {}
    for tid, d, is_disarmed in (
        ArmedDay.objects
        .filter(tracker_id__in=ids)
        .values_list("tracker_id", "armed_date", "is_disarmed")
    ):
        if is_disarmed:
            disarmed_by.setdefault(tid, set()).add(d)
        else:
            armed_by.setdefault(tid, set()).add(d)

    out: dict[int, set[date_cls]] = {}
    trackers = Tracker.objects.filter(id__in=ids).only(
        "id", "auto_arm_days"
    )
    earliest_by: dict[int, date_cls] = {}
    from django.db.models import Min
    for row in (
        Entry.objects
        .filter(tracker_id__in=ids)
        .values("tracker_id")
        .annotate(earliest=Min("entry_date"))
    ):
        earliest_by[row["tracker_id"]] = row["earliest"]

    fallback_start = today - timedelta(days=_PATTERN_LOOKBACK_DAYS)
    for t in trackers:
        earliest = earliest_by.get(t.id)
        start = earliest if earliest is not None and earliest < fallback_start else fallback_start
        pattern = _pattern_dates(t.auto_arm_days, start, today)
        armed = armed_by.get(t.id, set())
        disarmed = disarmed_by.get(t.id, set())
        out[t.id] = (armed | pattern) - disarmed
    return out
