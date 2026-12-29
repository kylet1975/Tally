"""
Streak math. Pure functions over sets of dates — no DB, no model imports —
so they're trivially unit-tested and portable to Postgres later as a view
if performance warrants it.

A "hit" is a day where `entry.value >= tracker.target`. A "required day" is
a day the cadence says the user should log. The current streak is the number
of consecutive required days counting backward from today (or yesterday if
today is still open) where every required day has a hit. The longest streak
is the longest such run anywhere in the user's history.

Cadence formats supported:
- "daily" — every day
- "weekdays" — Mon–Fri
- "weekends" — Sat–Sun
- "custom:XXXX" — any subset of M T W R F S U (R=Thu, U=Sun — standard
  university scheduling convention to avoid T/S collisions)
"""
from __future__ import annotations

from collections.abc import Iterable, Iterator
from datetime import date, timedelta


# ---------------------------------------------------------------------------
# Cadence
# ---------------------------------------------------------------------------

DAILY = "daily"
WEEKDAYS = "weekdays"
WEEKENDS = "weekends"
CUSTOM_PREFIX = "custom:"

# weekday() returns 0=Mon .. 6=Sun
_LETTER_TO_WEEKDAY = {"M": 0, "T": 1, "W": 2, "R": 3, "F": 4, "S": 5, "U": 6}
_WEEKDAY_TO_LETTER = {v: k for k, v in _LETTER_TO_WEEKDAY.items()}


def required_weekdays(cadence: str) -> frozenset[int]:
    """
    Resolve a cadence string to the set of weekday ints it applies to.
    Falls back to all 7 days for unknown values so we never under-count.
    """
    if cadence == WEEKDAYS:
        return frozenset({0, 1, 2, 3, 4})
    if cadence == WEEKENDS:
        return frozenset({5, 6})
    if cadence.startswith(CUSTOM_PREFIX):
        letters = cadence[len(CUSTOM_PREFIX):]
        picked = {_LETTER_TO_WEEKDAY[c] for c in letters if c in _LETTER_TO_WEEKDAY}
        return frozenset(picked) if picked else frozenset(range(7))
    return frozenset(range(7))  # daily or unknown


def is_required(d: date, cadence: str) -> bool:
    """Does the user's cadence call for logging on this date?"""
    return d.weekday() in required_weekdays(cadence)


def iter_required_days(start: date, end: date, cadence: str) -> Iterator[date]:
    """Yield every required date in [start, end] inclusive."""
    if start > end:
        return
    days = required_weekdays(cadence)
    cursor = start
    while cursor <= end:
        if cursor.weekday() in days:
            yield cursor
        cursor += timedelta(days=1)


def cadence_letters(cadence: str) -> str:
    """
    Return the canonical day-letter string for a cadence, in weekday order.
    Used by form round-trip and by the day-strip UI planned in #22.
    """
    picked = sorted(required_weekdays(cadence))
    return "".join(_WEEKDAY_TO_LETTER[d] for d in picked)


# ---------------------------------------------------------------------------
# Streaks
# ---------------------------------------------------------------------------

def current_streak(
    hits: Iterable[date],
    cadence: str,
    today: date,
    grace_dates: Iterable[date] = (),
    armed_dates: Iterable[date] | None = None,
) -> int:
    """
    Count required days backward from `today` until we hit a required day
    without a hit. If today is required but not yet logged, we start from
    yesterday — so an un-logged "today" doesn't visibly break the streak
    before the user has had a chance to log.

    `grace_dates` are days where the source was missed but a resolved
    consequence obligation (Phase M.2) saved the day. They count as hits.

    `armed_dates` (Phase R.1): when provided, "required" means "in the
    armed set" rather than "cadence-matches." Callers in the armed-day
    world (every view after R.1) pass this; legacy callers that still
    want cadence-enforced behavior omit it.
    """
    hit_set = set(hits) | set(grace_dates)
    if not hit_set:
        return 0

    if armed_dates is not None:
        armed_set = set(armed_dates)
        is_required_day = lambda d: d in armed_set  # noqa: E731
    else:
        is_required_day = lambda d: is_required(d, cadence)  # noqa: E731

    cursor = today
    if is_required_day(cursor) and cursor not in hit_set:
        cursor -= timedelta(days=1)

    earliest = min(hit_set)
    streak = 0
    while cursor >= earliest - timedelta(days=1):
        if is_required_day(cursor):
            if cursor in hit_set:
                streak += 1
            else:
                break
        cursor -= timedelta(days=1)
    return streak


def longest_streak(
    hits: Iterable[date],
    cadence: str,
    grace_dates: Iterable[date] = (),
    armed_dates: Iterable[date] | None = None,
) -> int:
    """
    Longest run of consecutive required days with a hit, anywhere in the
    history. Grace dates count as hits. When `armed_dates` is provided,
    we walk those in sorted order and treat a gap between adjacent armed
    dates as transparent — a non-armed day doesn't break the streak,
    only an armed-and-missed day does.
    """
    hit_set = set(hits) | set(grace_dates)
    if not hit_set:
        return 0

    best = current = 0
    if armed_dates is not None:
        for d in sorted(set(armed_dates)):
            if d in hit_set:
                current += 1
                if current > best:
                    best = current
            else:
                current = 0
    else:
        for d in iter_required_days(min(hit_set), max(hit_set), cadence):
            if d in hit_set:
                current += 1
                if current > best:
                    best = current
            else:
                current = 0
    return best


# ---------------------------------------------------------------------------
# Rate rollups (used by Stats)
# ---------------------------------------------------------------------------

def completion_rate(
    hits: Iterable[date],
    cadence: str,
    window_start: date,
    window_end: date,
    grace_dates: Iterable[date] = (),
    armed_dates: Iterable[date] | None = None,
) -> tuple[int, int]:
    """
    (hits_in_window, required_in_window) over the inclusive window.
    Returning both counts lets the caller aggregate across trackers before
    computing a percentage. Grace dates count as hits. When `armed_dates`
    is provided, the denominator is the number of armed days in the
    window, not the number of cadence-required days.
    """
    hit_set = set(hits) | set(grace_dates)
    if armed_dates is not None:
        armed_in_window = [
            d for d in armed_dates if window_start <= d <= window_end
        ]
        required = len(armed_in_window)
        hit_count = sum(1 for d in armed_in_window if d in hit_set)
    else:
        required = sum(1 for _ in iter_required_days(window_start, window_end, cadence))
        hit_count = sum(1 for d in hit_set if window_start <= d <= window_end)
    return hit_count, required
