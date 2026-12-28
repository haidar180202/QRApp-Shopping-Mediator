from datetime import datetime
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import ListenerDevice, NotificationEvent, QRCode


@override_settings(SECURE_SSL_REDIRECT=False)
class EventViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.user = user_model.objects.create_user("event-owner")
        cls.other = user_model.objects.create_user("other-event-owner")
        cls.staff = user_model.objects.create_user("image-only-staff", is_staff=True)
        cls.staff.user_permissions.add(Permission.objects.get(codename="view_qrcode"))
        cls.event_staff = user_model.objects.create_user("event-staff", is_staff=True)
        cls.event_staff.user_permissions.add(Permission.objects.get(codename="view_notificationevent"))
        cls.qr = QRCode.objects.create(merchant_name="Own merchant", image="qris/test.png")
        cls.other_qr = QRCode.objects.create(merchant_name="Private other merchant", image="qris/other.png")
        cls.qr.allowed_users.add(cls.user)
        cls.other_qr.allowed_users.add(cls.other)
        cls.device = ListenerDevice.objects.create(device_id="view-test-device", qr_code=cls.qr, package_name="id.dana")
        cls.event = NotificationEvent.objects.create(
            qr_code=cls.qr, device=cls.device, package_name="id.dana",
            raw_title="Own event title", raw_text="Own raw notification",
        )
        cls.other_event = NotificationEvent.objects.create(
            qr_code=cls.other_qr, kind="SIMULATION", amount_idr=1000,
        )

    def setUp(self):
        self.client.force_login(self.user)

    def test_anonymous_routes_and_fragment_require_login(self):
        self.client.logout()
        for path in ["/notifications/", "/notifications/?fragment=1", "/history/"]:
            response = self.client.get(path)
            self.assertEqual(response.status_code, 302)
            self.assertTrue(response.url.startswith(reverse("login")))
            self.assertIn("no-store", response["Cache-Control"])

    def test_user_sees_only_events_from_assigned_qris(self):
        for name in ["notifications", "history"]:
            response = self.client.get(reverse("portal:" + name))
            self.assertContains(response, "Own event title")
            self.assertNotContains(response, "Private other merchant")
            self.assertNotContains(response, str(self.other_event.event_id))
            self.assertContains(response, "Belum diketahui")
            self.assertIn("no-store", response["Cache-Control"])
            self.assertIn("private", response["Cache-Control"])

    def test_fragment_keeps_same_access_rule_and_json_contract(self):
        response = self.client.get(reverse("portal:notifications"), {"fragment": "1"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/json")
        self.assertIn("Own event title", response.json()["html"])
        self.assertNotIn("Private other merchant", response.json()["html"])
        self.assertIn("no-store", response["Cache-Control"])

    def test_qris_image_permission_does_not_grant_global_event_access(self):
        self.client.force_login(self.staff)
        response = self.client.get(reverse("portal:notifications"))
        self.assertNotContains(response, "Own event title")
        self.assertNotContains(response, str(self.other_event.event_id))
        self.qr.allowed_users.add(self.staff)
        response = self.client.get(reverse("portal:notifications"))
        self.assertContains(response, "Own event title")
        self.assertNotContains(response, str(self.other_event.event_id))

    def test_event_permission_and_staff_are_both_needed_for_global_access(self):
        self.client.force_login(self.event_staff)
        response = self.client.get(reverse("portal:history"))
        self.assertContains(response, "Own event title")
        self.assertContains(response, "Private other merchant")
        self.user.user_permissions.add(Permission.objects.get(codename="view_notificationevent"))
        self.client.force_login(self.user)
        self.assertNotContains(self.client.get(reverse("portal:history")), "Private other merchant")

    def test_revocation_and_inactive_qris_hide_events_on_next_request(self):
        self.qr.allowed_users.remove(self.user)
        self.assertNotContains(self.client.get(reverse("portal:notifications")), "Own event title")
        self.qr.allowed_users.add(self.user)
        QRCode.objects.filter(pk=self.qr.pk).update(is_active=False)
        self.assertNotContains(self.client.get(reverse("portal:history")), "Own event title")
        self.client.force_login(self.event_staff)
        self.assertContains(self.client.get(reverse("portal:history")), "Own event title")

    def test_unauthorized_merchant_query_is_invalid_and_does_not_leak_name(self):
        response = self.client.get(reverse("portal:history"), {"merchant": self.other_qr.pk})
        self.assertEqual(response.status_code, 400)
        self.assertNotContains(response, "Private other merchant", status_code=400)
        self.assertNotContains(response, "Own event title", status_code=400)

    def test_history_merchant_and_kind_filters(self):
        own_test = NotificationEvent.objects.create(qr_code=self.qr, kind="SIMULATION", amount_idr=2000)
        response = self.client.get(reverse("portal:history"), {"merchant": self.qr.pk, "kind": "SIMULATION"})
        self.assertContains(response, str(own_test.event_id))
        self.assertContains(response, "TES · Bukan pembayaran")
        self.assertNotContains(response, "Own event title")
        self.assertNotContains(response, str(self.other_event.event_id))

    def test_history_dates_use_received_time_in_jakarta(self):
        jakarta = ZoneInfo("Asia/Jakarta")
        NotificationEvent.objects.filter(pk=self.event.pk).update(received_at=datetime(2026, 12, 28, 0, 0, tzinfo=jakarta))
        included = self.client.get(reverse("portal:history"), {"start": "2026-12-28", "end": "2026-12-28"})
        self.assertContains(included, "Own event title")
        excluded = self.client.get(reverse("portal:history"), {"start": "2026-12-29", "end": "2026-12-29"})
        self.assertNotContains(excluded, "Own event title")

    def test_invalid_dates_kind_page_and_merchant_return_clear_error(self):
        for query in [
            {"start": "invalid"}, {"end": "2026-02-30"},
            {"start": "2026-12-29", "end": "2026-12-28"},
            {"kind": "SENT"}, {"page": "-1"}, {"page": "word"},
            {"merchant": "not-an-id"}, {"merchant": "9" * 65},
            {"start": "0001-01-01"}, {"end": "9999-12-31"}, {"kind": ["SIMULATION", "NEEDS_REVIEW"]},
        ]:
            with self.subTest(query=query):
                response = self.client.get(reverse("portal:history"), query)
                self.assertEqual(response.status_code, 400)
                self.assertContains(response, "Filter belum valid", status_code=400)
                self.assertNotContains(response, "Own event title", status_code=400)

    def test_history_is_paginated_25_and_notification_list_is_latest_20(self):
        for index in range(29):
            NotificationEvent.objects.create(qr_code=self.qr, kind="SIMULATION", amount_idr=index + 1)
        history = self.client.get(reverse("portal:history"), {"merchant": self.qr.pk})
        self.assertEqual(len(history.context["events"]), 25)
        self.assertEqual(history.context["page_obj"].paginator.num_pages, 2)
        self.assertContains(history, "merchant=" + str(self.qr.pk) + "&amp;page=2")
        next_page = self.client.get(reverse("portal:history"), {"page": 2})
        self.assertEqual(len(next_page.context["events"]), 5)
        notifications = self.client.get(reverse("portal:notifications"))
        self.assertEqual(len(notifications.context["events"]), 20)
        self.assertNotContains(notifications, "Own event title")

    def test_equal_received_time_has_stable_primary_key_order(self):
        other_own = NotificationEvent.objects.create(qr_code=self.qr, kind="SIMULATION", amount_idr=1000)
        NotificationEvent.objects.filter(pk=other_own.pk).update(received_at=self.event.received_at)
        response = self.client.get(reverse("portal:history"))
        self.assertEqual([event.pk for event in response.context["events"]], [other_own.pk, self.event.pk])

    def test_notification_text_is_escaped_and_empty_state_is_clear(self):
        NotificationEvent.objects.filter(pk=self.event.pk).update(
            raw_title='<script>alert("title")</script>', raw_text='<img src=x onerror="alert(1)">'
        )
        response = self.client.get(reverse("portal:notifications"))
        self.assertContains(response, "&lt;script&gt;")
        self.assertContains(response, "&lt;img")
        self.assertNotContains(response, '<script>alert("title")</script>')
        self.qr.allowed_users.remove(self.user)
        self.assertContains(self.client.get(reverse("portal:notifications")), "Belum ada event yang sesuai")

    def test_navigation_active_state_and_refresh_is_opt_in(self):
        response = self.client.get(reverse("portal:notifications"))
        self.assertContains(response, 'href="/notifications/" aria-current="page">Notifikasi</a>')
        self.assertContains(response, 'id="auto-refresh" type="checkbox"')
        self.assertNotContains(response, 'id="auto-refresh" type="checkbox" checked')
        self.assertContains(response, "portal/events.js")
        history = self.client.get(reverse("portal:history"))
        self.assertContains(history, 'href="/history/" aria-current="page">Riwayat</a>')
        self.assertNotContains(history, "portal/events.js")
