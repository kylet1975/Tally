"""
Dev convenience: fire one push to every subscription of a given user.
`python manage.py send_test_push --email you@example.com`
"""
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from apps.push.services import PushDisabled, send_to_user

User = get_user_model()


class Command(BaseCommand):
    help = "Send a test push to every subscription of a user. Dev only."

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True)
        parser.add_argument("--title", default="Test push from Tally")
        parser.add_argument("--body", default="If you see this, your setup works.")

    def handle(self, *args, email, title, body, **options):
        try:
            user = User.objects.get(email__iexact=email)
        except User.DoesNotExist as exc:
            raise CommandError(f"No user with email {email}") from exc

        try:
            sent = send_to_user(user, {"title": title, "body": body, "url": "/today/"})
        except PushDisabled as exc:
            raise CommandError(str(exc))

        self.stdout.write(self.style.SUCCESS(
            f"Sent {sent} / {user.push_subscriptions.count()} test push(es) to {email}."
        ))
