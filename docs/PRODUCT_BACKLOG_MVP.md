# Product Backlog MVP & Rencana Kerja PM — Lectryx (Revisi Python Django 5)

> **Tim Pengembang:** Prodi Informatika — FTI UNU Yogyakarta (2026)  
> **Konsep Revisi:** Web LMS Mandiri berbasis **Python Django 5.x** (menggantikan koneksi API SIAKAD & EdLink yang berbayar), 2 peran inti MVP (**Admin** & **Mahasiswa**), tetap terintegrasi **Google OAuth 2.0 (Django Allauth)** & **Google Classroom API (read-only)**.

## 1. Penetapan Peran MVP (RBAC)
- **Admin (`is_staff=True`)**: Akses `/admin/` (Django Admin) & `/panel-admin/` — CRUD Semester, Mata Kuliah, Jadwal, Akun Mahasiswa, Enrollment (`filter_horizontal`), monitoring presensi `<75%`, verifikasi pengajuan izin, dan Arsip Semester 1-Klik.
- **Mahasiswa (`is_staff=False`)**: Akses Portal LMS & PWA (`/dashboard/`, `/campus/`, `/radar/`, `/vault/`, `/teams/`, `/exam-prep/`, `/kalender/`, `/kelas/`, `/obrolan/`, `/akademik/`). Ditolak (`403`/redirect) bila mengakses `/admin/` atau `/panel-admin/`.
- **Out-of-Scope MVP**: Peran Dosen terpisah (pasca-MVP), pembayaran UKT, penerbitan KHS/transkrip resmi kampus, dan validasi yudisium.

## 2. Product Backlog MVP (PB-01 s.d. PB-07 — Tabel 6 Makalah)
| Kode | Epic / Modul Backlog | Prioritas | Target Sprint | Status |
| :--- | :--- | :---: | :---: | :---: |
| **PB-01** | Setup Django 5, ORM & Django Allauth (GAuth + RBAC Admin/Mahasiswa) | Tinggi (MVP) | M3–M4 | ✅ Selesai |
| **PB-02** | Panel Django Admin & Monitoring Admin (Master Data & Enrollment) | Tinggi (MVP) | M3–M4 | ✅ Selesai |
| **PB-03** | LMS Jadwal Mingguan & Presensi Guard 75% | Tinggi (MVP) | M5–M7 | ✅ Selesai |
| **PB-04** | Academic Knowledge Vault (PDF/Markdown/#UTS) & Pencarian `Ctrl+K` | Tinggi (MVP) | M5–M7 | ✅ Selesai |
| **PB-05** | Integrasi Google Classroom API (Read-Only) & Unified Deadline Radar | Tinggi (MVP) | M8–M9 | ✅ Selesai |
| **PB-06** | Study Matrix (Auto-Sync PIC), Exam Prep, Flashcard & Arsip 1-Klik | Sedang (MVP) | M10–M11 | ✅ Selesai |
| **PB-07** | Django TestCase (T1–T7), Deployment Gunicorn & Slide Presentasi PPT | Tinggi (Final) | M12 | ✅ Selesai |
