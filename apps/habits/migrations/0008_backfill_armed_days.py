"""
Phase R.1 data migration — zero-visible-change refactor from
cadence-enforced to armed-day-enforced streaks.

Two tasks:
1. For each existing Tracker, copy its `cadence` string into `auto_arm_days`
   using the same letter format already used by `cadence_letters()`. So
   `cadence="daily"` becomes `auto_arm_days="MTWRFSU"`, `cadence="weekdays"`
   becomes "MTWRF", `cadence="custom:MWF"` becomes "MWF". Users who had a
   strict schedule keep it as a pre-armed pattern.
2. For every historical Entry with value >= tracker.target, create an
   ArmedDay row (is_auto_armed=True) for its entry_date. This preserves
   every existing streak exactly — the streak walker that now iterates
   ArmedDays will find the same hit-dates as the old walker that iterated
   cadence-required dates.

Idempotent via get_or_create on the unique constraint.
"""
from django.db import migrations


# weekday() → letter, matching apps.habits.services.streaks
_WEEKDAY_TO_LETTER = {0: "M", 1: "T", 2: "W", 3: "R", 4: "F", 5: "S", 6: "U"}

CUSTOM_PREFIX = "custom:"


def _cadence_to_letters(cadence: str) -> str:
    """Mirror of services.streaks.required_weekdays → letter string."""
    if cadence == "weekdays":
        return "MTWRF"
    if cadence == "weekends":
        return "SU"
    if cadence.startswith(CUSTOM_PREFIX):
        letters = cadence[len(CUSTOM_PREFIX):]
        # Keep the letters that are valid, in weekday order.
        valid = set("MTWRFSU")
        picked = {c for c in letters if c in valid}
        ordered = "".join(_WEEKDAY_TO_LETTER[d] for d in sorted(
            {"M": 0, "T": 1, "W": 2, "R": 3, "F": 4, "S": 5, "U": 6}[c]
            for c in picked
        ))
        return ordered
    # "daily" and anything unknown → all 7 days
    return "MTWRFSU"


def seed_auto_arm_and_backfill(apps, schema_editor):
    Tracker = apps.get_model("habits", "Tracker")
    Entry = apps.get_model("habits", "Entry")
    ArmedDay = apps.get_model("habits", "ArmedDay")

    # Step 1: cadence → auto_arm_days for every tracker (not just active).
    for t in Tracker.objects.all():
        t.auto_arm_days = _cadence_to_letters(t.cadence or "daily")
        t.save(update_fields=["auto_arm_days"])

    # Step 2: backfill ArmedDay for every historical hit. Done in bulk per
    # tracker to keep this efficient even on a large Entry table.
    for t in Tracker.objects.all():
        hit_dates = (
            Entry.objects
            .filter(tracker=t, value__gte=t.target)
            .values_list("entry_date", flat=True)
            .distinct()
        )
        ArmedDay.objects.bulk_create(
            [
                ArmedDay(tracker=t, armed_date=d, is_auto_armed=True)
                for d in hit_dates
            ],
            ignore_conflicts=True,  # unique(tracker, armed_date)
        )


def reverse_noop(apps, schema_editor):
    # Reversing only drops ArmedDay rows and clears auto_arm_days — the
    # schema-level reverse is handled by the previous migration. We just
    # need to nullify the data side.
    ArmedDay = apps.get_model("habits", "ArmedDay")
    Tracker = apps.get_model("habits", "Tracker")
    ArmedDay.objects.all().delete()
    Tracker.objects.update(auto_arm_days="")


class Migration(migrations.Migration):

    dependencies = [
        ("habits", "0007_tracker_auto_arm_days_armedday"),
    ]

    operations = [
        migrations.RunPython(seed_auto_arm_and_backfill, reverse_noop),
    ]
