# Lectryx (Lecture + Matrix) — All-in-One Academic Workspace

> **Proyek Pemrograman Web — Prodi Informatika, Fakultas Teknologi Informasi, UNU Yogyakarta (2026)**  
> Aplikasi web *campus-agnostic* berbasis **Python 3.12 + Flask** untuk mengatasi fragmentasi aplikasi perkuliahan (*app fatigue*) dengan menyatukan jadwal kuliah, penjaga absen 75% UAS, radar tenggat tugas, brankas materi kuliah, kolaborasi kelompok, dan mode persiapan ujian dalam satu ruang kerja terpadu.

---

## Fitur Utama (8 Modul Terintegrasi)
1. **Campus Sync Hub (`/campus`)** — Grid jadwal Senin–Sabtu, impor KRS `.csv` & `.ics` atomik (validasi Pydantic v2 + laporan nomor baris galat), pelacak presensi 1-klik (`HADIR | IZIN | SAKIT | ALPHA`) dengan **guard ambang batas <75% UAS**, serta log perubahan jam/ruang kelas.
2. **Unified Deadline Radar (`/radar`)** — Agregasi tugas (`GCLASSROOM | STUDY_MATRIX | MANUAL`), 3 mode tampilan (**Kanban Board**, **Timeline**, **Urgency Radar**), catatan revisi (`revision_log`), sinkronisasi Google Classroom mode lokal, serta pengingat otomatis **H-3, H-1, Hari-H** via **APScheduler**.
3. **Academic Knowledge Vault (`/vault`)** — Hierarki `Semester → Mata Kuliah → Pertemuan 1–16`, unggah berkas (`PDF/PPT/DOCX`), tautan eksternal, editor catatan **Markdown** (aman dengan sanitasi `bleach`), dan tagging `#UTS`, `#UAS`, `#Praktikum`, `#Penting`.
4. **Study Matrix (`/teams`)** — Ruang kerja proyek kelompok dengan otorisasi keanggotaan ketat (`403` untuk non-anggota), undangan tautan/email kampus, pusat tautan Google Docs & GitHub, sub-tugas + PIC + bobot progres otomatis, dan sinkronisasi otomatis ke Deadline Radar anggota.
5. **Exam Prep Mode & Arsip Semester (`/exam-prep`, `/archive`)** — Layar fokus bebas distraksi filter `#UTS` / `#UAS` per mata kuliah, plus **Arsip Semester 1-Klik** (`is_archived = True`, mode *read-only* namun tetap terindeks pencarian).
6. **Dashboard Analitik & Workload Meter (`/dashboard`)** — Kelas berlangsung + tombol **Catat Hadir** cepat, 4 KPI utama, grafik **Kepadatan Tugas (7 Hari)**, kartu hitam peringatan **Absen <75%**, 3 tugas terdekat, dan progress ring kelompok.
7. **Command Palette (`Ctrl+K`) & Quick Capture** — Pencarian instan global lintas mata kuliah, berkas, isi Markdown, tugas, dan tim; serta modal **Catat Cepat (<5 detik)**.
8. **PWA Offline-Ready & Keamanan** — `manifest.json`, Service Worker (`sw.js`), halaman `/offline`, CSRF protection, hashing password Werkzeug, validasi URL anti-XSS, dan isolasi konfigurasi via `.env`.

---  

## Desain UI/UX Resmi
Menggunakan palet ketat 3 warna sesuai desain Figma Lectryx:
- **Primary Violet**: `#7523C0`
- **Pure White**: `#FFFFFF`
- **Obsidian Black**: `#000000`
- Tipografi: **Plus Jakarta Sans** (responsif Mobile BottomNav + FAB `+` & Desktop Sidebar).

---

## Mode 100% Gratis & Open-Source (`USE_FREE`)
Aplikasi berjalan penuh **tanpa biaya dan tanpa kartu kredit**:
- **Database default**: SQLite lokal (`instance/lectryx.db`) — otomatis beralih ke PostgreSQL bila `DATABASE_URL` diisi.
- **Penyimpanan berkas**: Local Disk Storage (`instance/uploads/`).
- **Notifikasi**: In-App Notification Log + APScheduler lokal.

---

## Cara Menjalankan Secara Lokal (Windows PowerShell)

```powershell
# 1. Masuk ke folder proyek
cd D:\lectryx

# 2. (Opsional) Salin template konfigurasi
Copy-Item .env.example .env

# 3. Jalankan server lokal memakai virtual environment yang sudah terpasang
.\.venv\Scripts\python.exe wsgi.py
```

Buka browser di **`http://127.0.0.1:5000`**.
 
### Akun Demo Siap Pakai
Di halaman Landing atau Login (`/auth/login`), klik tombol **"Masuk Akun Demo (Zaki — Ganjil 2026)"** (atau login manual dengan `zaki@unu-jogja.ac.id` / `lectryx2026` setelah menekan demo 1x).

---

## Menjalankan Pengujian Otomatis (`pytest`)
Mencakup 7 Skenario Pengujian Wajib (Tabel 7 Makalah: T1–T7), PWA/Healthcheck, dan uji keamanan (IDOR, XSS URL, Archive Guard):

```powershell
.\.venv\Scripts\python.exe -m pytest -v
``` 

---

## Menjalankan dengan Docker (Opsional)

```powershell
# Jalankan Lectryx (SQLite lokal + Gunicorn)
docker build -t lectryx:latest .
docker run -p 5000:5000 -e SECRET_KEY=rahasia-anda lectryx:latest

# Atau jalankan Lectryx + PostgreSQL lokal via Docker Compose
docker compose up --build
```
# lectryx
