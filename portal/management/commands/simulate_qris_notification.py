from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from portal.models import NotificationEvent, QRCode, WhatsAppDelivery


class Command(BaseCommand):
    help = "Buat event TES fiktif dan outbox; tidak mengirim pesan."

    def add_arguments(self, parser):
        parser.add_argument("--qris-id", type=int, required=True)
        parser.add_argument("--amount", type=int, default=1000)

    def handle(self, *args, **options):
        if not 1 <= options["amount"] <= 1_000_000_000:
            raise CommandError("Nominal fiktif harus 1 sampai 1000000000 rupiah.")
        qr_code = QRCode.objects.filter(pk=options["qris_id"], is_active=True).first()
        if qr_code is None:
            raise CommandError("QRIS aktif tidak ditemukan.")
        with transaction.atomic():
            event = NotificationEvent.objects.create(
                qr_code=qr_code, kind=NotificationEvent.Kind.SIMULATION,
                amount_idr=options["amount"],
            )
            delivery = WhatsAppDelivery.objects.create(event=event)
        self.stdout.write(f"TES SIMULASI: event={event.event_id}, delivery={delivery.pk}; belum dikirim.")
