import warnings
from pathlib import Path
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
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
