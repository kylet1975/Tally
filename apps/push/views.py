import json

from django.http import HttpResponse, JsonResponse
from django.views.decorators.http import require_POST

from apps.accounts.decorators import verified_email_required

from .models import PushSubscription
from .services import PushDisabled, send_to_user


@verified_email_required
@require_POST
def subscribe(request):
    """
    Register a push subscription for the signed-in user. The JS caller
    (static/js/push.js) sends the serialized `PushSubscription` from the
    browser's PushManager; we store `endpoint` + `p256dh` + `auth` so the
    server can target this device later.

    Idempotent per (user, endpoint): re-subscribing with the same endpoint
    just refreshes the auth/p256dh on the existing row.
    """
    try:
        data = json.loads(request.body or b"{}")
    except json.JSONDecodeError:
        return JsonResponse({"error": "invalid json"}, status=400)

    endpoint = (data.get("endpoint") or "").strip()
    keys = data.get("keys") or {}
    p256dh = (keys.get("p256dh") or "").strip()
    auth = (keys.get("auth") or "").strip()

    if not (endpoint and p256dh and auth):
        return JsonResponse({"error": "missing endpoint or keys"}, status=400)

    PushSubscription.objects.update_or_create(
        user=request.user,
        endpoint=endpoint,
        defaults={
            "p256dh": p256dh,
            "auth": auth,
            "user_agent": (request.META.get("HTTP_USER_AGENT") or "")[:200],
        },
    )
    return HttpResponse(status=204)


@verified_email_required
@require_POST
def unsubscribe(request):
    """Delete subscriptions for the signed-in user. Optional `endpoint` body
    targets just one device; no body deletes everything (used by Settings)."""
    try:
        data = json.loads(request.body or b"{}")
    except json.JSONDecodeError:
        data = {}
    endpoint = (data.get("endpoint") or "").strip()

    qs = request.user.push_subscriptions.all()
    if endpoint:
        qs = qs.filter(endpoint=endpoint)
    deleted, _ = qs.delete()
    return JsonResponse({"deleted": deleted})


@verified_email_required
@require_POST
def send_test(request):
    """
    Fire a one-off test push to every subscription on this account. Bypasses
    the cron's time-bucket and cadence checks so the user can prove the
    subscribe → SW → notification chain end-to-end in isolation.
    """
    sub_count = request.user.push_subscriptions.count()
    if sub_count == 0:
        return JsonResponse(
            {"ok": False, "reason": "no_subs", "sent": 0, "subs": 0},
            status=200,
        )

    payload = {
        "title": "Tally test",
        "body": "If you see this, push works end-to-end.",
        "url": "/settings/notifications/",
        "tag": "tally-test",
    }
    try:
        sent = send_to_user(request.user, payload)
    except PushDisabled:
        return JsonResponse(
            {"ok": False, "reason": "disabled", "sent": 0, "subs": sub_count},
            status=200,
        )

    return JsonResponse(
        {"ok": sent > 0, "sent": sent, "subs": sub_count},
        status=200,
    )
