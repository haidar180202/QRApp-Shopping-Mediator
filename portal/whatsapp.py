import http.client
import json
import re
import ssl
from datetime import timedelta
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from .models import IngestNonce, NotificationEvent, WhatsAppDelivery


MAX_ATTEMPTS = 3
SEND_TIMEOUT = 10
STALE_CLAIM_SECONDS = 120


def waha_config():
    try:
        url = urlsplit(settings.WAHA_BASE_URL)
        port = url.port or (443 if url.scheme == "https" else 80)
    except ValueError:
        raise ImproperlyConfigured("Invalid WAHA URL; value hidden.") from None
    if (
        url.scheme not in ("http", "https")
        or not url.hostname or url.username or url.password or url.query or url.fragment
        or url.path not in ("", "/")
        or (url.scheme == "http" and url.hostname not in ("127.0.0.1", "localhost", "::1"))
    ):
        raise ImproperlyConfigured("WAHA requires HTTPS, or HTTP on loopback only; value hidden.")
    if (
        len(settings.WAHA_API_KEY) < 32
        or not re.fullmatch(r"[\x21-\x7e]+", settings.WAHA_API_KEY)
        or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", settings.WAHA_SESSION)
        or not re.fullmatch(r"[0-9]{5,32}(?:-[0-9]{5,20})?@g\.us", settings.WAHA_GROUP_JID)
        or not re.fullmatch(r"[1-9][0-9]{6,14}@c\.us", settings.WAHA_PIC_JID)
    ):
        raise ImproperlyConfigured("Set WAHA API key, session, one group JID and one PIC JID; values hidden.")
    return url.scheme, url.hostname, port


def message_payload(event, group_jid, pic_jid, session):
    if event.kind != NotificationEvent.Kind.SIMULATION:
        raise ValueError("Real notification parsing is not enabled; only simulations may be sent.")
    # Do not forward raw notification text, payer names, OTPs, or arbitrary merchant text.
    amount = f"{event.amount_idr:,}".replace(",", ".")
    posted = timezone.localtime(event.posted_at).strftime("%Y-%m-%d %H:%M:%S %Z")
    return {
        "session": session,
        "chatId": group_jid,
        "text": (
            "[TES QRIS - SIMULASI]\nBukan pembayaran nyata. Jangan proses pesanan.\n"
            f"Merchant ID: {event.qr_code_id}\nNominal fiktif: Rp{amount}\n"
            f"Waktu: {posted}\nRef: {event.event_id}\nPIC: @{pic_jid.split('@')[0]}"
        ),
        "mentions": [pic_jid],
        "linkPreview": False,
    }


@sensitive_variables()
def send_waha(payload):
    scheme, host, port = waha_config()
    if scheme == "https":
        connection = http.client.HTTPSConnection(host, port, timeout=SEND_TIMEOUT, context=ssl.create_default_context())
    else:
        connection = http.client.HTTPConnection(host, port, timeout=SEND_TIMEOUT)
    try:
        # Only connection failures before sending request bytes are safe to retry.
        try:
            connection.connect()
        except (ssl.SSLError, ValueError):
            return WhatsAppDelivery.Status.FAILED, "connection_security_failed", ""
        except (OSError, TimeoutError):
            return WhatsAppDelivery.Status.PENDING, "connect_failed", ""
        try:
            connection.request(
                "POST", "/api/sendText", body=json.dumps(payload).encode(),
                headers={"Content-Type": "application/json", "X-Api-Key": settings.WAHA_API_KEY},
            )
            response = connection.getresponse()
            if response.status in (401, 403, 404, 422):
                return WhatsAppDelivery.Status.FAILED, "sender_rejected_request", ""
            if not 200 <= response.status < 300:
                return WhatsAppDelivery.Status.UNKNOWN, "sender_result_uncertain", ""
            body = json.loads(response.read(64 * 1024))
            message_id = body.get("id") if isinstance(body, dict) else None
            if not isinstance(message_id, str) or not 1 <= len(message_id) <= 512:
                return WhatsAppDelivery.Status.UNKNOWN, "sender_id_missing", ""
            return WhatsAppDelivery.Status.SENT, "", message_id
        except (OSError, http.client.HTTPException, ValueError, TypeError, RecursionError):
            return WhatsAppDelivery.Status.UNKNOWN, "send_result_uncertain", ""
    finally:
        connection.close()


def dispatch_once(*, live=False):
    if live:
        waha_config()  # Fail before claiming a job if configuration is incomplete.
    now = timezone.now()
    IngestNonce.objects.filter(expires_at__lt=now).delete()
    WhatsAppDelivery.objects.filter(
        status=WhatsAppDelivery.Status.SENDING,
        claimed_at__lt=now - timedelta(seconds=STALE_CLAIM_SECONDS),
    ).update(status=WhatsAppDelivery.Status.UNKNOWN, last_error="worker_interrupted_check_manually")
    delivery = WhatsAppDelivery.objects.select_related("event", "event__qr_code").filter(
        status=WhatsAppDelivery.Status.PENDING, next_attempt_at__lte=now
    ).order_by("pk").first()
    if delivery is None:
        return None
    if delivery.event.kind != NotificationEvent.Kind.SIMULATION or not delivery.event.qr_code.is_active:
        WhatsAppDelivery.objects.filter(pk=delivery.pk, status=WhatsAppDelivery.Status.PENDING).update(
            status=WhatsAppDelivery.Status.FAILED, last_error="event_not_sendable"
        )
        return "blocked"
    if not live:
        changed = WhatsAppDelivery.objects.filter(pk=delivery.pk, status=WhatsAppDelivery.Status.PENDING).update(
            status=WhatsAppDelivery.Status.MOCKED, last_error="mock_only_no_message_sent"
        )
        return "mocked" if changed else "claimed_elsewhere"

    group_jid, pic_jid, session = settings.WAHA_GROUP_JID, settings.WAHA_PIC_JID, settings.WAHA_SESSION
    if delivery.group_jid and (delivery.group_jid, delivery.pic_jid, delivery.session) != (group_jid, pic_jid, session):
        WhatsAppDelivery.objects.filter(pk=delivery.pk, status=WhatsAppDelivery.Status.PENDING).update(
            status=WhatsAppDelivery.Status.FAILED, last_error="destination_changed_check_manually"
        )
        return "blocked"
    if delivery.attempt_count >= MAX_ATTEMPTS:
        WhatsAppDelivery.objects.filter(pk=delivery.pk, status=WhatsAppDelivery.Status.PENDING).update(
            status=WhatsAppDelivery.Status.FAILED, last_error="retry_limit_reached"
        )
        return "blocked"
    attempt = delivery.attempt_count + 1
    claimed = WhatsAppDelivery.objects.filter(
        pk=delivery.pk, status=WhatsAppDelivery.Status.PENDING,
        attempt_count=delivery.attempt_count, next_attempt_at__lte=now,
    ).update(
        status=WhatsAppDelivery.Status.SENDING, attempt_count=attempt, claimed_at=now,
        group_jid=group_jid, pic_jid=pic_jid, session=session,
    )
    if not claimed:
        return "claimed_elsewhere"
    status, error, message_id = send_waha(message_payload(delivery.event, group_jid, pic_jid, session))
    if status == WhatsAppDelivery.Status.PENDING and attempt >= MAX_ATTEMPTS:
        status, error = WhatsAppDelivery.Status.FAILED, "retry_limit_reached"
    WhatsAppDelivery.objects.filter(
        pk=delivery.pk, status=WhatsAppDelivery.Status.SENDING, attempt_count=attempt, claimed_at=now,
    ).update(
        status=status, last_error=error, provider_message_id=message_id,
        sent_at=timezone.now() if status == WhatsAppDelivery.Status.SENT else None,
        next_attempt_at=timezone.now() + timedelta(seconds=10 * 2 ** (attempt - 1)),
    )
    return status
