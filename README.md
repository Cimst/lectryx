# Lectryx (Lecture + Matrix) — Platform LMS Mandiri Berbasis Python Django 5

> **Proyek Pemrograman Web — Prodi Informatika, Fakultas Teknologi Informasi, UNU Yogyakarta (2026)**  
> Migrasi penuh dari Python Flask menuju **Python Django 5.x** sebagai Web LMS Mandiri (tanpa ketergantungan API SIAKAD/EdLink berbayar), dilengkapi **Django Admin**, **Django ORM**, **Django Allauth (Google OAuth 2.0 + Google Classroom API)**, **RBAC 3-Role (Admin, Dosen, Mahasiswa)**, **Absensi QR Dinamis 10 Detik (anti titip absen)**, serta antarmuka 3 warna persis desain Figma (`#7523C0`, `#FFFFFF`, `#000000`).

## Cara Menjalankan Lokal (100% Gratis)
```powershell
cd D:\lectryx
.\.venv\Scripts\python.exe manage.py runserver
```
Buka **`http://127.0.0.1:8000`** di browser Anda.

### Portal Login Terpisah & Akun Demo Siap Pakai (Mode Lokal / `DEBUG=true`)
- **Portal Mahasiswa** (`/auth/login/`): `zaki` / `lectryx2026` (atau `novisa` / `lectryx2026`) → melihat kelas & scan QR absensi 10 detik
- **Portal Dosen** (`/auth/login/dosen/`): `dosen` / `dosen123` (pengampu `IF304`) atau `dosen_siti` / `dosen123` (pengampu `IF302`) → khusus menampilkan kode QR absensi dinamis 10 detik
- **Portal Admin** (`/auth/login/admin/`): `admin` / `admin123` → membuat kelas, memasukkan mahasiswa ke kelas yang sesuai (`/panel-admin/`), serta akses penuh `/admin/` Django Admin

## Menjalankan Pengujian Otomatis (`Django TestCase` T1–T21)
```powershell
cd D:\lectryx
.\.venv\Scripts\python.exe manage.py test lms -v 2
```

## Slide Presentasi Laporan Hasil Kerja (PPT)
Tersedia langsung di `D:\lectryx\docs\Presentasi_Lectryx_Django_LMS.pptx`.
