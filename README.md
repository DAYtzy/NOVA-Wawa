# NOVA WAWA

Aplikasi chat bergaya WhatsApp yang berjalan di browser: chat pribadi, grup, saluran, status foto/video/teks, panggilan suara dan video, stiker buatan sendiri, notifikasi push, tampilan pribadi (tema, latar, animasi), musik, dan panel owner.

Frontend memakai HTML, CSS, dan JavaScript biasa. Backend memakai Flask dengan database SQLAlchemy (SQLite untuk lokal, PostgreSQL seperti Neon untuk produksi). Aplikasi dijalankan di Vercel.

---

## Daftar isi

1. [Fitur](#fitur)
2. [Cara kerja NOVA](#cara-kerja-nova)
3. [Cara pakai untuk pengguna](#cara-pakai-untuk-pengguna)
4. [Persyaratan](#persyaratan)
5. [Menjalankan di terminal](#menjalankan-di-terminal)
6. [Variabel lingkungan](#variabel-lingkungan)
7. [Deploy ke Vercel](#deploy-ke-vercel)
8. [Struktur folder](#struktur-folder)
9. [Endpoint API](#endpoint-api)
10. [Owner dan panel admin](#owner-dan-panel-admin)
11. [Batasan dan catatan](#batasan-dan-catatan)
12. [Keamanan repo](#keamanan-repo)
13. [Lisensi](#lisensi)

---

## Fitur

### Akun dan keamanan
- Daftar dengan nama, email, password, tahun lahir, dan persetujuan Syarat & Privasi. Usia di bawah 13 tahun (dihitung dari tahun lahir) wajib mengisi email orang tua, dan akun aktif setelah orang tua menyetujui lewat link di email. Akun dibuat setelah kode 6 digit dari email dimasukkan (anti-bot).
- Setiap akun punya **ID numerik unik** yang dipakai untuk saling menambah teman.
- Masuk dengan email dan password, lalu memasukkan kode 6 digit yang dikirim ke email (anti-bot). Kode berlaku 10 menit dan hanya bisa dipakai sekali. Sesi berlaku 7 hari.
- Lupa password lewat email (perlu email terkirim), ganti password dari Profil.
- Verifikasi email (opsional, lewat link email; bisa kirim ulang).
- Mode anak (di bawah 13 tahun): anak tidak bisa chat, menelepon, membuat grup atau status, atau bergabung ke saluran. Anak hanya bisa chat dengan anak lain yang saling menyimpan ID. Pengguna 13 tahun ke atas tidak bisa dihubungi anak di bawah 13 tahun.
- Hapus akun sendiri.
- Kunci aplikasi: kunci layar lokal di perangkat memakai sidik jari atau PIN (WebAuthn).
- Batas percobaan masuk dan pendaftaran untuk mengurangi penyalahgunaan.

### Chat
- Chat pribadi dengan teman yang sudah disimpan ID-nya.
- Kirim teks, foto, video, audio, stiker, dan pesan suara.
- Foto atau video **sekali lihat**: hilang dari penyimpanan setelah dibuka.
- Edit dan hapus pesan, reaksi emoji pada pesan.
- Pin pesan dan pin chat.
- Indikator sedang mengetik dan status online / terakhir dilihat (bisa diatur di privasi).
- Pesan menghilang otomatis (pengaturan per chat).
- Pencarian chat atau ID.
- Pengaturan "Siapa yang bisa mengirim pesan ke aku": semua orang, atau hanya orang yang ID-nya sudah kamu simpan.
- Blokir pengguna dan lapor pengguna.

### Grup dan saluran
- Grup dengan anggota, ganti nama grup, ganti foto grup, keluar, dan kick anggota oleh pembuat.
- Saluran: hanya pemilik saluran yang bisa memposting. Pengguna lain bisa mengikuti.

### Panggilan suara dan video
- Panggilan suara dan video langsung dari browser (WebRTC).
- Sinyal panggilan lewat server NOVA. Panggilan hanya bisa masuk dari orang yang sudah disimpan oleh penerima.
- Riwayat panggilan (masuk, keluar, terjawab, atau tidak terjawab).
- Untuk panggilan antar jaringan yang ketat (misalnya 4G ke WiFi kantor), perlu server TURN (lihat variabel lingkungan).

### Status (story)
- Status teks, foto, atau video yang tampil 24 jam.
- Atur siapa yang bisa melihat status: semua yang menyimpan ID-mu, atau pilihan lain di pengaturan privasi.

### Profil dan privasi
- Foto profil, foto sampul, nama, status, dan ID.
- Profil publik (bisa dimatikan).
- Pengaturan privasi: siapa yang bisa melihat story, siapa yang bisa melihat terakhir dilihat dan status online, dan siapa yang bisa mengirim pesan.

### Notifikasi
- Notifikasi push lewat Web Push (VAPID). Kunci VAPID dibuat otomatis oleh server dan disimpan di database.
- Di iPhone, notifikasi web hanya berjalan setelah situs ditambahkan ke Layar Utama.

### Tampilan pribadi
- Tema warna per akun (beberapa preset, warna aksen, warna teks, dan pilihan font). Tema tersimpan di akun, jadi sama di semua perangkat.
- Latar belakang dari foto atau video (diunggah ke Cloudinary), dengan atur kepekatan dan blur.
- Animasi untuk kartu dan baris chat: muncul pelan, pop, geser naik, atau mengambang, dengan kecepatan yang bisa diatur.
- Gaya baris chat: warna kartu, bentuk sudut, garis tepi, dan bayangan.

### Musik
- **Lagu saya:** setiap akun bisa menambah sampai 30 lagu (MP3, M4A, AAC, OGG, atau WAV), maksimal 12 MB per lagu. Lagu diunggah ke Cloudinary dan diputar di pemutar dashboard.
- Pemutar muncul di bagian atas dashboard dan tetap ada saat pindah tab. Ada tombol putar, jeda, sebelumnya, berikutnya, dan geser posisi.
- Toggle "Putar musik di dashboard" untuk menghidupkan atau mematikan musik.
- **Perpustakaan lagu bebas:** lagu berlisensi bebas (CC0, CC BY, CC BY-SA, CC BY-NC, CC BY-NC-SA, atau Public Domain) yang bisa diputar semua pengguna. Hanya pemilik yang bisa menambah lagu, dan setiap lagu wajib punya nama artis dan link sumber untuk atribusi. Maksimal 200 lagu.

### Stiker dan lainnya
- Stiker buatan sendiri yang bisa dipakai di chat.
- Bisa dipasang di layar utama HP sebagai aplikasi (PWA) lewat manifest dan service worker.
- Pengumuman berjalan di bagian atas beranda, bisa diubah oleh owner.

### Panel owner
- Statistik pengguna, aktivitas, dan log audit.
- Kelola pengguna: verifikasi (centang biru), badge, peran, blokir, bisukan, dan peringatan.
- Kelola laporan dan grup/saluran.
- Pengumuman, banner, dan mode pemeliharaan.
- Status keamanan (apakah enkripsi, email, Cloudinary, dan TURN sudah diisi).
- Statistik negara dan petunjuk VPN (data dari alamat IP saat masuk, hanya untuk owner).

---

## Cara kerja NOVA

### Gambaran besar

```
Browser (HP / laptop)
  ├─ index.html, login.html, dashboard.html   → halaman
  ├─ script.js, style.css, theme-boot.js      → logika dan tampilan
  └─ panggil API /api/...  ───────────────┐
                                           ▼
                                   app.py (Flask)
                                   ├─ database (SQLAlchemy)  → SQLite (lokal) / PostgreSQL (Neon)
                                   ├─ Cloudinary            → foto, video, lagu (upload langsung dari browser)
                                   ├─ Resend / SMTP         → email verifikasi dan lupa password
                                   ├─ Web Push              → notifikasi
                                   └─ STUN / TURN           → sambungan panggilan
```

### Frontend
- Semua halaman adalah file HTML, CSS, dan JavaScript biasa. Tidak ada framework.
- `dashboard.html` adalah aplikasi utama: tab Chat, Pembaruan, Panggilan, dan Profil.
- `theme-boot.js` menerapkan tema dan latar sebelum halaman tampil, supaya tidak berkedip. File ini terpisah karena aturan keamanan (CSP) melarang script inline.
- Aplikasi bisa dipasang di layar utama HP (PWA) lewat `manifest.json` dan `sw.js`.

### Backend
- `app.py` berisi semua endpoint `/api/...` dan logika server. Untuk halaman statis, server hanya menyajikan file yang ada dalam daftar `PUBLIC_FILES`.
- Setiap request yang butuh login memakai token berbentuk `Authorization: Bearer <token>`. Token ditandatangani dengan `SECRET_KEY` dan otomatis tidak berlaku lagi setelah password diganti.
- Batas pemakaian (rate limit) disimpan di tabel `rate_hits`.

### Database
- Tabel dibuat otomatis saat aplikasi pertama kali jalan (`create_all`). Kolom baru untuk tabel yang sudah ada ditambahkan otomatis lewat `_patch_column`.
- Lokal: `sqlite:///nova.db` (file `nova.db` dibuat di folder proyek).
- Produksi: PostgreSQL, misalnya Neon, lewat `DATABASE_URL`. SQLite tidak cocok untuk Vercel karena penyimpanannya tidak permanen.
- Tabel utama: `users`, `profiles`, `profile_ext`, `contacts`, `messages`, `msg_meta`, `msg_edit`, `reactions`, `typing`, `rooms`, `room_members`, `room_ext`, `stories`, `calls`, `media`, `stickers`, `blocks`, `reports`, `push_subs`, `priv_pref`, `chat_pref`, `chat_pin`, `disappear`, `app_settings` (tema, musik on/off, VAPID, dan pengaturan lain), `music_track`, `lib_track`, `audit_log`, `user_meta`, `roles`, `user_flags`, `email_ok`, `pw_changes`, `geo`, `rate_hits`.

### Real-time (long polling)
- Pesan baru, panggilan, dan perubahan lain diambil lewat `/api/poll`. Browser menahan request selama beberapa detik sampai ada data baru, lalu meminta lagi.
- Ini dipilih karena Vercel tidak mendukung WebSocket. Konsekuensinya, pesan bisa tertunda beberapa detik.

### Panggilan (WebRTC)
- Browser membuat sambungan langsung (peer-to-peer) memakai WebRTC.
- Server hanya meneruskan sinyal (offer, answer, dan ICE candidate) lewat pesan bertipe `sig`.
- Server STUN default Google dipakai di awal. Untuk sambungan yang tidak bisa tembus langsung, dipakai server TURN (relay), yang diatur lewat variabel lingkungan.

### Media dan penyimpanan
- Dengan Cloudinary: browser meminta tanda tangan upload dari server (`/api/media/new`, `/api/theme/sign`, `/api/music/sign`, `/api/library/sign`), lalu mengunggah file langsung ke Cloudinary. Server memeriksa hasilnya lewat Admin API (ukuran, format, durasi) sebelum menyimpannya.
- Tanpa Cloudinary: foto dan audio kecil disimpan di database. Video dan lagu butuh Cloudinary.
- Berkas yang ditolak atau sudah tidak dipakai dihapus dari Cloudinary.

### Email
- Kalau `RESEND_API_KEY` diisi, email dikirim lewat Resend. Kalau tidak, bisa lewat SMTP (`SMTP_HOST`, `SMTP_USER`, `SMTP_PASS`, dan `MAIL_FROM`).
- Dipakai untuk kode masuk dan daftar (anti-bot), verifikasi email, dan lupa password. Kalau email belum diatur, kode masuk dan daftar dilewati dan login langsung memberi sesi. Mode ini hanya untuk percobaan lokal, jangan dipakai di produksi.

### Notifikasi push
- Browser mendaftarkan langganan ke `/api/push/subscribe`. Server mengirim notifikasi dengan Web Push (RFC 8030, 8291, dan 8292) memakai kunci VAPID yang dibuat otomatis.

### Keamanan dan enkripsi
- Password disimpan dalam bentuk hash bcrypt. Kode email disimpan dalam bentuk HMAC, berlaku 10 menit, dan hangus setelah 5 kali salah.
- Isi pesan teks dienkripsi di database dengan kunci dari `DATA_KEY` (Fernet). Kalau `DATA_KEY` kosong, pesan disimpan tanpa enkripsi.
- Ini **bukan** enkripsi ujung-ke-ujung. Server bisa membaca isi pesan. Panel owner menampilkan status enkripsi.
- Header keamanan (Content-Security-Policy) dipasang untuk semua respons. Script inline dilarang.
- Panggilan hanya dari kontak yang sudah disimpan, dan pesan bisa dibatasi dengan pengaturan privasi.

---

## Cara pakai untuk pengguna

1. **Daftar** di halaman masuk. Isi nama, email, password, tahun lahir, lalu centang persetujuan. Masukkan kode 6 digit yang dikirim ke email untuk menyelesaikan pendaftaran.
2. **Catat ID kamu** dari halaman Profil. ID ini dipakai teman untuk menambahkanmu.
3. **Tambah teman**: tekan tombol tambah di tab Chat, masukkan ID teman, lalu mulai chat.
4. **Chat, telepon, dan video call** langsung dari tab Chat. Panggilan hanya bisa masuk dari teman yang sudah menyimpan ID-mu.
5. **Pasang status** dari tab Pembaruan, lalu tentukan siapa yang bisa melihatnya.
6. **Atur tampilan** di Profil: tema, latar, animasi, dan gaya baris chat.
7. **Tambah lagu** di Profil, bagian MUSIK, lalu tekan "Lagu saya". Lagu bisa diputar dari pemutar di atas daftar chat.
8. **Lupa password?** Pakai "Lupa password" di halaman masuk. Linknya dikirim ke email.

---

## Persyaratan

- **Python 3.10 atau lebih baru** (disarankan 3.11 atau 3.12).
- **Git** untuk mengunduh kode.
- Akun opsional untuk fitur lengkap: Cloudinary (foto, video, lagu), Resend atau SMTP (email), Neon atau PostgreSQL lain (database produksi), dan Vercel (hosting).

---

## Menjalankan di terminal

Langkahnya sama di semua sistem. Bedanya hanya perintah untuk membuat dan mengaktifkan virtual environment, serta cara mengisi variabel lingkungan.

### Windows (PowerShell)

```powershell
git clone https://github.com/DAYtzy/NOVA-Wawa.git
cd NOVA-Wawa
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

Kalau muncul pesan bahwa skrip tidak boleh dijalankan (execution policy), jalankan sekali:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

Lalu ketik `Y` dan Enter, kemudian ulangi `.\.venv\Scripts\Activate.ps1`.

### Windows (Command Prompt / CMD)

```bat
git clone https://github.com/DAYtzy/NOVA-Wawa.git
cd NOVA-Wawa
py -3 -m venv .venv
.venv\Scripts\activate.bat
pip install -r requirements.txt
python app.py
```

Kalau `python` tidak dikenali, install Python dari python.org dan centang **Add python.exe to PATH** saat instalasi.

### macOS (Terminal)

```bash
git clone https://github.com/DAYtzy/NOVA-Wawa.git
cd NOVA-Wawa
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 app.py
```

Kalau `python3` belum ada, install dari python.org atau lewat Homebrew (`brew install python`).

### Linux (Ubuntu / Debian)

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip git
git clone https://github.com/DAYtzy/NOVA-Wawa.git
cd NOVA-Wawa
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 app.py
```

### Linux (Fedora)

```bash
sudo dnf install -y python3 git
git clone https://github.com/DAYtzy/NOVA-Wawa.git
cd NOVA-Wawa
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 app.py
```

### Setelah server jalan

Buka browser dan kunjungi:

- `http://127.0.0.1:5000` untuk beranda
- `http://127.0.0.1:5000/login.html` untuk masuk atau daftar
- `http://127.0.0.1:5000/api/health` untuk mengecek server (harus menampilkan JSON)

Untuk menghentikan server, tekan **Ctrl+C** di terminal. Untuk keluar dari virtual environment, ketik `deactivate`.

Setiap kali mau menjalankan lagi, buka terminal di folder `NOVA-Wawa`, aktifkan `.venv` lagi, lalu jalankan `python app.py` (atau `python3 app.py`).

### Membuat kunci rahasia

Jalankan perintah ini di terminal (semua sistem, asal Python sudah terpasang):

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Hasilnya dipakai sebagai `SECRET_KEY` (minimal 16 karakter) dan `DATA_KEY` (minimal 24 karakter). Jalankan dua kali untuk dua kunci yang berbeda.

### Membuat file .env

`app.py` membaca file `.env` secara otomatis (lewat `python-dotenv`). Buat file bernama `.env` di folder `NOVA-Wawa`, di sebelah `app.py`:

```ini
SECRET_KEY=isi-kunci-acak-minimal-16-karakter
DATA_KEY=isi-kunci-acak-minimal-24-karakter
# DATABASE_URL=postgresql://... (opsional, kosong = pakai nova.db di folder proyek)
# RESEND_API_KEY=re_xxx
# MAIL_FROM=NOVA WAWA <no-reply@domainmu.com>
# CLOUDINARY_CLOUD_NAME=...
# CLOUDINARY_API_KEY=...
# CLOUDINARY_API_SECRET=...
```

Tanpa `.env` pun server tetap jalan untuk percobaan lokal. Tapi `SECRET_KEY` dan `DATA_KEY` sebaiknya diisi.

Cara mengisi variabel lewat terminal (hanya untuk sesi itu):

| Sistem | Perintah |
|---|---|
| Windows PowerShell | `$env:SECRET_KEY="..."` |
| Windows CMD | `set SECRET_KEY=...` |
| macOS / Linux | `export SECRET_KEY="..."` |

### Masalah umum

- **`No module named flask` atau `ModuleNotFoundError`**: virtual environment belum aktif. Aktifkan `.venv` dulu, lalu jalankan `pip install -r requirements.txt` lagi.
- **`Address already in use` atau port 5000 terpakai**: ada aplikasi lain di port 5000. Di macOS, matikan **AirPlay Receiver** di Pengaturan Sistem karena memakai port 5000. Di Windows, cari yang memakai port: `netstat -ano | findstr :5000`. Di Linux: `sudo lsof -i :5000`.
- **Email tidak terkirim**: `RESEND_API_KEY` atau SMTP belum diisi. Lihat panel owner, bagian status keamanan.
- **Kode tidak masuk ke email**: cek folder spam, lalu tunggu 60 detik dan minta kode baru. Di Resend, alamat `onboarding@resend.dev` hanya bisa mengirim ke email akun Resend kamu. Untuk mengirim ke Gmail orang lain, verifikasi domain di Resend lalu isi `MAIL_FROM` dengan alamat dari domain itu.
- **Upload foto/video/lagu gagal**: Cloudinary belum diisi.
- **Pesan tampil "[pesan terenkripsi: kunci belum diisi]"**: `DATA_KEY` berubah atau hilang setelah pesan dienkripsi. Pakai `DATA_KEY` yang sama seperti sebelumnya.
- **Mode `debug=True` di lokal**: hanya untuk pengembangan. Jangan dipakai di produksi.

---

## Variabel lingkungan

| Nama | Wajib? | Fungsi |
|---|---|---|
| `SECRET_KEY` | Disarankan (wajib di Vercel), minimal 16 karakter | Menandatangani token login. Tanpa ini, server lokal memakai kunci cadangan khusus komputer lokal. |
| `DATA_KEY` | Disarankan, minimal 24 karakter | Kunci enkripsi isi pesan di database. Kalau kosong, pesan tidak dienkripsi. |
| `DATABASE_URL` | Opsional | Default `sqlite:///nova.db`. Produksi: `postgresql://...` (misalnya Neon). |
| `PUBLIC_URL` | Opsional | Alamat situs, dipakai di link email dan Web Push. Kalau kosong, diambil dari alamat request. |
| `OWNER_IDS` | Opsional | ID owner, dipisah koma. Kalau kosong, akun pertama yang mendaftar jadi owner. |
| `VERIFIED_IDS` | Opsional | ID yang otomatis mendapat centang biru. |
| `ANNOUNCEMENT` | Opsional | Teks pengumuman awal di beranda. |
| `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET` | Opsional | Upload foto, video, dan lagu. Bisa juga diganti `CLOUDINARY_URL`. |
| `RESEND_API_KEY` | Opsional | Kirim email lewat Resend. |
| `MAIL_FROM` | Opsional | Alamat pengirim email. Default `NOVA WAWA <onboarding@resend.dev>`. |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS` | Opsional | Kirim email lewat SMTP, jika tidak pakai Resend. |
| `VAPID_SUBJECT` | Opsional | Kontak untuk Web Push (`mailto:...` atau URL). Default dari `PUBLIC_URL`. |
| `METERED_DOMAIN`, `METERED_API_KEY` | Opsional | Server TURN dari Metered untuk panggilan. |
| `TURN_URL`, `TURN_USER`, `TURN_PASS` | Opsional | Server TURN sendiri. `TURN_URL` bisa lebih dari satu, dipisah koma. |
| `VERCEL` | Diisi otomatis oleh Vercel | Menandai server berjalan di Vercel. |

---

## Deploy ke Vercel

1. Push kode ke repository GitHub (misalnya `DAYtzy/NOVA-Wawa`).
2. Buat database PostgreSQL di Neon, lalu salin connection string-nya ke `DATABASE_URL`.
3. Di Vercel, pilih **Add New > Project**, lalu import repository tersebut. Framework bisa dibiarkan default karena `vercel.json` sudah mengatur build Python dan route ke `app.py`.
4. Isi variabel lingkungan di **Settings > Environment Variables**, minimal `SECRET_KEY`, `DATA_KEY`, dan `DATABASE_URL`. Tambahkan variabel Cloudinary, email, dan TURN sesuai kebutuhan.
5. Deploy ulang setelah variabel diisi.

Catatan:
- `vercel.json` memakai region `sin1` (Singapura).
- Kalau `SECRET_KEY` belum diisi di Vercel, endpoint `/api/...` mengembalikan pesan konfigurasi (HTTP 503).
- Untuk mengganti kode, cukup push ke GitHub. Vercel deploy otomatis.

---

## Struktur folder

| File | Fungsi |
|---|---|
| `app.py` | Semua endpoint API dan logika server. Dijalankan dengan `python app.py`. |
| `database.py` | Model tabel dan koneksi database. |
| `security.py` | Enkripsi isi pesan (`DATA_KEY`), header keamanan (CSP), dan helper rate limit. |
| `mailer.py` | Kirim email lewat Resend atau SMTP. |
| `push.py` | Web Push: kunci VAPID, enkripsi payload, dan pengiriman. |
| `tzmap.py` | Pemetaan zona waktu ke kode negara, untuk petunjuk negara dan VPN di panel admin. |
| `index.html` | Beranda. |
| `login.html` | Masuk dan daftar. |
| `dashboard.html` | Aplikasi utama: Chat, Pembaruan, Panggilan, dan Profil. |
| `forgot.html`, `reset.html`, `verify.html` | Lupa password, reset password, dan verifikasi email. |
| `terms.html`, `privacy.html`, `about.html` | Syarat, kebijakan privasi, dan halaman tentang. |
| `script.js` | Logika frontend dashboard. |
| `style.css` | Gaya tampilan, termasuk animasi dan pemutar musik. |
| `theme-boot.js` | Menerapkan tema dan latar sebelum halaman tampil. |
| `sw.js`, `manifest.json`, `icon-192.png`, `icon-512.png` | PWA: install ke layar utama dan service worker. |
| `logo.png` | Logo. |
| `vercel.json` | Konfigurasi deploy Vercel. |
| `requirements.txt` | Dependensi Python. |
| `TODO.md` | Daftar pekerjaan dan catatan perbaikan. |

File lain yang bisa dibersihkan: `requirements-1.txt` (isinya sama dengan `requirements.txt`), `app.zip` (backup lama), dan `qrcode.js` (tidak dipakai).

---

## Endpoint API

Semua endpoint di bawah `/api/`. Endpoint yang butuh login memakai header `Authorization: Bearer <token>`.

| Kelompok | Endpoint utama |
|---|---|
| Akun | `POST /register`, `POST /login`, `GET /me`, `POST /profile`, `POST /password`, `POST /account/delete` |
| Lupa password dan email | `POST /forgot`, `POST /reset`, `POST /email/verify`, `POST /email/resend` |
| Kontak dan pemblokiran | `GET/POST /contacts`, `GET/POST /blocks`, `POST /blocks/<pid>` |
| Chat | `GET /chats`, `GET /history`, `GET /poll`, `POST /send`, `POST /typing`, `POST /voice`, `POST /messages/<id>/edit`, `POST /messages/<id>/delete`, `POST /messages/<id>/react`, `POST /disappear` |
| Pin | `GET/POST /pins`, `GET/POST /chatpins` |
| Media | `POST /media/new`, `POST /media/<mid>/ready`, `POST /media/<mid>/open`, `POST /media/<mid>/done`, `POST /media/meta`, `GET /media/<mid>/file` |
| Stiker | `GET /stickers/<sid>`, `POST /stickers` |
| Grup dan saluran | `GET/POST /rooms`, `POST /rooms/<id>/join`, `POST /rooms/<id>/leave`, `POST /rooms/<id>/members`, `POST /rooms/<id>/kick`, `POST /rooms/<id>/rename`, `POST /rooms/<id>/avatar`, `DELETE /rooms/<id>` |
| Status | `GET/POST /stories` |
| Panggilan | `GET /calls`, `GET /ice` (server STUN/TURN) |
| Notifikasi push | `GET /push/key`, `POST /push/subscribe`, `POST /push/unsubscribe`, `POST /push/test` |
| Laporan | `POST /reports` |
| Presence | `GET /presence` |
| Tema | `GET/POST /theme`, `POST /theme/sign`, `POST /theme/discard` |
| Musik pribadi | `GET/POST /music`, `POST /music/toggle`, `POST /music/sign`, `POST /music/delete` |
| Perpustakaan lagu bebas | `GET/POST /library`, `POST /library/sign`, `POST /library/delete` |
| Kesehatan | `GET /health` |
| Panel owner | `GET /admin/stats`, `GET /admin/users`, `POST /admin/users/<pid>/verify`, `POST /admin/users/<pid>/block`, `POST /admin/users/<pid>/mute`, `POST /admin/users/<pid>/warn`, `POST /admin/users/<pid>/role`, `POST /admin/users/<pid>/badge`, `POST /admin/announce`, `POST /admin/banner`, `POST /admin/maint`, `GET /admin/reports`, `GET /admin/rooms`, `GET /admin/security`, `GET /admin/audit`, `GET /admin/activity`, `GET /admin/geo`, `GET /admin/health` |

---

## Owner dan panel admin

- Kalau `OWNER_IDS` kosong, **akun pertama yang mendaftar otomatis jadi owner**.
- Untuk menentukan owner sendiri, isi `OWNER_IDS` dengan ID akun (dipisah koma), lalu jalankan ulang server.
- Owner melihat tombol panel admin di Profil. Di sana ada statistik, pengelolaan pengguna, laporan, pengumuman, banner, mode pemeliharaan, dan status keamanan.
- Owner adalah satu-satunya yang bisa menambah lagu ke perpustakaan lagu bebas.

---

## Batasan dan catatan

- **Bukan enkripsi ujung-ke-ujung.** Pesan dienkripsi di database, tapi server bisa membacanya. Pengguna perlu tahu ini sebelum membagikan data sensitif.
- **Real-time lewat long polling.** Pesan bisa tertunda beberapa detik. Ini batasan Vercel, bukan bug.
- **Panggilan antar jaringan butuh TURN.** Tanpa TURN, panggilan dari jaringan seluler ke WiFi kantor atau kampus sering gagal.
- **Notifikasi di iPhone** hanya berjalan setelah situs ditambahkan ke Layar Utama.
- **Musik dan latar video** memakai Cloudinary. Tanpa Cloudinary, fitur ini tidak tersedia.
- **Pemutar musik** hanya berjalan selama halaman terbuka. Kalau halaman ditutup, musik berhenti.
- **Perpustakaan lagu bebas** hanya boleh diisi lagu yang benar-benar berlisensi CC atau Public Domain. Pemilik bertanggung jawab memeriksa lisensinya. Atribusi (artis dan sumber) wajib dicantumkan.
- **Batas penyimpanan Cloudinary** bisa habis kalau pengguna banyak mengunggah. Pantau pemakaian di dashboard Cloudinary.
- **SQLite lokal** cocok untuk percobaan. Untuk pengguna sungguhan, pakai PostgreSQL.
- **Usia dihitung dari tahun lahir saja**, jadi bisa meleset sampai setahun. Remaja 13 sampai 17 tahun masih bisa chat dengan orang dewasa seperti biasa.
- **Kode email bukan CAPTCHA.** Bot yang memakai email sekali pakai atau banyak akun email tetap bisa lolos. Kalau serangan masih terjadi, tambahkan CAPTCHA (misalnya Cloudflare Turnstile).

---

## Keamanan repo

Tambahkan file `.gitignore` di folder proyek supaya rahasia dan file lokal tidak ikut terunggah:

```gitignore
.env
.venv/
__pycache__/
*.pyc
*.db
```

Jangan pernah menaruh `SECRET_KEY`, `DATA_KEY`, API key Cloudinary, atau password email di kode atau di README. Simpan di `.env` (lokal) atau di Environment Variables Vercel.

---

## Lisensi

Belum ada file `LICENSE` di repository ini. Kalau ingin membuka kode untuk dipakai dan dikembangkan orang lain, tambahkan lisensinya (misalnya MIT) sebagai file `LICENSE`.
