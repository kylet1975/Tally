"""
Production settings for Railway. All secrets come from env vars; nothing
sensitive is in this file.
"""
import environ
from .base import *  # noqa: F401,F403

env = environ.Env()

# Deliberately no default. base.py falls back to a development key so local
# work needs no .env, but that value is committed to this repo — anything it
# signs (sessions, password-reset links, email-verification links, the public
# ICS feed token) is forgeable by anyone who can read the source. Requiring it
# here means a misconfigured deploy fails loudly at boot instead of coming up
# and quietly signing with a public key. `check --deploy` only warns.
SECRET_KEY = env("SECRET_KEY")

DEBUG = False
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=[".up.railway.app"])
# Leading-dot hosts (".up.railway.app") are Django's subdomain wildcard; CSRF
# origins need the "*." form instead.
CSRF_TRUSTED_ORIGINS = [
    f"https://*{h}" if h.startswith(".") else f"https://{h}"
    for h in ALLOWED_HOSTS
    if not h.startswith("*")
]
if any(h.startswith("*.") for h in ALLOWED_HOSTS):
    CSRF_TRUSTED_ORIGINS.append("https://*.up.railway.app")
# Railway's deploy health check sends this Host header. Added after the env
# value so it applies when ALLOWED_HOSTS is set, and after the CSRF origins
# because it never submits forms.
ALLOWED_HOSTS.append("healthcheck.railway.app")

# Railway's deploy health probe requests /health/ with this Host header.
# Added after the CSRF list is built; the probe never submits forms.
ALLOWED_HOSTS.append("healthcheck.railway.app")

# Database — Railway auto-injects DATABASE_URL
DATABASES = {"default": env.db("DATABASE_URL")}
DATABASES["default"]["CONN_MAX_AGE"] = 600

# Database-backed cache. One extra table (`cache_table`) created by
# `python manage.py createcachetable`. No Redis to run.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "cache_table",
    }
}

# Email — swap to a real provider (Resend / Postmark / Mailgun) before launch.
EMAIL_BACKEND = env("EMAIL_BACKEND", default="django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = env("EMAIL_HOST", default="")
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=True)
# Fail fast instead of hanging a worker if the mail server is unreachable.
EMAIL_TIMEOUT = env.int("EMAIL_TIMEOUT", default=10)

# HTTPS email API via django-anymail (SMTP is blocked on Railway's non-Pro
# plans). Set EMAIL_BACKEND=anymail.backends.brevo.EmailBackend and
# BREVO_API_KEY; other anymail providers work with their own *_API_KEY vars.
INSTALLED_APPS = [*INSTALLED_APPS, "anymail"]
ANYMAIL = {
    "BREVO_API_KEY": env("BREVO_API_KEY", default=""),
    "RESEND_API_KEY": env("RESEND_API_KEY", default=""),
    "POSTMARK_SERVER_TOKEN": env("POSTMARK_SERVER_TOKEN", default=""),
}
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="Tally <no-reply@tally.local>")

# Security headers
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = True
# The health check needs a 200, not a redirect to HTTPS.
SECURE_REDIRECT_EXEMPT = [r"^health/$"]
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = 31_536_000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

# Send unhandled-exception tracebacks (django.request) to stdout so they show
# up in Railway deploy logs. Django's default only mails admins when DEBUG=False.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {
        "django.request": {"handlers": ["console"], "level": "ERROR", "propagate": False},
    },
}
