"""
Shared contract for calendar providers. One class per vendor; the service
layer calls these generically so a new provider just drops in.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass
class OAuthConfig:
    client_id: str
    client_secret: str
    authorize_url: str
    token_url: str
    scopes: list[str]
    userinfo_url: str


class CalendarProvider(Protocol):
    """
    All OAuth-based providers implement this. Apple-ICS implements a narrow
    subset (just `is_configured` and the methods the sync service skips for it).
    """

    key: str  # "outlook" | "google" | "apple-ics"

    @classmethod
    def is_configured(cls) -> bool:
        """True when the environment has the creds to use this provider."""
        ...

    @classmethod
    def authorize_url(cls, redirect_uri: str, state: str) -> str:
        """Where to send the browser to start the OAuth dance."""
        ...

    @classmethod
    def exchange_code(cls, code: str, redirect_uri: str) -> dict:
        """
        Trade an auth-code for tokens. Returns a dict shaped like:
          {access_token, refresh_token, expires_in, account_email}
        """
        ...

    @classmethod
    def refresh_token(cls, refresh_token: str) -> dict:
        """Rotate an expired access token. Same shape as `exchange_code`."""
        ...

    @classmethod
    def create_event(cls, access_token: str, tracker) -> str:
        """Create a recurring free-busy event; return the provider's event id."""
        ...

    @classmethod
    def update_event(cls, access_token: str, event_id: str, tracker) -> None:
        """Push edits — name, target, reminder_time, cadence."""
        ...

    @classmethod
    def delete_event(cls, access_token: str, event_id: str) -> None:
        """Remove the event. Treat 404 as 'already gone — don't error'."""
        ...
