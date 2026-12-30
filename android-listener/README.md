# QRIS Listener — Android Test APK

A notification listener for **Android 8 or later (API 26)**, targeting API 35. Install and test directly on a physical phone; Android Studio and an emulator are not required on the user's laptop. This is a test build, not an official financial application. **Physical-device and vendor-specific compatibility testing has not yet been completed.**

The listener captures **new notifications** from one selected merchant application and sends HTTPS events to the configured backend. The web portal displays them in Notifications and History as `NEEDS_REVIEW`. It does not retrieve old DANA transactions, read DANA's private database, or automatically send WhatsApp messages. The application interface currently uses Indonesian; this guide is in English.

## Download

- [APK: qris-listener-v0.1.0-test.apk](https://github.com/haidar180202/QRApp-Shopping-Mediator/releases/download/android-listener-v0.1.0-test/qris-listener-v0.1.0-test.apk)
- [SHA-256 checksum file](https://github.com/haidar180202/QRApp-Shopping-Mediator/releases/download/android-listener-v0.1.0-test/qris-listener-v0.1.0-test.apk.sha256)
- [Release notes](https://github.com/haidar180202/QRApp-Shopping-Mediator/releases/tag/android-listener-v0.1.0-test)
- [Backend and local Wi-Fi setup](../README.md#connect-the-phone-and-laptop-on-the-same-wi-fi)

The published APK was built from commit `58f7ca64bf57b26cef7ec6e550ce80f40034cdb9` in [this successful workflow run](https://github.com/haidar180202/QRApp-Shopping-Mediator/actions/runs/52557609550). Its SHA-256 is:

```text
6fa678dab1aed8fae9f8b0005db30bc7967acbe094d23fb20d3a5a55ea4faca4
```

The build passed 66 backend tests, the Java contract self-check, and APK signature verification. Lint reported zero errors and seven warnings concerning SharedPreferences, the target SDK version, and text internationalization. Android 12+ cloud-backup and device-transfer exclusions were verified in the APK. These checks do not replace installation, permission, or background-delivery tests on a real phone.

## Build without installing an SDK on your laptop

The manual workflow is [`.github/workflows/android-listener.yml`](../.github/workflows/android-listener.yml). JDK, Android SDK, Gradle, and build caches reside on the GitHub Actions runner, not in Git history or on the user's laptop. Actions usage follows the account's terms and quotas; it is not an unconditional promise of free execution.

Build configuration:

| Component | Version |
|---|---|
| JDK | 17 |
| Android Gradle Plugin | 8.9.2 |
| Gradle | 8.11.1, verified by SHA-256 |
| Compile / target SDK | 35 |
| Minimum SDK | 26 |
| SDK Build Tools used for signature verification | 35.0.0 |

There are no additional application-library dependencies. The workflow uses the hosted runner's licensed SDK and does not run `sdkmanager --licenses` or silently accept additional terms. It stops if the required hosted SDK is unavailable. Workflow permissions are limited to `contents: read`; APKs, checksums, and the lint report are uploaded as artifacts retained for 14 days. A separate, explicit release operation publishes downloadable APK assets.

To rebuild, open **Actions → Android listener APK test → Run workflow**, select the source branch, and wait for successful checks. Download the artifact, or use the published prerelease when an operator has verified and released that build. APKs have no preconfigured endpoint, device secret, private CA, or DANA account data.

**Test signing:** each runner generates a debug signing key. A later run may produce an APK with a different signing key, so Android may require uninstalling the previous build, which deletes configuration and queued events. Do not uninstall until pending events are delivered or otherwise accounted for. Persistent signing for long-term distribution has not been configured. No private signing key is committed or published.

The plain Java self-check uses `javac` and `java -ea` to verify the five-field payload, an HMAC signature against an independent Python test vector, package/sensitive-text filtering, HTTPS URL validation, and retry rules. Android Keystore, queue lifecycle, notification permissions, and JobScheduler behavior require physical-device testing.

## Install and configure

1. Download the `.apk` asset, not the source-code archive. Compare its SHA-256 with the published checksum if possible.
2. Install through Android's approved sideload mechanism for your browser or file manager. Do not disable Play Protect or global device protections. If device or administrator policy blocks notification access for sideloaded apps, do not bypass it; use a distribution method approved for that device.
3. Open **QRIS Listener · TES**. The listener is stopped by default.
4. Enter the backend's HTTPS origin, registered device ID, verified merchant package, and matching device secret. The origin has no API path, embedded credentials, or query string. The secret is **not a DANA PIN, password, or OTP**. Leaving the secret field empty preserves the saved secret for the same device ID.
5. For a LAN test server, import the **public CA certificate** from the laptop. Compare the displayed fingerprint with the laptop's fingerprint before trusting it, then save. The CA applies only to the saved application endpoint, and hostname verification remains enabled. For normal VPS HTTPS, select **Gunakan CA sistem** (Use system CAs). Changing the endpoint with a custom CA requires importing it again or reverting to system trust; trust is not silently carried to a different host.
6. Open Android's notification-access settings and grant permission yourself. Android's permission can expose other applications' notifications, even though this implementation filters one package before copying notification content. Do not grant it unless you accept that scope.
7. Select **Mulai listener** (Start listener) and confirm. Only new notifications are captured. The app does not scan existing active notifications or old transaction history when first enabled.
8. Check the queue status in the APK and `/notifications/` or `/history/` in the web portal. The backend stores incoming events as `NEEDS_REVIEW`; it does not confirm a payment or parse a verified payment amount.

Select the application receiving merchant notifications, not the buyer's payment application. Verify its actual package on the phone instead of assuming `id.dana` from an example. Promotional or unknown notification formats may appear as review events; they are not automatically classified as incoming payments.

Local example: `https://192.168.1.20:8443`, with the actual laptop LAN IP and a matching certificate. `127.0.0.1` on the phone refers to the phone itself. See the [backend setup guide](../README.md#connect-the-phone-and-laptop-on-the-same-wi-fi) for the ingress-only HTTPS server, CA generation, and Windows/WSL connectivity considerations. Do not expose the admin interface or disable TLS validation to make a connection work.

## Queue behavior and privacy

- Payloads and event UUIDs are saved before transmission. Retries preserve them but create a fresh request timestamp, nonce, and HMAC signature.
- The OS notification key plus the notification's original time form the local deduplication identity. Updates to that identity are not new events. A provider that reuses notification IDs/timestamps may combine several payments into one identity, so this log is not an authoritative transaction history. Different identities are not merged merely because their text or amounts match.
- Device secrets and queued payloads are encrypted with AES-GCM using an Android Keystore key. Storage is private, backup is disabled, and Android 12+ cloud/device-transfer exclusions are explicit. The app requests screen-capture protection and disables autofill for configuration inputs. Endpoint, package, and public CA data are stored in private configuration but are not treated as secret keys.
- At most **500 waiting or failed events** are retained in the queue. When full, additional events are not captured and a warning is shown; old events are not silently evicted. Deduplication retains the most recent 5,000 identities without notification text.
- Notifications with OTP/PIN/password markers are rejected before storage. This does not guarantee that every sensitive message can be recognized; select the correct source and define server retention and access controls before collecting real data.
- JobScheduler delivery can be delayed by Doze, connectivity, battery restrictions, and vendor behavior. There is no zero-delay real-time guarantee, and the app does not silently request battery exemptions or enable permissions.
- After at most six failed attempts, or a permanent response such as `400`, `401`, `403`, `409`, or `422`, the event remains held. Check the phone's automatic clock, CA, device ID/secret, selected package, and backend device status. Manual retry preserves the original event ID rather than creating a new payment/event.
- **Berhenti (simpan antrean)** (Stop and keep queue) stops capture and scheduling but keeps queued events. An already transmitted request may still reach the server. Changing the endpoint/device ID/package requires a stopped listener, an idle worker, and an empty queue. The secret or CA for the same profile can be corrected while stopped without discarding its queue.
- **Hapus antrean lokal** (Delete local queue) requires confirmation and does not delete server events. Failed events are not deleted automatically. Uninstalling the app or clearing its data removes local configuration, encryption keys, queued events, and deduplication identities.
- No contacts, SMS, accessibility access, root access, or DANA account credentials are needed. Server-side raw notifications can still contain personal data and need appropriate protection.

## Moving from a laptop to a VPS

Stop the listener and resolve the old endpoint's queue first. Migrate backend data and device mappings securely, configure the VPS HTTPS origin, select system CAs, save, and start again. The phone then sends directly to the VPS; the laptop is no longer part of the delivery path.

Do not put a WhatsApp group ID, WAHA API key, or DANA login into the APK. WhatsApp remains deferred for this milestone. Older DANA transaction history still requires a report/export or official integration authorized for the merchant account.
