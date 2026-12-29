"""
Phase Q — the Learn registry lives here, separate from the views that
render it, so both the Learn app and the Habits focus view can read the
same metadata (title, number, hook) without one importing the other.

Adding a lesson: append a dict below, drop a template at
`templates/learn/lessons/<slug>.html`, and the index page picks it up.
"""
from __future__ import annotations

from typing import Iterable


LESSONS = [
    {
        "slug": "small-habits",
        "number": 1,
        "title": "Why small habits beat big goals",
        "hook": "Identity first, outcomes second.",
        "read_minutes": 3,
    },
    {
        "slug": "make-it-obvious",
        "number": 2,
        "title": "Make it obvious",
        "hook": "Your environment is doing more work than your willpower.",
        "read_minutes": 3,
    },
    {
        "slug": "make-it-easy",
        "number": 3,
        "title": "Make it easy",
        "hook": "The 2-minute rule: start too small to fail.",
        "read_minutes": 3,
    },
    {
        "slug": "make-it-attractive",
        "number": 4,
        "title": "Make it attractive",
        "hook": "Pair the thing you should do with something you already want.",
        "read_minutes": 3,
    },
    {
        "slug": "make-it-satisfying",
        "number": 5,
        "title": "Make it satisfying",
        "hook": "Why streaks work — and when they stop working.",
        "read_minutes": 3,
    },
    {
        "slug": "habit-stacking",
        "number": 6,
        "title": "Habit stacking",
        "hook": "After I do X, then I'll do Y. The glue that holds routines together.",
        "read_minutes": 3,
    },
    {
        "slug": "breaking-bad-habits",
        "number": 7,
        "title": "Breaking a bad habit",
        "hook": "Invert the four laws. Make the bad habit invisible, hard, and boring.",
        "read_minutes": 3,
    },
    {
        "slug": "never-miss-twice",
        "number": 8,
        "title": "Never miss twice",
        "hook": "Missing once is noise. Missing twice is a new habit.",
        "read_minutes": 2,
    },
]

_LESSONS_BY_SLUG = {lesson["slug"]: lesson for lesson in LESSONS}

# Phase Q — lesson 7 (breaking-bad-habits) is the oddball: its "apply"
# creates a new habit instead of editing an existing one, so it's not in
# the per-lesson apply flow. Deferred to Q.2.
APPLY_LESSON_SLUGS = frozenset(
    slug for slug in _LESSONS_BY_SLUG if slug != "breaking-bad-habits"
)


def get_lesson(slug: str) -> dict | None:
    return _LESSONS_BY_SLUG.get(slug)


def neighbors(slug: str) -> tuple[dict | None, dict | None]:
    """(prev_lesson, next_lesson) for the given slug, or (None, None) if unknown."""
    lesson = _LESSONS_BY_SLUG.get(slug)
    if lesson is None:
        return None, None
    pos = LESSONS.index(lesson)
    prev_lesson = LESSONS[pos - 1] if pos > 0 else None
    next_lesson = LESSONS[pos + 1] if pos < len(LESSONS) - 1 else None
    return prev_lesson, next_lesson


def has_apply_block(slug: str) -> bool:
    return slug in APPLY_LESSON_SLUGS
