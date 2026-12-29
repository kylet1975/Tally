"""
Learn — a small set of curated lessons on building and breaking habits,
grounded in *Atomic Habits* by James Clear.

Lessons are hand-written templates, not DB rows. The registry in
`apps.learn.lessons` drives the index screen and validates slugs so users
can't hit arbitrary templates by typing a path.
"""
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST

from apps.accounts.decorators import verified_email_required
from apps.habits.models import Tracker

from .lessons import LESSONS, APPLY_LESSON_SLUGS, get_lesson, has_apply_block, neighbors


@verified_email_required
@require_GET
def index(request):
    return render(request, "learn/index.html", {"lessons": LESSONS})


@verified_email_required
@require_GET
def lesson(request, slug: str):
    lesson_meta = get_lesson(slug)
    if lesson_meta is None:
        raise Http404("No such lesson")

    prev_lesson, next_lesson = neighbors(slug)
    # Only populate the picker's dropdown if this lesson has an apply flow.
    # Lesson 7 (breaking-bad-habits) is deferred — no CTA shown.
    active_trackers = (
        Tracker.objects.active_for_user(request.user).order_by("name")
        if has_apply_block(slug)
        else []
    )

    return render(
        request,
        f"learn/lessons/{slug}.html",
        {
            "lesson": lesson_meta,
            "prev_lesson": prev_lesson,
            "next_lesson": next_lesson,
            "active_trackers": active_trackers,
            "has_apply_block": has_apply_block(slug),
        },
    )


@verified_email_required
@require_POST
def apply_redirect(request, slug: str):
    """
    Phase Q — the picker on a lesson page POSTs here with
    `tracker=<tracker-slug>`, and we redirect to that tracker's focus page
    with `?lesson=<lesson-slug>` so the focus page knows which apply block
    to render. Ownership is enforced by filtering on the user's own
    trackers; an unknown or other-user slug 404s.
    """
    if get_lesson(slug) is None or slug not in APPLY_LESSON_SLUGS:
        raise Http404("No such lesson")

    tracker_slug = (request.POST.get("tracker") or "").strip()
    try:
        tracker = Tracker.objects.active_for_user(request.user).get(slug=tracker_slug)
    except Tracker.DoesNotExist as exc:
        raise Http404("No such habit") from exc

    url = reverse("habits:focus_detail", kwargs={"slug": tracker.slug})
    return redirect(f"{url}?lesson={slug}")
