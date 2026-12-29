"""
Timezone helpers. "Today" is a user-local concept: at midnight in Tokyo it's
still yesterday in San Francisco. We always resolve "today" through the
user's `Profile.timezone` instead of the server's clock.
"""
from __future__ import annotations

from datetime import date
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.utils import timezone


def user_timezone(user) -> ZoneInfo:
    """
    The ZoneInfo for a user's local timezone. Falls back to UTC if the
    stored tz is empty, malformed, or unknown — never raises.
    """
    tz_name = ""
    profile = getattr(user, "profile", None)
    if profile is not None:
        tz_name = (profile.timezone or "").strip()
    try:
        return ZoneInfo(tz_name) if tz_name else ZoneInfo("UTC")
    except ZoneInfoNotFoundError:
        return ZoneInfo("UTC")


def user_today(user) -> date:
    """Today's date in the user's local timezone."""
    return timezone.now().astimezone(user_timezone(user)).date()
