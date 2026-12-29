"""
Local development settings. Loads .env if present, falls back to SQLite if no
DATABASE_URL is set so you can boot the app without installing Postgres first.
"""
import environ
from .base import *  # noqa: F401,F403
from .base import BASE_DIR, STORAGES

env = environ.Env()
# Load .env from the project root for local work
environ.Env.read_env(BASE_DIR / ".env")

DEBUG = True
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "0.0.0.0"]

# Database: use Postgres if DATABASE_URL is set, else SQLite
if env("DATABASE_URL", default=None):
    DATABASES = {"default": env.db("DATABASE_URL", conn_max_age=600)}
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

# Don't use the hashed manifest storage locally — it breaks when static files
# haven't been collected yet, which is normal in dev.
STORAGES["staticfiles"] = {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"}

# Local-memory cache (used by django-ratelimit).
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "tally-dev",
    }
}

# Email verification + password reset links print to the terminal in dev
# so you can grab the link without setting up SMTP.
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
