"""
Signed-token helpers for email verification. No DB storage needed — the token
itself encodes the user_id and a timestamp, signed by SECRET_KEY. If an
attacker tampers with it, the signature check fails.
"""
from django.conf import settings
from django.core.signing import TimestampSigner, BadSignature, SignatureExpired

_SALT = "accounts.email-verify"


def make_email_verify_token(user) -> str:
    """Produce a signed token identifying this user, good for N seconds."""
    signer = TimestampSigner(salt=_SALT)
    return signer.sign(str(user.pk))


def read_email_verify_token(token: str) -> int | None:
    """Return the user_id this token refers to, or None if invalid/expired."""
    signer = TimestampSigner(salt=_SALT)
    try:
        payload = signer.unsign(token, max_age=settings.EMAIL_VERIFICATION_MAX_AGE)
    except SignatureExpired:
        return None
    except BadSignature:
        return None
    try:
        return int(payload)
    except (TypeError, ValueError):
        return None
