import io
from datetime import timedelta

import pytest

from app import create_app
from app.config import TestingConfig
from app.extensions import db
from app.jobs.reminders import check_deadline_reminders
from app.models import Course, Notification, Semester, StudyTeam, Task, User, VaultItem
from app.models.user import utcnow_naive
from app.services.campus_service import SAMPLE_KRS_CSV


@pytest.fixture()
def app():
    app = create_app(TestingConfig)
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


def register_and_login(client, name="Zaki Test", email="zaki@test.id", password="password123"):
    resp = client.post(
        "/auth/register",
        data={"name": name, "email": email, "nim": "251111070", "program_study": "Informatika", "password": password},
        follow_redirects=False,
    )
    assert resp.status_code in (302, 200)
    return User.query.filter_by(email=email).first()


def test_t1_auth_onboarding_and_krs_csv_import(app, client):
    """T1: Login + impor krs_ganjil_2026.csv (7 mata kuliah valid) -> tersimpan & arahkan ke Dashboard Hub."""
    with app.app_context():
        user = register_and_login(client)
        resp = client.post(
            "/onboarding",
            data={
                "semester_name": "Ganjil 2026",
                "program_study": "Informatika",
                "krs_file": (io.BytesIO(SAMPLE_KRS_CSV.encode("utf-8")), "krs_ganjil_2026.csv"),
            },
            content_type="multipart/form-data",
            follow_redirects=False,
        )
        assert resp.status_code == 302
        assert "/dashboard" in resp.headers["Location"]

        sem = Semester.query.filter_by(user_id=user.id, name="Ganjil 2026").first()
        assert sem is not None
        assert len(sem.courses) == 7

        dash = client.get("/dashboard")
        assert dash.status_code == 200
        assert b"Manajemen Proyek" in dash.data


def test_t2_krs_csv_broken_rows_atomic_rollback(app, client):
    """T2: Unggah .csv rusak (kolom kode/jam kosong) -> Pydantic tolak atomik + tampilkan nomor baris galat."""
    with app.app_context():
        user = register_and_login(client)
        sem = Semester(user_id=user.id, name="Ganjil 2026")
        db.session.add(sem)
        db.session.commit()

        broken_csv = (
            "code,name,credits,day_of_week,start_time,end_time,room,lecturer\n"
            "IF301,Manajemen Proyek,3,Senin,09:30,12:00,R204,Dosen A\n"
            ",Statistika Dasar,3,Selasa,,10:30,R102,Dosen B\n"
        )
        resp = client.post(
            "/api/v1/courses/import",
            data={
                "semester_id": str(sem.id),
                "file": (io.BytesIO(broken_csv.encode("utf-8")), "rusak.csv"),
            },
            content_type="multipart/form-data",
        )
        assert resp.status_code == 422
        body = resp.get_json()
        assert body["ok"] is False
        assert body["error"]["code"] == "KRS_IMPORT_VALIDATION_ERROR"
        rows = [d["row"] for d in body["error"]["details"]]
        assert 3 in rows
        # Pastikan atomik: baris 2 yang valid TIDAK ikut tersimpan
        assert Course.query.filter_by(semester_id=sem.id).count() == 0


def test_t3_attendance_guard_below_75_percent(app, client):
    """T3: Catat 5 Hadir & 2 Alpha pada Jaringan Komputer -> rasio 71%, status Waspada, Alert UAS muncul."""
    with app.app_context():
        user = register_and_login(client)
        sem = Semester(user_id=user.id, name="Ganjil 2026")
        db.session.add(sem)
        db.session.flush()
        course = Course(semester_id=sem.id, code="IF303", name="Jaringan Komputer", credits=3, room="Lab 1", lecturer="Pak Budi")
        db.session.add(course)
        db.session.commit()

        for m in range(1, 6):
            r = client.put(f"/api/v1/courses/{course.id}/attendance/{m}", json={"status": "HADIR"})
            assert r.status_code == 200
        for m in (6, 7):
            r = client.put(f"/api/v1/courses/{course.id}/attendance/{m}", json={"status": "ALPHA"})
            assert r.status_code == 200

        data = r.get_json()["data"]
        assert data["ratio"] == 71
        assert data["alert_uas"] is True
        assert data["status_label"] == "Waspada"

        alert = Notification.query.filter_by(user_id=user.id, category="ATTENDANCE_ALERT").first()
        assert alert is not None
        assert "Jaringan Komputer" in alert.title


def test_t4_deadline_radar_kanban_and_apscheduler(app, client):
    """T4: Tugas sumber GCLASSROOM tenggat H-1, ubah status Kanban, dan verifikasi job APScheduler."""
    with app.app_context():
        user = register_and_login(client)
        due_h1 = (utcnow_naive() + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
        r = client.post(
            "/api/v1/tasks",
            json={"title": "Tugas GClassroom H-1", "source": "GCLASSROOM", "status": "TODO", "due_date": due_h1},
        )
        assert r.status_code == 201
        task_id = r.get_json()["data"]["id"]

        # Trigger APScheduler reminder job sebelum DONE
        created = check_deadline_reminders(app)
        assert created >= 1
        notif = Notification.query.filter_by(user_id=user.id, category="DEADLINE_H1").first()
        assert notif is not None
        assert "Tugas GClassroom H-1" in notif.title

        # Pindahkan di Kanban: TODO -> IN_PROGRESS -> DONE
        r2 = client.patch(f"/api/v1/tasks/{task_id}", json={"status": "IN_PROGRESS"})
        assert r2.status_code == 200
        assert r2.get_json()["data"]["status"] == "IN_PROGRESS"

        r3 = client.patch(f"/api/v1/tasks/{task_id}", json={"status": "DONE"})
        assert r3.status_code == 200
        assert db.session.get(Task, task_id).status == "DONE"


def test_t5_knowledge_vault_upload_and_ctrl_k_search(app, client):
    """T5: Unggah Slide_3NF_BCNF.pdf bertag #UTS lalu cari '3NF' via Ctrl+K -> muncul instan."""
    with app.app_context():
        user = register_and_login(client)
        sem = Semester(user_id=user.id, name="Ganjil 2026")
        db.session.add(sem)
        db.session.flush()
        course = Course(semester_id=sem.id, code="IF305", name="Basis Data Lanjut", credits=3)
        db.session.add(course)
        db.session.commit()

        r = client.post(
            "/api/v1/vault/items",
            data={
                "course_id": str(course.id),
                "meeting_no": "4",
                "title": "Slide Normalisasi 3NF & BCNF",
                "item_type": "FILE",
                "tags": "#UTS,#Penting",
                "file": (io.BytesIO(b"%PDF-1.4 dummy pdf content"), "Slide_3NF_BCNF.pdf"),
            },
            content_type="multipart/form-data",
        )
        assert r.status_code in (201, 302)

        search_resp = client.get("/api/v1/search?q=3NF")
        assert search_resp.status_code == 200
        vault_hits = search_resp.get_json()["data"]["vault_items"]
        assert any("Slide_3NF_BCNF.pdf" in (v.get("file_name") or "") for v in vault_hits)


def test_t6_study_matrix_rbac_and_subtask_radar_sync(app, client):
    """T6: Study Matrix tetapkan sub-tugas 'UI Vault' ke anggota -> progres update & auto-sync ke Radar PIC + RBAC 403."""
    with app.app_context():
        owner = register_and_login(client, name="Owner", email="owner@test.id")
        sem = Semester(user_id=owner.id, name="Ganjil 2026")
        db.session.add(sem)

        member = User(name="Anggota", email="anggota@test.id", onboarding_completed=True)
        member.set_password("password123")
        outsider = User(name="Orang Luar", email="luar@test.id", onboarding_completed=True)
        outsider.set_password("password123")
        db.session.add_all([member, outsider])
        db.session.commit()

        r_team = client.post("/api/v1/teams", json={"semester_id": sem.id, "name": "Tim Lectryx"})
        assert r_team.status_code == 201
        team_id = r_team.get_json()["data"]["id"]

        r_inv = client.post(f"/api/v1/teams/{team_id}/invite", json={"email": "anggota@test.id"})
        assert r_inv.status_code == 200

        due_h2 = (utcnow_naive() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
        r_sub = client.post(
            f"/api/v1/teams/{team_id}/subtasks",
            json={"title": "UI Vault", "pic_user_id": member.id, "due_date": due_h2, "weight": 2},
        )
        assert r_sub.status_code == 201
        sub_id = r_sub.get_json()["data"]["id"]

        # Pastikan sub-tugas otomatis masuk Deadline Radar milik member (PIC)
        synced = Task.query.filter_by(user_id=member.id, source="STUDY_MATRIX", subtask_id=sub_id).first()
        assert synced is not None
        assert "UI Vault" in synced.title

        # Toggle selesai -> progres tim jadi 100%
        r_done = client.patch(f"/api/v1/teams/{team_id}/subtasks/{sub_id}", json={"is_done": True})
        assert r_done.status_code == 200
        assert r_done.get_json()["data"]["team_progress_pct"] == 100

        # Outsider login -> harus ditolak 403 Forbidden
        client.post("/auth/logout")
        client.post("/auth/login", data={"email": "luar@test.id", "password": "password123"})
        r_forbid = client.get(f"/teams/{team_id}")
        assert r_forbid.status_code == 403


def test_t7_exam_prep_and_archive_semester_readonly(app, client):
    """T7: Exam Prep filter #UTS tampil fokus, Arsip Semester 1-Klik kunci semester menjadi read-only."""
    with app.app_context():
        user = register_and_login(client)
        sem = Semester(user_id=user.id, name="Ganjil 2026")
        db.session.add(sem)
        db.session.flush()
        course = Course(semester_id=sem.id, code="IF301", name="Manajemen Proyek", credits=3)
        db.session.add(course)
        db.session.flush()
        db.session.add(
            VaultItem(
                course_id=course.id,
                meeting_no=2,
                title="Kisi-Kisi UTS Manajemen",
                item_type="MARKDOWN",
                markdown_content="# Fokus UTS\nPelajari WBS dan CPM.",
                tags="#UTS",
            )
        )
        db.session.commit()

        prep = client.get("/exam-prep?tag=%23UTS")
        assert prep.status_code == 200
        assert b"Kisi-Kisi UTS Manajemen" in prep.data

        # Arsip Semester 1-Klik
        arch = client.post(f"/api/v1/semesters/{sem.id}/archive", json={})
        assert arch.status_code == 200
        assert arch.get_json()["data"]["is_archived"] is True

        # Mutasi pada semester arsip harus ditolak 403 Forbidden
        blocked = client.post(
            "/api/v1/courses",
            json={
                "semester_id": sem.id,
                "code": "IF999",
                "name": "MK Terlarang",
                "credits": 3,
                "day_of_week": 1,
                "start_time": "08:00",
                "end_time": "10:00",
            },
        )
        assert blocked.status_code == 403

        # Namun tetap terindeks di pencarian Ctrl+K!
        search_arch = client.get("/api/v1/search?q=Kisi-Kisi")
        assert search_arch.status_code == 200
        assert len(search_arch.get_json()["data"]["vault_items"]) == 1


def test_pwa_and_health_endpoints(client):
    assert client.get("/manifest.json").status_code == 200
    assert client.get("/sw.js").status_code == 200
    assert client.get("/offline").status_code == 200
    assert client.get("/health").status_code == 200


def test_security_idor_xss_and_archive_delete_guard(app, client):
    """Verifikasi perbaikan SEC-01 (IDOR course_id), SEC-02 (XSS javascript: URL), BUG-01 (delete task arsip)."""
    with app.app_context():
        user_a = register_and_login(client, name="User A", email="usera@test.id")
        sem_a = Semester(user_id=user_a.id, name="Ganjil 2026")
        db.session.add(sem_a)
        db.session.flush()
        course_a = Course(semester_id=sem_a.id, code="IF101", name="Algoritma A", credits=3)
        db.session.add(course_a)

        user_b = User(name="User B", email="userb@test.id", onboarding_completed=True)
        user_b.set_password("password123")
        db.session.add(user_b)
        db.session.flush()
        sem_b = Semester(user_id=user_b.id, name="Ganjil 2026 B")
        db.session.add(sem_b)
        db.session.flush()
        course_b = Course(semester_id=sem_b.id, code="IF202", name="Struktur Data B", credits=3)
        db.session.add(course_b)
        db.session.commit()

        due = (utcnow_naive() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")

        # SEC-01: User A mencoba membuat Task & StudyTeam memakai course_id milik User B -> 404
        r_idor_task = client.post("/api/v1/tasks", json={"title": "IDOR Task", "course_id": course_b.id, "due_date": due})
        assert r_idor_task.status_code == 404

        r_idor_team = client.post("/api/v1/teams", json={"semester_id": sem_a.id, "course_id": course_b.id, "name": "IDOR Team"})
        assert r_idor_team.status_code == 404

        # SEC-02: Payload javascript: pada external_url & docs_url -> 422
        r_xss_vault = client.post(
            "/api/v1/vault/items",
            json={"course_id": course_a.id, "meeting_no": 1, "title": "Bad Link", "item_type": "LINK", "external_url": "javascript:alert(1)"},
        )
        assert r_xss_vault.status_code == 422

        r_xss_team = client.post(
            "/api/v1/teams",
            json={"semester_id": sem_a.id, "name": "Tim Aman", "docs_url": "javascript:alert(document.domain)"},
        )
        assert r_xss_team.status_code == 422

        # BUG-01: Delete task milik semester arsip -> 403
        r_task = client.post("/api/v1/tasks", json={"title": "Tugas Arsip", "course_id": course_a.id, "due_date": due})
        assert r_task.status_code == 201
        task_id = r_task.get_json()["data"]["id"]

        client.post(f"/api/v1/semesters/{sem_a.id}/archive", json={})
        r_del = client.delete(f"/api/v1/tasks/{task_id}")
        assert r_del.status_code == 403


def test_figma_complete_modules_routes(app, client):
    """Verifikasi seluruh 11 menu Sidebar Figma (Layanan Akademik, Ruang Kelas, Kalender, Obrolan, Flashcard, Bantuan)."""
    with app.app_context():
        client.post("/auth/demo", follow_redirects=True)
        for path in ("/dashboard", "/akademik", "/kelas", "/campus", "/kalender", "/radar", "/vault", "/teams", "/obrolan", "/exam-prep", "/bantuan", "/notifications", "/archive"):
            resp = client.get(path)
            assert resp.status_code == 200, f"Route {path} returned {resp.status_code}"

        r_surat = client.post("/akademik/surat", data={"req_type": "SURAT_AKTIF", "subject": "Surat Aktif Beasiswa", "note": "Tes"}, follow_redirects=True)
        assert r_surat.status_code == 200
        assert b"Surat Aktif Beasiswa" in r_surat.data

        r_chat = client.post("/obrolan/kirim", data={"channel_key": "dosen:pa", "body": "Selamat pagi Pak, izin konsultasi KRS"}, follow_redirects=True)
        assert r_chat.status_code == 200
        assert b"izin konsultasi KRS" in r_chat.data

        r_card = client.post("/exam-prep/flashcards", data={"front_text": "Apa itu 2NF?", "back_text": "Bebas ketergantungan parsial"}, follow_redirects=True)
        assert r_card.status_code == 200
        assert b"Apa itu 2NF?" in r_card.data

