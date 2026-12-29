"""
Idempotent superuser bootstrap. Reads ADMIN_EMAIL + ADMIN_PASSWORD env vars
and upserts that user as a verified superuser. Chained into Railway's
preDeployCommand so no SSH session is ever needed to create an admin.

- Missing env vars → warning + clean exit (so deploys don't fail when the
  env isn't set, e.g. first-ever deploy before you add the vars).
- Existing user with that email → gets promoted to superuser/staff and
  the password is re-set to the current ADMIN_PASSWORD. This also lets
  you rotate the admin password by just updating the env var and
  redeploying.
"""
import os
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone


class Command(BaseCommand):
    help = "Upsert a superuser from ADMIN_EMAIL + ADMIN_PASSWORD env vars."

    def handle(self, *args, **options):
        email = os.environ.get("ADMIN_EMAIL", "").strip().lower()
        password = os.environ.get("ADMIN_PASSWORD", "")

        if not email or not password:
            self.stdout.write(self.style.WARNING(
                "ensure_superuser: ADMIN_EMAIL or ADMIN_PASSWORD not set — skipping."
            ))
            return

        User = get_user_model()
        user, created = User.objects.get_or_create(email=email)
        user.is_staff = True
        user.is_superuser = True
        user.is_active = True
        if not user.email_verified_at:
            user.email_verified_at = timezone.now()
        user.set_password(password)
        user.save()

        verb = "Created" if created else "Updated"
        self.stdout.write(self.style.SUCCESS(
            f"ensure_superuser: {verb} superuser {email}"
        ))
