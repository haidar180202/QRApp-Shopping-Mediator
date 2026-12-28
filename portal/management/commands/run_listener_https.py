import ipaddress
import ssl
from pathlib import Path
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.core.wsgi import get_wsgi_application
from django.db import close_old_connections


INGEST_PATH = "/api/v1/ingest/notifications"


def ingress_only(application):
    def handle(environ, start_response):
        if environ.get("PATH_INFO") != INGEST_PATH:
            start_response("404 Not Found", [("Content-Type", "text/plain"), ("Cache-Control", "no-store")])
            return [b"Not found"]
        return application(environ, start_response)
    return handle


class TLSHandler(WSGIRequestHandler):
    def get_environ(self):
        environ = super().get_environ()
        environ["HTTPS"] = "on"
        environ["wsgi.url_scheme"] = "https"
        return environ

    def handle(self):
        try:
            super().handle()
        finally:
            close_old_connections()

    def log_message(self, format, *args):
        pass  # Do not log headers, query strings, or notification payloads.


class LocalServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True
    allow_reuse_address = True

    def get_request(self):
        client, address = super().get_request()
        client.settimeout(15)
        try:
            return self.tls_context.wrap_socket(client, server_side=True), address
        except Exception:
            client.close()
            raise


class Command(BaseCommand):
    help = "Server HTTPS uji LAN, ingress saja. Bukan server production; admin tetap localhost."

    def add_arguments(self, parser):
        parser.add_argument("--bind", default="127.0.0.1")
        parser.add_argument("--port", type=int, default=8443)
        parser.add_argument("--cert", required=True)
        parser.add_argument("--key", required=True)

    def handle(self, *args, **options):
        try:
            address = ipaddress.ip_address(options["bind"])
            if not (address.is_private or address.is_loopback or address.is_unspecified):
                raise ValueError
            if not 1024 <= options["port"] <= 65535:
                raise ValueError
            if not settings.ALLOWED_HOSTS or "*" in settings.ALLOWED_HOSTS:
                raise ValueError
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(str(Path(options["cert"])), str(Path(options["key"])))
        except (ValueError, OSError, ssl.SSLError):
            raise CommandError("Bind/port/cert/key tidak valid; gunakan IP lokal, allowed host eksplisit, dan sertifikat SAN yang sesuai.") from None
        server = make_server(options["bind"], options["port"], ingress_only(get_wsgi_application()),
                             server_class=LocalServer, handler_class=TLSHandler)
        server.tls_context = context
        self.stdout.write("HTTPS ingress uji aktif. Firewall harus privat; admin/web tidak dilayani pada port ini. Ctrl+C untuk berhenti.")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            self.stdout.write("HTTPS ingress berhenti.")
        finally:
            server.server_close()
