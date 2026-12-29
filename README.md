# Portal akses QRIS

Web internal untuk akun dan akses QRIS merchant. Admin membuat akun, mengunggah gambar QRIS asli, dan memilih user yang boleh melihatnya. User biasa hanya bisa login dan melihat QRIS yang diizinkan. Tidak ada register publik.

**Tahap lokal: listener Android dan halaman Notifikasi/Riwayat, tanpa WhatsApp otomatis.** Source Android berada di `android-listener/`; build APK dijalankan manual lewat GitHub Actions agar SDK/cache tidak memenuhi laptop. Ingress menyimpan event sebagai `NEEDS_REVIEW`. Halaman `/notifications/` dan `/history/` mengikuti izin merchant akun. Parser pembayaran DANA terverifikasi, impor history lama, rekap harian, dan deployment VPS belum tersedia. Konektor WAHA lama tetap hanya simulasi dan tidak diaktifkan oleh listener. QRIS/notifikasi bukan bukti pembayaran resmi.

## Jalankan lokal

Kebutuhan: Python 3.14 dengan modul `venv`, Django 6.1.4, Pillow 13.0.0. SQLite bawaan Python dipakai untuk satu instance awal.

1. Siapkan dependency:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   python -m pip install -r requirements.txt
   ```
   Jika `ensurepip is not available`, pasang paket `python3.14-venv` melalui pengelola paket OS, lalu ulangi pembuatan virtual environment.
2. Atur environment untuk sesi terminal ini:
   ```bash
   export DJANGO_DEBUG=1
   export DJANGO_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(64))')"
   ```
   Aplikasi tidak membaca `.env` secara otomatis. Jangan menyimpan secret ke Git. Gunakan secret tetap di secret manager/environment layanan untuk deployment; menggantinya mengakhiri sesi login yang ada.
3. Buat database dan akun admin:
   ```bash
   python manage.py migrate
   python manage.py createsuperuser
   ```
   Username dan password admin ditentukan sendiri lewat prompt. Tidak ada akun atau password bawaan.
4. Jalankan server lokal:
   ```bash
   python manage.py runserver 127.0.0.1:8000
   ```
   Buka `http://127.0.0.1:8000/login/` atau `http://127.0.0.1:8000/admin/`.

## Daftarkan user dan pasangkan QRIS

1. Login sebagai admin di `/admin/`, buka **Users/Pengguna**, lalu **Add/Tambah**. Isi username dan password. Jangan beri user biasa izin **Staff status** atau **Superuser status**.
2. Buka **QRIS**, pilih **Tambah**. Isi nama merchant, NMID bila tersedia, dan unggah gambar QRIS asli. Hanya PNG/JPEG statis, maksimal 5 MB dan 20 megapiksel. Format file diperiksa dari konten, bukan MIME browser saja.
3. Pilih **User yang diberi akses**, pastikan **Aktif** dicentang, lalu simpan. Satu QRIS dapat dibagikan ke beberapa user; satu user dapat memiliki beberapa QRIS.
4. User login di `/login/`. Tanpa izin, halaman menampilkan kondisi kosong. Gambar QRIS memakai route privat `/qris/<id>/image/`, bukan public media URL.
5. Cabut akses dengan menghapus user dari pilihan QRIS, menonaktifkan QRIS, atau menonaktifkan akun. Request berikutnya ditolak, termasuk sesi akun nonaktif yang sudah login. Admin dengan izin lihat/ubah QRIS tetap dapat membuka gambar nonaktif untuk pengelolaan.
6. Password lupa diatur ulang melalui halaman user pada panel admin. Logout melalui tombol **Keluar**, bukan link GET.

Nama merchant dan NMID diisi admin; aplikasi belum mendekode atau membuktikan kepemilikan QRIS. Periksa kesesuaian nama penerima langsung pada aplikasi penyedia pembayaran sebelum membayar. Gambar yang sudah dilihat, disalin, atau di-screenshot tidak bisa ditarik kembali dengan pencabutan akses.

## Penyimpanan dan batas akses

- `db.sqlite3`: user, session, daftar QRIS, dan relasi akses.
- `private_uploads/qris/`: gambar bernama acak, file mode `0600`, direktori `0700`. Tidak ada route publik `/media/`.
- Template admin tidak menampilkan URL storage mentah. Preview memakai endpoint berotorisasi yang sama.
- Halaman QRIS dan respons gambar memakai `Cache-Control: private, no-store`. Memanipulasi ID objek lain tetap memerlukan izin; akses tanpa izin menghasilkan 404.
- Penggantian/penghapusan data QRIS tidak otomatis menghapus file lama. File tetap privat; bersihkan file yatim hanya setelah backup dan verifikasi referensi database. Tidak ada penghapusan otomatis untuk menghindari kehilangan file saat transaksi gagal.

## Pemeriksaan

Aktifkan virtual environment dan environment lokal di atas, lalu:

```bash
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
python -m compileall -q config portal manage.py
python -m pip check
```

Tes memakai database dan direktori unggahan sementara. Cakupan: akses portal, HMAC dan replay, deduplikasi, validasi event, antrean mock, payload WAHA, retry terbatas, status ambigu, serta ingress bersamaan. Semua koneksi WAHA pada tes diganti mock; tidak ada pembayaran atau pesan sungguhan. Repo belum memakai linter atau static typechecker.

## Sebelum deployment publik

1. Set `DJANGO_DEBUG=0`, `DJANGO_SECRET_KEY` kuat dan tetap, serta `DJANGO_ALLOWED_HOSTS` berisi hostname eksplisit, dipisahkan koma. Tanpa secret atau allowed hosts, startup production ditolak. Jangan gunakan wildcard.
2. Gunakan server WSGI production untuk `config.wsgi:application` di belakang reverse proxy HTTPS. `runserver` hanya untuk lokal. Pasang/pilih server WSGI ketika target deployment sudah ditentukan, bukan memakai development server untuk publik.
3. **Wajib pasang rate limit** untuk percobaan login di `/login/` dan `/admin/login/` melalui proxy, misalnya batas per-IP dan penundaan/penolakan setelah percobaan berulang. Autentikasi Django bawaan tidak membatasi percobaan login. Jangan publikasikan aplikasi sebelum proteksi ini terpasang. Batasi akses panel admin ke VPN/IP tepercaya bila memungkinkan.
4. Batasi request body di proxy sekitar 6 MB. Validasi aplikasi membatasi gambar 5 MB, tetapi pembatasan proxy diperlukan untuk menghentikan upload besar sebelum masuk worker.
5. `DJANGO_TRUST_PROXY=1` hanya boleh dipakai jika backend tidak dapat diakses langsung dan proxy menghapus header `X-Forwarded-Proto` dari klien lalu menetapkan nilainya sendiri. Tanpa proxy tepercaya, biarkan variabel ini tidak disetel. Production mewajibkan HTTPS dan secure cookies.
6. Jalankan `python manage.py collectstatic --noinput`; hanya `staticfiles/` boleh dilayani publik di `/static/`. **Jangan sajikan root proyek, `private_uploads/`, atau `db.sqlite3` melalui web server.**
7. Jalankan `python manage.py check --deploy` dengan environment production. HSTS berlaku satu tahun pada host ini; `includeSubDomains` dan `preload` sengaja tidak aktif karena domain lain belum diketahui. Nilai risiko seluruh subdomain sebelum mengaktifkannya.
8. Backup database dan unggahan secara konsisten; jaga izin file dan akses backup. SQLite dibatasi satu instance kecil, bukan deployment beberapa replica. Pindah PostgreSQL saat perlu penulisan bersamaan/skalabilitas dan tentukan retensi data sebelum menambah listener.

Tidak ada kredensial nyata, QRIS contoh, transaksi, atau nomor WhatsApp yang ditanam ke source code.

## APK dan Notifikasi/Riwayat lokal

Source dan petunjuk APK: [android-listener/README.md](android-listener/README.md). APK pengujian dipublikasikan terpisah sebagai asset GitHub prerelease setelah build lulus; bukan binary di history Git. Jangan menganggap file APK ada bila workflow masih berjalan/gagal. Minimal Android 8; uji fisik tetap diperlukan.

Web:
- `/notifications/`: 20 event terbaru milik merchant berizin; refresh manual atau opt-in tiap 15 detik saat tab terlihat. Detail terbuka/fokus membaca menunda pergantian daftar. Bukan notifikasi push OS/browser.
- `/history/`: event sejak listener aktif, filter merchant, jenis, tanggal diterima Asia/Jakarta, pagination 25. Tidak menarik transaksi lama dari DANA atau menjumlahkan nominal sebagai pendapatan.
- User biasa hanya melihat event QRIS aktif yang dipasangkan ke akun. Admin lintas merchant memerlukan status staff dan izin `view_notificationevent`; izin gambar QRIS tidak cukup. Pencabutan berlaku pada request berikutnya; data yang sudah dilihat tidak bisa ditarik dari ingatan/screenshot.
- Event `NEEDS_REVIEW` berarti belum terverifikasi; nominal tidak diparse ditampilkan belum diketahui. Simulasi selalu TES. Teks tampil sebagai teks escaped, bukan HTML.

### Hubungkan HP dan laptop pada satu Wi-Fi

`127.0.0.1` pada HP adalah HP, bukan laptop. Pakai IP privat laptop yang dapat dijangkau dari Wi-Fi. Pada Windows/WSL, cari IPv4 adaptor Wi-Fi Windows melalui `ipconfig`; IP subnet WSL biasanya bukan alamat yang langsung dijangkau HP. Catat `IP_LAPTOP` yang benar, misalnya `192.168.1.20` (contoh, ganti sendiri).

Dari virtual environment dan environment Django lokal yang aktif:

```bash
python manage.py init_listener_tls --ip 192.168.1.20
```

Command memakai OpenSSL lokal untuk membuat `.local-tls/` privat berisi CA/server sertifikat uji 30 hari, SAN IP yang dipilih, dan private key. Tidak membuka port/mengubah firewall. Folder yang sudah ada tidak ditimpa. Bandingkan SHA-256 CA yang dicetak command dengan aplikasi saat impor. Salin **hanya `ca.crt`** secara privat ke HP, jangan folder lengkap atau file `.key`. Jangan upload CA/key/secret ke release.

Jalankan ingress terpisah dari web:

```bash
export DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1,192.168.1.20
# INGEST_DEVICE_SECRETS harus berisi secret tetap yang cocok dengan APK dan perangkat admin.
python manage.py run_listener_https --bind 0.0.0.0 --port 8443 --cert .local-tls/server.crt --key .local-tls/server.key
```

Server ini **khusus uji**, hanya path `/api/v1/ingest/notifications` dilayani. `/admin/`, login, QRIS, Notifikasi/Riwayat pada port 8443 selalu 404. Buka web/admin tetap dari `http://127.0.0.1:8000` di laptop memakai `runserver` terpisah; kedua proses harus memakai database dan mapping secret konsisten. Jangan memakai server stdlib uji untuk production.

Di APK: `https://192.168.1.20:8443`, device ID yang didaftarkan admin, package sumber yang sudah diverifikasi, serta secret yang sama. Impor `ca.crt`, cocokkan fingerprint, simpan, beri izin notifikasi sendiri, lalu mulai. Tidak perlu memasang CA ke trust global Android dan jangan mematikan verifikasi TLS. Alamat server pada sertifikat harus sama dengan URL APK.

**Windows/WSL:** satu Wi-Fi belum menjamin port WSL tersedia. Mirrored networking atau forwarding Windows mungkin diperlukan tergantung pengaturan WSL. Jika port tidak terjangkau, periksa dokumentasi WSL dan firewall bersama operator. Jangan otomatis mengubah `netsh portproxy`, firewall, router, atau membuka port WAN. Jika operator membuka akses, batasi ke profil jaringan privat, port TCP 8443, dan IP HP/subnet Wi-Fi yang dipercaya; panel admin/WAHA tidak ikut dibuka. Client isolation pada router dapat memblokir HP ke laptop. Laptop dan dua proses backend harus hidup.

Untuk ganti IP/sertifikat: hentikan listener, selesaikan antrean sebelum perubahan endpoint, siapkan CA baru secara sadar, lalu impor ulang untuk alamat baru. Jangan menimpa kunci uji lama diam-diam. Tidak ada VPS/tunnel publik pada tahap ini.

## Uji notifikasi tanpa WhatsApp

Jalankan dari virtual environment dan environment Django lokal yang sama. Terapkan migrasi baru setelah backup jika database sudah berisi data penting:

```bash
python manage.py migrate
python manage.py shell -c 'from portal.models import QRCode; print(list(QRCode.objects.filter(is_active=True).values("id", "merchant_name")))'
```

Pilih ID QRIS yang sudah lu daftarkan. Contoh berikut memakai ID `1`; ganti sesuai hasil di atas:

```bash
python manage.py simulate_qris_notification --qris-id 1 --amount 1000
python manage.py dispatch_whatsapp
```

Hasil pertama `TES SIMULASI ... belum dikirim`. Worker default memindahkan satu outbox `PENDING` menjadi `MOCKED`, tanpa API key, nomor bot, container, atau jaringan. Lihat **Notification events** dan **WhatsApp deliveries** di `/admin/`. Log hanya dapat dilihat admin berizin, tidak dapat diubah menjadi pembayaran sukses lewat form admin. Satu pemanggilan worker memproses maksimal satu event; `--loop` memeriksa setiap 5 detik. Jangan menjalankan lebih dari satu worker pada percobaan SQLite.

`MOCKED` bukan `SENT` dan tidak dikirim ulang saat mode live diaktifkan. Buat simulasi baru jika nanti perlu uji ke grup sungguhan. Notifikasi ingress yang belum terverifikasi tidak membuat outbox.

## Kontrak ingress untuk listener berikutnya

Daftarkan **Listener device** melalui admin: `device_id` unik, QRIS yang benar, package aplikasi merchant yang dikonfirmasi pada HP, dan status aktif. Kolom identitas/mapping terkunci setelah disimpan; untuk menggantinya, nonaktifkan perangkat lama dan daftarkan ID baru. Package `id.dana` pada contoh ini harus dikonfirmasi pada HP, bukan diasumsikan dari aplikasi pembeli.

Buat secret unik per perangkat, lalu simpan pada environment backend dan konfigurasi privat listener, bukan di kode/gambar QRIS/password user. Contoh membuat secret tanpa mencetak nilainya:

```bash
export INGEST_DEVICE_SECRETS="$(python -c 'import json,secrets; print(json.dumps({"android-01": secrets.token_urlsafe(48)}))')"
```

Mapping JSON berbentuk `{ "device_id": "secret-kuat-unik" }`, minimal 32 karakter per secret. Buat secret tetap untuk perangkat nyata; jangan generate ulang tiap server restart. Aplikasi tidak membaca `.env` otomatis. Jangan kirim secret, token, OTP, cookie, atau QR penautan akun ke chat/Git/log.

`POST /api/v1/ingest/notifications` **tanpa slash penutup**, wajib HTTPS; HTTP ditolak meski `DEBUG=1`.

Headers:

```text
Content-Type: application/json
X-Device-Id: android-01
X-Timestamp: <Unix seconds saat request>
X-Nonce: <UUID v4 baru tiap request>
X-Signature: sha256=<HMAC-SHA256 hex lowercase>
```

Signature atas byte persis `timestamp + "." + nonce + "." + raw_body`, kunci secret perangkat. `X-Device-Id` memilih secret; perangkat lain tidak boleh berbagi secret. Body hanya menerima lima field berikut (contoh fiktif):

```json
{
  "event_id": "8d31dfd8-fb48-489c-9056-2d4b3ba0b10f",
  "package_name": "id.dana",
  "posted_at": "2026-12-28T10:00:00+07:00",
  "title": "TES notifikasi merchant",
  "text": "Data fiktif untuk pengujian, bukan format DANA terverifikasi."
}
```

UUID event disimpan listener dan tetap saat retry. Timestamp/nonce/signature request harus baru; tanggal `posted_at` tetap waktu notifikasi. Backend menolak request kedaluwarsa lebih dari 60 detik, nonce berulang, body lebih dari 16 KiB, judul lebih dari 256 karakter, teks lebih dari 2048 karakter, serta field tambahan seperti QRIS/nominal/tujuan WA. QRIS berasal dari mapping perangkat server. Event ID sama dengan isi berbeda menghasilkan `409`. SQLite sibuk menghasilkan `503`, `Retry-After: 2`; ulangi event yang sama dengan nonce baru.

Respons event baru `202`, retry event identik `200` dengan `duplicate: true`. Keduanya `status: NEEDS_REVIEW`, `queued: false`, nominal kosong. **Promo/format belum dikenal tetap perlu review, bukan diasumsikan pembayaran masuk.** Teks dengan penanda OTP/PIN/password ditolak sebagai perlindungan tambahan; regex ini bukan jaminan penyaringan semua data sensitif. Listener kelak harus menyaring sumber/channel dan tidak mengirim OTP sejak HP. Jangan kumpulkan notifikasi sebelum izin, retensi, dan contoh format DANA disepakati.

Nonce disimpan lima menit dan dibersihkan worker. Event deduplikasi dipertahankan selama data event ada. Log mentah dapat memuat data pribadi: batasi admin, lindungi backup, gunakan data tersamarkan selama uji. Tidak ada enkripsi database tambahan pada tahap lokal ini.

## WAHA di laptop: konfigurasi, belum kirim otomatis

WAHA merupakan jalur WhatsApp tidak resmi. Sesi bisa terputus dan akun bisa dibatasi. Gunakan nomor bot khusus dan satu grup tes berizin, bukan nomor utama atau broadcast. Menjalankan sesi menautkan akun WhatsApp ke software pihak ketiga; penautan dilakukan sendiri melalui QR di browser lokal.

Perintah Docker perlu Docker Desktop berjalan dengan **Settings → Resources → WSL Integration** aktif untuk distro ini. Jika muncul `The command 'docker' could not be found in this WSL 2 distro`, aktifkan integrasi tersebut sendiri sebelum melanjutkan; tidak perlu memasang daemon kedua di WSL.

`compose.yaml` dipin ke image resmi `devlikeapro/waha:latest-2026.11.1` dan digest yang diverifikasi pada Docker Hub. Image pihak ketiga tetap perlu ditinjau dan diperbarui; pin bukan jaminan audit keamanan. API/dashboard hanya terikat `127.0.0.1:3000`. Sesi tersimpan dalam Docker named volume privat, bukan source code; lindungi Docker host dan backup volume. Swagger dimatikan, dashboard dan API wajib autentikasi.

Jika nomor khusus dan grup tes sudah siap, operator dapat menjalankan sendiri:

```bash
export WAHA_API_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
export WAHA_DASHBOARD_PASSWORD="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
docker compose up -d waha
```

Simpan secret secara lokal dan tetap; restart shell tanpa secret lama akan kehilangan akses konfigurasi. Dashboard `http://127.0.0.1:3000/dashboard`, username `operator`; password dari environment, tidak ditanam ke repo. Buka dashboard dan isikan credential sendiri secara lokal. Buat/start sesi `default`, scan QR memakai akun bot, dan tambahkan bot ke satu grup tes. Gunakan daftar grup pada dashboard/API `GET /api/default/groups` untuk memperoleh group JID. Cek anggota PIC dan format nomor internasional.

Set konfigurasi di shell worker (placeholder di bawah wajib diganti lokal):

```bash
export WAHA_BASE_URL=http://127.0.0.1:3000
export WAHA_SESSION=default
export WAHA_GROUP_JID='<group-id>@g.us'
export WAHA_PIC_JID='<nomor-PIC-format-internasional>@c.us'
```

Mode live hanya menerima HTTPS untuk sender remote; HTTP hanya loopback. API key dikirim sebagai header `X-Api-Key`, bukan URL. Kontrak WAHA: `POST /api/sendText`, `session`, `chatId`, `text`, satu `mentions`, dan `linkPreview: false`. Target berasal dari konfigurasi operator, bukan payload Android.

Setelah izin grup tes jelas dan operator siap mengirim **satu pesan TES nyata**:

```bash
python manage.py simulate_qris_notification --qris-id 1 --amount 1000
python manage.py dispatch_whatsapp --live --confirm-test-group
```

Tanpa kedua flag tersebut, tidak ada pengiriman live. Pesan selalu diawali `[TES QRIS - SIMULASI]`, menyebut bukan pembayaran nyata, memakai ID merchant dan nominal fiktif; nama merchant bebas, raw notifikasi, dan nama pembayar tidak diteruskan. Mode live memproses satu job per pemanggilan; `--loop` mengulang sampai Ctrl+C. Jangan aktifkan loop jika belum memeriksa seluruh antrean simulasi yang masih `PENDING`.

Status pengiriman:
- `PENDING`: belum dikirim atau koneksi pasti gagal sebelum request terkirim; maksimal 3 percobaan, jeda 10 lalu 20 detik.
- `MOCKED`: simulasi lokal tanpa jaringan, tidak akan dikirim live.
- `SENDING`: worker sudah mengklaim job. Request tidak dijalankan ulang oleh worker lain.
- `SENT`: WAHA mengembalikan ID pesan; bukan bukti pesan dibaca, bukan bukti pembayaran.
- `FAILED`: ditolak sender, batas retry, QRIS nonaktif, atau target berubah saat retry.
- `UNKNOWN`: timeout/hasil ambigu setelah request atau worker berhenti setelah klaim lebih dari 120 detik. Periksa grup/sender manual; **tidak otomatis retry** karena pesan mungkin sudah terkirim.

Jangan ubah target untuk mengirim ulang job yang pernah dicoba. Tidak ada jaminan exactly-once dari API WhatsApp. Worker tidak membocorkan respons mentah/secret ke pesan kesalahan.

Dokumentasi kontrak: [send messages](https://waha.devlike.pro/docs/how-to/send-messages/), [security](https://waha.devlike.pro/docs/how-to/security/), [groups](https://waha.devlike.pro/docs/how-to/groups/).

## Agar notifikasi DANA benar-benar masuk WA

1. Verifikasi QRIS tersebut benar-benar dibayar ke merchant DANA Bisnis yang terpasang di HP dan notifikasinya aktif. Hak akses QRIS web tidak membuktikan kepemilikan akun merchant.
2. Siapkan nomor bot dan grup tes. Test sender menggunakan simulasi di atas, bukan menganggap scan QRIS menghasilkan event.
3. Berikan contoh judul/teks notifikasi pembayaran yang sudah disamarkan; konfirmasi package aktual. Parser nyata belum aktif sampai format masuk, promo, dan transfer keluar dapat dibedakan.
4. Gunakan project/APK pada `android-listener/` dengan izin `NotificationListenerService`, allowlist sumber, ID event stabil, dan antrean lokal. Build dilakukan di GitHub Actions, bukan memasang SDK di laptop. Pengujian HP fisik dan parser pembayaran tetap langkah terpisah.
5. Sediakan akses **HTTPS tepercaya** dari Android ke ingress laptop, dibatasi firewall/route ingress saja, tanpa mempublikasikan panel admin/WAHA. `127.0.0.1` pada HP menunjuk HP, bukan laptop. Jangan mematikan validasi sertifikat atau expose `runserver` ke internet.
6. Tes pada HP dan grup berizin. Laptop, koneksi, dan worker harus hidup; pindah ke VPS dan PostgreSQL sebelum operasional berkelanjutan. Tetap label notifikasi OS sebagai belum terverifikasi; jangan auto-fulfill pesanan berdasar sinyal ini.
