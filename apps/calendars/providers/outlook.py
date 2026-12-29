"""
Microsoft Graph / Outlook calendar provider.

Scope choices and endpoints are per Microsoft's docs (June 2026 shape).
Risks for this provider — Entra app registration, work-vs-personal account
quirks, Graph API versioning, 429 throttling — are tracked in issue #13.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from django.conf import settings

AUTHORIZE_URL = "https://login.microsoftonline.com/common/oauth2/v2.0/authorize"
TOKEN_URL = "https://login.microsoftonline.com/common/oauth2/v2.0/token"
USERINFO_URL = "https://graph.microsoft.com/v1.0/me"
EVENTS_URL = "https://graph.microsoft.com/v1.0/me/events"

SCOPES = ["offline_access", "Calendars.ReadWrite", "User.Read"]


class OutlookProvider:
    key = "outlook"

    @classmethod
    def is_configured(cls) -> bool:
        return bool(settings.OUTLOOK_CLIENT_ID and settings.OUTLOOK_CLIENT_SECRET)

    @classmethod
    def authorize_url(cls, redirect_uri: str, state: str) -> str:
        from requests_oauthlib import OAuth2Session
        session = OAuth2Session(
            settings.OUTLOOK_CLIENT_ID,
            redirect_uri=redirect_uri,
            scope=SCOPES,
            state=state,
        )
        url, _ = session.authorization_url(AUTHORIZE_URL)
        return url

    @classmethod
    def exchange_code(cls, code: str, redirect_uri: str) -> dict:
        from requests_oauthlib import OAuth2Session
        session = OAuth2Session(
            settings.OUTLOOK_CLIENT_ID,
            redirect_uri=redirect_uri,
            scope=SCOPES,
        )
        token = session.fetch_token(
            TOKEN_URL,
            code=code,
            client_secret=settings.OUTLOOK_CLIENT_SECRET,
            include_client_id=True,
        )
        # Grab the signed-in user's email so we can show it on settings.
        resp = session.get(USERINFO_URL)
        email = ""
        if resp.ok:
            body = resp.json()
            email = body.get("mail") or body.get("userPrincipalName") or ""
        return _normalize_token(token, email)

    @classmethod
    def refresh_token(cls, refresh_token: str) -> dict:
        from requests_oauthlib import OAuth2Session
        session = OAuth2Session(settings.OUTLOOK_CLIENT_ID, scope=SCOPES)
        token = session.refresh_token(
            TOKEN_URL,
            refresh_token=refresh_token,
            client_id=settings.OUTLOOK_CLIENT_ID,
            client_secret=settings.OUTLOOK_CLIENT_SECRET,
        )
        return _normalize_token(token, "")

    @classmethod
    def create_event(cls, access_token: str, tracker) -> str:
        import requests
        body = _event_body(tracker)
        resp = requests.post(
            EVENTS_URL,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
            },
            json=body,
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json()["id"]

    @classmethod
    def update_event(cls, access_token: str, event_id: str, tracker) -> None:
        import requests
        body = _event_body(tracker)
        resp = requests.patch(
            f"{EVENTS_URL}/{event_id}",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
            },
            json=body,
            timeout=15,
        )
        if resp.status_code == 404:
            return  # already gone; caller handles re-create
        resp.raise_for_status()

    @classmethod
    def delete_event(cls, access_token: str, event_id: str) -> None:
        import requests
        resp = requests.delete(
            f"{EVENTS_URL}/{event_id}",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=15,
        )
        if resp.status_code == 404:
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
    """Shape a Graph event payload for one tracker."""
    rt = tracker.reminder_time
    if rt is None:
        # If the user hasn't picked a time, default to 9am local — safer than
        # skipping, and the service layer only syncs when reminder_time exists.
        hour, minute = 9, 0
    else:
        hour, minute = rt.hour, rt.minute

    tz_name = "UTC"
    try:
        tz_name = tracker.user.profile.timezone or "UTC"
    except Exception:
        pass

    start_hhmm = f"{hour:02d}:{minute:02d}"
    end_minute = (minute + 15) % 60
    end_hour = hour + (1 if minute + 15 >= 60 else 0)
    end_hhmm = f"{end_hour % 24:02d}:{end_minute:02d}"

    # Dummy future date; the RRULE below makes it recurring.
    today = datetime.now(tz=timezone.utc).date().isoformat()

    rrule = {
        "pattern": {"type": "daily", "interval": 1},
        "range": {"type": "noEnd", "startDate": today},
    }
    if tracker.cadence == "weekdays":
        rrule["pattern"] = {
            "type": "weekly", "interval": 1,
            "daysOfWeek": ["monday", "tuesday", "wednesday", "thursday", "friday"],
        }

    return {
        "subject": f"Tally · {tracker.name}",
        "body": {
            "contentType": "text",
            "content": tracker.why or f"Target: {tracker.target} {tracker.unit}",
        },
        "start": {"dateTime": f"{today}T{start_hhmm}:00", "timeZone": tz_name},
        "end": {"dateTime": f"{today}T{end_hhmm}:00", "timeZone": tz_name},
        "showAs": "free",
        "recurrence": rrule,
    }
