# QRIS Listener · APK pengujian

Satu APK untuk **Android 8+ (API 26)**, target API 35. Uji langsung di HP; tidak membutuhkan Android Studio/emulator pada laptop pengguna. Belum diuji di HP fisik atau seluruh versi/merek Android. Build bersifat pengujian, bukan aplikasi keuangan resmi.

HP membaca **notifikasi baru** aplikasi merchant yang dipilih dan mengirim event HTTPS ke backend lokal. Web menampilkan Notifikasi/Riwayat sebagai **perlu review**. Tidak menarik history lama DANA, membaca database privat DANA, atau mengirim WhatsApp otomatis.

## Build tanpa SDK di laptop

Workflow `.github/workflows/android-listener.yml` dijalankan manual di GitHub Actions. SDK/JDK/Gradle dan cache berada pada runner GitHub, bukan di repo/laptop. Workflow memakai SDK hosted runner yang berlisensi; tidak menjalankan `sdkmanager --licenses` atau menerima syarat tambahan diam-diam. Build berhenti jika SDK hosted runner tidak tersedia.

Versi: JDK 17, AGP 8.9.2, Gradle 8.11.1 (checksum diverifikasi), compile/target 35, minimum 26. Tidak ada library aplikasi tambahan. Hak workflow `contents: read`; APK/laporan lint diupload sebagai artifact 14 hari. Pemakaian Actions mengikuti ketentuan/kuota akun; bukan janji bebas biaya.

Di repo GitHub: **Actions → Android listener APK test → Run workflow**, pilih branch source. Sesudah build lulus, unduh artifact atau APK pada prerelease yang disediakan operator. APK tidak diisi endpoint, secret, CA privat, atau data DANA.

**Signing uji:** debug key dibuat runner. APK dari run berikut dapat berbeda signing key; Android mungkin meminta uninstall APK lama, yang menghapus config/antrean lokal. Jangan uninstall sebelum antrean terkirim/dicatat. Signing persisten untuk distribusi jangka panjang belum disiapkan. Private key tidak disimpan dalam repo atau release.

Self-check murni memakai `javac`/`java -ea`: payload lima field, signature HMAC yang dicocokkan vektor Python, filter package/OTP, URL dan retry. Tes perangkat untuk antrean/Keystore/JobScheduler perlu HP nyata setelah pemasangan.

## Pasang APK di HP

1. Unduh APK dari release repo ini; cocokkan SHA-256 dengan file checksum bila memungkinkan.
2. Pasang melalui mekanisme sideload Android untuk browser/file manager yang dipakai. Jangan mematikan Play Protect atau proteksi sistem global. Jika perangkat/pengelola perangkat melarang akses notifikasi aplikasi sideload, jangan memintas kebijakannya; gunakan distribusi yang disetujui perangkat.
3. Buka **QRIS Listener · TES**. Belum ada listener aktif secara default.
4. Isi URL HTTPS, device ID, package merchant, dan secret sesuai backend. Secret **bukan PIN, password, atau OTP DANA**.
5. Untuk server LAN, impor **sertifikat publik CA** dari laptop, cocokkan fingerprint yang ditampilkan aplikasi dengan laptop, lalu simpan. CA hanya dipakai aplikasi untuk endpoint tersimpan; hostname tetap diperiksa. Untuk VPS pilih **CA sistem**. Perubahan alamat dengan CA lokal memerlukan impor ulang, bukan membawa trust ke host lain diam-diam.
6. Buka pengaturan akses notifikasi dan beri izin sendiri. Izin Android bisa membaca notifikasi aplikasi lain; kode memfilter satu package sebelum menyalin data. Jangan beri izin bila tidak menerima risiko itu.
7. Pilih **Mulai listener**. Hanya notifikasi baru setelah aktif yang ditangkap. Tidak memindai notifikasi aktif/history lama saat pertama aktif.
8. Periksa status antrean di aplikasi dan `/notifications/` pada web. Backend masih memberi status `NEEDS_REVIEW`, tanpa nominal pembayaran terverifikasi.

Jangan memasukkan aplikasi pembeli sebagai sumber. Pilih package aplikasi merchant penerima notifikasi yang benar-benar sudah diperiksa pada HP. Promo/format yang belum dikenali bisa masuk review; tidak otomatis disebut pembayaran masuk.

## Antrean dan privasi

- Payload dan UUID event disimpan sebelum dikirim; retry memakai timestamp/nonce/signature baru.
- Identitas OS notification key + original notification time menjadi dedupe lokal. Update notifikasi yang sama bukan event baru. Penyedia yang memakai ulang ID/waktu dapat menggabungkan beberapa pembayaran; karena itu log bukan riwayat transaksi resmi. Dua event OS berbeda tidak digabung hanya karena teks/nominal sama.
- Secret dan payload antrean dienkripsi AES-GCM dengan kunci Android Keystore; penyimpanan privat, backup dimatikan, layar aplikasi mencegah screenshot/autofill credential. Endpoint/package/CA publik bukan secret dan disimpan pada konfigurasi privat aplikasi.
- Maksimal 500 event menunggu/gagal; bila penuh, aplikasi tidak menangkap event tambahan dan menampilkan peringatan, bukan membuang event lama diam-diam. Dedupe menyimpan 5000 identitas tanpa teks.
- OTP/PIN/password berpenanda ditolak sebelum disimpan. Penyaringan bukan jaminan semua data sensitif terdeteksi; operator wajib memakai package/channel tepat dan membatasi retensi server.
- JobScheduler dapat ditunda Doze, jaringan, baterai/vendor. Tidak menjamin real-time tanpa jeda; tidak meminta pengecualian baterai atau membuka izin diam-diam.
- Setelah maksimal 6 retry, atau respons permanen seperti 400/401/403/409/422, event tetap tertahan. Periksa jam otomatis HP, CA, ID/secret, package, serta status perangkat backend. Tombol retry manual memakai event ID lama, bukan membuat pembayaran baru.
- **Berhenti** menyimpan antrean; request yang sudah berjalan mungkin tetap diterima server. Mengubah tujuan/ID/package hanya boleh saat berhenti, worker selesai, dan antrean kosong; secret atau CA untuk profil sama boleh diperbaiki saat worker berhenti tanpa membuang event. Ini mencegah data lama dikirim ke merchant/server baru tanpa sengaja.
- **Hapus antrean** memerlukan konfirmasi, tidak menghapus event server. Data gagal tidak dihapus otomatis. Uninstall/hapus data HP menghilangkan kunci, config, antrean, dan dedupe lokal.

## Laptop ke VPS

Saat VPS benar-benar tersedia, hentikan listener dan selesaikan antrean dengan endpoint lama. Pindahkan data/mapping perangkat secara aman; pilih URL VPS HTTPS dan CA sistem, simpan, aktifkan lagi. Jangan menyimpan group WA, API key WAHA, atau login DANA pada APK. WhatsApp tetap ditunda pada milestone ini.
