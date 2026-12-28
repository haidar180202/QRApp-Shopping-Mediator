import hashlib
import hmac
import json
import re
from datetime import timedelta
from uuid import UUID

from django.conf import settings
from django.core.exceptions import RequestDataTooBig
from django.db import IntegrityError, OperationalError, transaction
from django.http import JsonResponse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.debug import sensitive_variables
from django.views.decorators.http import require_POST

from .models import IngestNonce, ListenerDevice, NotificationEvent


MAX_BODY_BYTES = 16 * 1024
SENSITIVE_NOTIFICATION = re.compile(
    r"\b(?:otp|pin|password|passcode|kata\s+sandi|kode\s+(?:verifikasi|keamanan)|verification\s+code)\b",
    re.IGNORECASE,
)


def error_response(code, status):
    return JsonResponse({"error": code}, status=status)


@csrf_exempt
@never_cache
@require_POST
@sensitive_variables()
def ingest_notification(request):
    if not request.is_secure():
        return error_response("https_required", 403)
    if request.content_type != "application/json":
        return error_response("json_required", 415)
    try:
        if int(request.META.get("CONTENT_LENGTH") or 0) > MAX_BODY_BYTES:
            return error_response("body_too_large", 413)
        raw_body = request.body
    except (ValueError, RequestDataTooBig):
        return error_response("invalid_body", 400)
    if len(raw_body) > MAX_BODY_BYTES:
        return error_response("body_too_large", 413)

    device_id = request.headers.get("X-Device-Id", "")
    timestamp = request.headers.get("X-Timestamp", "")
    nonce_text = request.headers.get("X-Nonce", "")
    signature = request.headers.get("X-Signature", "")
    if (
        not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", device_id)
        or not re.fullmatch(r"[0-9]{1,12}", timestamp)
        or not re.fullmatch(r"[0-9a-fA-F-]{36}", nonce_text)
        or not re.fullmatch(r"sha256=[0-9a-f]{64}", signature)
    ):
        return error_response("authentication_failed", 401)
    now = timezone.now()
    if abs(now.timestamp() - int(timestamp)) > 60:
        return error_response("authentication_failed", 401)
    try:
        nonce = UUID(nonce_text)
        if nonce.version != 4 or str(nonce) != nonce_text:
            raise ValueError
    except ValueError:
        return error_response("authentication_failed", 401)
    device = ListenerDevice.objects.select_related("qr_code").filter(
        device_id=device_id, is_active=True, qr_code__is_active=True
    ).first()
    secret = settings.INGEST_DEVICE_SECRETS.get(device_id)
    if device is None or not secret:
        return error_response("authentication_failed", 401)
    expected = hmac.new(
        secret.encode(), timestamp.encode() + b"." + nonce_text.encode() + b"." + raw_body,
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest("sha256=" + expected, signature):
        return error_response("authentication_failed", 401)

    try:
        body = json.loads(raw_body)
        if not isinstance(body, dict) or set(body) != {
            "event_id", "package_name", "posted_at", "title", "text"
        }:
            raise ValueError
        lengths = {"event_id": 36, "package_name": 128, "posted_at": 40, "title": 256, "text": 2048}
        if any(not isinstance(body[key], str) or len(body[key]) > limit for key, limit in lengths.items()):
            raise ValueError
        event_id = UUID(body["event_id"])
        if event_id.version != 4 or str(event_id) != body["event_id"]:
            raise ValueError
        posted_at = parse_datetime(body["posted_at"])
        if posted_at is None or timezone.is_naive(posted_at) or posted_at > now + timedelta(seconds=60):
            raise ValueError
        if not (body["title"].strip() or body["text"].strip()) or any(
            (ord(char) < 32 and char not in "\n\r\t") or 0xD800 <= ord(char) <= 0xDFFF
            for char in body["title"] + body["text"]
        ):
            raise ValueError
    except (ValueError, TypeError, OverflowError, RecursionError):
        return error_response("invalid_payload", 400)
    if body["package_name"] != device.package_name:
        return error_response("package_not_allowed", 403)
    if SENSITIVE_NOTIFICATION.search(body["title"] + " " + body["text"]):
        return error_response("sensitive_notification_rejected", 422)

    # ponytail: no verified DANA sample yet; keep every accepted event in review, never queue it.
    payload_hash = hashlib.sha256(
        json.dumps(body, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode()
    ).hexdigest()
    try:
        with transaction.atomic():
            try:
                with transaction.atomic():
                    IngestNonce.objects.create(device=device, nonce=nonce, expires_at=now + timedelta(minutes=5))
            except IntegrityError:
                return error_response("replayed_request", 401)
            event, created = NotificationEvent.objects.get_or_create(
                device=device,
                event_id=event_id,
                defaults={
                    "qr_code": device.qr_code,
                    "package_name": body["package_name"],
                    "posted_at": posted_at,
                    "raw_title": body["title"],
                    "raw_text": body["text"],
                    "payload_hash": payload_hash,
                },
            )
            if not created and event.payload_hash != payload_hash:
                return error_response("event_id_conflict", 409)
    except OperationalError:
        response = error_response("storage_busy_retry_with_new_nonce", 503)
        response["Retry-After"] = "2"
        return response
    return JsonResponse(
        {"event_id": str(event.event_id), "duplicate": not created, "status": event.kind, "queued": False},
        status=202 if created else 200,
    )
