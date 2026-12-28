import time

from django.core.exceptions import ImproperlyConfigured
from django.core.management.base import BaseCommand, CommandError
from django.db import OperationalError

from portal.whatsapp import dispatch_once


class Command(BaseCommand):
    help = "Proses outbox; default MOCK tanpa koneksi WA. Satu worker untuk percobaan SQLite."

    def add_arguments(self, parser):
        parser.add_argument("--live", action="store_true", help="Kirim TES ke grup WAHA yang dikonfigurasi.")
        parser.add_argument("--confirm-test-group", action="store_true", help="Konfirmasi izin grup tes.")
        parser.add_argument("--loop", action="store_true", help="Tetap hidup, periksa antrean tiap 5 detik.")

    def handle(self, *args, **options):
        if options["live"] and not options["confirm_test_group"]:
            raise CommandError("Mode live wajib --confirm-test-group; pastikan grup tes sudah berizin.")
        self.stdout.write("Mode LIVE TES" if options["live"] else "Mode MOCK: tidak ada pesan WhatsApp dikirim.")
        try:
            while True:
                try:
                    result = dispatch_once(live=options["live"])
                except OperationalError:
                    if not options["loop"]:
                        raise CommandError("Database sibuk. Ulangi; gunakan hanya satu worker.") from None
                    result = None
                self.stdout.write(f"Hasil: {result or 'antrean kosong / menunggu jadwal'}.")
                if not options["loop"]:
                    break
                time.sleep(5)
        except ImproperlyConfigured:
            raise CommandError("Konfigurasi WAHA belum valid; periksa environment lokal, jangan bagikan secret.") from None
        except KeyboardInterrupt:
            self.stdout.write("Worker berhenti. Klaim terputus akan masuk UNKNOWN, bukan otomatis dikirim ulang.")
