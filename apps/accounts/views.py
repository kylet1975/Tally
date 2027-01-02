import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout, get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.core.mail import send_mail
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods
from django_ratelimit.decorators import ratelimit

from .decorators import verified_email_required
from .forms import EmailAuthenticationForm, SignUpForm
from .preferences import get_pref, set_pref
from .tokens import make_email_verify_token, read_email_verify_token

User = get_user_model()
logger = logging.getLogger(__name__)


@require_GET
def welcome(request):
    """Public landing. Logged-in users jump straight to Today."""
    if request.user.is_authenticated:
        return redirect(settings.LOGIN_REDIRECT_URL)
    return render(request, "accounts/welcome.html")


class TallyLoginView(LoginView):
    """
    Thin subclass of Django's LoginView so we can swap the form and template
    and still inherit all the auth plumbing (session cycle, redirect handling,
    `next` support).
    """
    template_name = "accounts/sign_in.html"
    authentication_form = EmailAuthenticationForm
    redirect_authenticated_user = True


# Rate-limit sign-in by IP: 6 attempts per minute. On a block, Django-ratelimit
# raises Ratelimited; we catch that in the decorator chain and show a message.
sign_in = ratelimit(key="ip", rate="6/m", method="POST", block=True)(
    TallyLoginView.as_view()
)


@ratelimit(key="ip", rate="6/m", method="POST", block=True)
@require_http_methods(["GET", "POST"])
def sign_up(request):
    """
    Create an account, send a verification email, and sign the user in so
    they land on a "please verify your email" screen that explains what
    happens next.
    """
    if request.user.is_authenticated:
        return redirect(settings.LOGIN_REDIRECT_URL)

    if request.method == "POST":
        form = SignUpForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)  # sign them in; verified_email_required bounces them
            # The account exists either way. If the email fails (provider
            # down, daily quota hit) they land on the same page and can use
            # the resend button instead of hitting a 500 with a stuck account.
            if not _send_verification_email(request, user):
                messages.error(
                    request,
                    "Your account is set up, but we couldn't send the "
                    "verification email just now. Try the resend button "
                    "in a few minutes.",
                )
            return redirect("accounts:verification_sent")
    else:
        form = SignUpForm()

    return render(request, "accounts/sign_up.html", {"form": form})


@require_http_methods(["POST"])
def sign_out(request):
    """
    Sign out via POST only (CSRF-protected). Django 5's default LogoutView is
    POST-only for the same reason — a GET sign-out can be triggered by any
    cross-origin link.
    """
    logout(request)
    return redirect("accounts:welcome")


@require_GET
def verification_sent(request):
    """A simple page explaining the verification email was sent."""
    return render(request, "accounts/verification_sent.html")


@ratelimit(key="user", rate="3/10m", method="POST", block=False)
@login_required
@require_http_methods(["POST"])
def resend_verification(request):
    """
    Send a fresh verification link to the signed-in user. Limited to 3 per
    10 minutes per user so the button can't be used to burn the email quota.
    """
    if request.user.is_email_verified:
        return redirect(settings.LOGIN_REDIRECT_URL)

    if getattr(request, "limited", False):
        messages.error(request, "That's a few tries already. Wait a few minutes and try again.")
    elif _send_verification_email(request, request.user):
        messages.success(request, f"Sent a new link to {request.user.email}.")
    else:
        messages.error(request, "We couldn't send the email just now. Try again in a few minutes.")
    return redirect("accounts:verification_sent")


@require_GET
def verify_email(request, token):
    """
    Click target for the verification link. Reads the signed token, flips
    `email_verified_at` on the matching user, and redirects to Today.
    """
    user_id = read_email_verify_token(token)
    if user_id is None:
        return render(request, "accounts/verify_failed.html", status=400)

    try:
        user = User.objects.get(pk=user_id)
    except User.DoesNotExist:
        return render(request, "accounts/verify_failed.html", status=400)

    if not user.is_email_verified:
        user.email_verified_at = timezone.now()
        user.save(update_fields=["email_verified_at"])

    messages.success(request, "Email verified. You're all set.")

    if request.user.is_authenticated and request.user.pk == user.pk:
        return redirect(settings.LOGIN_REDIRECT_URL)
    return redirect("accounts:sign_in")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

@verified_email_required
@require_http_methods(["GET", "POST"])
@verified_email_required
@require_GET
def settings_hub(request):
    """
    The one-stop Settings tab. Groups every surface that isn't the daily
    tap-to-log flow: stats, calendars, notifications, install, account.
    Routes stay owned by their apps — this view just hands the template
    the user context it needs for the labels.
    """
    return render(request, "accounts/settings.html", {
        "active_tab": "settings",
    })


@verified_email_required
@require_http_methods(["GET", "POST"])
def morning_time_onboarding(request):
    """
    Phase R.2 — one-step onboarding after first login to ask the user what
    time the morning "pick today's habits" push should fire. Shown only
    while `profile.preferences["onboarded_r2"]` is falsy; both Save and
    Skip flip that flag so this screen never shows twice.
    """
    profile = request.user.profile

    if request.method == "POST":
        morning_time = request.POST.get("morning_push_time", "").strip()
        if morning_time and request.POST.get("action") != "skip":
            try:
                parts = morning_time.split(":")
                hour, minute = int(parts[0]), int(parts[1])
                if 0 <= hour < 24 and 0 <= minute < 60:
                    from datetime import time as _time
                    profile.morning_push_time = _time(hour, minute)
                    profile.save(update_fields=["morning_push_time"])
            except (ValueError, IndexError):
                pass
        set_pref(request.user, "onboarded_r2", True)
        return redirect("habits:today")

    return render(request, "accounts/morning_time_onboarding.html", {
        "morning_push_time": profile.morning_push_time,
    })


@verified_email_required
def notifications_settings(request):
    """
    Toggle daily reminders and streak milestones per user. Both default to
    True (opt-out); turning off doesn't delete subscriptions — it just makes
    the cron + milestone check no-op for this user.

    Phase R.2 — also lets the user set `profile.morning_push_time`, the
    local time at which the "pick today's habits" push will fire once
    Phase R.3 lands the cron. Until R.3 the field is purely informational.
    """
    if request.method == "POST":
        daily = request.POST.get("daily_reminders") == "on"
        milestones = request.POST.get("streak_milestones") == "on"
        set_pref(request.user, "notifications.daily_reminders", daily)
        set_pref(request.user, "notifications.streak_milestones", milestones)

        morning_time = request.POST.get("morning_push_time", "").strip()
        if morning_time:
            try:
                parts = morning_time.split(":")
                hour, minute = int(parts[0]), int(parts[1])
                if 0 <= hour < 24 and 0 <= minute < 60:
                    profile = request.user.profile
                    from datetime import time as _time
                    profile.morning_push_time = _time(hour, minute)
                    profile.save(update_fields=["morning_push_time"])
            except (ValueError, IndexError):
                messages.error(request, "Couldn't parse the morning time.")

        messages.success(request, "Notification settings saved.")
        return redirect("accounts:notifications_settings")

    sub_count = request.user.push_subscriptions.count()
    return render(request, "accounts/notifications_settings.html", {
        "daily_reminders": get_pref(request.user, "notifications.daily_reminders", True),
        "streak_milestones": get_pref(request.user, "notifications.streak_milestones", True),
        "subscription_count": sub_count,
        "morning_push_time": request.user.profile.morning_push_time,
    })


def _send_verification_email(request, user) -> bool:
    """
    Build and send the verification email. In dev this prints to the terminal
    (configured by EMAIL_BACKEND); in prod it goes through the email API.
    Returns False if sending failed; the error is logged, not raised.
    """
    token = make_email_verify_token(user)
    path = reverse("accounts:verify_email", kwargs={"token": token})
    link = request.build_absolute_uri(path)
    try:
        send_mail(
            subject="Verify your Tally email",
            message=(
                "Welcome to Tally.\n\n"
                "Click the link below to verify your email and start tracking "
                "habits:\n\n"
                f"{link}\n\n"
                "This link is good for 3 days. If you didn't sign up for Tally, "
                "you can ignore this email."
            ),
            from_email=None,  # uses DEFAULT_FROM_EMAIL
            recipient_list=[user.email],
            fail_silently=False,
        )
    except Exception:
        logger.exception("Verification email to user %s failed", user.pk)
        return False
    return True

