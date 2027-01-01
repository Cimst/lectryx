from datetime import time, timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone

from lms.models import (
    AcademicRequest,
    Attendance,
    CampusCommunity,
    CampusFeedPost,
    ChatMessage,
    ClassAssignment,
    ClassroomPoll,
    ClassroomPost,
    CommunityPost,
    Course,
    CourseCPMK,
    CourseGrade,
    CourseSessionPlan,
    CPLOutcome,
    Faculty,
    Flashcard,
    GuidanceLog,
    LibraryBook,
    Notification,
    Quiz,
    QuizQuestion,
    Semester,
    SKPIActivity,
    StudentProfile,
    StudyProgram,
    StudyTeam,
    Task,
    TeamSubtask,
    ThesisProject,
    TuitionBill,
    VaultItem,
)

User = get_user_model()


def ensure_demo_users_and_data():
    admin_user, created_adm = User.objects.get_or_create(
        username="admin",
        defaults={
            "email": "admin@unu-jogja.ac.id",
            "first_name": "Admin",
            "last_name": "Lectryx",
            "is_staff": True,
            "is_superuser": True,
        },
    )
    if created_adm:
        admin_user.set_password("admin123")
        admin_user.save()
    StudentProfile.objects.update_or_create(
        user=admin_user, defaults={"role": "ADMIN", "nim": "ADMIN-01", "program_study": "FTI UNU Yogyakarta"}
    )

    dosen_user, created_dosen = User.objects.get_or_create(
        username="dosen",
        defaults={
            "email": "hendra.dosen@unu-jogja.ac.id",
            "first_name": "Pak Hendra",
            "last_name": "Wijaya",
            "is_staff": False,
        },
    )
    if created_dosen:
        dosen_user.set_password("dosen123")
        dosen_user.save()
    StudentProfile.objects.update_or_create(
        user=dosen_user, defaults={"role": "DOSEN", "nim": "NIDN-0512088901", "program_study": "Dosen Informatika — FTI UNU Yogyakarta"}
    )

    dosen_siti, created_siti = User.objects.get_or_create(
        username="dosen_siti",
        defaults={
            "email": "siti.dosen@unu-jogja.ac.id",
            "first_name": "Bu Siti",
            "last_name": "Rahma",
            "is_staff": False,
        },
    )
    if created_siti:
        dosen_siti.set_password("dosen123")
        dosen_siti.save()
    StudentProfile.objects.update_or_create(
        user=dosen_siti, defaults={"role": "DOSEN", "nim": "NIDN-0518049002", "program_study": "Dosen Informatika — FTI UNU Yogyakarta"}
    )

    zaki, created_zaki = User.objects.get_or_create(
        username="zaki",
        defaults={
            "email": "zaki@unu-jogja.ac.id",
            "first_name": "Muhammad Zaki",
            "last_name": "Mubarok",
            "is_staff": False,
        },
    )
    if created_zaki:
        zaki.set_password("lectryx2026")
        zaki.save()
    StudentProfile.objects.get_or_create(user=zaki, defaults={"nim": "251111070", "program_study": "Informatika — FTI UNU Yogyakarta"})

    novisa, created_nov = User.objects.get_or_create(
        username="novisa",
        defaults={
            "email": "novisa@unu-jogja.ac.id",
            "first_name": "Novisa Zaida",
            "last_name": "Laili Asih",
            "is_staff": False,
        },
    )
    if created_nov:
        novisa.set_password("lectryx2026")
        novisa.save()
    StudentProfile.objects.get_or_create(user=novisa, defaults={"nim": "251111042", "program_study": "Informatika — FTI UNU Yogyakarta"})

    sem, _ = Semester.objects.get_or_create(name="Ganjil 2026", defaults={"is_active": True, "is_archived": False})

    # Tambahan 5 akun Dosen agar seluruh 7 mata kuliah punya akun pengampu lengkap di Panel Admin
    extra_lecturers = [
        ("IF301", "dosen_ahmad", "ahmad.dosen@unu-jogja.ac.id", "Dr. Ahmad", "Fauzi", "NIDN-0501018501"),
        ("IF303", "dosen_budi", "budi.dosen@unu-jogja.ac.id", "Pak Budi", "Santoso", "NIDN-0503048703"),
        ("IF305", "dosen_dewi", "dewi.dosen@unu-jogja.ac.id", "Bu Dewi", "Lestari", "NIDN-0505098805"),
        ("IF306", "dosen_rina", "rina.dosen@unu-jogja.ac.id", "Dr. Rina", "Kartika", "NIDN-0506118606"),
        ("IF307", "dosen_agus", "agus.dosen@unu-jogja.ac.id", "Pak Agus", "Pratama", "NIDN-0507128907"),
    ]
    lecturer_assignments = {
        "IF304": dosen_user,
        "IF302": dosen_siti,
    }
    for code, uname, email, fname, lname, nidn in extra_lecturers:
        lu, created_lu = User.objects.get_or_create(
            username=uname,
            defaults={"email": email, "first_name": fname, "last_name": lname, "is_staff": False},
        )
        if created_lu:
            lu.set_password("dosen123")
            lu.save()
        StudentProfile.objects.update_or_create(
            user=lu, defaults={"role": "DOSEN", "nim": nidn, "program_study": "Dosen Informatika — FTI UNU Yogyakarta"}
        )
        lecturer_assignments[code] = lu

    # Pastikan relasi dosen pengampu terpasang pada mata kuliah demo (termasuk DB existing)
    for code, lect_obj in lecturer_assignments.items():
        Course.objects.filter(semester=sem, code=code, lecturer__isnull=True).update(lecturer=lect_obj)

    if not sem.courses.exists():
        specs = [
            ("IF301", "Manajemen Proyek", 3, "Ruang 204", "Dr. Ahmad Fauzi", "Senin", time(9, 30), time(12, 0)),
            ("IF302", "Statistika Dasar", 3, "Ruang 102", "Bu Siti Rahma", "Selasa", time(8, 0), time(10, 30)),
            ("IF303", "Jaringan Komputer", 3, "Lab Jaringan 1", "Pak Budi Santoso", "Rabu", time(13, 0), time(15, 30)),
            ("IF304", "Pemrograman Web", 3, "Lab Komputer 2", "Pak Hendra Wijaya", "Kamis", time(8, 0), time(10, 30)),
            ("IF305", "Basis Data Lanjut", 3, "Ruang 301", "Bu Dewi Lestari", "Kamis", time(13, 0), time(15, 30)),
            ("IF306", "Rekayasa Perangkat Lunak", 3, "Ruang 205", "Dr. Rina Kartika", "Jumat", time(8, 30), time(11, 0)),
            ("IF307", "Kecerdasan Buatan", 3, "Ruang 304", "Pak Agus Pratama", "Sabtu", time(9, 0), time(11, 30)),
        ]
        course_map = {}
        for code, name, sks, room, lect, day, st, et in specs:
            c, _ = Course.objects.get_or_create(
                code=code,
                defaults={
                    "semester": sem,
                    "name": name,
                    "credits": sks,
                    "room": room,
                    "lecturer": lecturer_assignments.get(code),
                    "lecturer_name": lect,
                    "schedule_day": day,
                    "schedule_time": st,
                    "end_time": et,
                },
            )
            c.students.add(zaki, novisa)
            course_map[code] = c

        # Presensi: Manajemen Proyek 88% (7 Hadir, 1 Izin), Statistika Dasar 71% (5 Hadir, 2 Alpha)
        for m in range(1, 8):
            Attendance.objects.get_or_create(student=zaki, course=course_map["IF301"], meeting_no=m, defaults={"status": "HADIR"})
        Attendance.objects.get_or_create(student=zaki, course=course_map["IF301"], meeting_no=8, defaults={"status": "IZIN"})

        for m in range(1, 6):
            Attendance.objects.get_or_create(student=zaki, course=course_map["IF302"], meeting_no=m, defaults={"status": "HADIR"})
        Attendance.objects.get_or_create(student=zaki, course=course_map["IF302"], meeting_no=6, defaults={"status": "ALPHA"})
        Attendance.objects.get_or_create(student=zaki, course=course_map["IF302"], meeting_no=7, defaults={"status": "ALPHA"})

        now = timezone.now()
        Task.objects.get_or_create(
            student=zaki,
            title="Makalah Analisis Usaha",
            defaults={
                "course": course_map["IF301"],
                "source": "GCLASSROOM",
                "status": "IN_PROGRESS",
                "due_date": now + timedelta(days=1),
                "revision_log": "[Google Classroom] Tambahkan matriks risiko & timeline 12 minggu.",
            },
        )
        Task.objects.get_or_create(
            student=zaki,
            title="Rangkuman Bab 4 Metode Penelitian",
            defaults={
                "course": course_map["IF304"],
                "source": "GCLASSROOM",
                "status": "TODO",
                "due_date": now + timedelta(days=2),
            },
        )
        Task.objects.get_or_create(
            student=zaki,
            title="Latihan Soal Statistika",
            defaults={
                "course": course_map["IF302"],
                "source": "MANUAL",
                "status": "TODO",
                "due_date": now + timedelta(days=3),
            },
        )

        VaultItem.objects.get_or_create(
            course=course_map["IF304"],
            meeting_no=4,
            title="Ringkasan Bab 4 Analisis Usaha",
            defaults={
                "uploaded_by": admin_user,
                "item_type": "MARKDOWN",
                "markdown_content": "# Ringkasan Bab 4\n\n- **Wawancara Mendalam**: Menggali alasan dan pengalaman responden secara utuh.\n- **Observasi Lapangan**: Membandingkan data wawancara dengan kondisi nyata.",
                "tags": "#UTS,#Penting",
            },
        )
        VaultItem.objects.get_or_create(
            course=course_map["IF301"],
            meeting_no=3,
            title="Kisi-Kisi Manajemen Risiko Proyek",
            defaults={
                "uploaded_by": admin_user,
                "item_type": "MARKDOWN",
                "markdown_content": "## Poin Penting UTS\n\n1. Perencanaan jadwal & anggaran\n2. Pembagian peran anggota tim\n3. Evaluasi risiko proyek",
                "tags": "#UTS",
            },
        )

        team, _ = StudyTeam.objects.get_or_create(
            semester=sem,
            name="Tim Lectryx Pemrograman Web",
            defaults={
                "course": course_map["IF304"],
                "description": "Penyusunan makalah analisis usaha UMKM dan presentasi kelompok.",
                "docs_url": "https://docs.google.com",
                "github_url": "https://github.com",
                "created_by": zaki,
            },
        )
        team.members.add(zaki, novisa)
        if not team.subtasks.exists():
            TeamSubtask.objects.create(team=team, title="Susun kerangka makalah & kuesioner wawancara", pic=zaki, due_date=now + timedelta(days=1), weight=3, is_done=True)
            sub2 = TeamSubtask.objects.create(team=team, title="UI Knowledge Vault & Exam Prep", pic=novisa, due_date=now + timedelta(days=2), weight=2, is_done=False)
            Task.objects.create(student=novisa, course=course_map["IF304"], title=f"[{team.name}] {sub2.title}", source="STUDY_MATRIX", status="TODO", due_date=sub2.due_date, subtask=sub2)

        ClassroomPost.objects.get_or_create(
            course=course_map["IF304"],
            author=admin_user,
            title="Selamat Datang di Lectryx",
            defaults={"content": "Seluruh jadwal, presensi batas 75%, materi resmi, dan tugas Google Classroom kini terpusat di sini."},
        )
        ChatMessage.objects.get_or_create(
            user=zaki,
            channel_key="dosen:pa",
            sender_name="Dr. Ahmad Fauzi (Dosen PA)",
            defaults={"is_me": False, "body": "Halo Zaki, pastikan kehadiran Statistika Dasar segera di atas 75% agar aman ikut UAS ya."},
        )
        Flashcard.objects.get_or_create(
            user=zaki,
            course=course_map["IF304"],
            front_text="Apa tujuan utama peneliti memakai wawancara mendalam?",
            defaults={"back_text": "Untuk menggali alasan, pengalaman, dan sudut pandang responden secara lebih utuh."},
        )
        AcademicRequest.objects.get_or_create(
            user=zaki,
            subject="Surat Keterangan Mahasiswa Aktif Semester Ganjil 2026",
            defaults={"req_type": "SURAT_AKTIF", "note": "Untuk pendaftaran beasiswa prestasi.", "status": "SELESAI"},
        )
        Notification.objects.get_or_create(
            user=zaki,
            category="ATTENDANCE_ALERT",
            title="Peringatan Batas UAS (<75%): Statistika Dasar",
            defaults={"message": "Kehadiran Statistika Dasar saat ini 71% (5 Hadir, 2 Alpha). Perhatikan syarat minimal 75% UAS."},
        )

    for code, lect_user in lecturer_assignments.items():
        Course.objects.filter(code=code, lecturer__isnull=True).update(lecturer=lect_user)

    # Seed data fitur EdLink lengkap (KHS, UKT, RPS/BAP, Tugas, CBT, Polling, TA, Feed Kampus)
    if4 = Course.objects.filter(code="IF304").first()
    if1 = Course.objects.filter(code="IF301").first()
    if if4:
        CourseSessionPlan.objects.get_or_create(
            course=if4,
            meeting_no=1,
            defaults={
                "topic": "Analisis Perencanaan & Risiko Proyek",
                "rps_objectives": "Mahasiswa mampu menyusun rencana proyek dan pembagian kerja tim.",
                "meeting_url": "https://meet.google.com/lectryx-if304",
                "bap_summary": "Pembahasan metode wawancara lapangan dan evaluasi studi kasus UMKM.",
                "bap_filled_by": dosen_user,
                "bap_filled_at": timezone.now(),
            },
        )
        ClassAssignment.objects.get_or_create(
            course=if4,
            title="Tugas 1: Makalah Analisis Usaha UMKM",
            defaults={
                "created_by": dosen_user,
                "description": "Unggah laporan dalam format PDF maksimal 10 halaman beserta lampiran foto.",
                "due_date": timezone.now() + timedelta(days=3),
            },
        )
        qz, qz_created = Quiz.objects.get_or_create(
            course=if4,
            title="Kuis 1: Manajemen Proyek & Metodologi",
            defaults={
                "created_by": dosen_user,
                "description": "Kuis pilihan ganda 15 menit dengan urutan soal acak.",
                "duration_minutes": 15,
                "shuffle_questions": True,
            },
        )
        if qz_created:
            QuizQuestion.objects.create(
                quiz=qz, q_type="PG", prompt="Mengapa wawancara mendalam penting dalam penelitian kualitatif?",
                option_a="MVC murni", option_b="MTV (Model-Template-View)", option_c="MVVM", option_d="SOA",
                correct_option="B", points=50, order=1,
            )
            QuizQuestion.objects.create(
                quiz=qz, q_type="PG", prompt="Mekanisme pencegahan titip absen QR pada Lectryx menggunakan?",
                option_a="QR statis 1 semester", option_b="Kode QR dinamis berganti tiap 10 detik", option_c="Input manual mahasiswa", option_d="Email konfirmasi",
                correct_option="B", points=50, order=2,
            )
        ClassroomPoll.objects.get_or_create(
            course=if4,
            question="Jadwal kelas pengganti praktikum minggu depan?",
            defaults={"author": dosen_user, "options_json": ["Jumat 13:30 WIB", "Sabtu 09:00 WIB", "Online via Google Meet"]},
        )
        CourseGrade.objects.get_or_create(
            student=zaki, course=if4,
            defaults={"tugas_score": 88, "uts_score": 85, "uas_score": 90, "kehadiran_score": 95, "updated_by": dosen_user},
        )
    if if1:
        CourseGrade.objects.get_or_create(
            student=zaki, course=if1,
            defaults={"tugas_score": 85, "uts_score": 82, "uas_score": 86, "kehadiran_score": 88, "updated_by": admin_user},
        )
        from lms.models import KRSPlan, LecturerEvaluation
        LecturerEvaluation.objects.get_or_create(
            student=zaki,
            course=if1,
            defaults={"rating": 5, "comment": "Materi terstruktur dan contoh studi kasus mudah dipahami."},
        )
        nov_krs, nov_krs_created = KRSPlan.objects.get_or_create(
            student=novisa,
            semester=sem,
            defaults={"status": "DIAJUKAN", "max_credits": 24, "advisor_note": "Menunggu verifikasi KRS Semester Ganjil 2026.", "submitted_at": timezone.now()},
        )
        if nov_krs_created:
            nov_krs.courses.set(list(sem.courses.all()))

    TuitionBill.objects.get_or_create(
        student=zaki, semester=sem, title="UKT Semester Ganjil 2026",
        defaults={
            "amount": 3500000, "virtual_account": "88010251111070",
            "due_date": timezone.localdate() + timedelta(days=14), "status": "LUNAS", "verified_by": admin_user,
        },
    )
    proj, proj_created = ThesisProject.objects.get_or_create(
        student=zaki, project_type="SKRIPSI",
        defaults={"title": "Strategi Pengelolaan Waktu Belajar Mahasiswa Aktif Organisasi di UNU Yogyakarta", "advisor": dosen_user, "status": "BIMBINGAN"},
    )
    if proj_created:
        GuidanceLog.objects.create(
            project=proj, topic="Bimbingan Bab I–III & Arsitektur Sistem",
            notes="Finalisasi ERD dan mekanisme QR dinamis 10 detik.", advisor_feedback="Lanjut ke implementasi & pengujian.", is_verified=True,
        )

    CampusFeedPost.objects.get_or_create(
        title="Pendaftaran Beasiswa Prestasi FTI UNU Yogyakarta 2026 Dibuka!",
        defaults={
            "author": admin_user, "category": "BEASISWA", "is_pinned": True,
            "body": "Mahasiswa aktif dengan IPK minimal 3.25 dapat mendaftar Beasiswa Prestasi FTI hingga akhir bulan ini.",
            "external_url": "https://unu-jogja.ac.id",
        },
    )
    CampusFeedPost.objects.get_or_create(
        title="Program Magang Software Engineer — Mitra Industri Yogyakarta",
        defaults={
            "author": admin_user, "category": "MAGANG",
            "body": "Kesempatan magang 6 bulan (konversi 20 SKS) untuk mahasiswa Informatika semester 5 ke atas.",
        },
    )

    # Seed Multi-Prodi, Akun Orang Tua/Wali, & Komunitas UKM/Himpunan
    fac, _ = Faculty.objects.get_or_create(code="FTI", defaults={"name": "Fakultas Teknologi Informasi"})
    StudyProgram.objects.get_or_create(code="IF", defaults={"faculty": fac, "name": "Informatika"})
    wali, created_wali = User.objects.get_or_create(
        username="wali_zaki",
        defaults={"email": "wali.zaki@unu-jogja.ac.id", "first_name": "Bapak", "last_name": "Mubarok", "is_staff": False},
    )
    if created_wali:
        wali.set_password("wali123")
        wali.save()
    StudentProfile.objects.update_or_create(
        user=wali, defaults={"role": "WALI", "ward_student": zaki, "program_study": "Orang Tua / Wali Mahasiswa"}
    )
    ukm, ukm_created = CampusCommunity.objects.get_or_create(
        name="Himpunan Mahasiswa Informatika (HMIF)",
        defaults={"category": "HIMPUNAN", "description": "Wadah kolaborasi, lomba & riset mahasiswa Informatika FTI.", "created_by": zaki},
    )
    if ukm_created:
        ukm.members.add(zaki, novisa)
        CommunityPost.objects.create(
            community=ukm, author=zaki, title="Open Recruitment Panitia Hackathon 2026",
            content="Yuk gabung menjadi panitia Hackathon FTI UNU Yogyakarta semester ini!",
        )

    # Seed OBE (CPL/CPMK), SKPI & E-Library
    cpl1, _ = CPLOutcome.objects.get_or_create(
        code="CPL-01",
        defaults={"description": "Mampu merancang dan mengembangkan aplikasi perangkat lunak web yang aman dan skalabel."},
    )
    if if4:
        CourseCPMK.objects.get_or_create(
            course=if4, cpl=cpl1, code="CPMK-1",
            defaults={"description": "Mampu merancang dan mengevaluasi manajemen proyek secara terstruktur."},
        )
    SKPIActivity.objects.get_or_create(
        student=zaki, title="Juara 1 Lomba Web Development FTI 2026",
        defaults={"category": "LOMBA", "organizer": "FTI UNU Yogyakarta", "points": 40, "status": "TERVERIFIKASI", "verified_by": admin_user},
    )
    LibraryBook.objects.get_or_create(
        isbn="978-602-0001-01",
        defaults={"title": "Dasar Manajemen Proyek & Metodologi Riset", "author": "Dr. Hendra Wijaya", "category": "Informatika", "total_copies": 5, "available_copies": 5},
    )
    LibraryBook.objects.get_or_create(
        isbn="978-602-0001-02",
        defaults={"title": "Rekayasa Perangkat Lunak Modern & Keamanan Siber", "author": "Dr. Rina Kartika", "category": "Keamanan Siber", "total_copies": 4, "available_copies": 4},
    )

    return admin_user, zaki
