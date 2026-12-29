"""
Template filters for rendering cadence strings as human text.
Used on Today, stats, and tracker focus. Keeps the day-letter encoding
out of templates.
"""
from django import template

from apps.habits.services.streaks import (
    CUSTOM_PREFIX,
    DAILY,
    WEEKDAYS,
    WEEKENDS,
    required_weekdays,
)

register = template.Library()

_DAY_NAMES_SHORT = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


@register.filter
def cadence_label(cadence: str) -> str:
    """
    Render a cadence string as a short label.
    - daily → "Every day"
    - weekdays → "Weekdays"
    - weekends → "Weekends"
    - custom:MWF → "Mon Wed Fri"
    - unknown → "Every day" (defensive fallback)
    """
    if cadence == WEEKDAYS:
        return "Weekdays"
    if cadence == WEEKENDS:
        return "Weekends"
    if cadence and cadence.startswith(CUSTOM_PREFIX):
        picked = sorted(required_weekdays(cadence))
        return " ".join(_DAY_NAMES_SHORT[d] for d in picked)
    return "Every day"
