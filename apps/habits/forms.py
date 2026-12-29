from django import forms

from .models import HabitCondition, HabitTemplate, Tracker
from .services.streaks import (
    CUSTOM_PREFIX,
    DAILY,
    WEEKDAYS,
    WEEKENDS,
    cadence_letters,
    required_weekdays,
)


# Day letters in weekday order: Mon, Tue, Wed, Thu, Fri, Sat, Sun
# R for Thursday, U for Sunday — standard scheduling convention.
DAY_LETTERS = ["M", "T", "W", "R", "F", "S", "U"]
DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


class TrackerForm(forms.ModelForm):
    """
    The "outline" form from the demo. Used for both create and edit.

    Cadence is composed from two UI inputs:
    - cadence_pattern: one of "daily" / "weekdays" / "weekends" / "custom"
    - cadence_days:    multi-check of day letters, only read when pattern == "custom"
    The resulting string is written to the Tracker.cadence CharField.
    `slug`, `user`, and `template` are set in the view, not from form input.
    """

    cadence_pattern = forms.ChoiceField(
        choices=[
            (DAILY, "Every day"),
            (WEEKDAYS, "Weekdays (Mon–Fri)"),
            (WEEKENDS, "Weekends (Sat–Sun)"),
            ("custom", "Pick my days"),
        ],
        initial=DAILY,
        label="How often?",
        widget=forms.Select(attrs={"x-model": "pattern"}),
    )
    cadence_days = forms.MultipleChoiceField(
        choices=list(zip(DAY_LETTERS, DAY_NAMES)),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        label="Which days",
    )

    class Meta:
        model = Tracker
        fields = ("name", "why", "target", "unit", "reminder_time")
        widgets = {
            "name": forms.TextInput(attrs={
                "placeholder": "e.g. Drink water",
                "autofocus": True,
                "autocomplete": "off",
                "maxlength": 120,
            }),
            "why": forms.Textarea(attrs={
                "rows": 2,
                "placeholder": "Why does this matter to you?",
                "maxlength": 240,
            }),
            "target": forms.NumberInput(attrs={
                "min": 1,
                "step": 1,
                "inputmode": "numeric",
            }),
            "unit": forms.TextInput(attrs={
                "placeholder": "minutes, cups, pages…",
                "list": "unit-suggestions",
                "autocomplete": "off",
                "maxlength": 32,
            }),
            "reminder_time": forms.TimeInput(attrs={"type": "time"}),
        }
        labels = {
            "name": "Name",
            "why": "Why does this matter to you?",
            "target": "Target",
            "unit": "Unit",
            "reminder_time": "Remind me at",
        }
        help_texts = {
            "name": "",
            "why": "",
            "target": "",
            "unit": "",
            "reminder_time": "Leave blank for no reminder.",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Round-trip: unpack existing cadence back into pattern + days so
        # editing an existing tracker pre-selects the right UI state.
        instance_cadence = getattr(self.instance, "cadence", "") or DAILY
        if instance_cadence == DAILY:
            self.fields["cadence_pattern"].initial = DAILY
        elif instance_cadence == WEEKDAYS:
            self.fields["cadence_pattern"].initial = WEEKDAYS
        elif instance_cadence == WEEKENDS:
            self.fields["cadence_pattern"].initial = WEEKENDS
        elif instance_cadence.startswith(CUSTOM_PREFIX):
            self.fields["cadence_pattern"].initial = "custom"
            # Rebuild the checkbox state from the stored letters.
            self.fields["cadence_days"].initial = list(cadence_letters(instance_cadence))

    def clean_name(self):
        name = (self.cleaned_data.get("name") or "").strip()
        if not name:
            raise forms.ValidationError("Give your habit a name.")
        return name

    def clean_target(self):
        target = self.cleaned_data.get("target")
        if target is None or target < 1:
            raise forms.ValidationError("Target must be at least 1.")
        return target

    def clean_unit(self):
        unit = (self.cleaned_data.get("unit") or "").strip().lower()
        if not unit:
            raise forms.ValidationError("Pick a unit — minutes, cups, pages, session…")
        return unit

    def clean(self):
        cleaned = super().clean()
        pattern = cleaned.get("cadence_pattern") or DAILY
        if pattern == "custom":
            picked = cleaned.get("cadence_days") or []
            if not picked:
                raise forms.ValidationError(
                    {"cadence_days": "Pick at least one day."}
                )
            # Sort by weekday order so "custom:MWF" is always canonical.
            ordered = sorted(picked, key=DAY_LETTERS.index)
            cleaned["_resolved_cadence"] = CUSTOM_PREFIX + "".join(ordered)
        else:
            cleaned["_resolved_cadence"] = pattern
        return cleaned

    def save(self, commit=True):
        self.instance.cadence = self.cleaned_data["_resolved_cadence"]
        return super().save(commit=commit)


# ---------------------------------------------------------------------------
# Phase M.2 — carrot / stick conditions
# ---------------------------------------------------------------------------

GRACE_CHOICES = (
    (1, "1 day — strict"),
    (2, "2 days"),
    (3, "3 days"),
    (7, "7 days — lenient"),
)


class HabitConditionForm(forms.Form):
    """
    Attach a reward or consequence to `source`. The target field is a single
    text input backed by an HTML `datalist` offering the user's own active
    trackers plus every HabitTemplate as suggestions. On save:

    - If the typed value matches one of the user's tracker names
      (case-insensitive, trimmed), we save it as a tracker-linked target
      (streak enforcement kicks in).
    - Otherwise it saves as `target_text` — a nudge-only target with no
      streak mechanic attached.

    Source is set from the view (not user input) to prevent cross-user
    tampering.
    """

    target_value = forms.CharField(
        max_length=120,
        label="Target",
        widget=forms.TextInput(attrs={
            "list": "condition-target-suggestions",
            "autocomplete": "off",
            "placeholder": "Type anything or pick from the list",
        }),
    )

    def __init__(self, *args, source: Tracker, when: str, **kwargs):
        super().__init__(*args, **kwargs)
        self.source = source
        self.when = when

        self.existing_targets = list(
            Tracker.objects
            .active_for_user(source.user)
            .exclude(pk=source.pk)
            .values_list("name", flat=True)
        )
        self.library_targets = list(
            HabitTemplate.objects
            .exclude(name__in=self.existing_targets)
            .values_list("name", flat=True)
        )

        if when == HabitCondition.SKIPPED:
            self.fields["grace_days"] = forms.TypedChoiceField(
                choices=GRACE_CHOICES,
                coerce=int,
                initial=1,
                label="Grace period",
                help_text=(
                    "How many days to do the backup habit before the streak breaks. "
                    "Grace only applies when the target is one of your existing habits."
                ),
            )

    @property
    def datalist_options(self) -> list[tuple[str, str]]:
        """(display, group) pairs for the datalist widget in the template."""
        out = [(name, "your habits") for name in self.existing_targets]
        out += [(name, "library") for name in self.library_targets]
        return out

    def clean_target_value(self):
        value = (self.cleaned_data.get("target_value") or "").strip()
        if not value:
            raise forms.ValidationError("Pick or type a target.")
        return value

    def save(self) -> HabitCondition:
        value = self.cleaned_data["target_value"]

        tracker_match = (
            Tracker.objects
            .active_for_user(self.source.user)
            .exclude(pk=self.source.pk)
            .filter(name__iexact=value)
            .first()
        )

        cond = HabitCondition(source=self.source, when=self.when)
        if tracker_match is not None:
            cond.target = tracker_match
            cond.target_text = ""
        else:
            cond.target = None
            cond.target_text = value

        if self.when == HabitCondition.SKIPPED:
            cond.grace_days = self.cleaned_data.get("grace_days", 1)
        else:
            cond.grace_days = 1  # ignored

        cond.save()
        return cond
