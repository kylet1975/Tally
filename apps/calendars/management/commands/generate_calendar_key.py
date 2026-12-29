"""
One-shot generator for the Fernet key used to encrypt calendar OAuth tokens
at rest. Prints to stdout — never to disk — so there's no risk of a committed
key. Paste into .env locally and Railway env vars in prod.

Rotation: generating a new key makes every stored token undecryptable, so
rotation requires re-connecting each provider. Flag that explicitly when
the rotation runbook gets written.
"""
from cryptography.fernet import Fernet
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Generate a Fernet key for CALENDAR_ENCRYPTION_KEY."

    def handle(self, *args, **options):
        key = Fernet.generate_key().decode()
        self.stdout.write(self.style.SUCCESS(
            "Add this line to your .env (and Railway env vars in prod):\n"
        ))
        self.stdout.write(f"CALENDAR_ENCRYPTION_KEY={key}")
        self.stdout.write(self.style.WARNING(
            "\nStays server-only — never commit it. Rotating it makes every "
            "already-stored calendar token undecryptable; users would have "
            "to reconnect every provider."
        ))
