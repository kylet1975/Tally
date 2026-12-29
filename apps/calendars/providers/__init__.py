"""
Calendar provider adapters. Each file wraps one provider's quirks so the
service layer in `apps.calendars.services` can treat all three uniformly.

The base interface lives in `base.py`. Outlook and Google use OAuth 2.0
through `requests-oauthlib`; Apple has no API and is served by an ICS feed
(see `ics.py`).
"""
from __future__ import annotations

from apps.calendars.models import CalendarConnection

from .base import CalendarProvider
from .google import GoogleProvider
from .ics import ApplecalProvider
from .outlook import OutlookProvider


PROVIDERS: dict[str, type[CalendarProvider]] = {
    CalendarConnection.OUTLOOK: OutlookProvider,
    CalendarConnection.GOOGLE: GoogleProvider,
    CalendarConnection.APPLE_ICS: ApplecalProvider,
}


def get_provider(key: str) -> type[CalendarProvider]:
    try:
        return PROVIDERS[key]
    except KeyError as exc:
        raise ValueError(f"Unknown calendar provider: {key!r}") from exc
