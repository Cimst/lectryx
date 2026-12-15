# DESIGN_SYSTEM.md — Lectryx UI/UX Specification

## 1. Palet Resmi 3 Warna Ketat (JANGAN gunakan warna di luar 3 warna ini!)
- **Primary Violet:** `#7523C0` (Aksi utama, Hero Card, Tab/Menu Aktif, Bar Chart normal, FAB `+`, Avatar, Progress Ring)
- **Pure White:** `#FFFFFF` (Latar kanvas utama, Card surface, Teks kontras pada latar Ungu & Hitam)
- **Obsidian Black:** `#000000` (Teks utama, Alert Card `<75%`, CTA Gelap `Catat Hadir`, Puncak Bar Chart, Badge `Besok/Mendesak`)
- **Violet Tint 12%:** `rgba(117, 35, 192, 0.12)` (Chip, hover state, icon container, tag `#UTS`/`#UAS`, tombol `Upload Jadwal KRS`)
- **Violet Tint 4%-6%:** `rgba(117, 35, 192, 0.04)` (Sidebar Desktop), `rgba(117, 35, 192, 0.06)` (Kartu Progres Tim)
- **Neutral Surface 3%:** `#F7F7F7` / `rgba(0, 0, 0, 0.03)` (Secondary card, search bar pill, badge `Google Classroom`)
- **Border Subtle:** `rgba(0, 0, 0, 0.09)`
- **Text Muted:** `rgba(0, 0, 0, 0.58)`

## 2. Tipografi & Elevation
- **Font:** `Plus Jakarta Sans` (400, 500, 600, 700, 800)
- **Radius:** `8px (sm)`, `12px (md)`, `16px (lg)`, `24px (xl)`, `999px (pill)`
- **Shadows:** `Shadow/Card: 0 4px 16px rgba(0, 0, 0, 0.06)` | `Shadow/BrandGlow: 0 10px 28px rgba(117, 35, 192, 0.28)`

## 3. Logo Brand SVG (Double-Loop Infinity-Matrix)
- Varian A (Violet `#7523C0`), Varian B (White-on-Violet `#7523C0` rounded square), Varian C (Obsidian Black `#000000`).

## 4. Layout Desktop & Mobile (W01–W10)
- **Desktop:** Sidebar kiri `w-[256px] bg-[#7523C0]/[0.04]` (Logo, Switcher Semester, 8 menu: `Beranda`, `Jadwal & Absen`, `Daftar Tugas`, `Folder Materi`, `Kerja Kelompok`, `Persiapan Ujian`, `Notifikasi`, `Arsip`, Profil Mahasiswa) + TopBar `h-[72px]` (Judul, Search `Ctrl+K`, `+ Catat Cepat`, Notifikasi).
- **Mobile:** TopBar ringkas + Floating Bottom Navigation Bar (`Beranda`, `Jadwal`, FAB `+` melayang ungu dengan `Shadow/BrandGlow`, `Materi`, `Kelompok`).
- **Halaman Wajib:** W01 Landing Page, W02 Masuk/Daftar Akun (dengan info ramah mode lokal gratis pada tombol Google), W03 Onboarding & Impor KRS (dengan tampilan error baris detail ala W11), W04 Beranda Utama (Hero Card ungu + tombol hitam `Catat Hadir`, 4 KPI, Grafik Kepadatan Tugas 7 Hari, Kartu Hitam `ABSEN <75%`, 3 Tugas Terdekat, Progress Ring Kelompok), W05 Jadwal & Absen (Grid Senin–Sabtu, Impor KRS `.csv`/`.ics`, Presensi 1-klik 1–16 + Guard `<75%`, Log Perubahan Jam/Ruang), W06 Daftar Semua Tugas (Kanban/Timeline/Urgency Radar, Filter Sumber, Sync Classroom lokal, Modal Detail & `revision_log`), W07 Folder Materi Kuliah (Hierarki `Semester -> MK -> Pertemuan 1–16`, Upload File, Tautan Drive/YouTube, Editor Markdown + Preview, Tag `#UTS/#UAS/#Praktikum/#Penting`), W08 Kerja Kelompok (Progress bar berbobot otomatis, Google Docs & GitHub links, Undang Anggota, Sub-tugas + PIC + Bobot auto-sync ke Radar), W09 Persiapan Ujian (Mode Fokus `#UTS/#UAS`) & Arsip Semester 1-Klik (`Mode Arsip Read-Only`), W10 Modal `Ctrl+K` Command Palette & Quick Capture `<5 detik`.
