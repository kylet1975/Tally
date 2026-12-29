"""
WSGI entry point. Used by gunicorn as a fallback; the ASGI entry point in
asgi.py is what we actually serve in prod.
"""
import os
from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")
application = get_wsgi_application()
