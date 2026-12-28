import hashlib
import ipaddress
import os
import ssl
import subprocess
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Buat CA/server TLS lokal untuk satu IP LAN. Tidak membuka port atau mengubah trust OS."

    def add_arguments(self, parser):
        parser.add_argument("--ip", required=True)

    def handle(self, *args, **options):
        try:
            address = ipaddress.ip_address(options["ip"])
            if not address.is_private or address.is_unspecified or address.is_multicast or address.is_link_local:
                raise ValueError
        except ValueError:
            raise CommandError("Gunakan satu IP LAN privat atau loopback, bukan domain/URL/IP publik.") from None
        root = settings.BASE_DIR / ".local-tls"
        if root.exists():
            raise CommandError(".local-tls sudah ada. Jangan timpa CA/key; simpan backup dan periksa setup lama.")
        root.mkdir(mode=0o700)
        ca_key, ca_cert, key, cert = [root / name for name in ("ca.key", "ca.crt", "server.key", "server.crt")]
        config = root / "server.ext"
        config.write_text(f"subjectAltName=IP:{address}\nkeyUsage=digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\nbasicConstraints=CA:FALSE\n")
        commands = [
            ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "30", "-keyout", str(ca_key), "-out", str(ca_cert), "-subj", "/CN=QRIS local test CA", "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign,cRLSign"],
            ["openssl", "req", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out", str(root / "server.csr"), "-subj", "/CN=QRIS local test server"],
            ["openssl", "x509", "-req", "-in", str(root / "server.csr"), "-CA", str(ca_cert), "-CAkey", str(ca_key), "-CAcreateserial", "-out", str(cert), "-days", "30", "-sha256", "-extfile", str(config)],
        ]
        try:
            for command in commands:
                subprocess.run(command, check=True, capture_output=True, timeout=30)
            for file in root.iterdir():
                file.chmod(0o600)
            fingerprint = hashlib.sha256(ssl.PEM_cert_to_DER_cert(ca_cert.read_text())).hexdigest()
        except (OSError, subprocess.SubprocessError):
            raise CommandError("Pembuatan sertifikat gagal. Periksa openssl dan folder .local-tls; tidak ada port dibuka.") from None
        self.stdout.write(f"Sertifikat uji 30 hari untuk {address}.\nSalin HANYA .local-tls/ca.crt ke HP.\nSHA-256 CA: {fingerprint}\nJangan bagikan file .key, secret, atau seluruh folder.")
