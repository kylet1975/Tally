from django.db import models


class TrackerManager(models.Manager):
    """
    The single entry point for querying trackers from app code. Every call
    site passes a user, so there's no way to accidentally pull another
    user's rows. The cross-user authz test asserts this at integration time.

    Admin (`ModelAdmin.get_queryset`) and management commands are allowed to
    bypass this — they use the default `all()` manager, which is why nothing
    else should.
    """

    def for_user(self, user):
        """Every tracker the user owns, active or archived."""
        return self.filter(user=user)

    def active_for_user(self, user):
        """Non-archived trackers only — the list shown on Today."""
        return self.filter(user=user, archived_at__isnull=True)
