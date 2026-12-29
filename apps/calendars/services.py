"""
The sync layer. Takes a user whose trackers have changed and reconciles each
of their calendar connections.

Debounce strategy:
  - A signal fires every time a Tracker is saved or deleted (see signals.py).
  - The signal writes `calendar.dirty.<user_id>` to the Django cache with a
    short TTL. Writing again within the TTL does not stack work.
  - `sync_pending_calendars` (Railway cron, every minute) reads the dirty set,
    flushes each user, and clears the key.
  - This gives us a quiet-window of ~10–60 seconds after the last edit — one
    calendar update per burst, not per keystroke.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from django.conf import settings
from django.core.cache import cache

from apps.habits.models import Tracker

from . import crypto
from .models import CalendarConnection, CalendarEventRef
from .providers import PROVIDERS, get_provider
from .providers.ics import build_ics_body  # noqa: F401 (re-exported helper)


log = logging.getLogger(__name__)

DIRTY_KEY = "calendar.dirty.{user_id}"
DIRTY_TTL = 300  # 5 minutes — long enough to survive a 1-minute cron miss


# ---------------------------------------------------------------------------
# Debounce
# ---------------------------------------------------------------------------

def mark_dirty(user_id: int) -> None:
    cache.set(DIRTY_KEY.format(user_id=user_id), True, DIRTY_TTL)


def is_dirty(user_id: int) -> bool:
    return bool(cache.get(DIRTY_KEY.format(user_id=user_id)))


def clear_dirty(user_id: int) -> None:
    cache.delete(DIRTY_KEY.format(user_id=user_id))


# ---------------------------------------------------------------------------
# Token helpers
# ---------------------------------------------------------------------------

def get_valid_access_token(connection: CalendarConnection) -> str | None:
    """
    Decrypt the connection's access token, refreshing first if it's expired
    (or expires within 60 seconds). Returns None if there's no refresh path
    and the token is already stale — the caller should surface a
    "Reconnect" card to the user.
    """
    now = datetime.now(tz=timezone.utc)
    if not connection.access_token_encrypted:
        return None

    needs_refresh = (
        connection.expires_at is not None
        and connection.expires_at <= now
    )

    if not needs_refresh:
        return crypto.decrypt(connection.access_token_encrypted)

    refresh = crypto.decrypt(connection.refresh_token_encrypted or b"")
    if not refresh:
        return None

    provider = get_provider(connection.provider)
    try:
        payload = provider.refresh_token(refresh)
    except Exception as exc:  # noqa: BLE001 - treat any failure as "needs reconnect"
        log.warning("Token refresh failed for connection %s: %s", connection.pk, exc)
        return None

    save_token(connection, payload)
    return payload["access_token"]


def save_token(connection: CalendarConnection, payload: dict) -> None:
    """Write a fresh token payload to the connection, encrypting."""
    connection.access_token_encrypted = crypto.encrypt(payload["access_token"])
    if payload.get("refresh_token"):
        connection.refresh_token_encrypted = crypto.encrypt(payload["refresh_token"])
    connection.expires_at = payload.get("expires_at")
    if payload.get("account_email"):
        connection.account_email = payload["account_email"]
    connection.save()


# ---------------------------------------------------------------------------
# Sync
# ---------------------------------------------------------------------------

def sync_user(user) -> dict:
    """
    Flush every connection the user owns. Returns a report dict:
        {connection_id: {"created": N, "updated": N, "deleted": N, "skipped": N}}
    Apple-ICS connections no-op here — the ICS feed is generated on demand.
    """
    report: dict[int, dict[str, int]] = {}

    active_trackers = list(
        Tracker.objects
        .filter(user=user, archived_at__isnull=True, reminder_time__isnull=False)
    )

    for connection in CalendarConnection.objects.filter(user=user):
        if connection.provider == CalendarConnection.APPLE_ICS:
            # Pulled on demand; nothing to push.
            report[connection.pk] = {"created": 0, "updated": 0, "deleted": 0, "skipped": len(active_trackers)}
            continue

        token = get_valid_access_token(connection)
        if token is None:
            # Expired + refresh failed. Surface via settings "Reconnect" card.
            report[connection.pk] = {"created": 0, "updated": 0, "deleted": 0, "skipped": -1}
            continue

        provider = get_provider(connection.provider)
        stats = _reconcile(connection, provider, token, active_trackers)
        report[connection.pk] = stats

    return report


def _reconcile(connection, provider, access_token: str, trackers) -> dict:
    """Create/update/delete events per tracker for one connection."""
    existing_refs = {r.tracker_id: r for r in connection.events.select_related("tracker")}
    desired_tracker_ids = {t.id for t in trackers}

    created = updated = deleted = 0

    # Create / update the desired set.
    for tracker in trackers:
        ref = existing_refs.get(tracker.id)
        if ref is None:
            event_id = provider.create_event(access_token, tracker)
            CalendarEventRef.objects.create(
                tracker=tracker,
                connection=connection,
                provider_event_id=event_id,
            )
            created += 1
        else:
            provider.update_event(access_token, ref.provider_event_id, tracker)
            updated += 1

    # Delete events for trackers that no longer exist (archived or deleted).
    for tracker_id, ref in existing_refs.items():
        if tracker_id in desired_tracker_ids:
            continue
        try:
            provider.delete_event(access_token, ref.provider_event_id)
        except Exception as exc:  # noqa: BLE001
            log.warning("Delete failed for event %s: %s", ref.provider_event_id, exc)
        ref.delete()
        deleted += 1

    return {"created": created, "updated": updated, "deleted": deleted, "skipped": 0}
