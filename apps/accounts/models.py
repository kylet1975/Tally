from datetime import time

from django.contrib.auth.models import AbstractUser
from django.db import models

from .managers import UserManager

# Every account runs on Eastern time (EST/EDT); there is no per-user detection.
APP_TIMEZONE = "America/New_York"


class User(AbstractUser):
    """
    Custom user with email as the login identifier. We keep `username` from
    AbstractUser (nullable) because Django's admin and some third-party pieces
    still look for it; it isn't shown or used anywhere user-facing.
    """
    username = models.CharField(max_length=150, blank=True, null=True)
    email = models.EmailField(unique=True)

    # Email verification is tracked here; a non-null value means verified.
    # The verification link itself is a signed token (no DB storage needed).
    email_verified_at = models.DateTimeField(null=True, blank=True)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []  # email is already required by USERNAME_FIELD

    objects = UserManager()

    class Meta:
        db_table = "accounts_user"
        verbose_name = "user"
        verbose_name_plural = "users"

    def __str__(self):
        return self.email

    @property
    def is_email_verified(self) -> bool:
        return self.email_verified_at is not None


class Profile(models.Model):
    """
    Per-user settings and preferences. Separated from `User` so Django's auth
    tables stay strictly about auth; app-level state lives here.

    `preferences` is JSON so we can add v2 agent-controlled settings without
    migrating the schema every time.
    """
    user = models.OneToOneField(
        User, on_delete=models.CASCADE, primary_key=True, related_name="profile"
    )
    display_name = models.CharField(max_length=120, blank=True)
    timezone = models.CharField(max_length=64, default=APP_TIMEZONE)
    preferences = models.JSONField(default=dict, blank=True)
    # Phase R.1 — local time at which the "pick today's habits" push fires.
    # Editable in Settings → Notifications after Phase R.2 lands; until then
    # the default stands and no push is sent (Phase R.3 wires the cron).
    morning_push_time = models.TimeField(default=time(9, 0))
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "accounts_profile"

    def __str__(self):
        return self.display_name or self.user.email
