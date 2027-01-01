from datetime import time, timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone

from lms.models import AcademicRequest, Attendance, AttendanceAuditLog, AttendanceSession, Course, LecturerEvaluation, Notification, Semester, StudentProfile, StudyTeam, Task, VaultItem

User = get_user_model()


class LectryxDjangoLMSTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(username="admin_test", email="admin@test.id", password="password123")
        self.student = User.objects.create_user(username="mhs1", email="mhs1@test.id", password="password123", first_name="Zaki")

    def test_t1_django_admin_and_5_students_enrollment(self):
        """T1: Admin buat semester Ganjil 2026, tambah MK Pemrograman Web & daftarkan 5 mahasiswa."""
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get("/admin/").status_code, 200)

        sem = Semester.objects.create(name="Ganjil 2026", is_active=True)
        course = Course.objects.create(
            semester=sem, code="IF304", name="Pemrograman Web", credits=3,
            room="Lab 2", lecturer_name="Pak Hendra", schedule_day="Kamis", schedule_time=time(8, 0),
        )
        students = [self.student] + [
            User.objects.create_user(username=f"mhs{i}", email=f"mhs{i}@test.id", password="password123")
            for i in range(2, 6)
        ]
        course.students.set(students)
        self.assertEqual(course.students.count(), 5)

        for stu in students:
            self.client.force_login(stu)
            resp = self.client.get("/campus/")
            self.assertEqual(resp.status_code, 200)
            self.assertContains(resp, "Pemrograman Web")

    def test_t2_rbac_student_blocked_from_admin(self):
        """T2: Mahasiswa (is_staff=False) ditolak akses ke /admin/ dan /panel-admin/."""
        self.client.force_login(self.student)
        r_admin = self.client.get("/admin/")
        self.assertEqual(r_admin.status_code, 302)  # redirect to admin login
        r_panel = self.client.get("/panel-admin/")
        self.assertEqual(r_panel.status_code, 403)

    def test_t3_auth_register_and_profile(self):
        """T3: Registrasi akun mahasiswa & sesi aktif."""
        resp = self.client.post(
            "/auth/register/",
            {"name": "Novisa Zaida", "nim": "251111042", "program_study": "Informatika", "email": "novisa@test.id", "password": "password123"},
        )
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.client.get("/dashboard/").status_code, 200)

    def test_t4_attendance_guard_75_and_admin_monitoring(self):
        """T4: Mahasiswa diblokir ubah manual (403); Admin catat 5 Hadir & 2 Alpha -> rasio 71%, alert_uas=True & tampil di Panel Admin."""
        sem = Semester.objects.create(name="Ganjil 2026")
        course = Course.objects.create(semester=sem, code="IF303", name="Jaringan Komputer", credits=3)
        course.students.add(self.student)

        # Mahasiswa tidak boleh mengubah absensi secara manual (anti kecurangan -> 403)
        self.client.force_login(self.student)
        r_cheat = self.client.post(f"/api/attendance/{course.id}/checkin/", {"meeting_no": 1, "status": "HADIR"})
        self.assertEqual(r_cheat.status_code, 403)

        # Admin mengelola 5 Hadir & 2 Alpha untuk mahasiswa
        self.client.force_login(self.admin)
        for m in range(1, 6):
            r = self.client.post(f"/api/attendance/{course.id}/checkin/", {"student_id": self.student.id, "meeting_no": m, "status": "HADIR"})
            self.assertEqual(r.status_code, 200)
        for m in (6, 7):
            r = self.client.post(f"/api/attendance/{course.id}/checkin/", {"student_id": self.student.id, "meeting_no": m, "status": "ALPHA"})
            self.assertEqual(r.status_code, 200)

        data = r.json()
        self.assertEqual(data["ratio"], 71.4)
        self.assertTrue(data["alert_uas"])
        self.assertTrue(Notification.objects.filter(user=self.student, category="ATTENDANCE_ALERT").exists())

        # Cek log monitoring Admin
        admin_resp = self.client.get("/panel-admin/")
        self.assertEqual(admin_resp.status_code, 200)
        self.assertContains(admin_resp, "Jaringan Komputer")

    def test_t5_deadline_radar_gclassroom_sync(self):
        """T5: Sinkronisasi Google Classroom tarik tugas tenggat H-1 ke Kanban berlabel GCLASSROOM."""
        sem = Semester.objects.create(name="Ganjil 2026")
        course = Course.objects.create(semester=sem, code="IF301", name="Manajemen Proyek", credits=3)
        course.students.add(self.student)

        self.client.force_login(self.student)
        r = self.client.post("/radar/sync-classroom/")
        self.assertEqual(r.status_code, 302)
        self.assertTrue(Task.objects.filter(student=self.student, source="GCLASSROOM").exists())
        self.assertTrue(Notification.objects.filter(user=self.student, category="DEADLINE_H1").exists())

    def test_t6_knowledge_vault_upload_and_ctrl_k_search(self):
        """T6: Unggah Slide_Django_ORM.pdf bertag #UTS lalu cari 'ORM' via Ctrl+K."""
        sem = Semester.objects.create(name="Ganjil 2026")
        course = Course.objects.create(semester=sem, code="IF304", name="Pemrograman Web", credits=3)
        course.students.add(self.student)

        self.client.force_login(self.student)
        pdf = SimpleUploadedFile("Slide_Django_ORM.pdf", b"%PDF-1.4 dummy django orm", content_type="application/pdf")
        r = self.client.post(
            "/vault/create/",
            {"course_id": course.id, "meeting_no": 4, "title": "Slide Django ORM", "item_type": "FILE", "tags": "#UTS", "file": pdf},
        )
        self.assertEqual(r.status_code, 302)

        search = self.client.get("/api/v1/search/?q=ORM")
        self.assertEqual(search.status_code, 200)
        hits = search.json()["data"]["vault_items"]
        self.assertTrue(any("Slide_Django_ORM" in (h["file_name"] or h["title"]) for h in hits))

    def test_t7_study_matrix_sync_and_admin_archive_readonly(self):
        """T7: Sub-tugas tim otomatis masuk radar anggota & Admin arsipkan semester jadi read-only."""
        sem = Semester.objects.create(name="Ganjil 2026")
        course = Course.objects.create(semester=sem, code="IF304", name="Pemrograman Web", credits=3)
        member = User.objects.create_user(username="mhs2", email="mhs2@test.id", password="password123")
        course.students.add(self.student, member)

        team = StudyTeam.objects.create(semester=sem, course=course, name="Tim Django", created_by=self.student)
        team.members.add(self.student, member)

        self.client.force_login(self.student)
        due_h2 = (timezone.now() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
        r_sub = self.client.post(
            f"/teams/{team.id}/subtasks/create/",
            {"title": "Implementasi Admin", "pic_user_id": member.id, "due_date": due_h2, "weight": 2},
        )
        self.assertEqual(r_sub.status_code, 302)
        self.assertTrue(Task.objects.filter(student=member, source="STUDY_MATRIX", title__icontains="Implementasi Admin").exists())

        # Admin arsipkan semester 1-klik
        self.client.force_login(self.admin)
        r_arch = self.client.post(f"/archive/{sem.id}/lock/")
        self.assertEqual(r_arch.status_code, 302)
        sem.refresh_from_db()
        self.assertTrue(sem.is_archived)

        # Mutasi presensi pada semester arsip diblokir (403) bahkan untuk Admin
        r_block = self.client.post(f"/api/attendance/{course.id}/checkin/", {"student_id": self.student.id, "meeting_no": 1, "status": "HADIR"})
        self.assertEqual(r_block.status_code, 403)

    def test_t8_qr_attendance_rbac_3_roles(self):
        """T8: RBAC 3 Role — Admin kelola penuh, Dosen hanya buka sesi/QR, Mahasiswa hanya scan QR."""
        sem = Semester.objects.create(name="Ganjil 2026")
        dosen = User.objects.create_user(username="dosen_test", email="dosen@test.id", password="password123")
        course = Course.objects.create(semester=sem, code="IF304", name="Pemrograman Web", credits=3, lecturer=dosen)
        course.students.add(self.student)

        StudentProfile.objects.create(user=dosen, role="DOSEN", nim="NIDN-01")
        StudentProfile.objects.create(user=self.student, role="MAHASISWA", nim="251111070")

        # 1. Mahasiswa ditolak buka sesi QR & ditolak edit absensi Admin
        self.client.force_login(self.student)
        self.assertEqual(self.client.get("/absen-qr/dosen/").status_code, 403)
        self.assertEqual(self.client.post("/api/qr/sessions/open/", {"course_id": course.id, "meeting_no": 1}).status_code, 403)
        self.assertEqual(
            self.client.post("/panel-admin/absensi/update/", {"student_id": self.student.id, "course_id": course.id, "meeting_no": 1, "status": "HADIR"}).status_code,
            403,
        )

        # 2. Dosen boleh buka sesi QR, tapi ditolak akses Panel Admin & edit absensi
        self.client.force_login(dosen)
        self.assertEqual(self.client.get("/absen-qr/dosen/").status_code, 200)
        r_open = self.client.post("/api/qr/sessions/open/", {"course_id": course.id, "meeting_no": 2}, HTTP_ACCEPT="application/json")
        self.assertEqual(r_open.status_code, 200)
        self.assertEqual(self.client.get("/panel-admin/").status_code, 403)
        self.assertEqual(
            self.client.post("/panel-admin/absensi/update/", {"student_id": self.student.id, "course_id": course.id, "meeting_no": 2, "status": "IZIN"}).status_code,
            403,
        )

        # 3. Admin boleh kelola & edit absensi mahasiswa secara penuh
        self.client.force_login(self.admin)
        r_adm = self.client.post(
            "/panel-admin/absensi/update/",
            {"student_id": self.student.id, "course_id": course.id, "meeting_no": 2, "status": "IZIN"},
        )
        self.assertEqual(r_adm.status_code, 302)
        att = Attendance.objects.get(student=self.student, course=course, meeting_no=2)
        self.assertEqual(att.status, "IZIN")
        self.assertEqual(att.checked_in_via, "ADMIN")

    def test_t9_dynamic_qr_10s_expiry_and_anti_cheat(self):
        """T9: Token QR valid dalam 10 detik, langsung expired (>10 detik) untuk cegah titip absen."""
        import time as time_mod

        sem = Semester.objects.create(name="Ganjil 2026")
        dosen = User.objects.create_user(username="dosen_qr", email="dosenqr@test.id", password="password123")
        course = Course.objects.create(semester=sem, code="IF304", name="Pemrograman Web", credits=3, lecturer=dosen)
        course.students.add(self.student)

        StudentProfile.objects.create(user=dosen, role="DOSEN")
        StudentProfile.objects.create(user=self.student, role="MAHASISWA")

        session = AttendanceSession.objects.create(course=course, meeting_no=5, opened_by=dosen, token_ttl_seconds=10, is_active=True)

        # Token dari 15 detik lalu (simulasi foto QR dikirim ke WA) -> langsung kedaluwarsa (410)
        expired_token = session.generate_dynamic_token(now_ts=time_mod.time() - 15)["token"]
        self.client.force_login(self.student)
        r_exp = self.client.post("/api/qr/scan/", {"token": expired_token})
        self.assertEqual(r_exp.status_code, 410)
        self.assertTrue(r_exp.json()["expired"])

        # Token palsu / tanda tangan diubah -> ditolak (400)
        valid_token = session.generate_dynamic_token()["token"]
        forged_token = valid_token[:-4] + "0000"
        r_forge = self.client.post("/api/qr/scan/", {"token": forged_token})
        self.assertEqual(r_forge.status_code, 400)

        # Token valid (< 10 detik) -> berhasil dicatat via QR
        r_ok = self.client.post("/api/qr/scan/", {"token": valid_token})
        self.assertEqual(r_ok.status_code, 200)
        self.assertTrue(r_ok.json()["ok"])
        att = Attendance.objects.get(student=self.student, course=course, meeting_no=5)
        self.assertEqual(att.status, "HADIR")
        self.assertEqual(att.checked_in_via, "QR")

        # Setelah dosen menutup sesi -> token langsung tidak berlaku (410)
        self.client.force_login(dosen)
        self.client.post(f"/api/qr/sessions/{session.id}/close/", HTTP_ACCEPT="application/json")
        self.client.force_login(self.student)
        r_closed = self.client.post("/api/qr/scan/", {"token": valid_token})
        self.assertEqual(r_closed.status_code, 410)

    def test_t10_dosen_course_ownership(self):
        """T10: Dosen hanya bisa membuka sesi QR untuk mata kuliah yang ia ampu (403 untuk MK dosen lain)."""
        sem = Semester.objects.create(name="Ganjil 2026")
        dosen_a = User.objects.create_user(username="dosen_a", email="a@test.id", password="password123")
        dosen_b = User.objects.create_user(username="dosen_b", email="b@test.id", password="password123")
        StudentProfile.objects.create(user=dosen_a, role="DOSEN")
        StudentProfile.objects.create(user=dosen_b, role="DOSEN")

        mk_a = Course.objects.create(semester=sem, code="IF304", name="Pemrograman Web", credits=3, lecturer=dosen_a)
        mk_b = Course.objects.create(semester=sem, code="IF302", name="Statistika Dasar", credits=3, lecturer=dosen_b)

        self.client.force_login(dosen_a)
        page = self.client.get("/absen-qr/dosen/")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Pemrograman Web")
        self.assertNotContains(page, "Statistika Dasar")

        # Dosen A boleh buka MK miliknya
        r_ok = self.client.post("/api/qr/sessions/open/", {"course_id": mk_a.id, "meeting_no": 1}, HTTP_ACCEPT="application/json")
        self.assertEqual(r_ok.status_code, 200)
        sid = r_ok.json()["session"]["session_id"]

        # Dosen A ditolak buka MK milik Dosen B
        r_deny = self.client.post("/api/qr/sessions/open/", {"course_id": mk_b.id, "meeting_no": 1}, HTTP_ACCEPT="application/json")
        self.assertEqual(r_deny.status_code, 403)

        # Dosen B tidak bisa ambil token sesi milik Dosen A
        self.client.force_login(dosen_b)
        self.assertEqual(self.client.get(f"/api/qr/sessions/{sid}/token/").status_code, 404)

    def test_t11_duplicate_device_detection_and_rate_limit(self):
        """T11: 2 akun scan QR dengan perangkat/IP identik ditandai mencurigakan; Admin dapat menghapus flag; rate limit 429."""
        cache.clear()
        sem = Semester.objects.create(name="Ganjil 2026")
        dosen = User.objects.create_user(username="dosen_dev", email="dd@test.id", password="password123")
        StudentProfile.objects.create(user=dosen, role="DOSEN")
        m2 = User.objects.create_user(username="mhs_dup2", email="m2@test.id", password="password123", first_name="Budi")
        m3 = User.objects.create_user(username="mhs_clean3", email="m3@test.id", password="password123", first_name="Citra")
        course = Course.objects.create(semester=sem, code="IF304", name="Pemrograman Web", credits=3, lecturer=dosen)
        course.students.add(self.student, m2, m3)

        session = AttendanceSession.objects.create(course=course, meeting_no=3, opened_by=dosen, token_ttl_seconds=10, is_active=True)
        token = session.generate_dynamic_token()["token"]

        same_headers = {"REMOTE_ADDR": "10.0.0.15", "HTTP_USER_AGENT": "LectryxPhone/1.0"}
        # M1 scan pertama -> aman
        self.client.force_login(self.student)
        r1 = self.client.post("/api/qr/scan/", {"token": token, "device_fp": "fp-hp-1"}, **same_headers)
        self.assertEqual(r1.status_code, 200)
        self.assertFalse(r1.json()["suspicious"])

        # M1 scan ulang sendiri -> tetap aman
        r1_again = self.client.post("/api/qr/scan/", {"token": token, "device_fp": "fp-hp-1"}, **same_headers)
        self.assertFalse(r1_again.json()["suspicious"])

        # M2 scan dari perangkat/IP identik (titip HP) -> keduanya ditandai mencurigakan
        self.client.force_login(m2)
        r2 = self.client.post("/api/qr/scan/", {"token": token, "device_fp": "fp-hp-1"}, **same_headers)
        self.assertEqual(r2.status_code, 200)
        self.assertTrue(r2.json()["suspicious"])

        # M3 scan dari perangkat berbeda di IP Wi-Fi yang sama -> tetap aman
        self.client.force_login(m3)
        r3 = self.client.post("/api/qr/scan/", {"token": token, "device_fp": "fp-hp-3"}, REMOTE_ADDR="10.0.0.15", HTTP_USER_AGENT="OtherPhone/2.0")
        self.assertEqual(r3.status_code, 200)
        self.assertFalse(r3.json()["suspicious"])

        att1 = Attendance.objects.get(student=self.student, course=course, meeting_no=3)
        att2 = Attendance.objects.get(student=m2, course=course, meeting_no=3)
        att3 = Attendance.objects.get(student=m3, course=course, meeting_no=3)
        self.assertTrue(att1.is_suspicious)
        self.assertTrue(att2.is_suspicious)
        self.assertFalse(att3.is_suspicious)
        self.assertEqual(att1.ip_address, "10.0.0.15")

        # Admin melihat peringatan di Panel Admin & menghapus flag
        self.client.force_login(self.admin)
        panel = self.client.get("/panel-admin/")
        self.assertContains(panel, "Indikasi Titip Absen")
        self.assertEqual(self.client.post(f"/panel-admin/absensi/{att1.id}/clear-flag/").status_code, 302)
        att1.refresh_from_db()
        self.assertFalse(att1.is_suspicious)

        # Rate limit scan (>15 kali/menit) -> 429
        self.client.force_login(m3)
        last_status = 200
        for _ in range(16):
            last_status = self.client.post("/api/qr/scan/", {"token": "INVALID"}).status_code
        self.assertEqual(last_status, 429)

    def test_t12_auto_alpha_on_close_session(self):
        """T12: Menutup sesi QR otomatis mencatat ALPHA bagi mahasiswa yang belum presensi tanpa menimpa HADIR/IZIN."""
        sem = Semester.objects.create(name="Ganjil 2026")
        dosen = User.objects.create_user(username="dosen_aa", email="daa@test.id", password="password123")
        StudentProfile.objects.create(user=dosen, role="DOSEN")
        m_izin = User.objects.create_user(username="m_izin", email="mi@test.id", password="password123")
        m_absent = User.objects.create_user(username="m_absent", email="ma@test.id", password="password123")
        course = Course.objects.create(semester=sem, code="IF304", name="Pemrograman Web", credits=3, lecturer=dosen)
        course.students.add(self.student, m_izin, m_absent)

        Attendance.objects.create(student=m_izin, course=course, meeting_no=4, status="IZIN", checked_in_via="ADMIN")
        session = AttendanceSession.objects.create(course=course, meeting_no=4, opened_by=dosen, token_ttl_seconds=10, is_active=True)

        # self.student scan QR HADIR
        self.client.force_login(self.student)
        self.client.post("/api/qr/scan/", {"token": session.generate_dynamic_token()["token"]})

        # Dosen tutup sesi -> m_absent otomatis ALPHA
        self.client.force_login(dosen)
        r_close = self.client.post(f"/api/qr/sessions/{session.id}/close/", HTTP_ACCEPT="application/json")
        self.assertEqual(r_close.status_code, 200)
        self.assertEqual(r_close.json()["auto_alpha_count"], 1)

        self.assertEqual(Attendance.objects.get(student=self.student, course=course, meeting_no=4).status, "HADIR")
        self.assertEqual(Attendance.objects.get(student=m_izin, course=course, meeting_no=4).status, "IZIN")
        att_abs = Attendance.objects.get(student=m_absent, course=course, meeting_no=4)
        self.assertEqual(att_abs.status, "ALPHA")
        self.assertEqual(att_abs.checked_in_via, "SYSTEM")
        self.assertTrue(Notification.objects.filter(user=m_absent, category="ATTENDANCE_ALERT").exists())

        # Tutup ulang idempoten
        r_again = self.client.post(f"/api/qr/sessions/{session.id}/close/", HTTP_ACCEPT="application/json")
        self.assertEqual(r_again.json()["auto_alpha_count"], 0)

    def test_t13_admin_export_attendance_csv(self):
        """T13: Export CSV rekap absensi hanya untuk Admin, dukung filter MK & cegah CSV formula injection."""
        sem = Semester.objects.create(name="Ganjil 2026")
        dosen = User.objects.create_user(username="dosen_csv", email="dc@test.id", password="password123")
        StudentProfile.objects.create(user=dosen, role="DOSEN")
        self.student.first_name = "=CMD()"
        self.student.save()
        StudentProfile.objects.create(user=self.student, role="MAHASISWA", nim="251111070")
        c1 = Course.objects.create(semester=sem, code="IF304", name="Pemrograman Web", credits=3, lecturer=dosen)
        c2 = Course.objects.create(semester=sem, code="IF301", name="Manajemen Proyek", credits=3)
        Attendance.objects.create(student=self.student, course=c1, meeting_no=1, status="HADIR", checked_in_via="QR")
        Attendance.objects.create(student=self.student, course=c2, meeting_no=1, status="ALPHA", checked_in_via="SYSTEM")

        # Mahasiswa & Dosen ditolak (403)
        self.client.force_login(self.student)
        self.assertEqual(self.client.get("/panel-admin/absensi/export-csv/").status_code, 403)
        self.client.force_login(dosen)
        self.assertEqual(self.client.get("/panel-admin/absensi/export-csv/").status_code, 403)

        # Admin ekspor filter c1
        self.client.force_login(self.admin)
        resp = self.client.get(f"/panel-admin/absensi/export-csv/?course_id={c1.id}")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("text/csv", resp["Content-Type"])
        csv_text = resp.content.decode("utf-8-sig")
        self.assertIn("IF304", csv_text)
        self.assertNotIn("IF301", csv_text)
        self.assertIn("'=CMD()", csv_text)

    def test_t14_academic_request_attachment_and_attendance_sync(self):
        """T14: Lampiran bukti izin/sakit divalidasi, diproteksi RBAC, dan saat disetujui Admin otomatis update absensi."""
        import tempfile
        from django.test import override_settings

        with tempfile.TemporaryDirectory() as tmpdir, override_settings(MEDIA_ROOT=tmpdir):
            self._run_t14()

    def _run_t14(self):
        sem = Semester.objects.create(name="Ganjil 2026")
        course = Course.objects.create(semester=sem, code="IF302", name="Statistika Dasar", credits=3)
        other_stu = User.objects.create_user(username="other_stu", email="os@test.id", password="password123")
        course.students.add(self.student, other_stu)
        Attendance.objects.create(student=self.student, course=course, meeting_no=6, status="ALPHA", checked_in_via="SYSTEM")

        self.client.force_login(self.student)
        # Tolak ekstensi berbahaya (.exe)
        bad_file = SimpleUploadedFile("virus.exe", b"MZ", content_type="application/octet-stream")
        self.client.post(
            "/akademik/surat/",
            {"req_type": "SAKIT", "course_id": course.id, "meeting_no": 6, "subject": "Sakit Demam", "attachment": bad_file},
        )
        self.assertEqual(AcademicRequest.objects.count(), 0)

        # Terima PDF valid
        pdf = SimpleUploadedFile("surat_dokter.pdf", b"%PDF-1.4 surat sakit", content_type="application/pdf")
        r_sub = self.client.post(
            "/akademik/surat/",
            {"req_type": "SAKIT", "course_id": course.id, "meeting_no": 6, "subject": "Surat Sakit Dokter", "attachment": pdf},
        )
        self.assertEqual(r_sub.status_code, 302)
        req = AcademicRequest.objects.get(user=self.student)
        self.assertEqual(req.course_id, course.id)
        self.assertEqual(req.meeting_no, 6)
        self.assertTrue(bool(req.attachment))

        # Mahasiswa lain ditolak mengunduh lampiran (403)
        self.client.force_login(other_stu)
        self.assertEqual(self.client.get(f"/akademik/surat/{req.id}/lampiran/").status_code, 403)

        # Pemilik & Admin boleh mengunduh (200)
        self.client.force_login(self.student)
        r_dl = self.client.get(f"/akademik/surat/{req.id}/lampiran/")
        self.assertEqual(r_dl.status_code, 200)
        r_dl.close()

        # Admin setujui -> absensi P6 otomatis berubah dari ALPHA ke SAKIT
        self.client.force_login(self.admin)
        r_dl_adm = self.client.get(f"/akademik/surat/{req.id}/lampiran/")
        self.assertEqual(r_dl_adm.status_code, 200)
        r_dl_adm.close()

        r_app = self.client.post(f"/panel-admin/surat/{req.id}/approve/", {"sync_status": "SAKIT"})
        self.assertEqual(r_app.status_code, 302)
        req.refresh_from_db()
        self.assertEqual(req.status, "SELESAI")
        att = Attendance.objects.get(student=self.student, course=course, meeting_no=6)
        self.assertEqual(att.status, "SAKIT")
        self.assertEqual(att.checked_in_via, "ADMIN")
        self.assertTrue(Notification.objects.filter(user=self.student, category="ACADEMIC_APPROVED").exists())

    def test_t15_security_idor_uploads_redirect_calendar_xff(self):
        """T15: Tutup IDOR vault/kelas, validasi upload vault, open redirect, bug kalender, media publik & XFF spoofing."""
        import tempfile
        from django.test import RequestFactory, override_settings
        from lms.views import get_client_ip

        sem = Semester.objects.create(name="Ganjil 2026")
        course = Course.objects.create(semester=sem, code="IF304", name="Pemrograman Web", credits=3)
        outsider = User.objects.create_user(username="outsider_t15", email="out@test.id", password="password123")
        course.students.add(self.student)

        with tempfile.TemporaryDirectory() as tmpdir, override_settings(MEDIA_ROOT=tmpdir):
            # Outsider tidak boleh upload materi atau post forum di kelas orang lain
            self.client.force_login(outsider)
            self.assertEqual(
                self.client.post("/vault/create/", {"course_id": course.id, "item_type": "MARKDOWN", "title": "Hack"}).status_code,
                403,
            )
            self.assertEqual(
                self.client.post(f"/kelas/{course.id}/post/", {"title": "Spam", "content": "Halo"}).status_code,
                403,
            )

            # Mahasiswa terdaftar: tolak .exe, terima .pdf
            self.client.force_login(self.student)
            bad = SimpleUploadedFile("shell.exe", b"MZ", content_type="application/octet-stream")
            self.client.post("/vault/create/", {"course_id": course.id, "item_type": "FILE", "title": "Bad", "file": bad})
            self.assertEqual(VaultItem.objects.count(), 0)

            good = SimpleUploadedFile("modul.pdf", b"%PDF-1.4 ok", content_type="application/pdf")
            self.client.post("/vault/create/", {"course_id": course.id, "item_type": "FILE", "title": "Modul", "file": good})
            item = VaultItem.objects.get()

            # Akses langsung /media/ ditolak (404), download RBAC diizinkan untuk anggota & ditolak untuk outsider
            self.assertEqual(self.client.get(f"/media/{item.file.name}").status_code, 404)
            r_dl = self.client.get(f"/vault/{item.id}/download/")
            self.assertEqual(r_dl.status_code, 200)
            r_dl.close()

            self.client.force_login(outsider)
            self.assertEqual(self.client.get(f"/vault/{item.id}/download/").status_code, 403)

            # Post forum pada semester arsip ditolak (403)
            sem.is_archived = True
            sem.save()
            self.client.force_login(self.student)
            self.assertEqual(
                self.client.post(f"/kelas/{course.id}/post/", {"title": "Late", "content": "Test"}).status_code,
                403,
            )

        # Open redirect via HTTP_REFERER diblokir
        sem2 = Semester.objects.create(name="Genap 2027", is_archived=False)
        c2 = Course.objects.create(semester=sem2, code="IF308", name="Keamanan", credits=3)
        c2.students.add(self.student)
        self.client.force_login(self.student)
        r_redir = self.client.post(
            "/radar/create/",
            {"title": "Tugas Aman", "course_id": c2.id, "due_date": "2027-01-10T10:00"},
            HTTP_REFERER="https://evil.example/phish",
        )
        self.assertEqual(r_redir.status_code, 302)
        self.assertEqual(r_redir["Location"], "/radar/")

        # Kalender tidak 500 dengan parameter invalid
        self.assertEqual(self.client.get("/kalender/?month=abc&year=99999").status_code, 200)
        self.assertEqual(self.client.get("/kalender/?month=99&year=-5").status_code, 200)

        # X-Forwarded-For hanya dipercaya bila TRUST_PROXY_HEADERS=True
        rf = RequestFactory()
        req = rf.get("/", REMOTE_ADDR="192.168.1.5", HTTP_X_FORWARDED_FOR="8.8.8.8")
        with override_settings(TRUST_PROXY_HEADERS=False):
            self.assertEqual(get_client_ip(req), "192.168.1.5")
        with override_settings(TRUST_PROXY_HEADERS=True):
            self.assertEqual(get_client_ip(req), "8.8.8.8")

    def test_t16_auth_demo_guards_login_rate_limit_and_dosen_redirect(self):
        """T16: demo_dosen wajib POST, semua demo mati saat DEMO_LOGIN_ENABLED=False, dosen redirect ke QR, rate limit login 429."""
        from django.test import override_settings

        cache.clear()
        self.assertEqual(self.client.get("/auth/demo-dosen/").status_code, 405)

        with override_settings(DEMO_LOGIN_ENABLED=False):
            self.assertEqual(self.client.post("/auth/demo/").status_code, 403)
            self.assertEqual(self.client.post("/auth/demo-dosen/").status_code, 403)
            self.assertEqual(self.client.post("/auth/demo-admin/").status_code, 403)
            login_page = self.client.get("/auth/login/")
            self.assertNotContains(login_page, "/auth/demo-admin/")

        # Dosen login melalui portal khusus Dosen (/auth/login/dosen/) diarahkan ke /absen-qr/dosen/
        dosen = User.objects.create_user(username="dosen_t16", email="dt16@test.id", password="password123")
        StudentProfile.objects.create(user=dosen, role="DOSEN")
        r_login = self.client.post("/auth/login/dosen/", {"email": "dosen_t16", "password": "password123"})
        self.assertRedirects(r_login, "/absen-qr/dosen/")
        self.client.logout()

        # Password seluruhnya angka ditolak validator
        r_num = self.client.post(
            "/auth/register/",
            {"name": "Uji Angka", "nim": "111", "email": "angka@test.id", "password": "123456"},
        )
        self.assertEqual(r_num.status_code, 400)

        # Rate limit login (10 gagal -> ke-11 returns 429)
        last = 200
        for _ in range(11):
            last = self.client.post("/auth/login/dosen/", {"email": "dosen_t16", "password": "wrong"}).status_code
        self.assertEqual(last, 429)

    def test_t17_google_classroom_live_api_mocked(self):
        """T17: Jika SocialToken Google tersedia, sync_google_classroom memanggil REST API Google Classroom sungguhan."""
        from unittest.mock import MagicMock, patch
        from allauth.socialaccount.models import SocialAccount, SocialApp, SocialToken

        sem = Semester.objects.create(name="Ganjil 2026")
        course = Course.objects.create(semester=sem, code="IF304", name="Pemrograman Web", credits=3)
        course.students.add(self.student)

        app = SocialApp.objects.create(provider="google", name="Google", client_id="cid", secret="sec")
        acct = SocialAccount.objects.create(user=self.student, provider="google", uid="google-uid-1")
        SocialToken.objects.create(app=app, account=acct, token="fake-live-oauth-token")

        resp_courses = MagicMock(status_code=200)
        resp_courses.json.return_value = {"courses": [{"id": "101", "name": "IF304 Pemrograman Web"}]}
        resp_cw = MagicMock(status_code=200)
        resp_cw.json.return_value = {
            "courseWork": [{
                "id": "cw9",
                "title": "Tugas Live Google Classroom",
                "dueDate": {"year": 2026, "month": 12, "day": 25},
                "dueTime": {"hours": 10, "minutes": 0},
            }]
        }

        resp_subs = MagicMock(status_code=200)
        resp_subs.json.return_value = {"studentSubmissions": []}

        self.client.force_login(self.student)
        with patch("lms.views.requests.get", side_effect=[resp_courses, resp_subs, resp_cw]):
            r = self.client.post("/radar/sync-classroom/")
        self.assertEqual(r.status_code, 302)
        t = Task.objects.get(student=self.student, external_id="gcr-101-cw9")
        self.assertEqual(t.title, "Tugas Live Google Classroom")
        self.assertEqual(t.course_id, course.id)

    def test_t18_notifications_reject_delete_audit_log_and_edom(self):
        """T18: Notifikasi mark-read, tolak pengajuan, hapus tugas/materi, audit log absensi & EDOM database."""
        sem = Semester.objects.create(name="Ganjil 2026")
        course = Course.objects.create(semester=sem, code="IF304", name="Pemrograman Web", credits=3)
        peer = User.objects.create_user(username="peer_t18", email="peer@test.id", password="password123")
        course.students.add(self.student, peer)

        # Notifikasi mark-read & mark-all-read
        n1 = Notification.objects.create(user=self.student, title="N1", message="m1")
        Notification.objects.create(user=self.student, title="N2", message="m2")
        self.client.force_login(self.student)
        self.assertEqual(self.client.post(f"/notifications/{n1.id}/read/").status_code, 302)
        n1.refresh_from_db()
        self.assertTrue(n1.is_read)
        self.assertEqual(Notification.objects.filter(user=self.student, is_read=False).count(), 1)
        self.client.post("/notifications/read-all/")
        self.assertEqual(Notification.objects.filter(user=self.student, is_read=False).count(), 0)

        # Hapus tugas (peer ditolak 404, pemilik berhasil)
        task = Task.objects.create(student=self.student, course=course, title="Hapus Saya", due_date=timezone.now() + timedelta(days=1))
        self.client.force_login(peer)
        self.assertEqual(self.client.post(f"/radar/{task.id}/delete/").status_code, 404)
        self.client.force_login(self.student)
        self.assertEqual(self.client.post(f"/radar/{task.id}/delete/").status_code, 302)
        self.assertFalse(Task.objects.filter(id=task.id).exists())

        # Hapus materi vault (peer ditolak 403, pemilik berhasil)
        vi = VaultItem.objects.create(course=course, uploaded_by=self.student, meeting_no=1, title="Note", item_type="MARKDOWN", markdown_content="hi")
        self.client.force_login(peer)
        self.assertEqual(self.client.post(f"/vault/{vi.id}/delete/").status_code, 403)
        self.client.force_login(self.student)
        self.assertEqual(self.client.post(f"/vault/{vi.id}/delete/").status_code, 302)
        self.assertFalse(VaultItem.objects.filter(id=vi.id).exists())

        # EDOM tersimpan di database & rata-rata tampil anonim di Panel Admin
        self.client.post("/akademik/edom/", {f"rating_{course.id}": 4, f"comment_{course.id}": "Sangat jelas"})
        ev = LecturerEvaluation.objects.get(student=self.student, course=course)
        self.assertEqual(ev.rating, 4)

        # Tolak pengajuan + alasan & notifikasi
        req = AcademicRequest.objects.create(user=self.student, req_type="IZIN", subject="Izin Acara")
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(f"/panel-admin/surat/{req.id}/reject/", {"reason": "Bukti kurang"}).status_code, 302)
        req.refresh_from_db()
        self.assertEqual(req.status, "DITOLAK")
        self.assertEqual(req.rejection_reason, "Bukti kurang")
        self.assertTrue(Notification.objects.filter(user=self.student, category="ACADEMIC_REJECTED").exists())

        # Audit log perubahan absensi oleh Admin
        Attendance.objects.create(student=self.student, course=course, meeting_no=2, status="ALPHA", checked_in_via="SYSTEM")
        self.client.post(
            "/panel-admin/absensi/update/",
            {"student_id": self.student.id, "course_id": course.id, "meeting_no": 2, "status": "HADIR", "reason": "Koreksi sistem"},
        )
        audit = AttendanceAuditLog.objects.get(student=self.student, course=course, meeting_no=2)
        self.assertEqual(audit.old_status, "ALPHA")
        self.assertEqual(audit.new_status, "HADIR")
        self.assertEqual(audit.changed_by_id, self.admin.id)
        self.assertEqual(audit.reason, "Koreksi sistem")

        panel = self.client.get("/panel-admin/")
        self.assertContains(panel, "Koreksi sistem")
        self.assertContains(panel, "4,00 / 5")

    def test_t19_database_url_parser_and_whitenoise(self):
        """T19: Parser DATABASE_URL mendukung PostgreSQL/SQLite & WhiteNoise middleware aktif."""
        from django.conf import settings as dj_settings
        from lectryx_project.settings import _parse_database_url

        pg = _parse_database_url("postgresql://user:p%40ss@db.host.id:5433/lectryx?sslmode=require")
        self.assertEqual(pg["ENGINE"], "django.db.backends.postgresql")
        self.assertEqual(pg["PASSWORD"], "p@ss")
        self.assertEqual(pg["PORT"], "5433")
        self.assertEqual(pg["OPTIONS"], {"sslmode": "require"})

        sq = _parse_database_url("sqlite:///D:/lectryx/db.sqlite3")
        self.assertEqual(sq["ENGINE"], "django.db.backends.sqlite3")
        self.assertEqual(sq["NAME"], "D:/lectryx/db.sqlite3")

        with self.assertRaises(ValueError):
            _parse_database_url("mysql://user:pass@localhost/db")

        self.assertIn("whitenoise.middleware.WhiteNoiseMiddleware", dj_settings.MIDDLEWARE)

    def test_t20_separate_login_portals_and_dosen_qr_only_isolation(self):
        """T20: Login Admin, Dosen, dan Mahasiswa terpisah ketat (403 lintas role) & Dosen hanya bisa mengakses layar QR 10 detik."""
        cache.clear()
        dosen = User.objects.create_user(username="dosen_t20", email="d20@test.id", password="password123")
        StudentProfile.objects.create(user=dosen, role="DOSEN")
        StudentProfile.objects.create(user=self.student, role="MAHASISWA")

        # Semua portal login dapat diakses
        self.assertEqual(self.client.get("/auth/login/").status_code, 200)
        self.assertEqual(self.client.get("/auth/login/dosen/").status_code, 200)
        self.assertEqual(self.client.get("/auth/login/admin/").status_code, 200)

        # Lintas portal ditolak (403): Admin & Dosen tidak bisa login di portal Mahasiswa
        self.assertEqual(self.client.post("/auth/login/", {"email": "admin_test", "password": "password123"}).status_code, 403)
        self.assertEqual(self.client.post("/auth/login/", {"email": "dosen_t20", "password": "password123"}).status_code, 403)

        # Admin & Mahasiswa ditolak di portal Dosen
        self.assertEqual(self.client.post("/auth/login/dosen/", {"email": "admin_test", "password": "password123"}).status_code, 403)
        self.assertEqual(self.client.post("/auth/login/dosen/", {"email": "mhs1", "password": "password123"}).status_code, 403)

        # Dosen & Mahasiswa ditolak di portal Admin
        self.assertEqual(self.client.post("/auth/login/admin/", {"email": "dosen_t20", "password": "password123"}).status_code, 403)
        self.assertEqual(self.client.post("/auth/login/admin/", {"email": "mhs1", "password": "password123"}).status_code, 403)

        # Login sesuai portal masing-masing berhasil & diarahkan ke beranda peran
        self.assertRedirects(
            self.client.post("/auth/login/admin/", {"email": "admin_test", "password": "password123"}),
            "/panel-admin/",
        )
        self.client.logout()

        self.assertRedirects(
            self.client.post("/auth/login/dosen/", {"email": "dosen_t20", "password": "password123"}),
            "/absen-qr/dosen/",
        )
        # Dosen mencoba buka menu khusus mahasiswa diarahkan ke /absen-qr/dosen/; portal kelas Dosen (/dosen/kelas/) bisa diakses
        self.assertRedirects(self.client.get("/dashboard/"), "/absen-qr/dosen/")
        self.assertRedirects(self.client.get("/radar/"), "/absen-qr/dosen/")
        self.assertEqual(self.client.get("/dosen/kelas/").status_code, 200)
        # Akses Admin & Scan Mahasiswa tetap 403
        self.assertEqual(self.client.get("/panel-admin/").status_code, 403)
        self.assertEqual(self.client.get("/absen-qr/scan/").status_code, 403)
        self.client.logout()

        self.assertRedirects(
            self.client.post("/auth/login/", {"email": "mhs1", "password": "password123"}),
            "/dashboard/",
        )

    def test_t21_admin_create_course_enroll_student_and_qr_flow(self):
        """T21: Admin buat kelas & masukkan mahasiswa lewat Panel Admin -> Dosen buka QR 10 detik -> Mahasiswa terdaftar bisa scan, yang belum terdaftar ditolak (403)."""
        sem = Semester.objects.create(name="Ganjil 2026", is_active=True, is_archived=False)
        dosen = User.objects.create_user(username="dosen_t21", email="d21@test.id", password="password123", first_name="Bu Rina")
        StudentProfile.objects.create(user=dosen, role="DOSEN")
        mhs_lain = User.objects.create_user(username="mhs_luar", email="luar@test.id", password="password123")
        StudentProfile.objects.create(user=self.student, role="MAHASISWA")
        StudentProfile.objects.create(user=mhs_lain, role="MAHASISWA")

        # 1. Admin membuat kelas baru melalui Panel Admin
        self.client.force_login(self.admin)
        r_create = self.client.post(
            "/panel-admin/kelas/create/",
            {
                "semester_id": sem.id,
                "code": "IF309",
                "name": "Keamanan Siber",
                "credits": 3,
                "room": "Lab 3",
                "lecturer_id": dosen.id,
                "schedule_day": "Jumat",
                "schedule_time": "09:00",
                "end_time": "11:30",
            },
        )
        self.assertRedirects(r_create, "/panel-admin/")
        course = Course.objects.get(code="IF309")
        self.assertEqual(course.lecturer_id, dosen.id)
        self.assertEqual(course.students.count(), 0)

        # 2. Admin memasukkan self.student ke kelas IF309 (mhs_lain tidak dimasukkan)
        r_enroll = self.client.post(
            f"/panel-admin/kelas/{course.id}/enroll/",
            {"action": "add", "student_id": self.student.id},
        )
        self.assertRedirects(r_enroll, "/panel-admin/")
        self.assertTrue(course.students.filter(id=self.student.id).exists())
        self.assertFalse(course.students.filter(id=mhs_lain.id).exists())

        # 3. Dosen buka sesi QR 10 detik untuk IF309
        self.client.force_login(dosen)
        r_open = self.client.post("/api/qr/sessions/open/", {"course_id": course.id, "meeting_no": 1}, HTTP_ACCEPT="application/json")
        self.assertEqual(r_open.status_code, 200)
        token = r_open.json()["session"]["token"]

        # 4. Mahasiswa yang belum dimasukkan Admin ditolak scan (403)
        self.client.force_login(mhs_lain)
        r_deny = self.client.post("/api/qr/scan/", {"token": token})
        self.assertEqual(r_deny.status_code, 403)

        # 5. Mahasiswa yang sudah dimasukkan Admin berhasil scan QR 10 detik
        self.client.force_login(self.student)
        r_ok = self.client.post("/api/qr/scan/", {"token": token})
        self.assertEqual(r_ok.status_code, 200)
        self.assertTrue(Attendance.objects.filter(student=self.student, course=course, meeting_no=1, status="HADIR", checked_in_via="QR").exists())

        # 6. Admin mengeluarkan mahasiswa dari kelas
        self.client.force_login(self.admin)
        self.client.post(f"/panel-admin/kelas/{course.id}/enroll/", {"action": "remove", "student_id": self.student.id})
        self.assertFalse(course.students.filter(id=self.student.id).exists())

    def test_t22_siakad_krs_conflict_khs_ukt_kartu_and_skripsi(self):
        """T22: SIAKAD lengkap — KRS deteksi bentrok & approval Admin, UKT upload bukti & verifikasi LUNAS, KHS/IPK, Kartu Ujian & Skripsi."""
        from lms.models import CourseGrade, GuidanceLog, KRSPlan, ThesisProject, TuitionBill

        sem = Semester.objects.create(name="Ganjil 2026", is_active=True, is_archived=False)
        dosen = User.objects.create_user(username="dosen_t22", email="d22@test.id", password="password123")
        StudentProfile.objects.create(user=dosen, role="DOSEN")
        StudentProfile.objects.create(user=self.student, role="MAHASISWA", nim="251111070")

        c1 = Course.objects.create(
            semester=sem, code="IF401", name="Basis Data", credits=3, lecturer=dosen,
            schedule_day="Senin", schedule_time=time(8, 0), end_time=time(10, 30),
        )
        c2 = Course.objects.create(
            semester=sem, code="IF402", name="Sistem Operasi", credits=3, lecturer=dosen,
            schedule_day="Senin", schedule_time=time(9, 0), end_time=time(11, 30),  # bentrok dengan c1
        )
        c3 = Course.objects.create(
            semester=sem, code="IF403", name="Pemrograman Web", credits=3, lecturer=dosen,
            schedule_day="Selasa", schedule_time=time(8, 0), end_time=time(10, 30),
        )

        # 1. KRS bentrok ditolak saat diajukan
        self.client.force_login(self.student)
        self.client.post("/siakad/krs/save/", {"course_ids": [c1.id, c2.id], "action": "submit"})
        plan = KRSPlan.objects.get(student=self.student, semester=sem)
        self.assertEqual(plan.status, "DRAFT")
        self.assertTrue(len(plan.detect_schedule_conflicts()) > 0)

        # KRS tanpa bentrok berhasil diajukan & disetujui Admin -> otomatis enroll kelas
        self.client.post("/siakad/krs/save/", {"course_ids": [c1.id, c3.id], "action": "submit"})
        plan.refresh_from_db()
        self.assertEqual(plan.status, "DIAJUKAN")

        self.client.force_login(self.admin)
        self.client.post(f"/panel-admin/krs/{plan.id}/review/", {"decision": "approve"})
        plan.refresh_from_db()
        self.assertEqual(plan.status, "DISETUJUI")
        self.assertTrue(c1.students.filter(id=self.student.id).exists())
        self.assertTrue(c3.students.filter(id=self.student.id).exists())

        # 2. Tagihan UKT dibuat Admin -> Mahasiswa lihat & Admin verifikasi LUNAS
        self.client.post("/panel-admin/ukt/create/", {"student_id": self.student.id, "semester_id": sem.id, "title": "UKT Ganjil", "amount": 3500000})
        bill = TuitionBill.objects.get(student=self.student)
        self.assertEqual(bill.status, "BELUM_LUNAS")
        self.client.post(f"/panel-admin/ukt/{bill.id}/verify/", {"action": "lunas"})
        bill.refresh_from_db()
        self.assertEqual(bill.status, "LUNAS")

        # 3. Dosen input nilai KHS -> otomatis hitung final_score, huruf & IPK
        self.client.force_login(dosen)
        self.client.post(f"/dosen/kelas/{c1.id}/nilai/save/", {"student_id": self.student.id, "tugas_score": 90, "uts_score": 85, "uas_score": 90, "kehadiran_score": 100})
        g = CourseGrade.objects.get(student=self.student, course=c1)
        self.assertEqual(g.letter_grade, "A")
        self.assertEqual(g.grade_point, 4.0)

        # 4. Skripsi + Logbook Bimbingan + verifikasi pembimbing
        self.client.force_login(self.student)
        self.client.post("/siakad/ta/create/", {"project_type": "SKRIPSI", "advisor_id": dosen.id, "title": "Sistem LMS Mandiri Django 5"})
        proj = ThesisProject.objects.get(student=self.student)
        self.client.post(f"/siakad/ta/{proj.id}/log/", {"topic": "Bab I Pendahuluan", "notes": "Draft selesai"})
        log = GuidanceLog.objects.get(project=proj)
        self.assertFalse(log.is_verified)

        self.client.force_login(dosen)
        self.client.post(f"/siakad/ta/log/{log.id}/verify/", {"advisor_feedback": "Bagus, lanjut Bab II"})
        log.refresh_from_db()
        self.assertTrue(log.is_verified)

        # Cek semua tab SIAKAD render 200 untuk Mahasiswa
        self.client.force_login(self.student)
        for tab in ("krs", "khs", "ukt", "kartu", "ta"):
            self.assertEqual(self.client.get(f"/siakad/?tab={tab}").status_code, 200)

    def test_t23_lms_rps_bap_assignments_cbt_forum_poll_and_progress(self):
        """T23: LMS lengkap — RPS/BAP/Live Meet, Tugas & Grading, Kuis CBT auto-grading, Forum nested reply, Polling & Progres Materi."""
        from lms.models import (
            AssignmentSubmission,
            ClassAssignment,
            ClassroomComment,
            ClassroomPoll,
            ClassroomPost,
            CourseSessionPlan,
            MaterialProgress,
            Quiz,
            QuizAttempt,
            QuizQuestion,
        )

        sem = Semester.objects.create(name="Ganjil 2026", is_active=True, is_archived=False)
        dosen = User.objects.create_user(username="dosen_t23", email="d23@test.id", password="password123")
        StudentProfile.objects.create(user=dosen, role="DOSEN")
        StudentProfile.objects.create(user=self.student, role="MAHASISWA")
        course = Course.objects.create(semester=sem, code="IF404", name="Pemrograman Web", credits=3, lecturer=dosen)
        course.students.add(self.student)

        # 1. Dosen simpan RPS, link Zoom/Meet & BAP
        self.client.force_login(dosen)
        self.client.post(
            f"/dosen/kelas/{course.id}/rps-bap/",
            {"meeting_no": 1, "topic": "Django ORM", "meeting_url": "https://meet.google.com/abc", "bap_summary": "Materi selesai"},
        )
        sp = CourseSessionPlan.objects.get(course=course, meeting_no=1)
        self.assertEqual(sp.topic, "Django ORM")

        # 2. Dosen buat Tugas -> Mahasiswa kumpulkan -> Dosen beri nilai & feedback
        self.client.post(f"/dosen/kelas/{course.id}/tugas/create/", {"title": "Tugas CRUD", "due_date": "2026-12-30T23:59"})
        asg = ClassAssignment.objects.get(course=course)
        self.client.force_login(self.student)
        self.client.post(f"/kelas/tugas/{asg.id}/submit/", {"answer_text": "Sudah saya kerjakan lengkap."})
        sub = AssignmentSubmission.objects.get(assignment=asg, student=self.student)

        self.client.force_login(dosen)
        self.client.post(f"/dosen/tugas/sub/{sub.id}/grade/", {"score": 92, "feedback": "Sangat rapi!"})
        sub.refresh_from_db()
        self.assertEqual(sub.score, 92.0)

        # 3. Dosen buat Kuis CBT + 2 soal PG -> Mahasiswa kerjakan -> Auto-grading
        self.client.post(f"/dosen/kelas/{course.id}/cbt/create/", {"title": "Kuis 1", "duration_minutes": 15, "shuffle_questions": "on"})
        qz = Quiz.objects.get(course=course)
        self.client.post(f"/dosen/cbt/{qz.id}/question/", {"q_type": "PG", "prompt": "1+1=?", "option_a": "1", "option_b": "2", "correct_option": "B", "points": 50})
        self.client.post(f"/dosen/cbt/{qz.id}/question/", {"q_type": "PG", "prompt": "2+2=?", "option_a": "4", "option_b": "5", "correct_option": "A", "points": 50})
        qs = list(QuizQuestion.objects.filter(quiz=qz))

        self.client.force_login(self.student)
        self.assertEqual(self.client.get(f"/cbt/{qz.id}/take/").status_code, 200)
        self.client.post(f"/cbt/{qz.id}/take/", {f"q_{qs[0].id}": "B", f"q_{qs[1].id}": "A"})
        att = QuizAttempt.objects.get(quiz=qz, student=self.student)
        self.assertEqual(att.score, 100.0)

        # 4. Forum Diskusi Bertingkat (nested comment) & Polling Kelas
        post = ClassroomPost.objects.create(course=course, author=dosen, title="Diskusi P1", content="Silakan tanya.")
        self.client.post(f"/kelas/post/{post.id}/comment/", {"content": "Izin bertanya Pak"})
        parent_cmt = ClassroomComment.objects.get(post=post)
        self.client.force_login(dosen)
        self.client.post(f"/kelas/post/{post.id}/comment/", {"parent_id": parent_cmt.id, "content": "Silakan, apa pertanyaannya?"})
        self.assertEqual(ClassroomComment.objects.filter(parent=parent_cmt).count(), 1)

        self.client.post(f"/kelas/{course.id}/poll/create/", {"question": "Jadwal pengganti?", "options": "Jumat\nSabtu"})
        poll = ClassroomPoll.objects.get(course=course)
        self.client.force_login(self.student)
        self.client.post(f"/kelas/poll/{poll.id}/vote/", {"option_index": 1})
        self.assertEqual(poll.results()[1]["count"], 1)

        # 5. Progres baca materi (Completion Tracking)
        vi = VaultItem.objects.create(course=course, meeting_no=1, title="Slide 1", item_type="MARKDOWN", markdown_content="Halo")
        self.client.post(f"/vault/{vi.id}/progress/")
        self.assertTrue(MaterialProgress.objects.filter(item=vi, student=self.student).exists())
        self.assertEqual(self.client.get(f"/kelas/{course.id}/").status_code, 200)

    def test_t24_group_chat_and_campus_feed(self):
        """T24: Grup Chat Kelas bersama (lintas user + HTMX partial) & Feed Kampus/Beasiswa."""
        from lms.models import CampusFeedPost

        sem = Semester.objects.create(name="Ganjil 2026", is_active=True, is_archived=False)
        dosen = User.objects.create_user(username="dosen_t24", email="d24@test.id", password="password123")
        StudentProfile.objects.create(user=dosen, role="DOSEN")
        StudentProfile.objects.create(user=self.student, role="MAHASISWA")
        course = Course.objects.create(semester=sem, code="IF405", name="AI Dasar", credits=3, lecturer=dosen)
        course.students.add(self.student)

        # Dosen kirim pesan di grup kelas -> Mahasiswa melihat pesan tersebut di partial HTMX
        self.client.force_login(dosen)
        self.client.post("/obrolan/kirim/", {"channel_key": f"course:{course.id}", "body": "Halo semua, kelas mulai jam 8."})
        self.client.force_login(self.student)
        r_partial = self.client.get(f"/obrolan/messages/?channel=course:{course.id}")
        self.assertEqual(r_partial.status_code, 200)
        self.assertContains(r_partial, "Halo semua, kelas mulai jam 8.")

        # Admin publikasikan Info Beasiswa -> Mahasiswa lihat & like
        self.client.force_login(self.admin)
        self.client.post("/kampus-feed/create/", {"category": "BEASISWA", "title": "Beasiswa Unggulan 2026", "body": "Segera daftar!"})
        fp = CampusFeedPost.objects.get(title="Beasiswa Unggulan 2026")
        self.client.force_login(self.student)
        self.assertContains(self.client.get("/kampus-feed/"), "Beasiswa Unggulan 2026")
        self.client.post(f"/kampus-feed/{fp.id}/like/")
        self.assertEqual(fp.likes.count(), 1)

    def test_t25_cbt_essay_grading_anti_cheat_csv_and_rubric(self):
        """T25: CBT koreksi esai, tab-switch count, max_attempts, impor soal CSV & rubrik tugas multi-kriteria."""
        from lms.models import AssignmentSubmission, ClassAssignment, Quiz, QuizAttempt, QuizQuestion

        sem = Semester.objects.create(name="Ganjil 2026", is_active=True, is_archived=False)
        dosen = User.objects.create_user(username="dosen_t25", email="d25@test.id", password="password123")
        StudentProfile.objects.create(user=dosen, role="DOSEN")
        StudentProfile.objects.create(user=self.student, role="MAHASISWA")
        course = Course.objects.create(semester=sem, code="IF501", name="RPL Lanjut", credits=3, lecturer=dosen)
        course.students.add(self.student)

        # 1. Rubrik multi-kriteria tugas (40% Konten + 30% Kerapian + 30% Ketepatan)
        asg = ClassAssignment.objects.create(course=course, created_by=dosen, title="Tugas Rubrik", due_date=timezone.now() + timedelta(days=2))
        sub = AssignmentSubmission.objects.create(assignment=asg, student=self.student, answer_text="Jawaban saya")
        self.client.force_login(dosen)
        self.client.post(f"/dosen/tugas/sub/{sub.id}/grade/", {"rubric_konten": 90, "rubric_kerapian": 80, "rubric_ketepatan": 100})
        sub.refresh_from_db()
        self.assertEqual(sub.score, 90.0)  # 36 + 24 + 30 = 90
        self.assertEqual(sub.rubric_scores["konten"], 90.0)

        # 2. Impor soal CBT (PG + Esai) via CSV + max_attempts=1
        qz = Quiz.objects.create(course=course, created_by=dosen, title="UTS CBT", duration_minutes=30, max_attempts=1)
        csv_data = (
            "q_type,prompt,option_a,option_b,option_c,option_d,correct_option,points\n"
            "PG,Apa itu ORM?,Object Relational Mapping,Only Raw Model,,,A,50\n"
            "ESAI,Jelaskan pola MTV pada Django,,,,,,50\n"
        ).encode("utf-8")
        self.client.post(f"/dosen/cbt/{qz.id}/import-csv/", {"csv_file": SimpleUploadedFile("soal.csv", csv_data, content_type="text/csv")})
        qs = list(QuizQuestion.objects.filter(quiz=qz).order_by("order"))
        self.assertEqual(len(qs), 2)

        # 3. Mahasiswa kerjakan CBT dengan 2x pindah tab -> PG auto-graded (50), esai belum dinilai
        self.client.force_login(self.student)
        self.client.post(f"/cbt/{qz.id}/take/", {f"q_{qs[0].id}": "A", f"q_{qs[1].id}": "Model Template View", "tab_switch_count": 2})
        att = QuizAttempt.objects.get(quiz=qz, student=self.student)
        self.assertEqual(att.score, 50.0)
        self.assertEqual(att.tab_switch_count, 2)
        self.assertFalse(att.is_graded)

        # Percobaan ke-2 ditolak karena max_attempts=1 (redirect ke /cbt/)
        self.assertRedirects(self.client.get(f"/cbt/{qz.id}/take/"), "/cbt/")

        # 4. Dosen koreksi esai (45/50) -> total skor 95.0 & is_graded=True
        self.client.force_login(dosen)
        self.client.post(f"/dosen/cbt/attempt/{att.id}/grade-essay/", {f"essay_{qs[1].id}": 45})
        att.refresh_from_db()
        self.assertEqual(att.score, 95.0)
        self.assertTrue(att.is_graded)

    def test_t26_krs_prerequisites_gps_geofence_csv_import_and_pddikti(self):
        """T26: Prasyarat KRS, GPS Geofencing QR, Multi-Prodi, Impor CSV Mahasiswa/Nilai & Ekspor PDDikti CSV."""
        from lms.models import CourseGrade, KRSPlan, StudyProgram

        sem = Semester.objects.create(name="Ganjil 2026", is_active=True, is_archived=False)
        dosen = User.objects.create_user(username="dosen_t26", email="d26@test.id", password="password123")
        StudentProfile.objects.create(user=dosen, role="DOSEN")
        StudentProfile.objects.create(user=self.student, role="MAHASISWA", nim="251111070")

        mk_dasar = Course.objects.create(semester=sem, code="IF101", name="Basis Data Dasar", credits=3, lecturer=dosen)
        mk_lanjut = Course.objects.create(
            semester=sem, code="IF201", name="Basis Data Lanjut", credits=3, lecturer=dosen,
            geofence_lat=-7.7750, geofence_lng=110.3750, geofence_radius_m=100,
        )
        mk_lanjut.prerequisites.add(mk_dasar)
        mk_lanjut.students.add(self.student)

        # 1. KRS ditolak jika prasyarat mk_dasar belum lulus
        self.client.force_login(self.student)
        self.client.post("/siakad/krs/save/", {"course_ids": [mk_lanjut.id], "action": "submit"})
        self.assertEqual(KRSPlan.objects.get(student=self.student, semester=sem).status, "DRAFT")

        # Lulus mk_dasar -> KRS mk_lanjut berhasil diajukan
        CourseGrade.objects.create(student=self.student, course=mk_dasar, tugas_score=80, uts_score=80, uas_score=80, kehadiran_score=100)
        self.client.post("/siakad/krs/save/", {"course_ids": [mk_lanjut.id], "action": "submit"})
        self.assertEqual(KRSPlan.objects.get(student=self.student, semester=sem).status, "DIAJUKAN")

        # 2. GPS Geofencing pada scan QR: di luar radius (10 km) -> 403, di dalam radius (10 m) -> 200
        session = AttendanceSession.objects.create(course=mk_lanjut, meeting_no=1, opened_by=dosen, token_ttl_seconds=10, is_active=True)
        token = session.generate_dynamic_token()["token"]
        r_far = self.client.post("/api/qr/scan/", {"token": token, "latitude": "-7.8500", "longitude": "110.3750"})
        self.assertEqual(r_far.status_code, 403)
        r_near = self.client.post("/api/qr/scan/", {"token": token, "latitude": "-7.77505", "longitude": "110.37505"})
        self.assertEqual(r_near.status_code, 200)

        # 3. Admin: Multi-Prodi, Impor CSV Mahasiswa & Nilai, Ekspor PDDikti CSV
        self.client.force_login(self.admin)
        self.client.post("/panel-admin/prodi/create/", {"faculty_code": "FTI", "faculty_name": "FTI", "program_code": "SI", "program_name": "Sistem Informasi"})
        self.assertTrue(StudyProgram.objects.filter(code="SI").exists())

        stu_csv = b"username,email,full_name,nim,program_study,password\nmhs_csv1,csv1@test.id,Ani Putri,251111099,Informatika,pass12345\n"
        self.client.post("/panel-admin/import/mahasiswa-csv/", {"csv_file": SimpleUploadedFile("mhs.csv", stu_csv, content_type="text/csv")})
        self.assertTrue(User.objects.filter(username="mhs_csv1").exists())

        grade_csv = b"username,course_code,tugas,uts,uas,kehadiran\nmhs_csv1,IF101,85,85,90,100\n"
        self.client.post("/panel-admin/import/nilai-csv/", {"csv_file": SimpleUploadedFile("nilai.csv", grade_csv, content_type="text/csv")})
        self.assertTrue(CourseGrade.objects.filter(student__username="mhs_csv1", course=mk_dasar).exists())

        r_pdd = self.client.get("/panel-admin/export/pddikti-csv/?dataset=nilai")
        self.assertEqual(r_pdd.status_code, 200)
        self.assertIn("251111099", r_pdd.content.decode("utf-8-sig"))

    def test_t27_official_pdf_qr_verification_and_va_webhook(self):
        """T27: Generate PDF resmi ber-QR verifikasi publik & Webhook VA HMAC-SHA256 otomatis melunasi UKT."""
        import hashlib
        import hmac
        import json
        from django.conf import settings as dj_settings
        from lms.models import IssuedDocument, TuitionBill

        sem = Semester.objects.create(name="Ganjil 2026", is_active=True, is_archived=False)
        StudentProfile.objects.create(user=self.student, role="MAHASISWA", nim="251111070")

        # 1. Unduh PDF Resmi KHS & verifikasi publik
        self.client.force_login(self.student)
        r_pdf = self.client.get("/dokumen/pdf/KHS/")
        self.assertEqual(r_pdf.status_code, 200)
        self.assertEqual(r_pdf["Content-Type"], "application/pdf")
        self.assertTrue(r_pdf.content.startswith(b"%PDF-1.4"))
        doc = IssuedDocument.objects.get(student=self.student, doc_type="KHS")

        self.client.logout()
        r_ver = self.client.get(f"/verifikasi-dokumen/{doc.verify_code}/")
        self.assertEqual(r_ver.status_code, 200)
        self.assertContains(r_ver, "DOKUMEN SAH")

        # 2. Webhook VA HMAC-SHA256 otomatis melunasi UKT
        bill = TuitionBill.objects.create(
            student=self.student, semester=sem, title="UKT Ganjil", amount=3500000,
            virtual_account="8801099999", due_date=timezone.localdate() + timedelta(days=7),
        )
        body = json.dumps({"virtual_account": "8801099999", "amount": 3500000}).encode("utf-8")
        # Signature palsu ditolak 403
        r_bad = self.client.post("/api/payments/va-webhook/", data=body, content_type="application/json", HTTP_X_LECTRYX_SIGNATURE="bad")
        self.assertEqual(r_bad.status_code, 403)

        # Signature valid -> otomatis LUNAS
        good_sig = hmac.new(dj_settings.SECRET_KEY.encode("utf-8"), body, hashlib.sha256).hexdigest()
        r_ok = self.client.post("/api/payments/va-webhook/", data=body, content_type="application/json", HTTP_X_LECTRYX_SIGNATURE=good_sig)
        self.assertEqual(r_ok.status_code, 200)
        bill.refresh_from_db()
        self.assertEqual(bill.status, "LUNAS")

    def test_t28_wali_portal_communities_and_chat_attachment(self):
        """T28: Portal Orang Tua/Wali (read-only), Ruang Komunitas UKM & Lampiran file di Chat Grup Kelas."""
        import tempfile
        from django.test import override_settings
        from lms.models import CampusCommunity, ChatMessage, CommunityPost

        sem = Semester.objects.create(name="Ganjil 2026", is_active=True, is_archived=False)
        StudentProfile.objects.create(user=self.student, role="MAHASISWA", nim="251111070")
        wali = User.objects.create_user(username="wali_t28", email="wali28@test.id", password="password123")
        StudentProfile.objects.create(user=wali, role="WALI", ward_student=self.student)
        course = Course.objects.create(semester=sem, code="IF502", name="Jaringan", credits=3)
        course.students.add(self.student)

        # 1. Portal Wali terpisah & read-only
        self.assertEqual(self.client.post("/auth/login/", {"email": "wali_t28", "password": "password123"}).status_code, 403)
        self.assertRedirects(self.client.post("/auth/login/wali/", {"email": "wali_t28", "password": "password123"}), "/wali/")
        r_wali = self.client.get("/wali/")
        self.assertEqual(r_wali.status_code, 200)
        self.assertContains(r_wali, "Zaki")
        self.client.logout()

        # 2. Ruang Komunitas UKM/Himpunan
        self.client.force_login(self.student)
        self.client.post("/komunitas/create/", {"name": "UKM Robotika", "category": "UKM", "description": "Riset robot"})
        comm = CampusCommunity.objects.get(name="UKM Robotika")
        self.client.post(f"/komunitas/{comm.id}/post/", {"title": "Latihan Perdana", "content": "Sabtu pagi di Lab."})
        self.assertEqual(CommunityPost.objects.filter(community=comm).count(), 1)

        # 3. Lampiran file di Chat Grup Kelas
        with tempfile.TemporaryDirectory() as tmpdir, override_settings(MEDIA_ROOT=tmpdir):
            att_file = SimpleUploadedFile("catatan.pdf", b"%PDF-1.4 chat", content_type="application/pdf")
            self.client.post("/obrolan/kirim/", {"channel_key": f"course:{course.id}", "body": "Ini file modul", "attachment": att_file})
            msg = ChatMessage.objects.get(channel_key=f"course:{course.id}")
            r_dl = self.client.get(f"/obrolan/attachment/{msg.id}/")
            self.assertEqual(r_dl.status_code, 200)
            r_dl.close()

    def test_t29_obe_mbkm_conversion_and_skpi_pdf(self):
        """T29: OBE (CPL/CPMK), MBKM konversi SKS otomatis ke KHS & SKPI poin TAK + PDF resmi."""
        from lms.models import CourseCPMK, CourseGrade, CPLOutcome, MBKMApplication, SKPIActivity

        sem = Semester.objects.create(name="Ganjil 2026", is_active=True, is_archived=False)
        StudentProfile.objects.create(user=self.student, role="MAHASISWA", nim="251111070")
        course = Course.objects.create(semester=sem, code="IF601", name="Proyek MBKM", credits=3)

        # 1. Admin membuat pemetaan OBE (CPL-01 -> CPMK-1 pada IF601)
        self.client.force_login(self.admin)
        self.client.post("/enterprise/obe/save/", {"cpl_code": "CPL-01", "cpl_desc": "Rekayasa Web", "course_id": course.id, "cpmk_code": "CPMK-1"})
        self.assertTrue(CPLOutcome.objects.filter(code="CPL-01").exists())
        self.assertTrue(CourseCPMK.objects.filter(course=course).exists())

        # 2. Mahasiswa mengajukan MBKM -> Admin setujui & konversi nilai 92 -> otomatis masuk CourseGrade
        self.client.force_login(self.student)
        self.client.post("/enterprise/mbkm/submit/", {"program_type": "STUDI_INDEPENDEN", "partner_org": "Bangkit", "title": "Cloud Engineering", "target_course_id": course.id, "converted_credits": 3})
        app = MBKMApplication.objects.get(student=self.student)
        self.client.force_login(self.admin)
        self.client.post(f"/enterprise/mbkm/{app.id}/review/", {"decision": "approve", "converted_score": 92})
        g = CourseGrade.objects.get(student=self.student, course=course)
        self.assertEqual(g.letter_grade, "A")

        # 3. Mahasiswa ajukan SKPI -> Admin verifikasi -> Mahasiswa unduh PDF SKPI valid
        self.client.force_login(self.student)
        self.client.post("/enterprise/skpi/submit/", {"category": "LOMBA", "title": "Juara 1 Coding", "organizer": "UNU", "points": 40})
        act = SKPIActivity.objects.get(student=self.student)
        self.client.force_login(self.admin)
        self.client.post(f"/enterprise/skpi/{act.id}/verify/", {"decision": "approve"})
        act.refresh_from_db()
        self.assertEqual(act.status, "TERVERIFIKASI")

        self.client.force_login(self.student)
        r_pdf = self.client.get("/dokumen/pdf/SKPI/")
        self.assertEqual(r_pdf.status_code, 200)
        self.assertTrue(r_pdf.content.startswith(b"%PDF-1.4"))

    def test_t30_internal_plagiarism_detection(self):
        """T30: Deteksi kemiripan / plagiarisme internal menandai jawaban copy-paste >= 50%."""
        from lms.models import AssignmentSubmission, ClassAssignment

        sem = Semester.objects.create(name="Ganjil 2026", is_active=True, is_archived=False)
        dosen = User.objects.create_user(username="dosen_t30", email="d30@test.id", password="password123")
        StudentProfile.objects.create(user=dosen, role="DOSEN")
        m2 = User.objects.create_user(username="mhs_copy", email="copy@test.id", password="password123")
        m3 = User.objects.create_user(username="mhs_uniq", email="uniq@test.id", password="password123")
        course = Course.objects.create(semester=sem, code="IF602", name="Algoritma", credits=3, lecturer=dosen)
        asg = ClassAssignment.objects.create(course=course, created_by=dosen, title="Esai Django", due_date=timezone.now() + timedelta(days=2))

        AssignmentSubmission.objects.create(assignment=asg, student=self.student, answer_text="Django menggunakan arsitektur Model Template View untuk memisahkan logika bisnis dan tampilan web.")
        AssignmentSubmission.objects.create(assignment=asg, student=m2, answer_text="Django menggunakan arsitektur Model Template View untuk memisahkan logika bisnis dan tampilan web.")
        AssignmentSubmission.objects.create(assignment=asg, student=m3, answer_text="Jaringan komputer modern memakai protokol TCP IP dan routing dinamis pada lapisan transport.")

        self.client.force_login(dosen)
        r = self.client.get(f"/dosen/tugas/{asg.id}/plagiarism/", HTTP_ACCEPT="application/json")
        self.assertEqual(r.status_code, 200)
        pairs = r.json()["pairs"]
        self.assertTrue(pairs[0]["flagged"])
        self.assertEqual(pairs[0]["similarity_pct"], 100.0)
        self.assertFalse(pairs[-1]["flagged"])

    def test_t31_room_clash_prevention_bkd_and_system_audit(self):
        """T31: Cegah bentrok ruangan saat Admin buat kelas, hitung BKD Dosen & catat Audit Log Sistem."""
        from lms.models import SystemAuditLog

        sem = Semester.objects.create(name="Ganjil 2026", is_active=True, is_archived=False)
        dosen = User.objects.create_user(username="dosen_t31", email="d31@test.id", password="password123", first_name="Pak Andi")
        StudentProfile.objects.create(user=dosen, role="DOSEN")

        self.client.force_login(self.admin)
        # Buat kelas pertama di Lab 2 Senin 08:00-10:30 -> sukses
        self.client.post("/panel-admin/kelas/create/", {
            "semester_id": sem.id, "code": "IF603", "name": "Web 1", "credits": 3, "room": "Lab 2",
            "lecturer_id": dosen.id, "schedule_day": "Senin", "schedule_time": "08:00", "end_time": "10:30",
        })
        self.assertTrue(Course.objects.filter(code="IF603").exists())
        self.assertTrue(SystemAuditLog.objects.filter(action="COURSE_CREATE").exists())

        # Buat kelas kedua di ruangan & jam bentrok (Lab 2 Senin 09:00-11:00) -> ditolak
        self.client.post("/panel-admin/kelas/create/", {
            "semester_id": sem.id, "code": "IF604", "name": "Web 2", "credits": 3, "room": "Lab 2",
            "lecturer_id": dosen.id, "schedule_day": "Senin", "schedule_time": "09:00", "end_time": "11:00",
        })
        self.assertFalse(Course.objects.filter(code="IF604").exists())

        # Cek halaman BKD & Audit Log
        self.assertContains(self.client.get("/enterprise/?tab=bkd"), "3 SKS")
        self.assertContains(self.client.get("/enterprise/?tab=audit"), "COURSE_CREATE")

    def test_t32_elibrary_and_totp_2fa_login(self):
        """T32: E-Library (tambah, pinjam, kembalikan buku) & Keamanan 2FA TOTP RFC 6238 saat login."""
        from lms.enterprise_views import totp_code_at
        from lms.models import LibraryBook, LibraryLoan

        StudentProfile.objects.create(user=self.student, role="MAHASISWA")

        # 1. E-Library: Admin tambah buku (stok 2) -> Mahasiswa pinjam (stok 1) -> Kembalikan (stok 2)
        self.client.force_login(self.admin)
        self.client.post("/enterprise/library/add/", {"isbn": "ISBN-999", "title": "Clean Architecture", "author": "Uncle Bob", "total_copies": 2})
        book = LibraryBook.objects.get(isbn="ISBN-999")
        self.assertEqual(book.available_copies, 2)

        self.client.force_login(self.student)
        self.client.post(f"/enterprise/library/{book.id}/borrow/")
        book.refresh_from_db()
        self.assertEqual(book.available_copies, 1)
        loan = LibraryLoan.objects.get(book=book, borrower=self.student)
        self.client.post(f"/enterprise/library/loan/{loan.id}/return/")
        book.refresh_from_db()
        self.assertEqual(book.available_copies, 2)

        # 2. Aktifkan 2FA TOTP -> Logout -> Login diarahkan ke /auth/2fa-verify/ -> Kode OTP 6 digit berhasil masuk
        self.assertEqual(self.client.get("/keamanan/2fa/").status_code, 200)
        prof = StudentProfile.objects.get(user=self.student)
        valid_otp = totp_code_at(prof.totp_secret)
        self.client.post("/keamanan/2fa/", {"action": "enable", "otp_code": valid_otp})
        prof.refresh_from_db()
        self.assertTrue(prof.totp_enabled)
        self.client.logout()

        r_login = self.client.post("/auth/login/", {"email": "mhs1", "password": "password123"})
        self.assertRedirects(r_login, "/auth/2fa-verify/")
        r_2fa = self.client.post("/auth/2fa-verify/", {"otp_code": totp_code_at(prof.totp_secret)})
        self.assertRedirects(r_2fa, "/dashboard/")

    def test_t33_admin_user_course_semester_and_pa_chat(self):
        """T33: Admin kelola user (buat/ubah role/reset sandi/nonaktif), edit & hapus kelas, buat semester, serta Chat PA 2 arah."""
        self.client.force_login(self.admin)

        # 1. Buat semester baru dan aktifkan
        self.client.post("/panel-admin/semester/create/", {"name": "Genap 2027", "is_active": "on"})
        sem = Semester.objects.get(name="Genap 2027")
        self.assertTrue(sem.is_active)

        # 2. Buat akun Dosen baru via Panel Admin, lalu ubah NIM/reset sandi
        self.client.post("/panel-admin/akun/create/", {
            "full_name": "Dr. Rina Wijaya",
            "username": "rina_dosen",
            "email": "rina@unu-jogja.ac.id",
            "role": "DOSEN",
            "nim": "05123456",
            "password": "password123",
        })
        dosen = User.objects.get(username="rina_dosen")
        self.assertEqual(dosen.profile.role, "DOSEN")
        self.client.post(f"/panel-admin/akun/{dosen.id}/update/", {"role": "DOSEN", "nim": "05999999", "new_password": "newpass999"})
        dosen.refresh_from_db()
        self.assertTrue(dosen.check_password("newpass999"))

        # 3. Buat kelas, edit jadwal/nama, lalu hapus
        self.client.post("/panel-admin/kelas/create/", {
            "semester_id": sem.id, "code": "IF701", "name": "Cloud Computing", "credits": 3, "room": "Lab 3",
            "lecturer_id": dosen.id, "schedule_day": "Selasa", "schedule_time": "08:00", "end_time": "10:30",
        })
        course = Course.objects.get(code="IF701")
        self.client.post(f"/panel-admin/kelas/{course.id}/edit/", {
            "code": "IF701", "name": "Cloud Computing Lanjut", "credits": 4, "room": "Lab 4",
            "lecturer_id": dosen.id, "schedule_day": "Rabu", "schedule_time": "09:00", "end_time": "11:30",
        })
        course.refresh_from_db()
        self.assertEqual(course.name, "Cloud Computing Lanjut")
        self.assertEqual(course.credits, 4)
        self.client.post(f"/panel-admin/kelas/{course.id}/delete/")
        self.assertFalse(Course.objects.filter(id=course.id).exists())

        # 4. Chat PA 2 arah antara Mahasiswa dan Dosen
        StudentProfile.objects.get_or_create(user=self.student, defaults={"role": "MAHASISWA"})
        self.client.force_login(self.student)
        self.client.post("/obrolan/kirim/", {"channel_key": f"pa:{self.student.id}", "body": "Halo Pak, izin konsultasi KRS."})

        self.client.force_login(dosen)
        r_dosen_chat = self.client.get(f"/obrolan/?ch=pa:{self.student.id}")
        self.assertContains(r_dosen_chat, "Halo Pak, izin konsultasi KRS.")
        self.client.post("/obrolan/kirim/", {"channel_key": f"pa:{self.student.id}", "body": "Silakan, KRS kamu sudah aman."})

        self.client.force_login(self.student)
        r_mhs_partial = self.client.get(f"/obrolan/messages/?channel=pa:{self.student.id}")
        self.assertContains(r_mhs_partial, "Silakan, KRS kamu sudah aman.")
