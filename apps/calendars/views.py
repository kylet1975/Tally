"""
Calendar integration views:
  * `/settings/calendars/` — list providers, show per-connection state,
    render the Apple ICS URL + QR code (QR future).
  * `/calendars/<provider>/connect/` + `/callback/` — OAuth dance.
  * `/calendars/<provider>/disconnect/` — delete the stored connection + events.
  * `/calendars/ics/<user_id>/` — the Apple ICS feed itself (public,
    gated by a signed token).
"""
from __future__ import annotations

import logging
import secrets
from datetime import datetime, timezone

from django.contrib import messages
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.accounts.decorators import verified_email_required

from . import crypto, services
from .models import CalendarConnection
from .providers import PROVIDERS, get_provider
from .providers.ics import build_ics_body, make_subscribe_token, read_subscribe_token

log = logging.getLogger(__name__)
OAUTH_STATE_SESSION_KEY = "calendars.oauth_state"


# ---------------------------------------------------------------------------
# Settings page
# ---------------------------------------------------------------------------

@verified_email_required
@require_GET
def settings_page(request):
    user_conns = {
        c.provider: c for c in CalendarConnection.objects.filter(user=request.user)
    }

    now = datetime.now(tz=timezone.utc)
    rows = []
    for key, cls in PROVIDERS.items():
        conn = user_conns.get(key)
        rows.append({
            "provider": key,
            "label": _label_for(key),
            "is_configured": cls.is_configured(),
            "connection": conn,
            "needs_reconnect": bool(
                conn and conn.expires_at and conn.expires_at <= now
                and not conn.refresh_token_encrypted
            ),
        })

    ics_url = request.build_absolute_uri(reverse(
        "calendars:ics_feed",
        kwargs={"user_id": request.user.pk},
    )) + f"?token={make_subscribe_token(request.user)}"

    return render(request, "calendars/settings.html", {
        "rows": rows,
        "ics_url": ics_url,
    })


# ---------------------------------------------------------------------------
# OAuth connect / callback / disconnect
# ---------------------------------------------------------------------------

@verified_email_required
@require_POST
def connect(request, provider_key):
    provider_cls = _provider_or_404(provider_key)
    if provider_key == CalendarConnection.APPLE_ICS:
        # Apple-ICS doesn't go through OAuth — there's nothing to connect.
        # Just create the row so the settings page shows "Connected" and the
        # user knows the ICS URL is theirs to subscribe to.
        CalendarConnection.objects.get_or_create(
            user=request.user,
            provider=CalendarConnection.APPLE_ICS,
            defaults={"account_email": request.user.email},
        )
        messages.success(request, "Apple subscription URL ready.")
        return redirect("calendars:settings")

    if not provider_cls.is_configured():
        messages.error(
            request,
            f"{_label_for(provider_key)} isn't configured on this environment. "
            "Set the OAuth client env vars first.",
        )
        return redirect("calendars:settings")

    state = secrets.token_urlsafe(32)
    request.session[OAUTH_STATE_SESSION_KEY] = state
    redirect_uri = request.build_absolute_uri(reverse(
        "calendars:callback", kwargs={"provider_key": provider_key},
    ))
    return redirect(provider_cls.authorize_url(redirect_uri, state))


@verified_email_required
@require_GET
def callback(request, provider_key):
    provider_cls = _provider_or_404(provider_key)
    expected_state = request.session.pop(OAUTH_STATE_SESSION_KEY, None)
    returned_state = request.GET.get("state")
    if not expected_state or expected_state != returned_state:
        messages.error(request, "Calendar sign-in state mismatch. Please try again.")
        return redirect("calendars:settings")

    code = request.GET.get("code")
    error = request.GET.get("error")
    if error or not code:
        messages.error(request, f"Calendar sign-in failed: {error or 'no code returned'}.")
        return redirect("calendars:settings")

    redirect_uri = request.build_absolute_uri(reverse(
        "calendars:callback", kwargs={"provider_key": provider_key},
    ))

    try:
        payload = provider_cls.exchange_code(code, redirect_uri)
    except Exception as exc:  # noqa: BLE001 — surface a friendly message
        log.exception("OAuth exchange failed for %s", provider_key)
        messages.error(request, f"Calendar sign-in failed: {exc}")
        return redirect("calendars:settings")

    connection, _ = CalendarConnection.objects.get_or_create(
        user=request.user,
        provider=provider_key,
        account_email=payload.get("account_email", "") or "",
    )
    services.save_token(connection, payload)
    services.mark_dirty(request.user.pk)

    messages.success(
        request,
        f"{_label_for(provider_key)} connected as {payload.get('account_email') or 'your account'}.",
    )
    return redirect("calendars:settings")


@verified_email_required
@require_POST
def disconnect(request, provider_key):
    conn = get_object_or_404(
        CalendarConnection, user=request.user, provider=provider_key
    )
    # Best-effort: delete remote events before we lose the token.
    token = services.get_valid_access_token(conn)
    provider_cls = _provider_or_404(provider_key)
    if token and provider_key != CalendarConnection.APPLE_ICS:
        for ref in conn.events.all():
            try:
                provider_cls.delete_event(token, ref.provider_event_id)
            except Exception as exc:  # noqa: BLE001
                log.warning("Delete during disconnect failed: %s", exc)
    conn.delete()
    messages.success(request, f"{_label_for(provider_key)} disconnected.")
    return redirect("calendars:settings")


# ---------------------------------------------------------------------------
# Apple ICS feed — public, gated by signed token
# ---------------------------------------------------------------------------

@require_GET
def ics_feed(request, user_id: int):
    """
    Public endpoint (no login) so Apple Calendar can poll it. The signed
    `token` param ties the URL to a specific user; invalid or expired
    tokens 404 so the URL can't be enumerated.
    """
    token = request.GET.get("token", "")
    if not read_subscribe_token(token, user_id):
        raise Http404()

    from django.contrib.auth import get_user_model
    User = get_user_model()
    user = get_object_or_404(User, pk=user_id)

    body = build_ics_body(user)
    response = HttpResponse(body, content_type="text/calendar; charset=utf-8")
    response["Content-Disposition"] = 'inline; filename="tally.ics"'
    # Short cache so subscribers pick up changes without hammering us.
    response["Cache-Control"] = "public, max-age=60"
    return response


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _provider_or_404(key: str):
    if key not in PROVIDERS:
        raise Http404()
    return get_provider(key)


def _label_for(key: str) -> str:
    return dict(CalendarConnection.PROVIDER_CHOICES).get(key, key)
