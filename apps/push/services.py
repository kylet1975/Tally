"""
Web Push delivery. One function, one call site per push kind (reminder /
milestone). All retries and dead-endpoint cleanup happen here so callers
don't have to think about pywebpush internals.
"""
from __future__ import annotations

import json
import logging
from typing import Any

from django.conf import settings

from .models import PushSubscription

log = logging.getLogger(__name__)


class PushDisabled(Exception):
    """VAPID keys aren't configured — can't send push, gracefully no-op."""


def send_push(subscription: PushSubscription, payload: dict[str, Any]) -> bool:
    """
    Send one Web Push to one subscription. Returns True on 2xx, False on
    failure. If the endpoint is dead (HTTP 404/410), the subscription row is
    deleted.

    `payload` is JSON-encodable and shown to the SW's `push` handler as
    `event.data.json()`. Keys used by `templates/sw.js`: `title`, `body`, `url`.
    """
    if not (settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY):
        raise PushDisabled("VAPID keys not configured; set VAPID_* env vars.")

    # Import pywebpush lazily so a dev install without the dep still boots.
    from pywebpush import WebPushException, webpush

    try:
        webpush(
            subscription_info={
                "endpoint": subscription.endpoint,
                "keys": {"p256dh": subscription.p256dh, "auth": subscription.auth},
            },
            data=json.dumps(payload),
            vapid_private_key=settings.VAPID_PRIVATE_KEY,
            vapid_claims={"sub": settings.VAPID_SUBJECT},
        )
        return True
    except WebPushException as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status in (404, 410):
            # Endpoint is permanently gone — tidy up.
            log.info("Pruning dead push subscription %s (HTTP %s)", subscription.pk, status)
            subscription.delete()
        else:
            log.warning("Push failed for sub %s: %s", subscription.pk, exc)
        return False


def send_to_user(user, payload: dict[str, Any]) -> int:
    """
    Dispatch one payload to every subscription this user owns. Returns the
    count of successful sends. Used by both the reminders cron and the
    milestone check inside `upsert_entry`.
    """
    sent = 0
    for sub in list(user.push_subscriptions.all()):
        try:
            if send_push(sub, payload):
                sent += 1
        except PushDisabled:
            # Config missing — this will be the same for every sub; stop.
            return sent
    return sent
