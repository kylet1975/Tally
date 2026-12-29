"""
Google Calendar provider. Same shape as the Outlook one (OAuth 2.0 with
`requests-oauthlib`, event create/update/delete via REST), different
endpoints and payload keys.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from django.conf import settings

AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://www.googleapis.com/oauth2/v3/userinfo"
EVENTS_URL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"

SCOPES = [
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/userinfo.email",
    "openid",
]


class GoogleProvider:
    key = "google"

    @classmethod
    def is_configured(cls) -> bool:
        return bool(settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET)

    @classmethod
    def authorize_url(cls, redirect_uri: str, state: str) -> str:
        from requests_oauthlib import OAuth2Session
        session = OAuth2Session(
            settings.GOOGLE_CLIENT_ID,
            redirect_uri=redirect_uri,
            scope=SCOPES,
            state=state,
        )
        # `access_type=offline` + `prompt=consent` makes Google return a
        # refresh_token on every auth, not just the first.
        url, _ = session.authorization_url(
            AUTHORIZE_URL,
            access_type="offline",
            prompt="consent",
        )
        return url

    @classmethod
    def exchange_code(cls, code: str, redirect_uri: str) -> dict:
        from requests_oauthlib import OAuth2Session
        session = OAuth2Session(
            settings.GOOGLE_CLIENT_ID,
            redirect_uri=redirect_uri,
            scope=SCOPES,
        )
        token = session.fetch_token(
            TOKEN_URL,
            code=code,
            client_secret=settings.GOOGLE_CLIENT_SECRET,
            include_client_id=True,
        )
        resp = session.get(USERINFO_URL)
        email = resp.json().get("email", "") if resp.ok else ""
        return _normalize_token(token, email)

    @classmethod
    def refresh_token(cls, refresh_token: str) -> dict:
        from requests_oauthlib import OAuth2Session
        session = OAuth2Session(settings.GOOGLE_CLIENT_ID, scope=SCOPES)
        token = session.refresh_token(
            TOKEN_URL,
            refresh_token=refresh_token,
            client_id=settings.GOOGLE_CLIENT_ID,
            client_secret=settings.GOOGLE_CLIENT_SECRET,
        )
        return _normalize_token(token, "")

    @classmethod
    def create_event(cls, access_token: str, tracker) -> str:
        import requests
        resp = requests.post(
            EVENTS_URL,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
            },
            json=_event_body(tracker),
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json()["id"]

    @classmethod
    def update_event(cls, access_token: str, event_id: str, tracker) -> None:
        import requests
        resp = requests.patch(
            f"{EVENTS_URL}/{event_id}",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
            },
            json=_event_body(tracker),
            timeout=15,
        )
        if resp.status_code in (404, 410):
            return
        resp.raise_for_status()

    @classmethod
    def delete_event(cls, access_token: str, event_id: str) -> None:
        import requests
        resp = requests.delete(
            f"{EVENTS_URL}/{event_id}",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=15,
        )
        if resp.status_code in (404, 410):
            return
        resp.raise_for_status()


# ---------- helpers ----------

def _normalize_token(token: dict, email: str) -> dict:
    expires_in = int(token.get("expires_in", 3600))
    return {
        "access_token": token["access_token"],
        "refresh_token": token.get("refresh_token", ""),
        "expires_at": datetime.now(tz=timezone.utc) + timedelta(seconds=expires_in),
        "account_email": email,
    }


def _event_body(tracker) -> dict:
    rt = tracker.reminder_time
    hour, minute = (rt.hour, rt.minute) if rt else (9, 0)
    tz_name = "UTC"
    try:
        tz_name = tracker.user.profile.timezone or "UTC"
    except Exception:
        pass

    today = datetime.now(tz=timezone.utc).date().isoformat()
    start = f"{today}T{hour:02d}:{minute:02d}:00"
    end_minute = (minute + 15) % 60
    end_hour = hour + (1 if minute + 15 >= 60 else 0)
    end = f"{today}T{end_hour % 24:02d}:{end_minute:02d}:00"

    if tracker.cadence == "weekdays":
        rrule = ["RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR"]
    else:
        rrule = ["RRULE:FREQ=DAILY"]

    return {
        "summary": f"Tally · {tracker.name}",
        "description": tracker.why or f"Target: {tracker.target} {tracker.unit}",
        "start": {"dateTime": start, "timeZone": tz_name},
        "end": {"dateTime": end, "timeZone": tz_name},
        "transparency": "transparent",  # "free", not "busy"
        "recurrence": rrule,
    }
