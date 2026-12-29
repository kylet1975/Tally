"""
Apple Calendar "provider" — not really a provider, since Apple has no
Calendar API we can push events into. Instead, the user subscribes to a
URL (`/calendars/ics/<user_id>/?token=<signed>`) and Apple polls it. This
module renders the ICS body from the user's current Tracker set.

Caveats (full list in issue #13):
- Apple polls when it wants; changes may surface slowly.
- Deleting events after they've synced is unreliable.
- We can't tell whether the user has actually subscribed.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

from django.conf import settings


def build_ics_body(user) -> str:
    """
    Render a VCALENDAR with one recurring VEVENT per active tracker that has
    a reminder_time. Returns the full ICS payload as a string.
    """
    from apps.habits.models import Tracker

    trackers = (
        Tracker.objects.active_for_user(user)
        .filter(reminder_time__isnull=False)
        .order_by("created_at")
    )

    tz_name = "UTC"
    try:
        tz_name = user.profile.timezone or "UTC"
    except Exception:
        pass

    lines: list[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Tally//Tally Habits//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:Tally — {user.email}",
        f"X-WR-TIMEZONE:{tz_name}",
    ]

    now = datetime.now(tz=timezone.utc)
    dtstamp = _fmt(now)

    for t in trackers:
        rt: time = t.reminder_time
        start_dt = datetime.combine(date.today(), rt)
        end_dt = start_dt + timedelta(minutes=15)

        uid = f"tally-{user.pk}-{t.slug}@tally.local"
        rrule = "FREQ=DAILY"
        if t.cadence == "weekdays":
            rrule = "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR"

        description = (t.why or f"Target: {t.target} {t.unit}").replace("\n", " ")

        lines.extend([
            "BEGIN:VEVENT",
            f"UID:{uid}",
            f"DTSTAMP:{dtstamp}",
            f"DTSTART;TZID={tz_name}:{_fmt_floating(start_dt)}",
            f"DTEND;TZID={tz_name}:{_fmt_floating(end_dt)}",
            f"RRULE:{rrule}",
            f"SUMMARY:Tally · {_ics_escape(t.name)}",
            f"DESCRIPTION:{_ics_escape(description)}",
            "TRANSP:TRANSPARENT",
            "END:VEVENT",
        ])

    lines.append("END:VCALENDAR")
    # ICS line endings per RFC 5545
    return "\r\n".join(lines) + "\r\n"


def make_subscribe_token(user) -> str:
    from django.core.signing import TimestampSigner
    signer = TimestampSigner(salt="calendars.ics")
    return signer.sign(str(user.pk))


def read_subscribe_token(token: str, user_id: int) -> bool:
    """Validate a token for the given user id. Returns True if valid, else False."""
    from django.core.signing import BadSignature, SignatureExpired, TimestampSigner
    signer = TimestampSigner(salt="calendars.ics")
    try:
        unsigned = signer.unsign(
            token,
            max_age=settings.CALENDAR_ICS_TOKEN_MAX_AGE,
        )
    except (BadSignature, SignatureExpired):
        return False
    return str(unsigned) == str(user_id)


# ---------- ICS formatting helpers ----------

def _fmt(dt: datetime) -> str:
    return dt.strftime("%Y%m%dT%H%M%SZ")


def _fmt_floating(dt: datetime) -> str:
    """Local-time ICS format (no Z suffix). Paired with a TZID in the field."""
    return dt.strftime("%Y%m%dT%H%M%S")


def _ics_escape(s: str) -> str:
    return (
        (s or "")
        .replace("\\", "\\\\")
        .replace(";", r"\;")
        .replace(",", r"\,")
        .replace("\n", r"\n")
    )


# Minimal shim so `providers/__init__.py` can treat this uniformly.
class ApplecalProvider:
    key = "apple-ics"

    @classmethod
    def is_configured(cls) -> bool:
        # Apple-ICS has no env dependency; it's always "configured."
        return True

    # OAuth methods are not applicable — the sync service checks `key` and
    # skips these for Apple-ICS.
