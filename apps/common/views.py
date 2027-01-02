"""
Views shared across the app. Phase A: `/health/`. Phase F: `/manifest.webmanifest`
and `/sw.js` served at the origin root so the service worker's scope controls
the whole app.
"""
from django.conf import settings
from django.db import connection, OperationalError
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.templatetags.static import static
from django.template.loader import render_to_string
from django.views.decorators.http import require_GET

from apps.habits.models import Tracker


@require_GET
def health(request):
    """
    Prove the whole chain works: Django → URL routing → view → database round-trip
    → template render. Also used by Railway's HTTP health probe.
    """
    db_ok = False
    db_error = None
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            row = cursor.fetchone()
            db_ok = row == (1,)
    except OperationalError as exc:
        db_error = str(exc)

    context = {
        "status": "ok" if db_ok else "degraded",
        "db_ok": db_ok,
        "db_error": db_error,
        "db_vendor": connection.vendor,
    }

    if "application/json" in request.headers.get("Accept", ""):
        return JsonResponse(context, status=200 if db_ok else 503)

    return render(request, "common/health.html", context, status=200 if db_ok else 503)


@require_GET
def manifest(request):
    """
    PWA manifest, served at `/manifest.webmanifest`. Accepts an optional
    `?tracker=<slug>` to produce a per-tracker install URL — the user picks
    a habit from its detail page and installs it as its own home-screen icon.

    If the slug doesn't resolve to one of the signed-in user's trackers,
    fall back to the base manifest silently (don't leak which slugs exist
    for other users).
    """
    def icon_url(name):
        return request.build_absolute_uri(static(f"icons/{name}"))

    name = "Tally"
    short_name = "Tally"
    start_url = "/today/"

    tracker_slug = request.GET.get("tracker", "").strip()
    if tracker_slug and request.user.is_authenticated:
        tracker = (
            Tracker.objects
            .active_for_user(request.user)
            .filter(slug=tracker_slug)
            .first()
        )
        if tracker is not None:
            name = f"Tally — {tracker.name}"
            short_name = tracker.name[:12]
            start_url = f"/t/{tracker.slug}/"

    data = {
        "name": name,
        "short_name": short_name,
        "start_url": start_url,
        "scope": "/",
        "display": "standalone",
        "orientation": "portrait",
        "background_color": "#0b0d1a",
        "theme_color": "#0b0d1a",
        "description": "Small habits, counted every day.",
        "icons": [
            {"src": icon_url("icon-192.png"), "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": icon_url("icon-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "any"},
            # Full-bleed art kept inside the 80% safe circle, so the same file masks cleanly.
            {"src": icon_url("icon-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
            {"src": icon_url("tally-icon.svg"), "sizes": "any", "type": "image/svg+xml", "purpose": "any"},
        ],
    }
    response = JsonResponse(data)
    response["Content-Type"] = "application/manifest+json"
    # Short cache so the per-tracker variant can refresh after an edit.
    response["Cache-Control"] = "public, max-age=60"
    return response


@require_GET
def service_worker(request):
    """
    Serves the service worker at `/sw.js` so its scope is the whole origin.
    Rendered through Django so `{% static %}` resolves inside the precache
    list and WhiteNoise's hashed filenames stay in sync with the shell.
    """
    body = render_to_string("sw.js", request=request)
    response = HttpResponse(body, content_type="application/javascript")
    # Browsers byte-diff this file on every page load; max-age=0 means we
    # notice SW updates quickly without setting no-cache (which some proxies
    # mishandle).
    response["Cache-Control"] = "max-age=0, must-revalidate"
    response["Service-Worker-Allowed"] = "/"
    return response


@require_GET
def offline(request):
    """Static page precached by the service worker; shown when a navigation
    request fails with no cached hit."""
    return render(request, "common/offline.html")
