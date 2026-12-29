"""
Fernet-based encryption for calendar OAuth tokens at rest.

Why a separate wrapper: callers shouldn't think about Fernet, byte strings,
or the env var name — just `encrypt("some token")` and `decrypt(stored_bytes)`.
Key rotation (if we ever need it) also centralizes here.
"""
from __future__ import annotations

from django.conf import settings


class CalendarCryptoDisabled(Exception):
    """CALENDAR_ENCRYPTION_KEY isn't set — can't encrypt or decrypt."""


def _fernet():
    """Build a Fernet instance from the env-provided key. Lazy so modules
    that only ever touch the Apple-ICS code path still import cleanly."""
    key = (settings.CALENDAR_ENCRYPTION_KEY or "").strip()
    if not key:
        raise CalendarCryptoDisabled(
            "CALENDAR_ENCRYPTION_KEY is not set. Run `python manage.py "
            "generate_calendar_key` and paste the value into your .env."
        )
    from cryptography.fernet import Fernet
    return Fernet(key.encode() if isinstance(key, str) else key)


def encrypt(plaintext: str) -> bytes:
    if plaintext is None:
        return b""
    return _fernet().encrypt(plaintext.encode("utf-8"))


def decrypt(ciphertext: bytes) -> str:
    if not ciphertext:
        return ""
    return _fernet().decrypt(ciphertext).decode("utf-8")
