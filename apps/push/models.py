from django.conf import settings
from django.db import models


class PushSubscription(models.Model):
    """
    One Web Push endpoint, scoped to a user. The browser produces these via
    `pushManager.subscribe({userVisibleOnly: true, applicationServerKey: VAPID_PUBLIC_KEY})`;
    we POST them to `/push/subscribe/` and store them here.

    A user may have multiple subscriptions (one per device + browser). Dead
    endpoints (404/410 from the push service) are deleted automatically by
    `apps.push.services.send_push`.
    """
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="push_subscriptions",
    )
    endpoint = models.URLField(max_length=500)
    p256dh = models.CharField(max_length=128)
    auth = models.CharField(max_length=64)
    user_agent = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "push_subscription"
        ordering = ("-created_at",)
        constraints = [
            models.UniqueConstraint(
                fields=("user", "endpoint"),
                name="push_sub_unique_user_endpoint",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.user.email} · {self.endpoint[:48]}"
