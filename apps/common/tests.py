"""
Settings-security tests, written from the finding in issue #48 rather than
from the code.

The criterion: production must never sign anything with the development
SECRET_KEY that base.py falls back to, because that value is committed to
this repo. Anything signed with it — sessions, password-reset links,
email-verification links, the public ICS feed token — is forgeable by
anyone who can read the source. `manage.py check --deploy` only warns
about this, so a misconfigured deploy would otherwise come up and run.
"""
import importlib
import os
import sys
from unittest import mock

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

DEV_FALLBACK_KEY = "dev-insecure-override-in-env"


def _reload_prod_settings():
    """
    Import config.settings.prod fresh, so module-level env reads re-run.

    `base` must be evicted too. prod does `from .base import *`, and if base
    is still cached in sys.modules its SECRET_KEY was computed under the
    *previous* environment — which makes these tests pass no matter what
    prod does. Dropping only prod produced exactly that false green.
    """
    sys.modules.pop("config.settings.prod", None)
    sys.modules.pop("config.settings.base", None)
    return importlib.import_module("config.settings.prod")


class ProdSecretKeyRequired(SimpleTestCase):
    def tearDown(self):
        # Don't leave a half-configured module behind for other tests.
        sys.modules.pop("config.settings.prod", None)
        sys.modules.pop("config.settings.base", None)

    def test_prod_refuses_to_boot_without_a_secret_key(self):
        """
        Missing SECRET_KEY must fail loudly at import, not fall back.

        DATABASE_URL is supplied deliberately. Without it, prod's `env.db()`
        raises ImproperlyConfigured too, and a bare assertRaises then passes
        for the wrong reason even when SECRET_KEY is unguarded — so the
        message is asserted, not just the exception type.
        """
        with mock.patch.dict(os.environ):
            os.environ.pop("SECRET_KEY", None)
            os.environ["DATABASE_URL"] = "sqlite:///test-only.db"
            with self.assertRaises(ImproperlyConfigured) as ctx:
                _reload_prod_settings()
            self.assertIn("SECRET_KEY", str(ctx.exception))

    def test_prod_never_uses_the_committed_dev_fallback(self):
        """Even when base.py offers the fallback, prod must not serve it."""
        with mock.patch.dict(os.environ):
            os.environ.pop("SECRET_KEY", None)
            os.environ["DATABASE_URL"] = "sqlite:///test-only.db"
            try:
                prod = _reload_prod_settings()
            except ImproperlyConfigured:
                return  # refusing to boot is the stronger outcome
            self.assertNotEqual(prod.SECRET_KEY, DEV_FALLBACK_KEY)

    def test_prod_accepts_a_real_secret_key(self):
        """Control: a supplied key loads, so the test above isn't vacuous."""
        real = "k" * 60
        with mock.patch.dict(os.environ):
            os.environ["SECRET_KEY"] = real
            os.environ["DATABASE_URL"] = "sqlite:///test-only.db"
            prod = _reload_prod_settings()
            self.assertEqual(prod.SECRET_KEY, real)
            self.assertFalse(prod.DEBUG)


class ClientIpTests(SimpleTestCase):
    """Rate limiting behind Railway's proxy keys on the real visitor IP."""

    def _ip(self, **meta):
        from django.test import RequestFactory
        from apps.common.client_ip import client_ip
        return client_ip(RequestFactory().get("/", REMOTE_ADDR="10.0.0.1", **meta))

    def test_uses_proxy_written_entry(self):
        self.assertEqual(self._ip(HTTP_X_FORWARDED_FOR="203.0.113.7"), "203.0.113.7")

    def test_ignores_client_forged_entries(self):
        self.assertEqual(
            self._ip(HTTP_X_FORWARDED_FOR="1.2.3.4, 203.0.113.7"), "203.0.113.7"
        )

    def test_falls_back_to_remote_addr(self):
        self.assertEqual(self._ip(), "10.0.0.1")
        self.assertEqual(self._ip(HTTP_X_FORWARDED_FOR="not-an-ip"), "10.0.0.1")
