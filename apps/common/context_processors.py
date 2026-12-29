from django.conf import settings


def pwa_context(request):
    """
    Values every template needs for the PWA + notifications surface:
    the VAPID public key so push.js can subscribe the browser.
    """
    return {
        "vapid_public_key": settings.VAPID_PUBLIC_KEY or "",
    }
