from django.apps import AppConfig


class CalendarsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.calendars"
    label = "calendars"

    def ready(self):
        # Connect the Tracker post_save / post_delete signals that mark the
        # user "dirty" for the debounced calendar sync.
        from . import signals  # noqa: F401
