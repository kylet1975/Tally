from django.apps import AppConfig


class AccountsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.accounts"
    label = "accounts"

    def ready(self):
        # Connect the post_save signal that creates a Profile for each new User.
        from . import signals  # noqa: F401
