# QRIS Merchant Portal

An internal portal for managing merchant QRIS access and collecting Android notification events. Administrators create accounts, upload original QRIS images, and assign merchant access. Users can view only the QRIS images and events they are authorized to access. There is no public registration.

**Current scope: Android listener, local backend, and web Notifications/History.** Incoming notifications are stored as `NEEDS_REVIEW`, not confirmed payments. Automatic WhatsApp forwarding, a verified DANA payment parser, historical DANA imports, daily summaries, and VPS deployment are not enabled.

## Download the Android test APK

- [Download QRIS Listener v0.1.0-test](https://github.com/haidar180202/QRApp-Shopping-Mediator/releases/download/android-listener-v0.1.0-test/qris-listener-v0.1.0-test.apk)
- [Download the SHA-256 checksum](https://github.com/haidar180202/QRApp-Shopping-Mediator/releases/download/android-listener-v0.1.0-test/qris-listener-v0.1.0-test.apk.sha256)
- [Release notes](https://github.com/haidar180202/QRApp-Shopping-Mediator/releases/tag/android-listener-v0.1.0-test)
- [Android installation and configuration guide](android-listener/README.md)

The APK requires **Android 8 or later (API 26)** and targets API 35. It is a test build, not a production financial application. The published build passed 66 backend tests, the Java contract self-check, and APK signature verification. Android lint reported zero errors and seven warnings. **Physical-device testing is still required.**

The SDK and build cache stay on GitHub Actions runners, not in this repository or on the user's laptop. APKs are release assets rather than binaries committed to Git history. The APK contains no preconfigured backend address, device secret, or DANA account data. The interface currently uses Indonesian; this documentation is in English.

## How it works

1. A merchant's Android phone receives a new notification from the configured merchant application.
2. The listener filters the selected package, stores the event locally, and sends an authenticated HTTPS request to the backend.
3. The backend validates the device, signature, replay protection, and payload, then stores the event for review.
4. Authorized users view events on the local web portal.

The laptop is the server during local testing. After a future VPS deployment, the listener can send directly to the VPS by changing its configured HTTPS endpoint. The laptop will no longer need to act as an intermediary.

**A static QRIS image does not generate scan or payment events. Notification access does not grant access to the payment application's private database or old transaction history.** Use this project for internal monitoring, not as a financial source of truth or a trigger for automatic order fulfillment.

## Run the web portal locally

Requirements: Python 3.14 with `venv`, Django 6.1.4, and Pillow 13.0.0. SQLite is used for the initial single-instance setup.

1. Create the virtual environment and install dependencies:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   python -m pip install -r requirements.txt
   ```
   If creation fails with `ensurepip is not available`, install the matching `python3.14-venv` package through your OS package manager and retry. An existing working virtual environment does not need to be recreated.
2. Set the local environment in this terminal:
   ```bash
   export DJANGO_DEBUG=1
   export DJANGO_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(64))')"
   ```
   Django does **not** load `.env` files automatically. Never commit secrets. Generating a new Django secret invalidates existing login sessions; use a stable, securely stored secret for repeated use and deployment.
3. Apply migrations and create your first administrator:
   ```bash
   python manage.py migrate
   python manage.py createsuperuser
   ```
   Choose your own credentials when prompted. There are no default accounts or passwords. Skip `createsuperuser` if you already have an administrator.
4. Start the local web server:
   ```bash
   python manage.py runserver 127.0.0.1:8000
   ```
   Open [Login](http://127.0.0.1:8000/login/) or [Administration](http://127.0.0.1:8000/admin/). Leave the terminal running. If the server is already running, do not start a second instance on the same port.

## Create accounts and assign QRIS access

1. Sign in to `/admin/`, open **Users / Pengguna**, and add a username and password. Do not grant ordinary users **Staff status** or **Superuser status**.
2. Add a QRIS record with the merchant name, optional NMID, and original image. Uploads must be static PNG or JPEG images, at most **5 MB and 20 megapixels**. File contents are validated rather than trusting the browser's MIME type.
3. Select the permitted users under **User yang diberi akses** and enable **Aktif**. One QRIS can be assigned to multiple users; one user can access multiple QRIS records.
4. Users sign in at `/login/`. Accounts without assignments see an empty state. Images are served through the private `/qris/<id>/image/` endpoint, not a public media URL.
5. Revoke access by removing an assignment, disabling the QRIS record, or deactivating the account. Subsequent requests are denied, including requests from an already logged-in deactivated account. Authorized administrators can still inspect inactive QRIS images for management.
6. Reset forgotten passwords in the admin user form. Use the **Keluar** (Log out) button; logout requires POST, not a GET link.

Merchant names and NMIDs are entered by the administrator. The portal does not decode the QRIS payload or prove merchant ownership. Verify the recipient in the payment provider's application before paying. Revoking access cannot recall images or data already viewed, copied, or captured in screenshots.

## Notifications and History

- `/notifications/`: the latest 20 authorized events. Refresh manually or enable the optional 15-second refresh while the tab is visible. Open event details or keyboard focus inside the list pause replacement. This is not browser or OS push notification delivery.
- `/history/`: recorded events since collection began, with merchant, event-kind, and received-date filters, plus 25 events per page. Dates use `Asia/Jakarta`.
- Ordinary users see only events belonging to active QRIS records assigned to them. Cross-merchant event access requires staff status and `portal.view_notificationevent`; QRIS image permissions alone do not grant global event access.
- `NEEDS_REVIEW` means unverified. Amounts that have not been parsed are shown as unknown, not zero. Simulations are clearly labeled as tests, with fictional amounts.
- Event text is escaped, access is checked server-side, and responses use `Cache-Control: private, no-store`. Access revocation takes effect on the next request.

This history does not retrieve old DANA transactions or calculate confirmed revenue. Importing older history requires an authorized report/export or an official integration available to the merchant account. Do not combine imported records and notification events as confirmed transactions without reliable provider identifiers for reconciliation.

### Test the web pages without a phone or WhatsApp

With the virtual environment and local Django environment active, apply migrations if needed and list available QRIS IDs:

```bash
python manage.py migrate
python manage.py shell -c 'from portal.models import QRCode; print(list(QRCode.objects.filter(is_active=True).values("id", "merchant_name")))'
```

Replace `1` with an active QRIS ID, then create a fictional test event:

```bash
python manage.py simulate_qris_notification --qris-id 1 --amount 1000
```

The command stores a `SIMULATION` event and a `PENDING` outbox entry; **it does not send a message or perform a payment**. Open Notifications and History as an authorized user. No listener device, APK, Docker, or LAN certificate is required for this web-only test.

Optional: process one outbox entry without connecting to WhatsApp:

```bash
python manage.py dispatch_whatsapp
```

The default worker marks the entry `MOCKED`, with no network request or API key required. A `MOCKED` entry is never sent automatically when live mode is later enabled. Create a new simulation if a future live test is needed. Review event and delivery records in `/admin/`; the admin forms do not allow changing them into successful payments.

## Register the Android device

Add a **Listener device** in `/admin/`:

| Field | Value |
|---|---|
| Device ID | An administrator-chosen unique label, such as `android-01`; not an IMEI, phone number, or Android hardware ID. |
| QR code | The merchant QRIS whose payments are actually received by the account on this phone. |
| Package name | The verified Android package of the merchant application receiving notifications. `id.dana` is an example, not a value to assume without checking. |
| Is active | Enable when the device configuration is ready; disable it to revoke ingestion access. |
| Created at | Filled automatically after saving. |

The device ID, QRIS mapping, and package become read-only after creation. To remap a device, deactivate the old record and create a new device ID. Viewing a QRIS image does not grant permission to register devices.

Generate a unique device secret without printing its value:

```bash
export INGEST_DEVICE_SECRETS="$(python -c 'import json,secrets; print(json.dumps({"android-01": secrets.token_urlsafe(48)}))')"
```

The environment variable is a JSON mapping from device ID to secret, with at least 32 characters per secret. Secrets must be distinct between devices. Securely provision the matching value into the listener yourself; never send it to chat or commit it. Keep the secret stable across server restarts. It is unrelated to your web login, DANA PIN, password, or OTP.

## Connect the phone and laptop on the same Wi-Fi

`127.0.0.1` on the phone refers to the phone, not the laptop. Use a private laptop address reachable from the Wi-Fi network. On Windows/WSL, check the Windows Wi-Fi adapter's IPv4 address with `ipconfig`; the WSL virtual subnet address is often not directly reachable from the phone. Replace `192.168.1.20` below with your actual address.

1. From the active Django environment, generate test certificates:
   ```bash
   python manage.py init_listener_tls --ip 192.168.1.20
   ```
   OpenSSL creates a private `.local-tls/` directory with a local CA, server certificate with the selected IP as a SAN, and private keys. Certificates last 30 days. The command does not open ports, change firewall rules, or overwrite an existing directory.
2. Copy **only `.local-tls/ca.crt`** privately to the phone. Compare the CA SHA-256 fingerprint printed by the command with the fingerprint shown during import in the APK. Never share `.key` files, the entire directory, or device secrets.
3. Start the separate HTTPS ingestion server:
   ```bash
   export DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1,192.168.1.20
   # Set the same stable INGEST_DEVICE_SECRETS mapping used to provision the phone.
   python manage.py run_listener_https --bind 0.0.0.0 --port 8443 --cert .local-tls/server.crt --key .local-tls/server.key
   ```
4. Configure the APK with `https://192.168.1.20:8443`, the registered device ID and package, and the matching secret. Import `ca.crt`, compare its fingerprint, save the configuration, grant notification access yourself, and start the listener.
5. Keep the web server on `127.0.0.1:8000` in a separate terminal. Both processes must use the same database and consistent Django/device-secret configuration. View events on the laptop's web portal.

**The HTTPS server is for local testing only.** It serves only `/api/v1/ingest/notifications`; admin, login, QRIS, Notifications, and History paths return 404 on port 8443. Do not use this standard-library test server for production or expose `runserver` to the internet. Certificate hostname verification remains enabled; installing a CA globally on Android or disabling TLS checks is unnecessary.

**Windows/WSL networking:** sharing Wi-Fi does not guarantee that WSL ports are reachable. Mirrored networking or Windows forwarding may be required. Review WSL and firewall settings with the operator; no command here changes `netsh portproxy`, Windows Firewall, router configuration, or WAN exposure. If the operator explicitly opens access, restrict it to the private network profile, TCP port 8443, and the trusted phone IP/subnet. Never include admin or WAHA ports. Router client isolation can also prevent connectivity.

If the IP or endpoint changes, stop the listener and resolve its queue first. Prepare new certificates deliberately and import the new CA for the new endpoint; do not overwrite old keys silently. No public tunnel or VPS is needed for this stage.

## Notification ingestion API

`POST /api/v1/ingest/notifications` has **no trailing slash** and requires HTTPS, even with `DJANGO_DEBUG=1`.

Required headers:

```text
Content-Type: application/json
X-Device-Id: android-01
X-Timestamp: <Unix seconds at request time>
X-Nonce: <new lowercase UUID v4 for each request>
X-Signature: sha256=<lowercase HMAC-SHA256 hexadecimal digest>
```

Sign the exact bytes of `timestamp + "." + nonce + "." + raw_body` using the device secret. The device ID selects its secret; devices must not share secrets. Only these five JSON fields are accepted; this example is fictional:

```json
{
  "event_id": "8d31dfd8-fb48-489c-9056-2d4b3ba0b10f",
  "package_name": "id.dana",
  "posted_at": "2026-12-28T10:00:00+07:00",
  "title": "TEST merchant notification",
  "text": "Fictional test data, not a verified DANA notification format."
}
```

The event UUID and payload remain unchanged across retries. Every request uses a fresh timestamp, nonce, and signature. `posted_at` remains the notification's timestamp.

Validation includes active device/QRIS mapping, package allowlisting, a 60-second request clock window, replay protection, a 16 KiB body limit, a 256-character title limit, a 2,048-character text limit, timezone-aware notification timestamps, and strict field types. The server determines the merchant from the device record; clients cannot supply a QRIS ID, amount, or WhatsApp destination.

| Response | Meaning |
|---|---|
| `202` | A new event was stored as `NEEDS_REVIEW`, with `queued: false`. |
| `200` | An identical event already exists; `duplicate: true`, without creating another event. |
| `400` / `413` / `415` | Invalid payload, oversized body, or unsupported content type. |
| `401` | Authentication, clock-window, device-access, or replay validation failed. |
| `403` | HTTPS is missing or the package is not allowed. |
| `409` | The event ID already exists with different content. |
| `422` | Sensitive-notification markers were detected. |
| `503` | Storage is busy; retry the same event with a fresh nonce after `Retry-After: 2`. |

Promo notifications or unknown formats are not assumed to be incoming payments. They remain review-only, with an unknown amount and no WhatsApp outbox entry. OTP/PIN/password marker filtering is an additional safeguard, not a guarantee that all sensitive information is detected. Filter the correct merchant source on the phone and agree on access and retention before collecting real notifications.

Nonces are retained for five minutes and cleaned by the worker when it runs. Event deduplication lasts while the corresponding event record exists. Raw notifications may contain personal information; restrict access, protect backups, and use sanitized data for tests. The local server database has no additional application-level encryption.

## Storage and access boundaries

- `db.sqlite3`: accounts, sessions, QRIS assignments, registered devices, notification events, nonces, and delivery records.
- `private_uploads/qris/`: randomly named images, with file mode `0600` and directory mode `0700`. There is no public `/media/` route.
- Image previews use the authorized endpoint, not a raw storage URL. Unauthorized image IDs return 404.
- Replacing or deleting a QRIS record does not automatically delete old image files. They remain private. Back up and verify database references before cleaning orphaned files; automatic deletion is intentionally avoided to prevent data loss on transaction failure.
- `.local-tls/`, `.tools/`, virtual environments, build outputs, APKs, and signing keys are excluded from Git. Do not serve the repository root, database, or private directories through a web server.

## Run checks

With the virtual environment and local Django environment active:

```bash
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
python -m compileall -q config portal manage.py
python -m pip check
node --check portal/static/portal/events.js
```

Tests use temporary databases/uploads and mock all WAHA connections. Coverage includes account/merchant isolation, event views and filters, HMAC/replay protection, concurrent ingestion, deduplication, outbox handling, uncertain delivery, and the ingress-only TLS boundary. No actual payments or WhatsApp messages are made. No Python linter or static type checker is configured. The Android workflow additionally runs the Java contract self-check, Android lint, build, and signature verification.

## Optional WAHA simulation connector — not enabled by the listener

**WhatsApp forwarding is deferred for the current local-web milestone.** The existing connector can send only explicitly generated simulation events; it does not forward captured merchant notifications.

WAHA is an unofficial WhatsApp integration. Sessions can disconnect and accounts may be restricted. Use a dedicated bot number and one authorized internal test group, not a primary number or broadcasts. Linking a bot account gives third-party software access to that WhatsApp session; perform QR linking yourself in the local dashboard. This linking QR is unrelated to a payment QRIS image.

Docker Desktop must be running with **Settings → Resources → WSL Integration** enabled for your distribution. If Docker reports `The command 'docker' could not be found in this WSL 2 distro`, enable that integration before continuing; do not install a second daemon unnecessarily.

`compose.yaml` pins `devlikeapro/waha:latest-2026.11.1` and its verified registry digest. A pin is not a security audit. The API/dashboard bind only to `127.0.0.1:3000`; session data uses a private Docker named volume. Protect the Docker host and its backups. Swagger is disabled, and API/dashboard authentication is required.

When a dedicated bot and authorized test group are ready, an operator may run:

```bash
export WAHA_API_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
export WAHA_DASHBOARD_PASSWORD="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
docker compose up -d waha
```

Keep these secrets stable and stored securely. Open `http://127.0.0.1:3000/dashboard`, sign in as `operator` using your configured password, create/start session `default`, link the bot, and add it to the test group. Obtain the group JID through the dashboard or `GET /api/default/groups`, and verify the single PIC's international-format number.

Set the worker environment locally; replace the placeholders:

```bash
export WAHA_BASE_URL=http://127.0.0.1:3000
export WAHA_SESSION=default
export WAHA_GROUP_JID='<group-id>@g.us'
export WAHA_PIC_JID='<international-PIC-number>@c.us'
```

The connector requires HTTPS for a remote sender; HTTP is allowed only on loopback. It sends `X-Api-Key` as a header, never in the URL. The server-controlled payload uses `POST /api/sendText`, `session`, `chatId`, `text`, one `mentions` entry, and `linkPreview: false`. Android requests cannot choose recipients or sender URLs.

**The following commands send one real TEST message when the worker claims a pending simulation. Run them only after the group has authorized the test:**

```bash
python manage.py simulate_qris_notification --qris-id 1 --amount 1000
python manage.py dispatch_whatsapp --live --confirm-test-group
```

Without both live flags, the command makes no WhatsApp request. Messages start with `[TES QRIS - SIMULASI]`, state that they are not real payments, and contain a merchant ID and fictional amount. Arbitrary merchant names, raw notification text, and payer names are not forwarded.

Each invocation handles at most one outbox entry. `--loop` checks every five seconds until interrupted. Review every `PENDING` simulation before enabling a live loop, and run only one worker with SQLite.

| Delivery status | Meaning |
|---|---|
| `PENDING` | Waiting, or connection failed before request transmission. At most three attempts, with 10- then 20-second delays. |
| `MOCKED` | Local simulation; no message sent and no later automatic live send. |
| `SENDING` | A worker has claimed the entry. |
| `SENT` | WAHA returned a message ID; not proof of reading or payment. |
| `FAILED` | Rejection, retry limit, inactive QRIS, or destination changed between attempts. |
| `UNKNOWN` | Ambiguous send result or a claim interrupted for over 120 seconds. Check the group/sender manually; no automatic retry. |

Do not change destinations to resend previously attempted entries. There is no exactly-once WhatsApp delivery guarantee. Errors do not expose raw provider responses or secrets.

WAHA documentation: [Messages](https://waha.devlike.pro/docs/how-to/send-messages/), [Security](https://waha.devlike.pro/docs/how-to/security/), [Groups](https://waha.devlike.pro/docs/how-to/groups/).

## Before public deployment

1. Set `DJANGO_DEBUG=0`, a strong stable `DJANGO_SECRET_KEY`, and explicit comma-separated `DJANGO_ALLOWED_HOSTS`. Production startup rejects a missing secret or missing/wildcard host configuration.
2. Use a production WSGI server for `config.wsgi:application` behind an HTTPS reverse proxy. Both `runserver` and `run_listener_https` are development/test servers, not production entry points.
3. **Install login rate limiting** for `/login/` and `/admin/login/`. Built-in Django authentication does not limit attempts. Do not publish the service without this protection; restrict admin access to trusted IPs or a VPN where possible.
4. Limit image request bodies at the proxy to about 6 MB and the notification ingress to 16 KiB. Application validation alone does not stop oversized uploads before they reach a worker.
5. Enable `DJANGO_TRUST_PROXY=1` only when the backend is unreachable directly and a trusted proxy strips client-supplied `X-Forwarded-Proto` before setting it. Otherwise leave it unset. Production enforces HTTPS and secure cookies.
6. Run `python manage.py collectstatic --noinput`; only `staticfiles/` should be publicly served at `/static/`. Never publish `private_uploads/`, `.local-tls/`, `.tools/`, or `db.sqlite3`.
7. Run `python manage.py check --deploy` with production settings. HSTS lasts one year on the configured host. `includeSubDomains` and `preload` remain off until every relevant domain is confirmed HTTPS-only.
8. Back up the database and uploaded files consistently and protect backups. SQLite is for one small instance, not multiple replicas or parallel workers. Plan PostgreSQL, notification retention, TLS, and operational monitoring before continuous operation.
9. Verify the notification formats using sanitized examples before implementing real payment parsing. Prepare an authorized report/export or official integration for older transaction history. Do not bypass the provider application's private storage or use notification signals for automatic fulfillment.
