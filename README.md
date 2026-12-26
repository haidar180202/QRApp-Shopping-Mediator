# Portal akses QRIS

Web internal untuk akun dan akses QRIS merchant. Admin membuat akun, mengunggah gambar QRIS asli, dan memilih user yang boleh melihatnya. User biasa hanya bisa login dan melihat QRIS yang diizinkan. Tidak ada register publik.

**Tahap ini belum membaca notifikasi pembayaran.** Android listener, ingestion, pengiriman WhatsApp, dan rekap harian belum dibuat. QRIS bukan kredensial login dan gambar QRIS bukan bukti pembayaran.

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

Tes memakai database dan direktori unggahan sementara. Cakupan: login/logout, akun nonaktif dan sesi lama, otorisasi objek dua user, pencabutan izin, admin membuat akun dan QRIS, preview privat, validasi unggahan, CSRF, serta escaping HTML. Repo belum memakai linter atau static typechecker.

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
