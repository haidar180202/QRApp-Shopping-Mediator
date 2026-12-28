from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings

from .management.commands.run_listener_https import ingress_only


class LocalListenerTests(SimpleTestCase):
    def test_ingress_port_does_not_serve_admin_login_or_qris(self):
        called = []
        def app(environ, start_response):
            called.append(environ["PATH_INFO"])
            start_response("401 Unauthorized", [])
            return [b"auth required"]
        for path in ["/", "/admin/", "/login/", "/notifications/", "/history/", "/qris/1/image/"]:
            responses = []
            self.assertEqual(ingress_only(app)({"PATH_INFO": path}, lambda status, headers: responses.append(status)), [b"Not found"])
            self.assertEqual(responses, ["404 Not Found"])
        self.assertEqual(called, [])
        ingress_only(app)({"PATH_INFO": "/api/v1/ingest/notifications"}, lambda *args: None)
        self.assertEqual(called, ["/api/v1/ingest/notifications"])

    def test_tls_command_rejects_unsafe_bind_and_wildcard_allowed_hosts(self):
        with self.assertRaises(CommandError):
            call_command("run_listener_https", bind="8.8.8.8", cert="missing", key="missing", stdout=StringIO())
        with override_settings(ALLOWED_HOSTS=["*"]), self.assertRaises(CommandError):
            call_command("run_listener_https", cert="missing", key="missing", stdout=StringIO())

    def test_certificate_setup_rejects_url_and_does_not_overwrite(self):
        with self.assertRaises(CommandError):
            call_command("init_listener_tls", ip="https://example.invalid", stdout=StringIO())
        with TemporaryDirectory() as folder, override_settings(BASE_DIR=Path(folder)):
            (Path(folder) / ".local-tls").mkdir()
            with patch("subprocess.run") as run, self.assertRaises(CommandError):
                call_command("init_listener_tls", ip="127.0.0.1", stdout=StringIO())
            run.assert_not_called()
