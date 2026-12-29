"""
Upsert the preset habit templates. Idempotent: running this twice doesn't
create duplicates, and running it after you've edited copy in the admin
leaves your edits alone — pass `--force` to overwrite from the seed values.

Called from the Railway release command so a fresh deploy always has the
library populated.

Each template has a *suggested* target (e.g. "Read 10 pages"). The user can
change the target in the habit form (Phase D) when they create their own
tracker from a template — the template values are starting points, not caps.
"""
from django.core.management.base import BaseCommand

from apps.habits.models import HabitTemplate

SEED = [
    # ---------- Career ----------
    {
        "slug": "apply-internships",
        "name": "Apply to internships",
        "description": "Pick a daily target and send that many applications.",
        "default_unit": "applications",
        "default_target": 3,
        "default_cadence": "daily",
        "icon": "💼",
        "category": "Career",
        "sort_order": 1,
    },

    # ---------- Health ----------
    {
        "slug": "water",
        "name": "Drink water",
        "description": "8 cups a day. Count after each one.",
        "default_unit": "cups",
        "default_target": 8,
        "default_cadence": "daily",
        "icon": "💧",
        "category": "Health",
        "sort_order": 10,
    },
    {
        "slug": "workout",
        "name": "Workout",
        "description": "Did you work out today? One tap says yes.",
        "default_unit": "session",
        "default_target": 1,
        "default_cadence": "daily",
        "icon": "🏋️",
        "category": "Health",
        "sort_order": 20,
    },
    {
        "slug": "outside",
        "name": "Get outside",
        "description": "10 minutes of daylight. Walk, sit, breathe.",
        "default_unit": "minutes",
        "default_target": 10,
        "default_cadence": "daily",
        "icon": "☀️",
        "category": "Health",
        "sort_order": 30,
    },
    {
        "slug": "stretch",
        "name": "Stretch",
        "description": "5 minutes anywhere. Floor, desk, bed.",
        "default_unit": "minutes",
        "default_target": 5,
        "default_cadence": "daily",
        "icon": "🧎",
        "category": "Health",
        "sort_order": 40,
    },
    {
        "slug": "sleep-by",
        "name": "Sleep by 11pm",
        "description": "Lights out by your target time. Tap when you do.",
        "default_unit": "night",
        "default_target": 1,
        "default_cadence": "daily",
        "icon": "🌙",
        "category": "Health",
        "sort_order": 50,
    },
    {
        "slug": "medication",
        "name": "Take medication",
        "description": "Daily meds, as prescribed. One tap confirms the dose.",
        "default_unit": "dose",
        "default_target": 1,
        "default_cadence": "daily",
        "icon": "💊",
        "category": "Health",
        "sort_order": 55,
    },

    # ---------- Focus ----------
    {
        "slug": "read",
        "name": "Read 10 pages",
        "description": "Keep a book going. Pages, not minutes.",
        "default_unit": "pages",
        "default_target": 10,
        "default_cadence": "daily",
        "icon": "📖",
        "category": "Focus",
        "sort_order": 60,
    },

    # ---------- Learning ----------
    {
        "slug": "study",
        "name": "Study",
        "description": "30 minutes of focused study. Phone face-down.",
        "default_unit": "minutes",
        "default_target": 30,
        "default_cadence": "daily",
        "icon": "🎓",
        "category": "Learning",
        "sort_order": 70,
    },
    {
        "slug": "learn",
        "name": "Learn something new",
        "description": "One thing a day. A word, a fact, a how-to.",
        "default_unit": "thing",
        "default_target": 1,
        "default_cadence": "daily",
        "icon": "💡",
        "category": "Learning",
        "sort_order": 80,
    },
    {
        "slug": "practice",
        "name": "Practice",
        "description": "An instrument, a language, a sport — the thing you want to get good at.",
        "default_unit": "minutes",
        "default_target": 15,
        "default_cadence": "daily",
        "icon": "🎸",
        "category": "Learning",
        "sort_order": 90,
    },

    # ---------- Mind ----------
    {
        "slug": "meditate",
        "name": "Meditate 5 minutes",
        "description": "Short, daily, before 9am.",
        "default_unit": "minutes",
        "default_target": 5,
        "default_cadence": "daily",
        "icon": "🧘",
        "category": "Mind",
        "sort_order": 100,
    },
    {
        "slug": "gratitude",
        "name": "Gratitude",
        "description": "Three things you're thankful for. Can be tiny.",
        "default_unit": "things",
        "default_target": 3,
        "default_cadence": "daily",
        "icon": "🙏",
        "category": "Mind",
        "sort_order": 110,
    },
    {
        "slug": "journal",
        "name": "Journal one line",
        "description": "A single sentence counts.",
        "default_unit": "line",
        "default_target": 1,
        "default_cadence": "daily",
        "icon": "✍️",
        "category": "Mind",
        "sort_order": 120,
    },
]

# Slugs we've retired. The command deletes rows with these slugs so an old
# dev DB that already ran the earlier seed doesn't carry stale entries.
RETIRED_SLUGS = ["move"]


class Command(BaseCommand):
    help = "Upsert the preset habit templates. Idempotent."

    def add_arguments(self, parser):
        parser.add_argument(
            "--force",
            action="store_true",
            help="Overwrite existing templates with seed values (clobbers admin edits).",
        )

    def handle(self, *args, force=False, **options):
        created, updated, kept = 0, 0, 0
        for row in SEED:
            slug = row["slug"]
            existing = HabitTemplate.objects.filter(slug=slug).first()
            if existing is None:
                HabitTemplate.objects.create(**row)
                created += 1
                continue
            if force:
                for field, value in row.items():
                    setattr(existing, field, value)
                existing.save()
                updated += 1
            else:
                kept += 1

        retired_deleted, _ = HabitTemplate.objects.filter(slug__in=RETIRED_SLUGS).delete()

        self.stdout.write(self.style.SUCCESS(
            f"seed_templates: {created} created, {updated} overwritten, "
            f"{kept} kept-as-is, {retired_deleted} retired. "
            f"(use --force to overwrite admin edits)"
        ))
