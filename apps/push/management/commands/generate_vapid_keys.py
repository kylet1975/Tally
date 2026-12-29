"""
One-shot generator for a VAPID keypair. Run once per environment, paste the
two lines it prints into `.env` (local) or Railway env vars (prod).

Keys are *not* written to disk by this command — just printed — so there's
no risk of accidentally committing them.
"""
import base64

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Generate a VAPID keypair for Web Push. Prints two env var lines."

    def handle(self, *args, **options):
        private_key = ec.generate_private_key(ec.SECP256R1())
        public_key = private_key.public_key()

        private_bytes = private_key.private_numbers().private_value.to_bytes(32, "big")
        private_b64 = base64.urlsafe_b64encode(private_bytes).rstrip(b"=").decode()

        public_bytes = public_key.public_bytes(
            encoding=serialization.Encoding.X962,
            format=serialization.PublicFormat.UncompressedPoint,
        )
        public_b64 = base64.urlsafe_b64encode(public_bytes).rstrip(b"=").decode()

        self.stdout.write(self.style.SUCCESS(
            "Add these two lines to your .env (and Railway env vars in prod):\n"
        ))
        self.stdout.write(f"VAPID_PUBLIC_KEY={public_b64}")
        self.stdout.write(f"VAPID_PRIVATE_KEY={private_b64}")
        self.stdout.write(self.style.WARNING(
            "\nThe public key is safe to ship to the browser. The private key "
            "stays server-only — never commit it."
        ))
