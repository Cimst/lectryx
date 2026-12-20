from pathlib import Path
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Inches, Pt

PURPLE = RGBColor(0x75, 0x23, 0xC0)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
BLACK = RGBColor(0x00, 0x00, 0x00)
MUTED = RGBColor(0x55, 0x55, 0x55)
LAVENDER = RGBColor(0xF5, 0xEE, 0xFC)

ROOT = Path(__file__).resolve().parent.parent
LOGO_PURPLE = str(ROOT / "static" / "icons" / "lectryx-logo-purple.png")
LOGO_WHITE = str(ROOT / "static" / "icons" / "lectryx-logo-white.png")
OUT_PATH = ROOT / "docs" / "Presentasi_Lectryx_Django_LMS.pptx"


def set_bg(slide, color):
    fill = slide.background.fill
    fill.solid()
    fill.fore_color.rgb = color


def add_header(slide, badge_text, title_text, dark=False):
    # Top badge
    shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.7), Inches(0.45), Inches(3.2), Inches(0.36))
    shape.fill.solid()
    shape.fill.fore_color.rgb = PURPLE if not dark else WHITE
    shape.line.fill.background()
    tf = shape.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = badge_text
    p.font.name = "Plus Jakarta Sans"
    p.font.size = Pt(10)
    p.font.bold = True
    p.font.color.rgb = WHITE if not dark else PURPLE

    # Title
    tb = slide.shapes.add_textbox(Inches(0.7), Inches(0.92), Inches(11.0), Inches(0.8))
    tf2 = tb.text_frame
    tf2.word_wrap = True
    p2 = tf2.paragraphs[0]
    p2.text = title_text
    p2.font.name = "Plus Jakarta Sans"
    p2.font.size = Pt(28)
    p2.font.bold = True
    p2.font.color.rgb = WHITE if dark else BLACK

    # Small logo top-right
    logo = LOGO_WHITE if dark else LOGO_PURPLE
    if Path(logo).exists():
        slide.shapes.add_picture(logo, Inches(11.8), Inches(0.45), width=Inches(0.85))


def add_bullets(slide, left, top, width, height, items, font_size=15, color=BLACK):
    tb = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = tb.text_frame
    tf.word_wrap = True
    for i, item in enumerate(items):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = f"•  {item}"
        p.space_after = Pt(10)
        p.font.name = "Plus Jakarta Sans"
        p.font.size = Pt(font_size)
        p.font.color.rgb = color


def build_deck():
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    # SLIDE 1: COVER (Purple Brand)
    s1 = prs.slides.add_slide(blank)
    set_bg(s1, PURPLE)
    if Path(LOGO_WHITE).exists():
        s1.shapes.add_picture(LOGO_WHITE, Inches(0.8), Inches(0.8), width=Inches(1.2))
    tb = s1.shapes.add_textbox(Inches(0.8), Inches(2.0), Inches(11.6), Inches(2.2))
    tf = tb.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = "LECTRYX (LECTURE + MATRIX)"
    p.font.name = "Plus Jakarta Sans"
    p.font.size = Pt(44)
    p.font.bold = True
    p.font.color.rgb = WHITE
    p2 = tf.add_paragraph()
    p2.text = "Platform Web LMS Mandiri & Academic Workspace Berbasis Python Django 5"
    p2.space_before = Pt(10)
    p2.font.name = "Plus Jakarta Sans"
    p2.font.size = Pt(22)
    p2.font.color.rgb = RGBColor(0xEB, 0xDB, 0xFF)

    tb_team = s1.shapes.add_textbox(Inches(0.8), Inches(4.8), Inches(11.6), Inches(2.0))
    tf_t = tb_team.text_frame
    tf_t.word_wrap = True
    for idx, line in enumerate([
        "Prodi Informatika — Fakultas Teknologi Informasi, Universitas Nahdlatul Ulama Yogyakarta (2026)",
        "Tim: Muhammad Zaki Mubarok (251111070) • Novisa Zaida Laili Asih (251111042) • Juwita Khoirunnisa (251111043)",
        "M. Said Maulana (251111077) • Fathi Rizqy Ramadhan (251111068)",
    ]):
        pt = tf_t.paragraphs[0] if idx == 0 else tf_t.add_paragraph()
        pt.text = line
        pt.space_after = Pt(6)
        pt.font.name = "Plus Jakarta Sans"
        pt.font.size = Pt(13 if idx > 0 else 15)
        pt.font.bold = idx == 0
        pt.font.color.rgb = WHITE

    # SLIDE 2: LATAR BELAKANG & ALASAN REVISI
    s2 = prs.slides.add_slide(blank)
    set_bg(s2, WHITE)
    add_header(s2, "01 / LATAR BELAKANG & REVISI", "Mengapa Beralih ke Web LMS Mandiri & Python Django?")
    add_bullets(s2, 0.7, 2.0, 11.8, 4.8, [
        "App Fatigue Mahasiswa: Aktivitas kuliah terpecah di 5 aplikasi terpisah (SIAKAD, EdLink, Google Classroom, WhatsApp, Drive).",
        "Kendala API Berbayar: API SIAKAD & EdLink bersifat tertutup dan berbayar sehingga tidak layak dijadikan ketergantungan proyek.",
        "Solusi Web LMS Mandiri: Lectryx mengelola jadwal, presensi batas 75%, materi, tugas, dan kolaborasi secara mandiri.",
        "Pindah dari Flask ke Python Django 5: Memanfaatkan Django Admin, Django ORM, dan Django Allauth agar MVP cepat selesai dan aman.",
        "Tetap Terintegrasi Google: Login Google OAuth 2.0 (GAuth) + sinkronisasi tugas Google Classroom API (read-only) gratis.",
    ], font_size=16)

    # SLIDE 3: SCOPE MVP & RBAC (2 PERAN)
    s3 = prs.slides.add_slide(blank)
    set_bg(s3, WHITE)
    add_header(s3, "02 / MANAJEMEN PERAN (RBAC)", "Dua Peran Inti MVP: Admin & Mahasiswa")
    for idx, (title, bg, fg, pts) in enumerate([
        ("Peran Admin (is_staff=True)", BLACK, WHITE, [
            "Akses panel Django Admin (/admin/) & Monitoring (/panel-admin/)",
            "CRUD master data Semester, Mata Kuliah, Jadwal & Ruang",
            "Kelola akun Mahasiswa & Enrollment kelas (ManyToMany)",
            "Pantau log presensi mahasiswa waspada (<75% syarat UAS)",
            "Verifikasi bukti izin/surat & Arsip Semester 1-Klik",
        ]),
        ("Peran Mahasiswa (Authenticated)", PURPLE, WHITE, [
            "Login via akun lokal atau Google OAuth 2.0 (Django Allauth)",
            "Lihat matriks jadwal Senin–Sabtu & check-in presensi 1-klik",
            "Radar Tugas terpadu (Kanban/Timeline) + Sync Google Classroom",
            "Folder Materi Pertemuan 1–16 (PDF/Markdown) + Cari Ctrl+K",
            "Kerja Kelompok (auto-sync PIC), Exam Prep, Flashcard & Timer",
        ]),
    ]):
        card = s3.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.7 + idx * 6.1), Inches(2.0), Inches(5.8), Inches(4.7))
        card.fill.solid()
        card.fill.fore_color.rgb = bg
        card.line.fill.background()
        tb_c = s3.shapes.add_textbox(Inches(1.0 + idx * 6.1), Inches(2.25), Inches(5.2), Inches(0.6))
        p_c = tb_c.text_frame.paragraphs[0]
        p_c.text = title
        p_c.font.name = "Plus Jakarta Sans"
        p_c.font.size = Pt(19)
        p_c.font.bold = True
        p_c.font.color.rgb = fg
        add_bullets(s3, 1.0 + idx * 6.1, 2.95, 5.2, 3.5, pts, font_size=13.5, color=fg)

    # SLIDE 4: ARSITEKTUR 4 LAPIS PYTHON DJANGO 5
    s4 = prs.slides.add_slide(blank)
    set_bg(s4, WHITE)
    add_header(s4, "03 / ARSITEKTUR SISTEM", "Arsitektur 4 Lapis (MTV) Berbasis Python Django 5")
    layers = [
        ("1. Client Layer", "Django Templates + Tailwind CSS + Alpine.js + HTMX + PWA Offline-Ready (Palet 3 Warna Resmi)"),
        ("2. Application & MTV Layer", "Django 5 Views, Django Admin, Django Allauth (GAuth), RBAC Admin/Mahasiswa, Gunicorn WSGI"),
        ("3. Data & Storage Layer", "Django ORM (SQLite Lokal Gratis / Siap PostgreSQL) + Media Storage Materi PDF/PPT/Markdown"),
        ("4. External Sync Layer", "Google OAuth 2.0 & Google Classroom API (Read-Only) + In-App Notification Log"),
    ]
    for i, (lt, ld) in enumerate(layers):
        box = s4.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.7), Inches(1.95 + i * 1.2), Inches(11.9), Inches(1.0))
        box.fill.solid()
        box.fill.fore_color.rgb = LAVENDER if i % 2 == 0 else WHITE
        box.line.color.rgb = PURPLE
        tb_l = s4.shapes.add_textbox(Inches(1.0), Inches(2.08 + i * 1.2), Inches(11.3), Inches(0.8))
        tf_l = tb_l.text_frame
        tf_l.word_wrap = True
        p_l = tf_l.paragraphs[0]
        p_l.text = lt
        p_l.font.name = "Plus Jakarta Sans"
        p_l.font.size = Pt(15)
        p_l.font.bold = True
        p_l.font.color.rgb = PURPLE
        p_d = tf_l.add_paragraph()
        p_d.text = ld
        p_d.font.name = "Plus Jakarta Sans"
        p_d.font.size = Pt(13)
        p_d.font.color.rgb = BLACK

    # SLIDE 5: MODEL DJANGO ORM & DJANGO ADMIN
    s5 = prs.slides.add_slide(blank)
    set_bg(s5, WHITE)
    add_header(s5, "04 / SKEMA DATA & ADMIN", "Single Source of Truth pada Django ORM & Django Admin")
    add_bullets(s5, 0.7, 2.0, 11.8, 4.8, [
        "Semester -> Course (ManyToManyField students) -> Attendance (unique_together student, course, meeting_no).",
        "CourseAdmin dilengkapi list_display, list_filter, search_fields, dan filter_horizontal=('students',) untuk enrollment massal.",
        "SemesterAdmin dilengkapi bulk action 'Arsipkan semester terpilih (Mode Read-Only)' sekali klik.",
        "Guard Presensi 75%: Setiap check-in otomatis menghitung rasio kehadiran dan memicu alert_uas + log monitoring Admin bila <75%.",
        "Integrasi Modul: StudyTeam & TeamSubtask otomatis menyinkronkan tugas ke Task (Daftar Tugas) milik PIC terkait.",
    ], font_size=15.5)

    # SLIDE 6: ROMBAK PRODUCT BACKLOG MVP (PB-01 - PB-07)
    s6 = prs.slides.add_slide(blank)
    set_bg(s6, WHITE)
    add_header(s6, "05 / ROMBAK PM & BACKLOG", "Product Backlog MVP (PB-01 s.d. PB-07) — Sprint 12 Minggu")
    add_bullets(s6, 0.7, 1.95, 11.8, 5.0, [
        "PB-01 (M3–M4): Setup Django 5, ORM, Migrasi & Django Allauth (GAuth + RBAC Admin vs Mahasiswa).",
        "PB-02 (M3–M4): Panel Django Admin & Monitoring Admin (CRUD Semester, Kelas, Mahasiswa & Enrollment).",
        "PB-03 (M5–M7): LMS Jadwal Mingguan Senin–Sabtu & Pelacak Presensi Guard 75% UAS.",
        "PB-04 (M5–M7): Folder Materi Kuliah (Pertemuan 1–16, PDF/Markdown/#UTS) & Pencarian Instan Ctrl+K.",
        "PB-05 (M8–M9): Integrasi Google Classroom API (Read-Only) & Daftar Tugas (Kanban/Timeline/Urgency).",
        "PB-06 (M10–M11): Kerja Kelompok (Auto-Sync PIC), Persiapan Ujian, Flashcard, Timer Fokus & Arsip 1-Klik.",
        "PB-07 (M12): Pengujian Otomatis Django TestCase (T1–T7), Deployment Gunicorn & Presentasi PPT.",
    ], font_size=14.5)

    # SLIDE 7: HASIL PENGUJIAN (DJANGO TESTCASE T1-T7)
    s7 = prs.slides.add_slide(blank)
    set_bg(s7, BLACK)
    add_header(s7, "06 / VERIFIKASI & QA", "Hasil Pengujian Otomatis Django TestCase — 7/7 LULUS (OK)", dark=True)
    add_bullets(s7, 0.7, 2.0, 11.8, 4.8, [
        "T1 (Django Admin & Enrollment): Admin buat Semester Ganjil 2026, tambah MK & daftarkan 5 mahasiswa -> OK.",
        "T2 (RBAC Keamanan Admin): Mahasiswa (is_staff=False) ditolak akses ke /admin/ (302) & /panel-admin/ (403) -> OK.",
        "T3 (Autentikasi & Profil): Registrasi & sesi login mahasiswa aktif + profil terbuat -> OK.",
        "T4 (Guard Presensi 75%): 5 Hadir & 2 Alpha = 71.4%, alert_uas=True & tampil di Monitoring Admin -> OK.",
        "T5 (Google Classroom Sync): Tugas H-1 tertarik ke Kanban berlabel GCLASSROOM + notifikasi -> OK.",
        "T6 (Knowledge Vault & Ctrl+K): Unggah Slide_Django_ORM.pdf bertag #UTS & cari 'ORM' -> OK.",
        "T7 (Study Matrix & Arsip Read-Only): Sub-tugas auto-sync ke PIC & Arsip Admin kunci mutasi (403) -> OK.",
    ], font_size=14.5, color=WHITE)

    # SLIDE 8: PENUTUP & DEMO
    s8 = prs.slides.add_slide(blank)
    set_bg(s8, PURPLE)
    if Path(LOGO_WHITE).exists():
        s8.shapes.add_picture(LOGO_WHITE, Inches(5.8), Inches(1.5), width=Inches(1.7))
    tb_end = s8.shapes.add_textbox(Inches(1.0), Inches(3.3), Inches(11.3), Inches(2.4))
    tf_e = tb_end.text_frame
    tf_e.word_wrap = True
    pe = tf_e.paragraphs[0]
    pe.text = "Terima Kasih — Sesi Demo Aplikasi Lectryx Django 5"
    pe.font.name = "Plus Jakarta Sans"
    pe.font.size = Pt(34)
    pe.font.bold = True
    pe.font.color.rgb = WHITE
    pe2 = tf_e.add_paragraph()
    pe2.text = "Prodi Informatika • Fakultas Teknologi Informasi • UNU Yogyakarta 2026"
    pe2.space_before = Pt(14)
    pe2.font.name = "Plus Jakarta Sans"
    pe2.font.size = Pt(16)
    pe2.font.color.rgb = RGBColor(0xEB, 0xDB, 0xFF)

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(OUT_PATH))
    print(f"Generated PPTX: {OUT_PATH} ({OUT_PATH.stat().st_size} bytes)")


if __name__ == "__main__":
    build_deck()
