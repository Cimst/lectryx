from datetime import time, timedelta

from app.extensions import db
from app.models import (
    AcademicRequest,
    Attendance,
    ChatMessage,
    ClassroomPost,
    Course,
    Flashcard,
    Notification,
    ScheduleChangeLog,
    Semester,
    StudyTeam,
    StudyTeamMember,
    Task,
    TeamSubtask,
    User,
    VaultItem,
)
from app.models.user import utcnow_naive


def ensure_demo_data() -> User:
    zaki = User.query.filter_by(email="zaki@unu-jogja.ac.id").first()
    if zaki:
        return zaki

    zaki = User(
        name="Muhammad Zaki Mubarok",
        email="zaki@unu-jogja.ac.id",
        nim="251111070",
        program_study="Informatika — FTI UNU Yogyakarta",
        onboarding_completed=True,
    )
    zaki.set_password("lectryx2026")

    novisa = User(
        name="Novisa Zaida Laili Asih",
        email="novisa@unu-jogja.ac.id",
        nim="251111042",
        program_study="Informatika — FTI UNU Yogyakarta",
        onboarding_completed=True,
    )
    novisa.set_password("lectryx2026")

    db.session.add_all([zaki, novisa])
    db.session.flush()

    sem = Semester(user_id=zaki.id, name="Ganjil 2026", is_archived=False)
    db.session.add(sem)
    db.session.flush()

    courses_spec = [
        ("IF301", "Manajemen Proyek", 3, "Ruang 204", "Dr. Ahmad Fauzi", 1, time(9, 30), time(12, 0)),
        ("IF302", "Statistika Dasar", 3, "Ruang 102", "Bu Siti Rahma", 2, time(8, 0), time(10, 30)),
        ("IF303", "Jaringan Komputer", 3, "Lab Jaringan 1", "Pak Budi Santoso", 3, time(13, 0), time(15, 30)),
        ("IF304", "Pemrograman Web", 3, "Lab Komputer 2", "Pak Hendra Wijaya", 4, time(8, 0), time(10, 30)),
        ("IF305", "Basis Data Lanjut", 3, "Ruang 301", "Bu Dewi Lestari", 4, time(13, 0), time(15, 30)),
        ("IF306", "Rekayasa Perangkat Lunak", 3, "Ruang 205", "Dr. Rina Kartika", 5, time(8, 30), time(11, 0)),
        ("IF307", "Kecerdasan Buatan", 3, "Ruang 304", "Pak Agus Pratama", 6, time(9, 0), time(11, 30)),
    ]
    courses: dict[str, Course] = {}
    for code, name, sks, room, lecturer, day, st, et in courses_spec:
        c = Course(
            semester_id=sem.id,
            code=code,
            name=name,
            credits=sks,
            room=room,
            lecturer=lecturer,
            day_of_week=day,
            start_time=st,
            end_time=et,
            color_token="#7523C0",
        )
        db.session.add(c)
        courses[code] = c
    db.session.flush()

    # Manajemen Proyek: 7 Hadir, 1 Izin -> 88%
    for m in range(1, 8):
        db.session.add(Attendance(course_id=courses["IF301"].id, meeting_no=m, status="HADIR"))
    db.session.add(Attendance(course_id=courses["IF301"].id, meeting_no=8, status="IZIN"))

    # Statistika Dasar: 5 Hadir, 2 Alpha -> 71% (<75% Alert UAS!)
    for m in range(1, 6):
        db.session.add(Attendance(course_id=courses["IF302"].id, meeting_no=m, status="HADIR"))
    db.session.add(Attendance(course_id=courses["IF302"].id, meeting_no=6, status="ALPHA"))
    db.session.add(Attendance(course_id=courses["IF302"].id, meeting_no=7, status="ALPHA"))

    # Pemrograman Web: 6 Hadir -> 100%
    for m in range(1, 7):
        db.session.add(Attendance(course_id=courses["IF304"].id, meeting_no=m, status="HADIR"))

    # Schedule Change Log
    db.session.add(
        ScheduleChangeLog(
            course_id=courses["IF304"].id,
            old_schedule="Kamis, 08:00–10:30",
            new_schedule="Kamis, 08:00–10:30",
            old_room="Ruang 204",
            new_room="Lab Komputer 2",
            note="Pindah ke Lab Komputer 2 untuk praktikum Python Flask.",
        )
    )

    now = utcnow_naive()
    # Tasks across GCLASSROOM & MANUAL
    demo_tasks = [
        Task(
            user_id=zaki.id,
            course_id=courses["IF301"].id,
            title="Makalah Analisis Usaha",
            source="GCLASSROOM",
            status="IN_PROGRESS",
            due_date=now + timedelta(days=1),
            revision_log="[Dosen] Tambahkan matriks risiko & timeline Gantt 12 minggu.",
        ),
        Task(
            user_id=zaki.id,
            course_id=courses["IF303"].id,
            title="Rangkuman Bab 4 Subnetting & Routing",
            source="GCLASSROOM",
            status="TODO",
            due_date=now + timedelta(days=2),
            revision_log="[Google Classroom] Kumpulkan format PDF.",
        ),
        Task(
            user_id=zaki.id,
            course_id=courses["IF304"].id,
            title="Slide Presentasi Arsitektur Flask Lectryx",
            source="MANUAL",
            status="TODO",
            due_date=now + timedelta(days=3),
        ),
        Task(
            user_id=zaki.id,
            course_id=courses["IF305"].id,
            title="Latihan Normalisasi 3NF & BCNF",
            source="MANUAL",
            status="TODO",
            due_date=now + timedelta(days=4),
        ),
    ]
    db.session.add_all(demo_tasks)

    # Vault Items
    db.session.add_all(
        [
            VaultItem(
                course_id=courses["IF305"].id,
                meeting_no=4,
                title="Catatan Normalisasi 3NF & BCNF",
                item_type="MARKDOWN",
                markdown_content="# Ringkasan 3NF & BCNF\n\n- **1NF**: Nilai atomik.\n- **2NF**: Tidak ada ketergantungan parsial.\n- **3NF**: Tidak ada ketergantungan transitif.\n\n```sql\nSELECT code, name FROM courses WHERE semester_id = 1;\n```",
                tags="#UTS,#Penting",
            ),
            VaultItem(
                course_id=courses["IF304"].id,
                meeting_no=5,
                title="Dokumentasi Resmi Flask Blueprints",
                item_type="LINK",
                external_url="https://flask.palletsprojects.com/en/stable/blueprints/",
                tags="#Praktikum,#UAS",
            ),
            VaultItem(
                course_id=courses["IF301"].id,
                meeting_no=3,
                title="Kisi-Kisi Manajemen Risiko Proyek",
                item_type="MARKDOWN",
                markdown_content="## Poin Penting UTS\n\n1. Work Breakdown Structure (WBS)\n2. Critical Path Method (CPM)\n3. Mitigasi Risiko & Cost Guard",
                tags="#UTS",
            ),
        ]
    )

    # Study Matrix Team
    team = StudyTeam(
        semester_id=sem.id,
        course_id=courses["IF304"].id,
        name="Tim Lectryx Pemrograman Web",
        description="Pengembangan All-in-One Academic Workspace berbasis Python Flask.",
        docs_url="https://docs.google.com",
        github_url="https://github.com",
        created_by=zaki.id,
    )
    db.session.add(team)
    db.session.flush()
    db.session.add_all(
        [
            StudyTeamMember(team_id=team.id, user_id=zaki.id, role="OWNER"),
            StudyTeamMember(team_id=team.id, user_id=novisa.id, role="MEMBER"),
        ]
    )
    sub1 = TeamSubtask(team_id=team.id, title="Rancang ERD & Model SQLAlchemy", pic_user_id=zaki.id, due_date=now + timedelta(days=1), weight=3, is_done=True)
    sub2 = TeamSubtask(team_id=team.id, title="Implementasi UI Knowledge Vault", pic_user_id=novisa.id, due_date=now + timedelta(days=2), weight=2, is_done=False)
    sub3 = TeamSubtask(team_id=team.id, title="Integrasi Deadline Radar & APScheduler", pic_user_id=zaki.id, due_date=now + timedelta(days=3), weight=2, is_done=True)
    db.session.add_all([sub1, sub2, sub3])
    db.session.flush()

    db.session.add(
        Task(
            user_id=novisa.id,
            course_id=courses["IF304"].id,
            title=f"[{team.name}] {sub2.title}",
            source="STUDY_MATRIX",
            status="TODO",
            due_date=sub2.due_date,
            subtask_id=sub2.id,
        )
    )

    # Initial Notifications
    db.session.add_all(
        [
            Notification(
                user_id=zaki.id,
                category="ATTENDANCE_ALERT",
                title="Peringatan Batas UAS (<75%): Statistika Dasar",
                message="Kehadiran Statistika Dasar saat ini 71% (5 Hadir, 2 Alpha). Perhatikan syarat minimal 75% UAS.",
            ),
            Notification(
                user_id=zaki.id,
                category="DEADLINE_H1",
                title="Pengingat H-1 (Besok): Makalah Analisis Usaha",
                message="Tugas [Google Classroom] jatuh tempo besok.",
            ),
        ]
    )

    # Classroom Posts, Chat Messages, Flashcards & Academic Request demo
    db.session.add_all(
        [
            ClassroomPost(
                course_id=courses["IF301"].id,
                author_id=zaki.id,
                post_type="ANNOUNCEMENT",
                title="Pembagian Kelompok Presentasi Minggu Depan",
                content="Silakan cek pembagian topik studi kasus di Kerja Kelompok dan unggah draft slide sebelum hari Kamis pukul 23:59.",
            ),
            ClassroomPost(
                course_id=courses["IF304"].id,
                author_id=zaki.id,
                post_type="MATERIAL",
                title="Panduan Praktikum Flask Blueprints & SQLAlchemy",
                content="Materi praktikum pertemuan 5 sudah tersedia di Folder Materi. Pastikan virtual environment Python 3.12 sudah siap sebelum kelas.",
            ),
            ChatMessage(
                user_id=zaki.id,
                channel_key="dosen:pa",
                sender_name="Dr. Ahmad Fauzi (Dosen PA)",
                is_me=False,
                body="Halo Zaki, pastikan kehadiran Statistika Dasar segera dikejar di atas 75% agar aman saat UAS nanti ya.",
            ),
            ChatMessage(
                user_id=zaki.id,
                channel_key=f"course:{courses['IF301'].id}",
                sender_name="Novisa Zaida",
                is_me=False,
                body="Teman-teman, slide bagian analisis risiko sudah aku rapikan di Google Docs tim.",
            ),
            Flashcard(
                user_id=zaki.id,
                course_id=courses["IF305"].id,
                front_text="Apa syarat utama Bentuk Normal Ketiga (3NF)?",
                back_text="Sudah memenuhi 2NF dan tidak ada ketergantungan transitif antara atribut non-kunci terhadap primary key.",
            ),
            Flashcard(
                user_id=zaki.id,
                course_id=courses["IF301"].id,
                front_text="Apa fungsi Work Breakdown Structure (WBS) dalam manajemen proyek?",
                back_text="Memecah ruang lingkup proyek besar menjadi paket pekerjaan kecil yang terukur, terjadwal, dan jelas penanggung jawabnya.",
            ),
            AcademicRequest(
                user_id=zaki.id,
                req_type="SURAT_AKTIF",
                subject="Surat Keterangan Mahasiswa Aktif Semester Ganjil 2026",
                note="Untuk keperluan pendaftaran beasiswa prestasi.",
                status="SELESAI",
            ),
        ]
    )

    db.session.commit()
    return zaki
