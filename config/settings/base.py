"""
Base settings shared by dev and prod. Values that differ by environment live
in dev.py / prod.py and import from here with `from .base import *`.
"""
from pathlib import Path
import environ

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env()
# Reads from the real environment first; .env is loaded by dev.py / prod.py
# where appropriate.

# ---------- Core ----------
SECRET_KEY = env("SECRET_KEY", default="dev-insecure-override-in-env")
DEBUG = False
ALLOWED_HOSTS: list[str] = []

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Local
    "apps.common",
    "apps.accounts",
    "apps.habits",
    "apps.push",
    "apps.calendars",
    "apps.learn",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # WhiteNoise serves static files in prod. Must come right after SecurityMiddleware.
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.common.context_processors.pwa_context",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# ---------- Database (overridden in dev.py / prod.py) ----------
DATABASES = {}

# ---------- Auth ----------
AUTH_USER_MODEL = "accounts.User"

# Argon2 first; PBKDF2 kept as a fallback so Django can read any hash it previously wrote.
# When a user signs in with a PBKDF2 hash, Django will transparently upgrade it to Argon2.
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
    "django.contrib.auth.hashers.ScryptPasswordHasher",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
     "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LOGIN_URL = "accounts:sign_in"
LOGIN_REDIRECT_URL = "habits:today"
LOGOUT_REDIRECT_URL = "accounts:welcome"

# How long an email verification link stays valid.
EMAIL_VERIFICATION_MAX_AGE = 60 * 60 * 24 * 3  # 3 days

# ---------- Web Push (Phase G) ----------
# Generate with `python manage.py generate_vapid_keys`; paste into .env.
# The public key is safe to ship to the browser. The private key is server-only.
VAPID_PUBLIC_KEY = env("VAPID_PUBLIC_KEY", default="")
VAPID_PRIVATE_KEY = env("VAPID_PRIVATE_KEY", default="")
VAPID_SUBJECT = env("VAPID_SUBJECT", default="mailto:no-reply@tally.local")

# Streak thresholds that fire a milestone push. Checked at write time in
# apps/habits/services/logging.py.
STREAK_MILESTONES = (7, 21, 50, 100)

# ---------- Calendar integration (Phase H) ----------
# Fernet key for encrypting OAuth tokens at rest. Generate with:
#   python manage.py generate_calendar_key
CALENDAR_ENCRYPTION_KEY = env("CALENDAR_ENCRYPTION_KEY", default="")

# OAuth client credentials. Each provider is independent — missing creds
# make that provider show "Not configured on this environment" in settings
# without breaking the rest of the app.
OUTLOOK_CLIENT_ID = env("OUTLOOK_CLIENT_ID", default="")
OUTLOOK_CLIENT_SECRET = env("OUTLOOK_CLIENT_SECRET", default="")

GOOGLE_CLIENT_ID = env("GOOGLE_CLIENT_ID", default="")
GOOGLE_CLIENT_SECRET = env("GOOGLE_CLIENT_SECRET", default="")

# How long the signed Apple-ICS subscription token is good for. Long because
# resubscribing in Apple Calendar is a user-visible action.
CALENDAR_ICS_TOKEN_MAX_AGE = 60 * 60 * 24 * 90  # 90 days

# ---------- Caches (overridden in dev.py / prod.py) ----------
CACHES = {}

# ---------- Email (overridden in dev.py / prod.py) ----------
DEFAULT_FROM_EMAIL = "Tally <no-reply@tally.local>"
EMAIL_SUBJECT_PREFIX = "[Tally] "

# ---------- i18n ----------
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

# ---------- Static files ----------
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
