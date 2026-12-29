from django.conf import settings
from django.db import models


class CalendarConnection(models.Model):
    """
    One OAuth connection (or an Apple-ICS subscription) per (user, provider,
    account_email). Tokens are stored encrypted at rest with Fernet —
    plaintext never hits the database or logs. Apple doesn't have an API, so
    its row holds no tokens; the ICS feed URL carries a signed token
    computed on demand.

    Risks and gotchas catalogued in issue #13.
    """

    OUTLOOK = "outlook"
    GOOGLE = "google"
    APPLE_ICS = "apple-ics"
    PROVIDER_CHOICES = [
        (OUTLOOK, "Outlook"),
        (GOOGLE, "Google Calendar"),
        (APPLE_ICS, "Apple (ICS)"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="calendar_connections",
    )
    provider = models.CharField(max_length=16, choices=PROVIDER_CHOICES)
    account_email = models.EmailField(blank=True)

    access_token_encrypted = models.BinaryField(null=True, blank=True)
    refresh_token_encrypted = models.BinaryField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "calendars_connection"
        ordering = ("provider", "-created_at")
        constraints = [
            models.UniqueConstraint(
                fields=("user", "provider", "account_email"),
                name="calendars_unique_user_provider_email",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.user.email} · {self.get_provider_display()}"


class CalendarEventRef(models.Model):
    """
    Links one of the user's Tally trackers to an event in one of their
    connected calendars. We need the provider's own event ID so updates and
    deletes target the right row — Graph/Google issue their own IDs on
    create and we persist them here.

    Apple-ICS doesn't use these — the ICS feed is regenerated wholesale
    from current Tracker state on every subscriber poll.
    """
    tracker = models.ForeignKey(
        "habits.Tracker",
        on_delete=models.CASCADE,
        related_name="calendar_events",
    )
    connection = models.ForeignKey(
        CalendarConnection,
        on_delete=models.CASCADE,
        related_name="events",
    )
    provider_event_id = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "calendars_event_ref"
        constraints = [
            models.UniqueConstraint(
                fields=("tracker", "connection"),
                name="calendars_unique_tracker_connection",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.tracker.name} → {self.connection.get_provider_display()} ({self.provider_event_id[:12]})"
