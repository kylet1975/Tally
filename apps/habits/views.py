from datetime import timedelta

from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.contrib import messages
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from apps.accounts.decorators import verified_email_required

from .forms import HabitConditionForm, TrackerForm
from .models import ArmedDay, ConditionObligation, Entry, HabitCondition, HabitTemplate, Tracker
from .services import arming as arming_service
from .services import conditions as conditions_service
from .services import logging as logging_service
from .services.streak_inputs import streak_inputs
from .services.streaks import (
    completion_rate,
    current_streak,
    is_required,
    longest_streak,
    required_weekdays,
)
from .services.time import user_timezone, user_today


# ---------------------------------------------------------------------------
# Library (unchanged from Phase C — chip filter + HTMX search)
# ---------------------------------------------------------------------------

LIBRARY_CATEGORIES = [
    {"label": "All", "value": "all"},
    {"label": "Career", "value": "career"},
    {"label": "Health", "value": "health"},
    {"label": "Focus", "value": "focus"},
    {"label": "Mind", "value": "mind"},
    {"label": "Learning", "value": "learning"},
]


@verified_email_required
@require_GET
def library(request):
    q = request.GET.get("q", "").strip()
    templates = HabitTemplate.objects.all()
    if q:
        templates = templates.filter(
            Q(name__icontains=q) | Q(description__icontains=q)
        )

    context = {
        "templates": templates,
        "q": q,
        "categories": LIBRARY_CATEGORIES,
    }

    if request.headers.get("HX-Request") == "true":
        return render(request, "habits/_template_list.html", context)
    return render(request, "habits/library.html", context)


# ---------------------------------------------------------------------------
# Habit CRUD (Phase D)
# ---------------------------------------------------------------------------

@verified_email_required
@require_http_methods(["GET", "POST"])
def habit_new(request):
    template = None
    initial: dict = {}

    template_slug = request.GET.get("template", "").strip()
    if template_slug:
        template = HabitTemplate.objects.filter(slug=template_slug).first()
        if template:
            initial = {
                "name": template.name,
                "unit": template.default_unit,
                "target": template.default_target,
                "cadence": template.default_cadence,
            }

    if request.method == "POST":
        form = TrackerForm(request.POST)
        if form.is_valid():
            tracker = form.save(commit=False)
            tracker.user = request.user
            tracker.template = template
            tracker.save()
            messages.success(request, f"'{tracker.name}' added to your habits.")
            return redirect("habits:today")
    else:
        form = TrackerForm(initial=initial)

    return render(request, "habits/form.html", {
        "form": form,
        "mode": "new",
        "template": template,
    })


@verified_email_required
@require_http_methods(["GET", "POST"])
def habit_edit(request, tracker_id):
    tracker = get_object_or_404(
        Tracker.objects.for_user(request.user),
        pk=tracker_id,
    )

    if request.method == "POST":
        form = TrackerForm(request.POST, instance=tracker)
        if form.is_valid():
            form.save()
            messages.success(request, f"'{tracker.name}' updated.")
            return redirect("habits:today")
    else:
        form = TrackerForm(instance=tracker)

    return render(request, "habits/form.html", {
        "form": form,
        "mode": "edit",
        "tracker": tracker,
    })


@verified_email_required
@require_http_methods(["GET", "POST"])
def habit_archive(request, tracker_id):
    tracker = get_object_or_404(
        Tracker.objects.for_user(request.user),
        pk=tracker_id,
    )

    if tracker.is_archived:
        return render(
            request,
            "habits/archive_already.html",
            {"tracker": tracker},
            status=400,
        )

    if request.method == "POST":
        tracker.archived_at = timezone.now()
        tracker.save(update_fields=["archived_at"])
        messages.success(request, f"'{tracker.name}' archived. Your history is kept.")
        return redirect("habits:today")

    return render(request, "habits/archive_confirm.html", {"tracker": tracker})


# ---------------------------------------------------------------------------
# Today (Phase E) — one screen, one tap per habit
# ---------------------------------------------------------------------------

_DAY_LETTERS = ["M", "T", "W", "T", "F", "S", "S"]


def _day_cells(tracker, today_date):
    """
    Build the 7-cell day strip for one habit row. Each cell says whether the
    cadence requires that day and whether it's today — the template renders
    styling off those booleans.
    """
    required = required_weekdays(tracker.cadence)
    today_wd = today_date.weekday()
    return [
        {"letter": _DAY_LETTERS[i], "required": i in required, "is_today": i == today_wd}
        for i in range(7)
    ]


def _row_context(
    tracker, hit_dates, today_date, today_value, today_entry=None,
    grace_dates=None, reward_unlocked=None, armed_dates=None,
):
    """
    Build the dict a single habit-row template fragment needs. Shared between
    the full Today render and the HTMX swap after a tap.

    `grace_dates` are days where a consequence obligation saved a miss —
    they count as streak hits. `reward_unlocked` is the HabitCondition
    (when=completed) attached to this tracker; the row shows a reward toast
    only when the row has JUST been completed (is_done_today) and a reward
    is attached.

    `armed_dates` (Phase R.1) is the set of all dates this tracker has
    been armed on. The streak math treats these as required days. The
    row's "is required today" check consults the armed set.
    """
    is_done = today_value is not None and today_value >= tracker.target
    grace = grace_dates or ()
    armed = armed_dates if armed_dates is not None else set()
    return {
        "tracker": tracker,
        "today_value": today_value,
        "today_entry": today_entry,
        "is_done_today": is_done,
        "is_required_today": today_date in armed,
        "current_streak": current_streak(
            hit_dates, tracker.cadence, today_date,
            grace_dates=grace, armed_dates=armed,
        ),
        "day_cells": _day_cells(tracker, today_date),
        "reward_unlocked": reward_unlocked if is_done else None,
    }


@verified_email_required
@require_GET
def today(request):
    # Phase R.2 — one-time onboarding redirect to pick morning push time.
    from apps.accounts.preferences import get_pref
    if not get_pref(request.user, "onboarded_r2", False):
        return redirect("accounts:morning_time_onboarding")

    today_date = user_today(request.user)

    # Phase R.1 — auto-arm anything matching today's weekday. Idempotent
    # on repeat loads; preserves "cadence just happens" UX from pre-R days.
    arming_service.ensure_auto_armed_for_today(request.user, today_date)

    trackers = list(
        Tracker.objects.active_for_user(request.user)
        .select_related("template")
    )

    # One query for every entry across every active tracker, then zip in Python.
    tracker_ids = [t.id for t in trackers]
    entries = Entry.objects.filter(tracker_id__in=tracker_ids)

    entries_by_tracker: dict[int, list[Entry]] = {}
    for e in entries:
        entries_by_tracker.setdefault(e.tracker_id, []).append(e)

    # Grace dates per tracker — one query for the whole page, grouped in Python.
    grace_by_tracker: dict[int, set] = {}
    grace_rows = (
        ConditionObligation.objects
        .filter(
            condition__source_id__in=tracker_ids,
            condition__when=HabitCondition.SKIPPED,
            resolved_at__isnull=False,
        )
        .values_list("condition__source_id", "source_missed_date")
    )
    for src_id, missed_date in grace_rows:
        grace_by_tracker.setdefault(src_id, set()).add(missed_date)

    # Armed dates per tracker — one query grouped in Python.
    armed_by_tracker = arming_service.armed_dates_for_trackers(tracker_ids)

    rows = []
    for t in trackers:
        tracker_entries = entries_by_tracker.get(t.id, [])
        hit_dates = {e.entry_date for e in tracker_entries if e.value >= t.target}
        today_entry = next((e for e in tracker_entries if e.entry_date == today_date), None)
        today_value = today_entry.value if today_entry else None
        rows.append(_row_context(
            t, hit_dates, today_date, today_value, today_entry,
            grace_dates=grace_by_tracker.get(t.id, set()),
            armed_dates=armed_by_tracker.get(t.id, set()),
        ))

    # "N of M done today" — only counts habits whose cadence requires today.
    required_rows = [r for r in rows if r["is_required_today"]]
    done_today = sum(1 for r in required_rows if r["is_done_today"])

    # Phase R.2 — surface the review link if the user hasn't touched today's
    # commitment yet. "Touched" = any ArmedDay row exists for today (armed
    # or disarmed). If the user is riding the auto_arm pattern silently,
    # that's fine — the link is a prompt, not a block.
    show_pick_link = bool(trackers) and not ArmedDay.objects.filter(
        tracker_id__in=tracker_ids, armed_date=today_date,
    ).exists()

    return render(request, "habits/today.html", {
        "today_date": today_date,
        "rows": rows,
        "done_today": done_today,
        "total_today": len(required_rows),
        "show_pick_link": show_pick_link,
    })


@verified_email_required
@require_http_methods(["GET", "POST"])
def pick_today(request):
    """
    Phase R.2 — the morning review screen. User sees every active habit
    with a checkbox pre-checked if it's currently armed for today
    (explicit row OR auto_arm pattern match without a disarm override).

    POST writes ArmedDay rows for today based on each checkbox:
    - Checked → upsert a row with is_disarmed=False (removes any disarm)
    - Unchecked AND pattern-matches today → upsert a row with is_disarmed=True
    - Unchecked AND pattern does not match → delete any explicit armed row

    Redirects back to Today after saving.
    """
    today_date = user_today(request.user)
    trackers = list(
        Tracker.objects.active_for_user(request.user)
        .select_related("template")
        .order_by("created_at")
    )

    if request.method == "POST":
        checked_ids = {int(x) for x in request.POST.getlist("tracker_ids")}
        for t in trackers:
            if t.id in checked_ids:
                # Explicit arm. Clear any prior disarm.
                ArmedDay.objects.update_or_create(
                    tracker=t,
                    armed_date=today_date,
                    defaults={"is_disarmed": False, "is_auto_armed": False},
                )
            else:
                # Unchecked. If pattern matches today, write a disarm row to
                # override the pattern. Otherwise remove any explicit armed
                # row so this habit truly doesn't count for today.
                if arming_service.is_pattern_day(t, today_date):
                    ArmedDay.objects.update_or_create(
                        tracker=t,
                        armed_date=today_date,
                        defaults={"is_disarmed": True, "is_auto_armed": False},
                    )
                else:
                    ArmedDay.objects.filter(
                        tracker=t,
                        armed_date=today_date,
                        is_disarmed=False,
                    ).delete()
        messages.success(request, "Today's habits locked in.")
        return redirect("habits:today")

    # GET — pre-check currently armed trackers.
    armed_by = arming_service.armed_dates_for_trackers(
        [t.id for t in trackers], today=today_date,
    )
    rows = [
        {
            "tracker": t,
            "is_armed": today_date in armed_by.get(t.id, set()),
        }
        for t in trackers
    ]

    return render(request, "habits/pick_today.html", {
        "rows": rows,
        "today_date": today_date,
    })


@verified_email_required
@require_POST
def arm_entry(request, tracker_id):
    """
    Phase R.4 — arms one habit for today. Creates an explicit ArmedDay
    row (is_disarmed=False) and returns the refreshed row partial via
    HTMX so the "Turn on" button is replaced with the checkbox state.
    Does NOT create an Entry — that happens when the user taps the
    checkbox later.
    """
    today_date = user_today(request.user)
    try:
        tracker = Tracker.objects.active_for_user(request.user).get(pk=tracker_id)
    except Tracker.DoesNotExist:
        raise Http404()

    arming_service.arm_for_date(tracker, today_date, is_auto=False)

    entries = list(Entry.objects.filter(tracker=tracker))
    hit_dates = {e.entry_date for e in entries if e.value >= tracker.target}
    today_entry = next((e for e in entries if e.entry_date == today_date), None)
    today_value = today_entry.value if today_entry else None
    grace_dates = conditions_service.grace_dates_for_tracker(tracker)
    armed_dates = arming_service.armed_dates_for_tracker(tracker)

    row = _row_context(
        tracker, hit_dates, today_date, today_value, today_entry,
        grace_dates=grace_dates, armed_dates=armed_dates,
    )

    if request.headers.get("HX-Request") == "true":
        return render(request, "habits/_habit_row.html", {"row": row})
    return redirect("habits:today")


@verified_email_required
@require_POST
def log_entry(request, tracker_id):
    """
    Tap-to-log endpoint. Toggle semantics:
      - If today's entry is "done" (value >= target), delete it (undo).
      - Otherwise upsert today's entry with value = target (mark done).

    Returns just the updated habit-row partial for HTMX to swap in place.
    Falling back to a full-page redirect for non-HTMX requests so the view
    still works if JS hasn't loaded yet.
    """
    today_date = user_today(request.user)

    try:
        tracker = Tracker.objects.active_for_user(request.user).get(pk=tracker_id)
    except Tracker.DoesNotExist:
        raise Http404()

    existing = Entry.objects.filter(tracker=tracker, entry_date=today_date).first()
    reward_unlocked = None
    if existing and existing.value >= tracker.target:
        logging_service.remove_entry(request.user, tracker.id, today_date)
        today_value = None
    else:
        entry = logging_service.upsert_entry(request.user, tracker.id, today_date)
        today_value = entry.value
        reward_unlocked = getattr(entry, "_reward_unlocked", None)

    hit_dates, grace_dates, armed_dates = streak_inputs(tracker)

    today_entry = Entry.objects.filter(tracker=tracker, entry_date=today_date).first()
    row = _row_context(
        tracker, hit_dates, today_date, today_value, today_entry,
        grace_dates=grace_dates, armed_dates=armed_dates,
        reward_unlocked=reward_unlocked,
    )

    if request.headers.get("HX-Request") == "true":
        return render(request, "habits/_habit_row.html", {"row": row})
    return redirect("habits:today")


@verified_email_required
@require_POST
def save_note(request, entry_id):
    """
    Attach / update / clear the journal note on one of the user's entries.
    Returns the rendered note partial for HTMX to swap in place, or a full
    redirect for non-HTMX fallback.
    """
    try:
        entry = logging_service.save_entry_note(
            request.user, entry_id, request.POST.get("note", "")
        )
    except logging_service.TrackerNotOwned:
        raise Http404()

    if request.headers.get("HX-Request") == "true":
        return render(request, "habits/_entry_note.html", {"entry": entry})
    return redirect("habits:today")


@verified_email_required
@require_POST
def apply_lesson(request, slug, lesson_slug):
    """
    Phase Q — the per-lesson apply block POSTs here. Each lesson's block
    supplies an `action` field so one endpoint can handle them all.
    Redirects back to the focus page with ?lesson=<slug> so the user lands
    on the same apply block they just submitted, with a toast confirming
    the change (via the usual Django messages framework).

    Actions:
      - why_replace       (small-habits): replace tracker.why with POST["why"]
      - why_append        (make-it-obvious): append "When/where: <text>" to tracker.why
      - halve_target      (make-it-easy): tracker.target //= 2, min 1
      - save_today_win    (make-it-satisfying): upsert today's entry; set note to POST["win"]
    """
    from apps.learn.lessons import APPLY_LESSON_SLUGS

    if lesson_slug not in APPLY_LESSON_SLUGS:
        raise Http404("No such lesson apply flow")

    try:
        tracker = Tracker.objects.active_for_user(request.user).get(slug=slug)
    except Tracker.DoesNotExist as exc:
        raise Http404() from exc

    action = request.POST.get("action", "")

    if action == "why_replace":
        tracker.why = (request.POST.get("why", "") or "").strip()[:240]
        tracker.save(update_fields=["why"])
        messages.success(request, "Saved your identity statement.")

    elif action == "why_append":
        addition = (request.POST.get("where_when", "") or "").strip()
        if addition:
            prefix = (tracker.why + " · ") if tracker.why else ""
            new_why = (prefix + "When/where: " + addition)[:240]
            tracker.why = new_why
            tracker.save(update_fields=["why"])
            messages.success(request, "Added to your habit's why.")

    elif action == "halve_target":
        new_target = max(1, tracker.target // 2)
        if new_target != tracker.target:
            tracker.target = new_target
            tracker.save(update_fields=["target"])
            messages.success(request, f"Target lowered to {new_target}.")

    elif action == "save_today_win":
        today_date = user_today(request.user)
        entry = logging_service.upsert_entry(
            request.user, tracker.id, today_date
        )
        win = (request.POST.get("win", "") or "").strip()[:500]
        if win:
            logging_service.save_entry_note(request.user, entry.id, win)
            messages.success(request, "Nice — logged your win.")

    else:
        raise Http404("Unknown apply action")

    url = reverse("habits:focus_detail", kwargs={"slug": tracker.slug})
    return redirect(f"{url}?lesson={lesson_slug}")


# ---------------------------------------------------------------------------
# Stats (Phase E) — honest counts, no gamification
# ---------------------------------------------------------------------------

@verified_email_required
@require_GET
def tracker_focus(request, slug):
    """
    Single-tracker focus view — the destination for a per-tracker install URL
    (`/t/<slug>/`). Renders the same tap-to-log row as Today, big and alone,
    so tapping the home-screen icon is one-tap-to-log.

    404s if the slug belongs to another user (authz boundary).
    """
    tracker = get_object_or_404(
        Tracker.objects.active_for_user(request.user),
        slug=slug,
    )
    today_date = user_today(request.user)
    arming_service.ensure_auto_armed_for_today(request.user, today_date)
    entries = list(Entry.objects.filter(tracker=tracker))
    hit_dates = {e.entry_date for e in entries if e.value >= tracker.target}
    today_entry = next((e for e in entries if e.entry_date == today_date), None)
    today_value = today_entry.value if today_entry else None
    grace_dates = conditions_service.grace_dates_for_tracker(tracker)
    armed_dates = arming_service.armed_dates_for_tracker(tracker)
    row = _row_context(
        tracker, hit_dates, today_date, today_value,
        grace_dates=grace_dates, armed_dates=armed_dates,
    )

    return render(request, "habits/tracker_focus.html", {
        "tracker": tracker,
        "row": row,
        "today_date": today_date,
    })


@verified_email_required
@require_http_methods(["GET", "POST"])
def focus_detail(request, slug):
    """
    Phase M.1 — the per-habit configuration surface. Opened via swipe-right
    on a habit row on Today. Shows the habit's current state (streak) and
    an inline edit card directly under the name for everything editable
    (name, why, target, unit, cadence, reminder time).

    POST saves the inline edit and redirects back to this same page so the
    user sees the update without leaving the focus context.

    404s if the slug belongs to another user (authz boundary).
    """
    tracker = get_object_or_404(
        Tracker.objects.active_for_user(request.user),
        slug=slug,
    )

    if request.method == "POST":
        form = TrackerForm(request.POST, instance=tracker)
        if form.is_valid():
            form.save()
            messages.success(request, "Saved.")
            return redirect("habits:focus_detail", slug=tracker.slug)
    else:
        form = TrackerForm(instance=tracker)

    today_date = user_today(request.user)
    arming_service.ensure_auto_armed_for_today(request.user, today_date)
    entries = list(Entry.objects.filter(tracker=tracker))
    hit_dates = {e.entry_date for e in entries if e.value >= tracker.target}
    today_entry = next((e for e in entries if e.entry_date == today_date), None)
    grace_dates = conditions_service.grace_dates_for_tracker(tracker)
    armed_dates = arming_service.armed_dates_for_tracker(tracker)
    streak = current_streak(
        hit_dates, tracker.cadence, today_date,
        grace_dates=grace_dates, armed_dates=armed_dates,
    )

    reward = HabitCondition.objects.filter(
        source=tracker, when=HabitCondition.COMPLETED,
    ).select_related("target").first()
    consequence = HabitCondition.objects.filter(
        source=tracker, when=HabitCondition.SKIPPED,
    ).select_related("target").first()

    reward_form = HabitConditionForm(
        source=tracker, when=HabitCondition.COMPLETED,
    ) if reward is None else None
    consequence_form = HabitConditionForm(
        source=tracker, when=HabitCondition.SKIPPED,
    ) if consequence is None else None

    # Phase Q — if the user came here from a lesson's "apply" CTA we render
    # a lesson-specific apply block at the top of the page. apply_context
    # carries the lesson metadata plus whatever extra stats that lesson's
    # block needs (14-day rate, longest streak, today's entry, etc.).
    apply_context = _apply_lesson_context(
        request.GET.get("lesson"),
        tracker=tracker,
        hit_dates=hit_dates,
        grace_dates=grace_dates,
        armed_dates=armed_dates,
        today_date=today_date,
        today_entry=today_entry,
        current_streak_value=streak,
        has_reward=reward is not None,
    )

    return render(request, "habits/focus.html", {
        "tracker": tracker,
        "form": form,
        "current_streak": streak,
        "today_date": today_date,
        "today_entry": today_entry,
        "reward": reward,
        "consequence": consequence,
        "reward_form": reward_form,
        "consequence_form": consequence_form,
        "apply_lesson": apply_context,
    })


def _apply_lesson_context(
    lesson_slug,
    *,
    tracker,
    hit_dates,
    grace_dates,
    armed_dates,
    today_date,
    today_entry,
    current_streak_value,
    has_reward,
):
    """
    Build the context dict for the per-lesson apply block, or return None
    if `lesson_slug` is not a valid applyable lesson.
    """
    from apps.learn.lessons import get_lesson, has_apply_block

    if not lesson_slug:
        return None
    lesson = get_lesson(lesson_slug)
    if lesson is None or not has_apply_block(lesson_slug):
        return None

    ctx = {"slug": lesson_slug, "lesson": lesson}

    if lesson_slug == "make-it-easy":
        window_end = today_date
        window_start = window_end - timedelta(days=13)
        hits, required = completion_rate(
            hit_dates, tracker.cadence, window_start, window_end,
            grace_dates=grace_dates, armed_dates=armed_dates,
        )
        percent = int(round((hits / required) * 100)) if required else None
        ctx["fourteen_day_hits"] = hits
        ctx["fourteen_day_required"] = required
        ctx["fourteen_day_percent"] = percent
        ctx["suggest_halve"] = (
            percent is not None and percent < 50 and tracker.target > 1
        )
        ctx["suggested_target"] = max(1, tracker.target // 2)

    elif lesson_slug == "make-it-satisfying":
        ctx["longest_streak"] = longest_streak(
            hit_dates, tracker.cadence,
            grace_dates=grace_dates, armed_dates=armed_dates,
        )
        ctx["current_streak"] = current_streak_value
        ctx["today_logged"] = (
            today_entry is not None and today_entry.value >= tracker.target
        )

    elif lesson_slug == "never-miss-twice":
        ctx["today_logged"] = (
            today_entry is not None and today_entry.value >= tracker.target
        )
        ctx["gap_days"] = _longest_recent_gap(hit_dates, today_date)

    elif lesson_slug in ("make-it-attractive", "habit-stacking"):
        ctx["has_reward"] = has_reward

    return ctx


def _longest_recent_gap(hit_dates, today_date, lookback_days: int = 14) -> int:
    """
    Length of the current run of non-hit days ending at `today_date`, capped
    at `lookback_days`. Zero if today (or yesterday, if today is unlogged)
    is itself a hit.
    """
    gap = 0
    d = today_date
    for _ in range(lookback_days):
        if d in hit_dates:
            return gap
        gap += 1
        d = d - timedelta(days=1)
    return gap


@verified_email_required
@require_POST
def condition_add(request, slug, when):
    """
    Attach a reward (`when=completed`) or consequence (`when=skipped`) to
    the source tracker. The source and `when` are pulled from the URL so
    the client can't claim ownership of someone else's tracker.
    """
    if when not in (HabitCondition.COMPLETED, HabitCondition.SKIPPED):
        raise Http404("Unknown condition kind.")

    source = get_object_or_404(
        Tracker.objects.active_for_user(request.user), slug=slug,
    )
    form = HabitConditionForm(request.POST, source=source, when=when)
    if form.is_valid():
        form.save()
        messages.success(request, "Linked.")
    else:
        for err in form.non_field_errors():
            messages.error(request, err)
        for field, errs in form.errors.items():
            if field == "__all__":
                continue
            for e in errs:
                messages.error(request, e)
    return redirect("habits:focus_detail", slug=slug)


@verified_email_required
@require_POST
def condition_remove(request, slug, when):
    """Remove a reward or consequence from a tracker the user owns."""
    if when not in (HabitCondition.COMPLETED, HabitCondition.SKIPPED):
        raise Http404("Unknown condition kind.")

    source = get_object_or_404(
        Tracker.objects.active_for_user(request.user), slug=slug,
    )
    HabitCondition.objects.filter(source=source, when=when).delete()
    messages.success(request, "Removed.")
    return redirect("habits:focus_detail", slug=slug)


@verified_email_required
@require_GET
def pwa_install(request):
    """
    Installation walkthrough for iOS (the fallback when `beforeinstallprompt`
    is unavailable). Also useful on Android for users who want to install
    manually.
    """
    return render(request, "habits/pwa_install.html")


@verified_email_required
@require_GET
def stats(request):
    today_date = user_today(request.user)
    window_start = today_date - timedelta(days=13)   # inclusive 14-day window
    trackers = list(
        Tracker.objects.active_for_user(request.user)
        .select_related("template")
    )

    # Pre-fetch every entry once for all active trackers.
    entries = (
        Entry.objects
        .filter(tracker__user=request.user, tracker__archived_at__isnull=True)
        .order_by("entry_date")
    )
    entries_by_tracker: dict[int, list[Entry]] = {}
    for e in entries:
        entries_by_tracker.setdefault(e.tracker_id, []).append(e)

    # Grace dates — resolved consequence obligations per source tracker.
    tracker_ids = [t.id for t in trackers]
    grace_by_tracker: dict[int, set] = {}
    for src_id, missed in (
        ConditionObligation.objects
        .filter(
            condition__source_id__in=tracker_ids,
            condition__when=HabitCondition.SKIPPED,
            resolved_at__isnull=False,
        )
        .values_list("condition__source_id", "source_missed_date")
    ):
        grace_by_tracker.setdefault(src_id, set()).add(missed)

    # Armed dates — Phase R.1 streak-math denominator.
    armed_by_tracker = arming_service.armed_dates_for_trackers(tracker_ids)

    total_entries = sum(len(v) for v in entries_by_tracker.values())
    best_longest = 0
    agg_hits = 0
    agg_required = 0
    rows = []

    for t in trackers:
        tracker_entries = entries_by_tracker.get(t.id, [])
        hit_dates = {e.entry_date for e in tracker_entries if e.value >= t.target}
        grace = grace_by_tracker.get(t.id, set())
        armed = armed_by_tracker.get(t.id, set())

        row_longest = longest_streak(hit_dates, t.cadence, grace_dates=grace, armed_dates=armed)
        row_current = current_streak(
            hit_dates, t.cadence, today_date,
            grace_dates=grace, armed_dates=armed,
        )
        hits_14, required_14 = completion_rate(
            hit_dates, t.cadence, window_start, today_date,
            grace_dates=grace, armed_dates=armed,
        )

        # 14-day heatmap: level 0 (empty) or 4 (full) under Phase E's
        # binary semantics. Levels 1–3 unlock when incremental counting lands.
        cells = []
        for i in range(14):
            d = window_start + timedelta(days=i)
            level = 4 if d in hit_dates else 0
            cells.append({"date": d, "level": level})

        rows.append({
            "tracker": t,
            "longest_streak": row_longest,
            "current_streak": row_current,
            "hits_14": hits_14,
            "required_14": required_14,
            "cells": cells,
        })

        best_longest = max(best_longest, row_longest)
        agg_hits += hits_14
        agg_required += required_14

    rate_14 = round(100 * agg_hits / agg_required) if agg_required else 0

    return render(request, "habits/stats.html", {
        "today_date": today_date,
        "longest_overall": best_longest,
        "rate_14": rate_14,
        "active_count": len(trackers),
        "total_entries": total_entries,
        "rows": rows,
        "active_tab": "analytics",
    })


# ---------------------------------------------------------------------------
# Phase N — per-habit analytics detail
# ---------------------------------------------------------------------------

_WEEKDAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _format_hour(hour: int) -> str:
    """12-hour clock label for a 0-23 hour int ('7 AM', '2 PM')."""
    if hour == 0:
        return "12 AM"
    if hour < 12:
        return f"{hour} AM"
    if hour == 12:
        return "12 PM"
    return f"{hour - 12} PM"


@verified_email_required
@require_GET
def habit_analytics(request, slug):
    """
    Per-habit analytics drilldown. Shows streaks, completion rates over
    multiple windows, when the user tends to log it (weekday + hour-of-day
    histograms), and a timeline of notes. Cross-user authz: 404 if the slug
    belongs to another user.
    """
    tracker = get_object_or_404(
        Tracker.objects.for_user(request.user),
        slug=slug,
    )
    today_date = user_today(request.user)
    tz = user_timezone(request.user)

    entries = list(
        Entry.objects.filter(tracker=tracker).order_by("-entry_date")
    )
    hit_dates = {e.entry_date for e in entries if e.value >= tracker.target}
    grace_dates = conditions_service.grace_dates_for_tracker(tracker)
    armed_dates = arming_service.armed_dates_for_tracker(tracker)

    # Streaks
    current = current_streak(
        hit_dates, tracker.cadence, today_date,
        grace_dates=grace_dates, armed_dates=armed_dates,
    )
    longest = longest_streak(
        hit_dates, tracker.cadence,
        grace_dates=grace_dates, armed_dates=armed_dates,
    )

    # Completion rates over three windows.
    def _rate(days: int) -> int | None:
        if not hit_dates:
            return None
        start = today_date - timedelta(days=days - 1)
        hits, required = completion_rate(
            hit_dates, tracker.cadence, start, today_date,
            grace_dates=grace_dates, armed_dates=armed_dates,
        )
        if required == 0:
            return None
        return round(hits / required * 100)

    rate_14 = _rate(14)
    rate_30 = _rate(30)
    if entries:
        earliest = min(e.entry_date for e in entries)
        all_hits, all_req = completion_rate(
            hit_dates, tracker.cadence, earliest, today_date,
            grace_dates=grace_dates, armed_dates=armed_dates,
        )
        rate_all = round(all_hits / all_req * 100) if all_req else None
    else:
        rate_all = None

    # When they log — weekday + hour-of-day histograms, computed in user tz.
    weekday_counts = [0] * 7
    hour_counts = [0] * 24
    for e in entries:
        if e.value < tracker.target:
            continue  # only count hits
        weekday_counts[e.entry_date.weekday()] += 1
        logged_local = e.logged_at.astimezone(tz)
        hour_counts[logged_local.hour] += 1

    best_weekday = None
    if any(weekday_counts):
        idx = max(range(7), key=lambda i: weekday_counts[i])
        best_weekday = _WEEKDAY_NAMES[idx]

    best_hour = None
    if any(hour_counts):
        idx = max(range(24), key=lambda i: hour_counts[i])
        best_hour = _format_hour(idx)

    hour_max = max(hour_counts) if hour_counts else 0
    hour_bars = [
        {"hour": h, "count": c, "height_pct": round(c / hour_max * 100) if hour_max else 0}
        for h, c in enumerate(hour_counts)
    ]

    # Notes timeline — reverse-chronological, only entries with text.
    notes = [e for e in entries if e.note]

    return render(request, "habits/habit_analytics.html", {
        "tracker": tracker,
        "current_streak": current,
        "longest_streak": longest,
        "rate_14": rate_14,
        "rate_30": rate_30,
        "rate_all": rate_all,
        "best_weekday": best_weekday,
        "best_hour": best_hour,
        "hour_bars": hour_bars,
        "notes": notes,
        "total_logged": len(hit_dates),
        "active_tab": "analytics",
    })
