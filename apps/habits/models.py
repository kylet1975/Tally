from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils.text import slugify

from .managers import TrackerManager


class HabitTemplate(models.Model):
    """
    A preset the user can start a new tracker from. Templates are shared
    across all users (not user-scoped) and seeded via the `seed_templates`
    management command.
    """

    slug = models.SlugField(unique=True, max_length=50)
    name = models.CharField(max_length=120)
    description = models.CharField(max_length=240, blank=True)
    default_unit = models.CharField(max_length=32, help_text="cups, minutes, pages…")
    default_target = models.PositiveIntegerField()
    default_cadence = models.CharField(
        max_length=32,
        help_text="daily | weekdays | custom:MTWRF",
        default="daily",
    )
    icon = models.CharField(max_length=8, blank=True, help_text="Single emoji")
    category = models.CharField(max_length=32, blank=True)
    sort_order = models.PositiveIntegerField(
        default=0,
        help_text="Lower numbers show first; ties broken by name.",
    )

    class Meta:
        db_table = "habits_template"
        ordering = ("sort_order", "name")
        verbose_name = "habit template"
        verbose_name_plural = "habit templates"

    def __str__(self) -> str:
        return self.name


class Tracker(models.Model):
    """
    One of a user's habits. Created from a `HabitTemplate` or from scratch.
    Streak history lives on `Entry` rows and is tied to the Tracker, not to
    any specific target value — so changing `target` later doesn't reset the
    user's history.

    Soft-delete via `archived_at`: archived trackers vanish from Today but
    keep their entries. Hard delete only via admin or account deletion.
    """

    DAILY = "daily"
    WEEKDAYS = "weekdays"
    WEEKENDS = "weekends"
    CUSTOM_PREFIX = "custom:"
    CADENCE_CHOICES = [
        (DAILY, "Every day"),
        (WEEKDAYS, "Weekdays (Mon–Fri)"),
        (WEEKENDS, "Weekends (Sat–Sun)"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="trackers",
    )
    template = models.ForeignKey(
        HabitTemplate,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="trackers",
        help_text="The library template this tracker started from, if any.",
    )
    slug = models.SlugField(
        max_length=50,
        help_text="Auto-generated from name; used by the Phase F per-tracker URL.",
    )
    name = models.CharField(max_length=120)
    why = models.CharField(
        max_length=240,
        blank=True,
        help_text="Short reminder of what this habit is for.",
    )
    unit = models.CharField(
        max_length=32,
        help_text="minutes, cups, pages, session…",
    )
    target = models.PositiveIntegerField(
        validators=[MinValueValidator(1)],
        help_text="How many units to count a day as complete.",
    )
    cadence = models.CharField(
        max_length=32,
        default=DAILY,
        help_text="daily, weekdays, weekends, or custom:XXXX (M/T/W/R/F/S/U).",
    )
    reminder_time = models.TimeField(
        null=True,
        blank=True,
        help_text="Local time to send the daily nudge. Null means no reminder.",
    )
    # Phase R.1 — the set of weekdays (letter format, same as cadence) on which
    # this tracker auto-arms. Empty string means never auto-arm — the user has
    # to opt in each day via the morning review screen. The data migration
    # seeds this from each existing tracker's `cadence` so no user's current
    # behavior changes on deploy day.
    auto_arm_days = models.CharField(
        max_length=7,
        blank=True,
        default="",
        help_text="Weekday letters (M T W R F S U) this habit auto-arms on.",
    )
    archived_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = TrackerManager()

    class Meta:
        db_table = "habits_tracker"
        ordering = ("-created_at",)
        constraints = [
            models.UniqueConstraint(
                fields=("user", "slug"),
                name="trackers_unique_user_slug",
            ),
        ]
        indexes = [
            models.Index(fields=["user"], name="trackers_user_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.user_id})"

    @property
    def is_archived(self) -> bool:
        return self.archived_at is not None

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = self._generate_unique_slug()
        # Phase R.1 — if auto_arm_days is blank, fill it from cadence so a
        # new tracker inherits the schedule the user picked. The migration
        # did the same for existing trackers; this keeps new ones consistent
        # without the UI having to know about both fields yet.
        if not self.auto_arm_days and self.cadence:
            from .services.streaks import cadence_letters
            self.auto_arm_days = cadence_letters(self.cadence)
        super().save(*args, **kwargs)

    def _generate_unique_slug(self) -> str:
        base = slugify(self.name)[:40] or "habit"
        candidate = base
        suffix = 2
        qs = Tracker.objects.filter(user=self.user).exclude(pk=self.pk)
        while qs.filter(slug=candidate).exists():
            candidate = f"{base}-{suffix}"
            suffix += 1
        return candidate

    def get_absolute_url(self) -> str:
        return reverse("habits:edit", kwargs={"tracker_id": self.pk})


class Entry(models.Model):
    """
    One row per (tracker, date). The user "logging" a habit for today creates
    or updates this row. `value` is the count (e.g. cups drunk, pages read);
    for the current one-tap-to-complete semantic in Phase E, value is either
    0 (undone) or tracker.target (done). Later phases can support partial
    counts without a schema change.

    Streaks ask: is `value >= tracker.target`? That gates the "hit" in
    `services/streaks.py`.
    """
    tracker = models.ForeignKey(
        Tracker,
        on_delete=models.CASCADE,
        related_name="entries",
    )
    entry_date = models.DateField(
        help_text="The day the entry is counted for, in the user's local timezone.",
    )
    value = models.PositiveIntegerField(
        default=1,
        validators=[MinValueValidator(0)],
    )
    note = models.CharField(
        max_length=500,
        blank=True,
        help_text="Optional short journal note the user attaches after logging.",
    )
    logged_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "habits_entry"
        ordering = ("-entry_date",)
        constraints = [
            models.UniqueConstraint(
                fields=("tracker", "entry_date"),
                name="entries_unique_tracker_date",
            ),
        ]
        indexes = [
            models.Index(fields=["-entry_date"], name="entries_date_desc_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.tracker.name} on {self.entry_date}: {self.value}"


class HabitCondition(models.Model):
    """
    Links two of a user's trackers. Two flavors, by `when`:

    - `when="completed"` — a *reward*: when the source habit is logged,
      the UI surfaces a reward toast nudging the user to also do the
      target. No streak mechanics; purely a nudge.
    - `when="skipped"` — a *consequence*: when the source habit is
      required-and-missed, a `ConditionObligation` is created at the
      user's local midnight rollover. The user then has `grace_days`
      to log the target. If they do, the missed source day counts as
      a streak hit (grace). If they don't, the obligation expires and
      the streak breaks.

    A source habit can have at most one reward and one consequence,
    which are independent (either, neither, or both).
    """

    COMPLETED = "completed"
    SKIPPED = "skipped"
    WHEN_CHOICES = (
        (COMPLETED, "When source is completed (reward)"),
        (SKIPPED, "When source is skipped (consequence)"),
    )

    source = models.ForeignKey(
        Tracker,
        on_delete=models.CASCADE,
        related_name="conditions_from",
    )
    target = models.ForeignKey(
        Tracker,
        on_delete=models.CASCADE,
        related_name="conditions_to",
        null=True,
        blank=True,
        help_text=(
            "Pick an existing tracker to enforce the streak mechanic. "
            "Leave null and set `target_text` for a nudge-only target."
        ),
    )
    target_text = models.CharField(
        max_length=120,
        blank=True,
        help_text=(
            "Free-text or library-template name — a target that is not a "
            "tracker. When set, the condition fires nudges only (no "
            "obligation row, no streak enforcement)."
        ),
    )
    when = models.CharField(max_length=10, choices=WHEN_CHOICES)
    grace_days = models.PositiveSmallIntegerField(
        default=1,
        validators=[MinValueValidator(1)],
        help_text=(
            "For consequence conditions only: days after a missed source "
            "the user has to complete the target before the streak breaks. "
            "Ignored for reward conditions and for text-only targets."
        ),
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "habits_condition"
        constraints = [
            models.UniqueConstraint(
                fields=("source", "when"),
                name="condition_one_per_source_per_when",
            ),
            models.CheckConstraint(
                check=~models.Q(source=models.F("target")),
                name="condition_no_self_link",
            ),
            models.CheckConstraint(
                check=(
                    (models.Q(target__isnull=False) & models.Q(target_text=""))
                    | (models.Q(target__isnull=True) & ~models.Q(target_text=""))
                ),
                name="condition_exactly_one_target",
            ),
        ]

    @property
    def target_label(self) -> str:
        """What to show in UI — the tracker's name or the free-text value."""
        if self.target_id is not None:
            return self.target.name
        return self.target_text

    @property
    def is_text_target(self) -> bool:
        return self.target_id is None

    def __str__(self) -> str:
        return f"{self.source.name} [{self.when}] → {self.target_label}"

    def save(self, *args, **kwargs):
        # Belt-and-suspenders authz: a cross-user link would be a serious
        # bug, so block it at the model layer regardless of form guards.
        if self.target_id is not None and self.source.user_id != self.target.user_id:
            raise ValueError("HabitCondition source and target must share a user.")
        super().save(*args, **kwargs)


class ConditionObligation(models.Model):
    """
    A debt the user owes because the source of a consequence condition
    was required and missed on `source_missed_date`. Resolution: log the
    target on or before `due_date`. Non-resolution: `expired_at` set by
    the rollover cron, which triggers the streak break for the source.
    """

    condition = models.ForeignKey(
        HabitCondition,
        on_delete=models.CASCADE,
        related_name="obligations",
    )
    source_missed_date = models.DateField()
    due_date = models.DateField(
        help_text="source_missed_date + condition.grace_days.",
    )
    resolved_at = models.DateTimeField(null=True, blank=True)
    expired_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "habits_condition_obligation"
        constraints = [
            models.UniqueConstraint(
                fields=("condition", "source_missed_date"),
                name="obligation_one_per_miss",
            ),
        ]
        indexes = [
            models.Index(fields=["due_date"], name="obligation_due_idx"),
        ]

    @property
    def is_open(self) -> bool:
        return self.resolved_at is None and self.expired_at is None

    @property
    def is_resolved(self) -> bool:
        return self.resolved_at is not None

    def __str__(self) -> str:
        state = (
            "resolved" if self.resolved_at
            else "expired" if self.expired_at
            else "open"
        )
        return f"obligation on {self.condition} (missed {self.source_missed_date}, {state})"


class ArmedDay(models.Model):
    """
    Phase R.1 — "this habit is committed-to for this date." The streak math
    treats the set of ArmedDay rows for a tracker as the set of required
    days. A day with an ArmedDay row AND an Entry (value >= target) counts
    as a hit. A day with an ArmedDay row but no qualifying Entry breaks
    the streak.

    Rows are created three ways:
    - Auto: the Today view calls `ensure_auto_armed_for_today` on load,
      which inserts rows (is_auto_armed=True) for every tracker whose
      `auto_arm_days` includes today's weekday.
    - Manual: the pick-today review screen (Phase R.2) inserts rows for
      whichever habits the user picks.
    - Retroactive: `upsert_entry` creates an ArmedDay (is_auto_armed=False)
      when the user logs a habit that isn't armed yet — so a late-evening
      logger still gets credit.
    """

    tracker = models.ForeignKey(
        Tracker,
        on_delete=models.CASCADE,
        related_name="armed_days",
    )
    armed_date = models.DateField()
    is_auto_armed = models.BooleanField(
        default=False,
        help_text="True if seeded from Tracker.auto_arm_days, False if picked manually or retroactively.",
    )
    is_disarmed = models.BooleanField(
        default=False,
        help_text=(
            "Phase R.2 — a row with is_disarmed=True overrides the "
            "auto_arm_days pattern for that day. Lets the user opt out "
            "of a pattern-matched day via the pick-today review screen."
        ),
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "habits_armed_day"
        constraints = [
            models.UniqueConstraint(
                fields=("tracker", "armed_date"),
                name="armed_day_unique_tracker_date",
            ),
        ]
        indexes = [
            models.Index(fields=["tracker", "armed_date"], name="armed_day_lookup_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.tracker.name} armed on {self.armed_date}"
