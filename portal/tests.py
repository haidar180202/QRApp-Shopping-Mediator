from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from PIL import Image

from .admin import QRCodeAdminForm
from .models import MAX_IMAGE_BYTES, QRCode


User = get_user_model()


def image_upload(name="merchant.png", image_format="PNG", size=(40, 40)):
    image = BytesIO()
    Image.new("RGB", size, "white").save(image, format=image_format)
    return SimpleUploadedFile(name, image.getvalue(), content_type="application/octet-stream")


@override_settings(SECURE_SSL_REDIRECT=False, LANGUAGE_CODE="en")
class PortalTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user("merchant-owner", password="test-only-password-A7!")
        cls.other = User.objects.create_user("other-owner", password="test-only-password-B8!")
        cls.admin = User.objects.create_superuser(
            "test-admin", "admin@example.invalid", "test-only-password-C9!"
        )
        cls.staff = User.objects.create_user(
            "test-staff", password="test-only-password-D0!", is_staff=True
        )

    def setUp(self):
        self.media = TemporaryDirectory(prefix="qris-test-media-")
        self.addCleanup(self.media.cleanup)
        self.storage_settings = override_settings(MEDIA_ROOT=self.media.name)
        self.storage_settings.enable()
        self.addCleanup(self.storage_settings.disable)
        self.qr_code = QRCode.objects.create(
            merchant_name="Merchant One", nmid="ID-TEST-001", image=image_upload()
        )
        self.qr_code.allowed_users.add(self.owner)
        self.image_url = reverse("portal:qris_image", args=[self.qr_code.pk])
        self.admin_add_url = reverse("admin:portal_qrcode_add")
        self.admin_change_url = reverse("admin:portal_qrcode_change", args=[self.qr_code.pk])

    def admin_form(self, upload, **changes):
        return QRCodeAdminForm(
            data={"merchant_name": "Test merchant", "is_active": True, **changes},
            files={"image": upload},
        )

    def test_anonymous_visitors_are_redirected_and_no_public_registration_exists(self):
        for url in [reverse("portal:dashboard"), self.image_url]:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response.url.startswith(reverse("login")))
        self.assertEqual(self.client.get("/register/").status_code, 404)
        self.assertEqual(self.client.get("/media/" + self.qr_code.image.name).status_code, 404)
        self.assertEqual(self.client.get("/private_uploads/" + self.qr_code.image.name).status_code, 404)

    def test_login_logout_and_safe_redirect(self):
        response = self.client.post(
            reverse("login"),
            {"username": self.owner.username, "password": "test-only-password-A7!"},
        )
        self.assertRedirects(response, reverse("portal:dashboard"))
        self.assertEqual(self.client.get(reverse("logout")).status_code, 405)
        self.assertRedirects(self.client.post(reverse("logout")), reverse("login"))
        self.assertEqual(self.client.get(self.image_url).status_code, 302)
        response = self.client.post(
            reverse("login"),
            {
                "username": self.owner.username,
                "password": "test-only-password-A7!",
                "next": "https://untrusted.example.invalid/",
            },
        )
        self.assertRedirects(response, reverse("portal:dashboard"))

    def test_wrong_password_and_inactive_account_share_generic_error(self):
        for active, password in [(True, "wrong-password"), (False, "test-only-password-A7!")]:
            with self.subTest(active=active):
                self.owner.is_active = active
                self.owner.save(update_fields=["is_active"])
                response = self.client.post(
                    reverse("login"), {"username": self.owner.username, "password": password}
                )
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "Username atau password tidak sesuai")
                self.assertNotIn("_auth_user_id", self.client.session)

    def test_deactivating_account_blocks_existing_session_and_admin_access(self):
        self.client.force_login(self.owner)
        User.objects.filter(pk=self.owner.pk).update(is_active=False)
        self.assertEqual(self.client.get(self.image_url).status_code, 302)
        self.assertEqual(self.client.get(reverse("portal:dashboard")).status_code, 302)
        self.client.force_login(self.admin)
        User.objects.filter(pk=self.admin.pk).update(is_active=False)
        self.assertEqual(self.client.get(self.admin_change_url).status_code, 302)

    def test_each_user_sees_only_assigned_qris(self):
        other_qr = QRCode.objects.create(merchant_name="Merchant Two", image=image_upload())
        other_qr.allowed_users.add(self.other)
        self.client.force_login(self.owner)
        response = self.client.get(reverse("portal:dashboard"))
        self.assertContains(response, "Merchant One")
        self.assertContains(response, "ID-TEST-001")
        self.assertNotContains(response, "Merchant Two")
        self.assertEqual(
            self.client.get(reverse("portal:qris_image", args=[other_qr.pk])).status_code, 404
        )
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.image_url).status_code, 404)
        self.assertNotContains(self.client.get(reverse("portal:dashboard")), "Merchant One")

    def test_revocation_and_inactive_qris_take_effect_on_next_request(self):
        self.client.force_login(self.owner)
        response = self.client.get(self.image_url)
        self.assertEqual(response.status_code, 200)
        response.close()
        self.qr_code.allowed_users.remove(self.owner)
        self.assertEqual(self.client.get(self.image_url).status_code, 404)
        self.qr_code.allowed_users.add(self.owner)
        self.qr_code.is_active = False
        self.qr_code.save(update_fields=["is_active"])
        self.assertEqual(self.client.get(self.image_url).status_code, 404)
        self.assertContains(
            self.client.get(reverse("portal:dashboard")), "Belum ada QRIS untuk akunmu"
        )

    def test_protected_image_headers_and_bytes(self):
        self.client.force_login(self.owner)
        response = self.client.get(self.image_url)
        self.assertEqual(response["Content-Type"], "image/png")
        self.assertIn("no-store", response["Cache-Control"])
        self.assertIn("private", response["Cache-Control"])
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response["X-Frame-Options"], "DENY")
        content = b"".join(response.streaming_content)
        with self.qr_code.image.open("rb") as original:
            self.assertEqual(content, original.read())
        response.close()
        dashboard = self.client.get(reverse("portal:dashboard"))
        self.assertIn("no-store", dashboard["Cache-Control"])

    def test_private_storage_uses_random_filename(self):
        name = Path(self.qr_code.image.name)
        self.assertEqual(name.parent.as_posix(), "qris")
        self.assertEqual(len(name.stem), 32)
        self.assertNotEqual(name.name, "merchant.png")
        self.assertEqual(Path(self.qr_code.image.path).parent.parent, Path(self.media.name))
        self.assertEqual(Path(self.qr_code.image.path).stat().st_mode & 0o777, 0o600)

    def test_missing_file_is_not_a_server_error(self):
        self.qr_code.image.storage.delete(self.qr_code.image.name)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(self.image_url).status_code, 404)

    def test_normal_user_cannot_manage_qris_or_create_accounts(self):
        self.client.force_login(self.owner)
        response = self.client.post(
            self.admin_add_url,
            {"merchant_name": "Unauthorized", "image": image_upload(), "is_active": True},
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(QRCode.objects.filter(merchant_name="Unauthorized").exists())
        response = self.client.post(
            reverse("admin:auth_user_add"),
            {"username": "unauthorized-account", "password1": "unused", "password2": "unused"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(User.objects.filter(username="unauthorized-account").exists())

    def test_only_authorized_staff_can_preview_unassigned_or_inactive_qris(self):
        self.qr_code.is_active = False
        self.qr_code.save(update_fields=["is_active"])
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(self.image_url).status_code, 404)
        self.staff.user_permissions.add(Permission.objects.get(codename="view_qrcode"))
        response = self.client.get(self.image_url)
        self.assertEqual(response.status_code, 200)
        response.close()
        self.client.force_login(self.admin)
        response = self.client.get(self.image_url)
        self.assertEqual(response.status_code, 200)
        response.close()

    def test_admin_creates_user_without_staff_privileges(self):
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse("admin:auth_user_add"),
            {
                "username": "new-merchant",
                "password1": "Separate-test-password-Q9!",
                "password2": "Separate-test-password-Q9!",
                "usable_password": "true",
                "_save": "Save",
            },
        )
        self.assertEqual(response.status_code, 302)
        account = User.objects.get(username="new-merchant")
        self.assertTrue(account.is_active)
        self.assertFalse(account.is_staff)
        self.assertFalse(account.is_superuser)
        self.assertTrue(account.check_password("Separate-test-password-Q9!"))

    def test_admin_uploads_assigns_and_revokes_access(self):
        self.client.force_login(self.admin)
        response = self.client.post(
            self.admin_add_url,
            {
                "merchant_name": "New merchant",
                "nmid": "ID-TEST-NEW",
                "image": image_upload("receipt.jpg", "JPEG"),
                "is_active": "on",
                "allowed_users": [self.other.pk],
                "_save": "Save",
            },
        )
        self.assertEqual(response.status_code, 302)
        qr = QRCode.objects.get(merchant_name="New merchant")
        self.assertEqual(list(qr.allowed_users.all()), [self.other])
        image_url = reverse("portal:qris_image", args=[qr.pk])
        self.client.force_login(self.other)
        response = self.client.get(image_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "image/jpeg")
        response.close()
        self.client.force_login(self.admin)
        response = self.client.post(
            reverse("admin:portal_qrcode_change", args=[qr.pk]),
            {"merchant_name": "New merchant", "nmid": qr.nmid, "is_active": "on", "_save": "Save"},
        )
        self.assertEqual(response.status_code, 302)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(image_url).status_code, 404)

    def test_admin_form_never_exposes_storage_url(self):
        self.client.force_login(self.admin)
        response = self.client.get(self.admin_change_url)
        self.assertContains(response, self.image_url)
        self.assertNotContains(response, self.qr_code.image.name)

    def test_admin_rejects_corrupt_upload_and_preserves_existing_image(self):
        old_name = self.qr_code.image.name
        self.client.force_login(self.admin)
        response = self.client.post(
            self.admin_change_url,
            {
                "merchant_name": self.qr_code.merchant_name,
                "image": SimpleUploadedFile("bad.png", b"not an image", content_type="image/png"),
                "is_active": "on",
                "allowed_users": [self.owner.pk],
                "_save": "Save",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.qr_code.refresh_from_db()
        self.assertEqual(self.qr_code.image.name, old_name)
        self.assertTrue(self.qr_code.image.storage.exists(old_name))

    def test_image_validation_accepts_png_jpeg_and_ignores_browser_mime(self):
        for name, image_format in [("test.png", "PNG"), ("test.JPG", "JPEG")]:
            with self.subTest(name=name):
                form = self.admin_form(image_upload(name, image_format))
                self.assertTrue(form.is_valid(), form.errors)

    def test_image_validation_rejects_unsupported_mismatched_corrupt_and_large_files(self):
        invalid_uploads = [
            image_upload("test.gif", "GIF"),
            image_upload("test.jpg", "PNG"),
            image_upload("test.svg", "PNG"),
            SimpleUploadedFile("fake.png", b"<html>not an image</html>", content_type="image/png"),
        ]
        oversized = image_upload()
        oversized.size = MAX_IMAGE_BYTES + 1
        invalid_uploads.append(oversized)
        for upload in invalid_uploads:
            with self.subTest(name=upload.name, size=upload.size):
                form = self.admin_form(upload)
                self.assertFalse(form.is_valid())
                self.assertIn("image", form.errors)

    def test_image_resolution_limit(self):
        with patch("portal.models.MAX_IMAGE_PIXELS", 100):
            form = self.admin_form(image_upload(size=(11, 10)))
            self.assertFalse(form.is_valid())
            self.assertIn("image", form.errors)

    def test_animated_png_is_rejected(self):
        output = BytesIO()
        Image.new("RGB", (10, 10), "white").save(
            output, format="PNG", save_all=True, append_images=[Image.new("RGB", (10, 10), "black")]
        )
        form = self.admin_form(SimpleUploadedFile("animated.png", output.getvalue()))
        self.assertFalse(form.is_valid())
        self.assertIn("image", form.errors)

    def test_write_routes_require_csrf(self):
        client = Client(enforce_csrf_checks=True)
        self.assertEqual(
            client.post(reverse("login"), {"username": self.owner.username, "password": "x"}).status_code,
            403,
        )
        client.force_login(self.admin)
        self.assertEqual(client.post(reverse("logout")).status_code, 403)
        self.assertEqual(
            client.post(self.admin_add_url, {"merchant_name": "No CSRF"}).status_code, 403
        )
        self.assertFalse(QRCode.objects.filter(merchant_name="No CSRF").exists())

    def test_merchant_text_is_html_escaped(self):
        self.qr_code.merchant_name = '<script>alert("test")</script>'
        self.qr_code.save(update_fields=["merchant_name"])
        self.client.force_login(self.owner)
        response = self.client.get(reverse("portal:dashboard"))
        self.assertNotContains(response, self.qr_code.merchant_name)
        self.assertContains(response, "&lt;script&gt;")
