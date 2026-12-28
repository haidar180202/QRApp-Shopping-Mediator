import hashlib
import hmac
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from io import StringIO
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, close_old_connections, transaction
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import IngestNonce, ListenerDevice, NotificationEvent, QRCode, WhatsAppDelivery
from .whatsapp import dispatch_once, message_payload, send_waha, waha_config


DEVICE_SECRET = "test-only-ingest-secret-A" * 3
OTHER_SECRET = "test-only-ingest-secret-B" * 3
INGEST_URL = "/api/v1/ingest/notifications"
WAHA_TEST_SETTINGS = {
    "WAHA_BASE_URL": "http://127.0.0.1:3000",
    "WAHA_API_KEY": "test-only-waha-api-key-" * 3,
    "WAHA_SESSION": "default",
    "WAHA_GROUP_JID": "123456789012345@g.us",
    "WAHA_PIC_JID": "6281234567890@c.us",
}


def notification_body(**changes):
    return {
        "event_id": str(uuid4()),
        "package_name": "id.dana",
        "posted_at": timezone.now().isoformat(),
        "title": "TES notifikasi merchant",
        "text": "Data fiktif, belum ada format DANA terverifikasi.",
        **changes,
    }


def request_headers(body, *, secret=DEVICE_SECRET, device_id="test-device", timestamp=None, nonce=None):
    timestamp = str(timestamp if timestamp is not None else int(timezone.now().timestamp()))
    nonce = str(nonce or uuid4())
    signature = hmac.new(
        secret.encode(), timestamp.encode() + b"." + nonce.encode() + b"." + body, hashlib.sha256
    ).hexdigest()
    return {
        "HTTP_X_DEVICE_ID": device_id,
        "HTTP_X_TIMESTAMP": timestamp,
        "HTTP_X_NONCE": nonce,
        "HTTP_X_SIGNATURE": "sha256=" + signature,
    }


@override_settings(SECURE_SSL_REDIRECT=False, INGEST_DEVICE_SECRETS={"test-device": DEVICE_SECRET})
class NotificationIngressTests(TestCase):
    def setUp(self):
        self.qr = QRCode.objects.create(merchant_name="Test merchant", image="qris/test-only.png")
        self.device = ListenerDevice.objects.create(
            device_id="test-device", qr_code=self.qr, package_name="id.dana"
        )
        self.client = Client(enforce_csrf_checks=True)

    def post(self, body=None, *, secure=True, secret=DEVICE_SECRET, **header_changes):
        raw = json.dumps(body if body is not None else notification_body()).encode()
        return self.client.post(
            INGEST_URL, raw, content_type="application/json", secure=secure,
            **request_headers(raw, secret=secret, **header_changes),
        )

    def test_valid_signed_notification_is_review_only_and_never_enqueued(self):
        response = self.post()
        self.assertEqual(response.status_code, 202)
        self.assertFalse(response.json()["queued"])
        event = NotificationEvent.objects.get()
        self.assertEqual(event.qr_code, self.qr)
        self.assertEqual(event.kind, NotificationEvent.Kind.NEEDS_REVIEW)
        self.assertIsNone(event.amount_idr)
        self.assertEqual(IngestNonce.objects.count(), 1)
        self.assertFalse(WhatsAppDelivery.objects.exists())

    def test_wrong_signature_stale_time_and_unknown_device_are_rejected(self):
        for values in [
            {"secret": OTHER_SECRET},
            {"timestamp": int(timezone.now().timestamp()) - 61},
            {"timestamp": int(timezone.now().timestamp()) + 120},
            {"device_id": "unknown-device"},
            {"nonce": "not-a-uuid"},
        ]:
            with self.subTest(values=values):
                self.assertEqual(self.post(**values).status_code, 401)
        self.assertFalse(NotificationEvent.objects.exists())
        self.assertFalse(IngestNonce.objects.exists())

    def test_https_required_even_in_local_debug_mode(self):
        self.assertEqual(self.post(secure=False).status_code, 403)
        self.assertEqual(self.client.get(INGEST_URL, secure=True).status_code, 405)

    def test_nonce_replay_is_rejected_and_retry_uses_new_nonce(self):
        body = notification_body()
        nonce = uuid4()
        self.assertEqual(self.post(body, nonce=nonce).status_code, 202)
        self.assertEqual(self.post(body, nonce=nonce).status_code, 401)
        retry = self.post(body)
        self.assertEqual(retry.status_code, 200)
        self.assertTrue(retry.json()["duplicate"])
        self.assertEqual(NotificationEvent.objects.count(), 1)

    def test_duplicate_event_with_changed_content_is_conflict(self):
        body = notification_body()
        self.assertEqual(self.post(body).status_code, 202)
        self.assertEqual(self.post(body | {"text": "Changed payload"}).status_code, 409)
        self.assertEqual(NotificationEvent.objects.count(), 1)

    def test_two_identical_text_notifications_with_distinct_event_ids_remain_separate(self):
        body = notification_body(text="TES Rp1.000, bukan transaksi nyata")
        self.assertEqual(self.post(body).status_code, 202)
        self.assertEqual(self.post(body | {"event_id": str(uuid4())}).status_code, 202)
        self.assertEqual(NotificationEvent.objects.count(), 2)

    def test_revoked_device_inactive_qris_and_wrong_package_rejected(self):
        self.device.is_active = False
        self.device.save(update_fields=["is_active"])
        self.assertEqual(self.post().status_code, 401)
        self.device.is_active = True
        self.device.save(update_fields=["is_active"])
        self.qr.is_active = False
        self.qr.save(update_fields=["is_active"])
        self.assertEqual(self.post().status_code, 401)
        self.qr.is_active = True
        self.qr.save(update_fields=["is_active"])
        self.assertEqual(self.post(notification_body(package_name="untrusted.app")).status_code, 403)

    def test_device_secret_and_event_id_are_scoped_to_device(self):
        qr = QRCode.objects.create(merchant_name="Other merchant", image="qris/other-test.png")
        ListenerDevice.objects.create(device_id="other-device", qr_code=qr, package_name="id.dana")
        body = notification_body()
        self.assertEqual(self.post(body).status_code, 202)
        with override_settings(INGEST_DEVICE_SECRETS={"test-device": DEVICE_SECRET, "other-device": OTHER_SECRET}):
            self.assertEqual(self.post(body, device_id="other-device").status_code, 401)
            self.assertEqual(self.post(body, device_id="other-device", secret=OTHER_SECRET).status_code, 202)
        self.assertEqual(NotificationEvent.objects.count(), 2)

    def test_payload_types_lengths_extra_fields_and_sensitive_content_rejected(self):
        cases = [
            (notification_body(qris_id=999), 400),
            (notification_body(chatId="123456789@g.us"), 400),
            (notification_body(amount_idr=1000), 400),
            (notification_body(event_id=True), 400),
            (notification_body(event_id=str(uuid4()).upper()), 400),
            (notification_body(posted_at="2026-12-28T10:00:00"), 400),
            (notification_body(posted_at=(timezone.now() + timedelta(minutes=5)).isoformat()), 400),
            (notification_body(title="x" * 257), 400),
            (notification_body(text="x" * 2049), 400),
            (notification_body(title="", text=" "), 400),
            (notification_body(text="contains\x00control"), 400),
            (notification_body(text="invalid\ud800unicode"), 400),
            (notification_body(text="Kode OTP 000000"), 422),
            (notification_body(title="Kode verifikasi", text="000000"), 422),
            (notification_body(text="Jangan bagikan PIN"), 422),
        ]
        for body, status in cases:
            with self.subTest(keys=list(body), status=status):
                self.assertEqual(self.post(body).status_code, status)
        self.assertFalse(NotificationEvent.objects.exists())

    def test_oversized_invalid_json_and_non_json_rejected(self):
        for raw, content_type, status in [
            (b"x" * (16 * 1024 + 1), "application/json", 413),
            (b"not-json", "application/json", 400),
            (b"[]", "application/json", 400),
            (b"{}", "text/plain", 415),
        ]:
            response = self.client.post(
                INGEST_URL, raw, content_type=content_type, secure=True, **request_headers(raw)
            )
            self.assertEqual(response.status_code, status)

    def test_promo_is_not_assumed_to_be_payment(self):
        self.assertEqual(self.post(notification_body(text="TES promo cashback")).status_code, 202)
        self.assertEqual(NotificationEvent.objects.get().kind, NotificationEvent.Kind.NEEDS_REVIEW)
        self.assertFalse(WhatsAppDelivery.objects.exists())

    def test_storage_busy_returns_safe_retry_instruction(self):
        from django.db import OperationalError
        with patch("portal.notifications.IngestNonce.objects.create", side_effect=OperationalError("locked")):
            response = self.post()
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response["Retry-After"], "2")
        self.assertFalse(NotificationEvent.objects.exists())

    def test_user_cannot_read_or_change_event_logs_or_register_device(self):
        user = get_user_model().objects.create_user("test-reader", password="test-only-password")
        self.qr.allowed_users.add(user)
        self.client.force_login(user)
        for name in ["portal_listenerdevice_add", "portal_notificationevent_changelist", "portal_whatsappdelivery_changelist"]:
            response = self.client.get(reverse("admin:" + name), secure=True)
            self.assertEqual(response.status_code, 302)
        self.assertEqual(self.post(secret=OTHER_SECRET).status_code, 401)


@override_settings(SECURE_SSL_REDIRECT=False, **WAHA_TEST_SETTINGS)
class WhatsAppWorkerTests(TestCase):
    def setUp(self):
        self.qr = QRCode.objects.create(merchant_name="TEST OTP must not be forwarded", image="qris/test.png")
        self.event = NotificationEvent.objects.create(
            qr_code=self.qr, kind=NotificationEvent.Kind.SIMULATION, amount_idr=1000,
            raw_title="OTP 000000", raw_text="sensitive raw data is never forwarded",
        )
        self.delivery = WhatsAppDelivery.objects.create(event=self.event)

    def test_default_worker_is_mock_and_never_calls_network(self):
        with patch("portal.whatsapp.send_waha") as sender:
            self.assertEqual(dispatch_once(), "mocked")
        sender.assert_not_called()
        self.delivery.refresh_from_db()
        self.assertEqual(self.delivery.status, WhatsAppDelivery.Status.MOCKED)
        self.assertEqual(self.delivery.attempt_count, 0)
        self.assertIsNone(self.delivery.sent_at)
        self.assertIsNone(dispatch_once(live=True))

    def test_live_worker_sends_one_test_message_and_records_sender_id(self):
        with patch("portal.whatsapp.send_waha", return_value=("SENT", "", "test-provider-id")) as sender:
            self.assertEqual(dispatch_once(live=True), "SENT")
            self.assertIsNone(dispatch_once(live=True))
        sender.assert_called_once()
        payload = sender.call_args.args[0]
        self.assertEqual(payload["chatId"], settings.WAHA_GROUP_JID)
        self.assertEqual(payload["mentions"], [settings.WAHA_PIC_JID])
        self.assertFalse(payload["linkPreview"])
        self.assertTrue(payload["text"].startswith("[TES QRIS - SIMULASI]"))
        self.assertIn("Bukan pembayaran nyata", payload["text"])
        self.assertIn("Rp1.000", payload["text"])
        self.assertNotIn("OTP", payload["text"])
        self.assertNotIn("sensitive raw", payload["text"])
        self.delivery.refresh_from_db()
        self.assertEqual(self.delivery.provider_message_id, "test-provider-id")
        self.assertIsNotNone(self.delivery.sent_at)

    def test_definite_connect_failure_backoff_and_retry_limit(self):
        with patch("portal.whatsapp.send_waha", return_value=("PENDING", "connect_failed", "")) as sender:
            for attempt in range(1, 4):
                WhatsAppDelivery.objects.filter(pk=self.delivery.pk).update(next_attempt_at=timezone.now())
                result = dispatch_once(live=True)
                self.delivery.refresh_from_db()
                self.assertEqual(self.delivery.attempt_count, attempt)
                if attempt < 3:
                    self.assertEqual(result, "PENDING")
                    self.assertGreater(self.delivery.next_attempt_at, timezone.now())
                    self.assertIsNone(dispatch_once(live=True))
                else:
                    self.assertEqual(result, "FAILED")
            self.assertIsNone(dispatch_once(live=True))
        self.assertEqual(sender.call_count, 3)

    def test_uncertain_delivery_is_never_automatically_retried(self):
        with patch("portal.whatsapp.send_waha", return_value=("UNKNOWN", "send_result_uncertain", "")) as sender:
            self.assertEqual(dispatch_once(live=True), "UNKNOWN")
            self.assertIsNone(dispatch_once(live=True))
        sender.assert_called_once()

    def test_stale_sending_after_worker_restart_becomes_unknown(self):
        WhatsAppDelivery.objects.filter(pk=self.delivery.pk).update(
            status="SENDING", claimed_at=timezone.now() - timedelta(minutes=3)
        )
        self.assertIsNone(dispatch_once())
        self.delivery.refresh_from_db()
        self.assertEqual(self.delivery.status, "UNKNOWN")

    def test_invalid_configuration_does_not_claim_or_lose_pending_job(self):
        with override_settings(WAHA_API_KEY=""):
            with self.assertRaises(ImproperlyConfigured):
                dispatch_once(live=True)
        self.delivery.refresh_from_db()
        self.assertEqual(self.delivery.status, "PENDING")
        self.assertEqual(self.delivery.attempt_count, 0)

    def test_destination_change_blocks_retry_and_inactive_qr_is_not_sent(self):
        WhatsAppDelivery.objects.filter(pk=self.delivery.pk).update(
            group_jid="99999999999@g.us", pic_jid=settings.WAHA_PIC_JID, session="default"
        )
        with patch("portal.whatsapp.send_waha") as sender:
            self.assertEqual(dispatch_once(live=True), "blocked")
        sender.assert_not_called()
        self.delivery.refresh_from_db()
        self.assertEqual(self.delivery.status, "FAILED")
        self.delivery.status = "PENDING"
        self.delivery.group_jid = ""
        self.delivery.save()
        self.qr.is_active = False
        self.qr.save(update_fields=["is_active"])
        self.assertEqual(dispatch_once(live=True), "blocked")

    def test_review_event_cannot_be_sent_even_if_outbox_is_manually_created(self):
        device = ListenerDevice.objects.create(device_id="review-device", qr_code=self.qr, package_name="id.dana")
        review = NotificationEvent.objects.create(device=device, qr_code=self.qr)
        self.delivery.delete()
        WhatsAppDelivery.objects.create(event=review)
        with self.assertRaises(ValueError):
            message_payload(review, settings.WAHA_GROUP_JID, settings.WAHA_PIC_JID, "default")
        with patch("portal.whatsapp.send_waha") as sender:
            self.assertEqual(dispatch_once(live=True), "blocked")
        sender.assert_not_called()

    def test_nonce_cleanup_and_constraint_protect_data_model(self):
        device = ListenerDevice.objects.create(device_id="nonce-device", qr_code=self.qr, package_name="id.dana")
        IngestNonce.objects.create(device=device, nonce=uuid4(), expires_at=timezone.now() - timedelta(seconds=1))
        dispatch_once()
        self.assertFalse(IngestNonce.objects.exists())
        with self.assertRaises(IntegrityError), transaction.atomic():
            NotificationEvent.objects.create(device=device, qr_code=self.qr, amount_idr=1000)
        with self.assertRaises(IntegrityError), transaction.atomic():
            NotificationEvent.objects.create(qr_code=self.qr, kind=NotificationEvent.Kind.SIMULATION)

    def test_simulator_is_atomic_and_validates_qris_and_amount(self):
        before = NotificationEvent.objects.count()
        with patch("portal.management.commands.simulate_qris_notification.WhatsAppDelivery.objects.create", side_effect=RuntimeError("test rollback")):
            with self.assertRaises(RuntimeError):
                call_command("simulate_qris_notification", qris_id=self.qr.pk, amount=1000, stdout=StringIO())
        self.assertEqual(NotificationEvent.objects.count(), before)
        for qris_id, amount in [(999999, 1000), (self.qr.pk, 0), (self.qr.pk, 1_000_000_001)]:
            with self.assertRaises(CommandError):
                call_command("simulate_qris_notification", qris_id=qris_id, amount=amount, stdout=StringIO())
        output = StringIO()
        call_command("simulate_qris_notification", qris_id=self.qr.pk, amount=1000, stdout=output)
        self.assertIn("TES SIMULASI", output.getvalue())
        self.assertEqual(NotificationEvent.objects.count(), before + 1)

    def test_stale_candidate_cannot_bypass_another_worker_retry_schedule(self):
        candidate = self.delivery
        WhatsAppDelivery.objects.filter(pk=candidate.pk).update(
            attempt_count=1, next_attempt_at=timezone.now() + timedelta(minutes=1)
        )
        with patch("portal.whatsapp.WhatsAppDelivery.objects.select_related") as query, patch("portal.whatsapp.send_waha") as sender:
            query.return_value.filter.return_value.order_by.return_value.first.return_value = candidate
            self.assertEqual(dispatch_once(live=True), "claimed_elsewhere")
        sender.assert_not_called()
        self.delivery.refresh_from_db()
        self.assertEqual(self.delivery.attempt_count, 1)
        self.assertEqual(self.delivery.status, "PENDING")

    def test_live_command_requires_explicit_test_group_confirmation(self):
        with self.assertRaises(CommandError):
            call_command("dispatch_whatsapp", live=True, stdout=StringIO())
        output = StringIO()
        with patch("portal.whatsapp.send_waha") as sender:
            call_command("dispatch_whatsapp", stdout=output)
        sender.assert_not_called()
        self.assertIn("MOCK", output.getvalue())

    def test_waha_destination_configuration_rejects_unsafe_urls_and_recipients(self):
        for changes in [
            {"WAHA_BASE_URL": "http://192.168.1.2:3000"},
            {"WAHA_BASE_URL": "http://127.0.0.1:3000/path"},
            {"WAHA_BASE_URL": "http://user:secret@localhost:3000"},
            {"WAHA_BASE_URL": "http://localhost:bad-port"},
            {"WAHA_BASE_URL": "http://[invalid"},
            {"WAHA_GROUP_JID": "6281234567890@c.us"},
            {"WAHA_PIC_JID": "all"},
            {"WAHA_SESSION": "default\r\nx-header:bad"},
        ]:
            with self.subTest(changes=changes), override_settings(**changes):
                with self.assertRaises(ImproperlyConfigured):
                    waha_config()

    def test_http_connector_payload_and_result_classification(self):
        payload = message_payload(self.event, settings.WAHA_GROUP_JID, settings.WAHA_PIC_JID, "default")
        with patch("portal.whatsapp.http.client.HTTPConnection") as connection_class:
            connection = connection_class.return_value
            connection.getresponse.return_value.status = 200
            connection.getresponse.return_value.read.return_value = b'{"id":"test-message-id"}'
            self.assertEqual(send_waha(payload), ("SENT", "", "test-message-id"))
            args, kwargs = connection.request.call_args
            self.assertEqual(args, ("POST", "/api/sendText"))
            self.assertEqual(json.loads(kwargs["body"]), payload)
            self.assertEqual(kwargs["headers"]["X-Api-Key"], settings.WAHA_API_KEY)
            connection.close.assert_called_once()
        with patch("portal.whatsapp.http.client.HTTPConnection") as connection_class:
            connection_class.return_value.connect.side_effect = ConnectionRefusedError()
            self.assertEqual(send_waha(payload)[0], "PENDING")
            connection_class.return_value.request.assert_not_called()
        with patch("portal.whatsapp.http.client.HTTPConnection") as connection_class:
            connection_class.return_value.request.side_effect = TimeoutError()
            self.assertEqual(send_waha(payload)[0], "UNKNOWN")
        for status, expected in [(401, "FAILED"), (403, "FAILED"), (422, "FAILED"), (500, "UNKNOWN"), (302, "UNKNOWN")]:
            with self.subTest(status=status), patch("portal.whatsapp.http.client.HTTPConnection") as connection_class:
                connection_class.return_value.getresponse.return_value.status = status
                self.assertEqual(send_waha(payload)[0], expected)
        with patch("portal.whatsapp.http.client.HTTPConnection") as connection_class:
            connection_class.return_value.getresponse.return_value.status = 200
            connection_class.return_value.getresponse.return_value.read.return_value = b'{}'
            self.assertEqual(send_waha(payload)[0], "UNKNOWN")


@override_settings(SECURE_SSL_REDIRECT=False, INGEST_DEVICE_SECRETS={"test-device": DEVICE_SECRET})
class ConcurrentIngressTests(TransactionTestCase):
    def test_simultaneous_same_nonce_creates_at_most_one_event(self):
        qr = QRCode.objects.create(merchant_name="Concurrency test", image="qris/test.png")
        ListenerDevice.objects.create(device_id="test-device", qr_code=qr, package_name="id.dana")
        raw = json.dumps(notification_body()).encode()
        headers = request_headers(raw)
        barrier = Barrier(2)

        def post():
            close_old_connections()
            try:
                barrier.wait(timeout=5)
                return Client().post(INGEST_URL, raw, content_type="application/json", secure=True, **headers).status_code
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: post(), range(2)))
        self.assertTrue(all(status in (202, 401, 503) for status in results), results)
        self.assertLessEqual(results.count(202), 1)
        self.assertEqual(NotificationEvent.objects.count(), results.count(202))
        if not NotificationEvent.objects.exists():
            response = Client().post(INGEST_URL, raw, content_type="application/json", secure=True, **request_headers(raw))
            self.assertEqual(response.status_code, 202)
        self.assertEqual(NotificationEvent.objects.count(), 1)
