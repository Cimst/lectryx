# Product Requirements Document (PRD) — Lectryx (Lecture + Matrix)

> **Status:** Final (Siap Handoff ke `dev-architect`, `dev-uiux`, & `dev-qa`)  
> **Referensi:** Makalah Perancangan Aplikasi Web *Lectryx (Lecture + Matrix): All-in-One Academic Workspace dan Campus Sync Platform Berbasis Python Flask* (Prodi Informatika, FTI, UNU Yogyakarta, 2026)  
> **Stack Acuan:** Python 3.12+ Flask (Blueprints, Jinja2), Tailwind CSS + HTMX / Alpine.js, Pydantic, Flask-Login + Authlib (Google OAuth 2.0 Read-Only + Lokal), SQLAlchemy + Flask-Migrate (PostgreSQL / SQLite fallback lokal), APScheduler, Gunicorn, PWA (Manifest & Service Worker)

## 1. Ringkasan Produk & Pemetaan Masalah (M1–M4)
- **M1 (Fragmentasi Aplikasi / App Fatigue):** Campus Sync Hub, Study Matrix, dan integrasi Google Classroom (read-only) dalam satu dashboard.
- **M2 (Notifikasi & Deadline Tercecer):** Unified Deadline Radar (Timeline, Kanban, Urgency Radar), `revision_log`, & APScheduler (H-3, H-1, Hari-H).
- **M3 (Arsip Akademik Tidak Terpusat):** Academic Knowledge Vault (`Semester -> Mata Kuliah -> Pertemuan 1–16`), Markdown Editor, Tagging, & Arsip Semester 1-Klik.
- **M4 (Alur Kerja Terputus):** Single Source of Truth pada entitas `Course`; Sub-tugas Study Matrix otomatis masuk Deadline Radar; Tag `#UTS/#UAS` otomatis masuk Exam Prep Mode; `Ctrl+K` global.

## 2. Batasan Tegas (Out-of-Scope)
- Tidak ada pembayaran UKT / tagihan keuangan kampus.
- Tidak ada pengisian KRS resmi ke server SIAKAD kampus.
- Tidak ada portal penilaian dosen / KHS resmi.
- Integrasi Google Classroom bersifat **read-only**.

## 3. Delapan Modul Fungsional (P0)
1. **Campus Sync Hub (M1, M4):** Grid jadwal Senin–Sabtu berkode warna, tambah kelas cepat, impor KRS `.csv` & `.ics` dengan validasi Pydantic + laporan nomor baris galat, pelacak presensi 1-klik (`HADIR | IZIN | SAKIT | ALPHA`) + guard `<75%` (status Waspada & Alert UAS otomatis), log perubahan jam/ruang kelas.
2. **Unified Deadline Radar (M2, M4):** Agregasi tugas (`GCLASSROOM | STUDY_MATRIX | MANUAL`) + label sumber + `revision_log`, 3 mode tampilan (Timeline, Kanban Board `TODO | IN_PROGRESS | DONE`, Urgency Radar), pengingat H-3 / H-1 / Hari-H via APScheduler, sync Google Classroom read-only (dengan fallback lokal bila kredensial `.env` kosong).
3. **Academic Knowledge Vault (M3, M4):** Hierarki `Semester -> Mata Kuliah -> Pertemuan 1–16`, unggah berkas PDF/PPT/DOCX (Object Storage / lokal fallback), tautan Drive/YouTube, editor Markdown (code block, tabel, checklist), tagging `#UTS`, `#UAS`, `#Praktikum`, `#Penting`.
4. **Study Matrix Kolaborasi Tim (M1, M4):** Ruang proyek kelompok, undangan tautan/email kampus, otorisasi berbasis keanggotaan tim (`403` untuk non-anggota), sub-tugas + PIC + bobot progres + persentase otomatis, sinkronisasi otomatis sub-tugas ke Deadline Radar anggota terkait, pusat tautan Google Docs & GitHub.
5. **Exam Prep Mode & Semester Archive:** Layar fokus bebas distraksi menghimpun materi & catatan `#UTS` / `#UAS` per mata kuliah; Arsip Semester 1-Klik (`is_archived = True`, read-only penuh namun tetap terindeks).
6. **Dashboard Analitik & Workload Meter:** Agenda hari ini (kelas sedang berlangsung + tombol Catat Hadir cepat), rata-rata kehadiran, jumlah tugas belum dikumpulkan, jumlah file materi, progres kelompok, alert Absen `<75%`, 3 tugas terdekat, dan grafik **Workload Meter 7 Hari**.
7. **Command Palette (`Ctrl+K`) & Quick Capture:** Pencarian instan global lintas mata kuliah, berkas, catatan Markdown, tugas, dan ruang tim (termasuk arsip); modal Quick Capture `<5 detik` langsung ke Deadline Radar.
8. **PWA Offline-Ready & Keamanan Akses:** `manifest.json` + Service Worker (cache luring jadwal harian), Flask-Login + Authlib (Google OAuth 2.0 read-only + akun lokal), proteksi CSRF & otorisasi.

## 4. Matriks 7 Skenario Pengujian Wajib (Tabel 7 Makalah)
- **T1:** Login + impor `krs_ganjil_2026.csv` (7 MK valid) -> 7 MK tersimpan + Pertemuan 1–16 terbentuk -> Dashboard Hub.
- **T2:** Unggah `.csv` rusak (kolom jam/kode kosong) -> Pydantic tolak atomik + tampilkan nomor baris galat.
- **T3:** Catat 5 Hadir & 2 Alpha pada *Jaringan Komputer* -> rasio 71%, status Waspada, Alert Batas UAS `<75%` muncul.
- **T4:** Tugas sumber `GCLASSROOM` tenggat H-1, ubah status di Kanban (`TODO -> IN_PROGRESS -> DONE`), verifikasi job APScheduler memicu reminder H-1.
- **T5:** Unggah `Slide_3NF_BCNF.pdf` tag `#UTS`, cari `"3NF"` via `Ctrl+K` -> muncul instan.
- **T6:** Study Matrix tetapkan sub-tugas `"UI Vault"` ke anggota dengan tenggat H-2 -> progres tim update otomatis & tampil di Deadline Radar anggota (`STUDY_MATRIX`).
- **T7:** Exam Prep filter `#UTS` tampil fokus, klik Arsip Semester 1-Klik -> semester lama `is_archived = True` (`read-only`) namun tetap terindeks.
