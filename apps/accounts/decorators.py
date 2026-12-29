from functools import wraps

from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect
from django.urls import reverse


def verified_email_required(view_func):
    """
    Use after @login_required. If the signed-in user hasn't verified their
    email, bounce them to the "check your email" page instead of letting
    them into the app.
    """
    @wraps(view_func)
    @login_required
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_email_verified:
            return redirect(reverse("accounts:verification_sent"))
        return view_func(request, *args, **kwargs)

    return _wrapped
