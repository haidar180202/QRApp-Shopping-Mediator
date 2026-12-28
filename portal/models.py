import warnings
from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models
from django.utils import timezone
from PIL import Image, UnidentifiedImageError


MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_IMAGE_PIXELS = 20_000_000
IMAGE_FORMATS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG"}


def validate_qris_image(upload):
    if upload.size > MAX_IMAGE_BYTES:
        raise ValidationError("Ukuran gambar maksimal 5 MB.")
    expected_format = IMAGE_FORMATS.get(Path(upload.name).suffix.lower())
    if expected_format is None:
        raise ValidationError("Gunakan gambar PNG atau JPEG.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            upload.seek(0)
            with Image.open(upload) as image:
                if image.format != expected_format:
                    raise ValidationError("Isi gambar harus sesuai format PNG atau JPEG.")
                if image.width * image.height > MAX_IMAGE_PIXELS:
                    raise ValidationError("Resolusi gambar maksimal 20 megapiksel.")
                if getattr(image, "is_animated", False):
                    raise ValidationError("Gunakan gambar statis, bukan animasi.")
                image.verify()
            upload.seek(0)
            with Image.open(upload) as image:
                image.load()
    except (
        OSError,
        ValueError,
        UnidentifiedImageError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ) as error:
        raise ValidationError("Gambar rusak atau bukan PNG/JPEG yang valid.") from error
    finally:
        upload.seek(0)


def qris_image_path(instance, filename):
    return f"qris/{uuid4().hex}{Path(filename).suffix.lower()}"


class QRCode(models.Model):
    merchant_name = models.CharField("Nama merchant", max_length=200)
    nmid = models.CharField("NMID", max_length=64, blank=True)
    image = models.ImageField(
        "Gambar QRIS",
        upload_to=qris_image_path,
        validators=[validate_qris_image],
        help_text="QRIS asli, PNG/JPEG, maksimal 5 MB dan 20 megapiksel.",
    )
    is_active = models.BooleanField("Aktif", default=True)
    allowed_users = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        verbose_name="User yang diberi akses",
        related_name="qr_codes",
        blank=True,
        help_text="Hanya user terpilih yang dapat melihat QRIS ini. Admin tetap dapat mengelolanya.",
    )
    created_at = models.DateTimeField("Dibuat pada", auto_now_add=True)

    class Meta:
        ordering = ("merchant_name", "pk")
        verbose_name = "QRIS"
        verbose_name_plural = "QRIS"

    def __str__(self):
        return self.merchant_name


class ListenerDevice(models.Model):
    device_id = models.CharField(
        max_length=64, unique=True,
        validators=[RegexValidator(r"\A[a-zA-Z0-9_-]{1,64}\Z")],
    )
    qr_code = models.ForeignKey(QRCode, on_delete=models.PROTECT)
    package_name = models.CharField(
        max_length=128,
        validators=[RegexValidator(r"\A[a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z0-9_]+)+\Z")],
        help_text="Package aplikasi merchant yang sudah dikonfirmasi pada HP, bukan aplikasi pembeli.",
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.device_id


class IngestNonce(models.Model):
    device = models.ForeignKey(ListenerDevice, on_delete=models.CASCADE)
    nonce = models.UUIDField()
    expires_at = models.DateTimeField(db_index=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("device", "nonce"), name="unique_device_nonce")]


class NotificationEvent(models.Model):
    class Kind(models.TextChoices):
        NEEDS_REVIEW = "NEEDS_REVIEW", "Perlu review, belum terverifikasi"
        SIMULATION = "SIMULATION", "TES, bukan pembayaran"

    device = models.ForeignKey(ListenerDevice, null=True, blank=True, on_delete=models.PROTECT)
    qr_code = models.ForeignKey(QRCode, on_delete=models.PROTECT)
    event_id = models.UUIDField(default=uuid4)
    kind = models.CharField(max_length=16, choices=Kind, default=Kind.NEEDS_REVIEW)
    package_name = models.CharField(max_length=128, blank=True)
    raw_title = models.CharField(max_length=256, blank=True)
    raw_text = models.TextField(max_length=2048, blank=True)
    payload_hash = models.CharField(max_length=64, blank=True)
    amount_idr = models.PositiveBigIntegerField(null=True, blank=True)
    posted_at = models.DateTimeField(default=timezone.now)
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-received_at",)
        constraints = [
            models.UniqueConstraint(fields=("device", "event_id"), name="unique_device_event"),
            models.CheckConstraint(
                condition=(
                    models.Q(kind="NEEDS_REVIEW", device__isnull=False, amount_idr__isnull=True)
                    | models.Q(kind="SIMULATION", device__isnull=True, amount_idr__isnull=False, amount_idr__gt=0)
                ),
                name="notification_kind_matches_source",
            ),
        ]

    def __str__(self):
        return str(self.event_id)


class WhatsAppDelivery(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Menunggu"
        SENDING = "SENDING", "Sedang dikirim"
        MOCKED = "MOCKED", "TES lokal, tidak dikirim"
        SENT = "SENT", "Diterima sender, bukan bukti pembayaran"
        FAILED = "FAILED", "Gagal"
        UNKNOWN = "UNKNOWN", "Hasil tidak pasti, periksa manual"

    event = models.OneToOneField(NotificationEvent, on_delete=models.PROTECT, related_name="delivery")
    status = models.CharField(max_length=10, choices=Status, default=Status.PENDING, db_index=True)
    attempt_count = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now)
    claimed_at = models.DateTimeField(null=True, blank=True)
    group_jid = models.CharField(max_length=128, blank=True)
    pic_jid = models.CharField(max_length=32, blank=True)
    session = models.CharField(max_length=64, blank=True)
    provider_message_id = models.CharField(max_length=512, blank=True)
    last_error = models.CharField(max_length=64, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.pk}: {self.status}"
