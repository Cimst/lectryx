import calendar
from datetime import date, time

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.extensions import db
from app.models import AcademicRequest, ChatMessage, ClassroomPost, Course, Flashcard, Semester, Task
from app.models.user import utcnow_naive
from app.services.campus_service import get_active_semester, get_user_semesters

extras_bp = Blueprint("extras", __name__)

MONTH_NAMES_ID = {
    1: "Januari", 2: "Februari", 3: "Maret", 4: "April",
    5: "Mei", 6: "Juni", 7: "Juli", 8: "Agustus",
    9: "September", 10: "Oktober", 11: "November", 12: "Desember",
}


# ---------------------------------------------------------------------------
# 1. LAYANAN AKADEMIK (M24–M41, M55–M59)
# ---------------------------------------------------------------------------
@extras_bp.get("/akademik")
@login_required
def akademik():
    active_tab = request.args.get("tab", "menu")
    semester = get_active_semester(current_user.id)
    courses = sorted(semester.courses, key=lambda c: c.code) if semester else []
    total_sks = sum(c.credits for c in courses)
    requests_list = AcademicRequest.query.filter_by(user_id=current_user.id).order_by(AcademicRequest.created_at.desc()).all()

    return render_template(
        "extras/akademik.html",
        semesters=get_user_semesters(current_user.id),
        semester=semester,
        courses=courses,
        total_sks=total_sks,
        active_tab=active_tab,
        requests_list=requests_list,
    )


@extras_bp.post("/akademik/surat")
@login_required
def submit_academic_request():
    req_type = (request.form.get("req_type") or "SURAT_AKTIF").strip()
    subject = (request.form.get("subject") or "").strip()
    note = (request.form.get("note") or "").strip()
    if len(subject) < 3:
        flash("Perihal pengajuan minimal 3 karakter.", "error")
        return redirect(url_for("extras.akademik", tab="surat"))

    db.session.add(
        AcademicRequest(
            user_id=current_user.id,
            req_type=req_type,
            subject=subject,
            note=note,
            status="DIPROSES",
        )
    )
    db.session.commit()
    flash(f'Pengajuan "{subject}" berhasil dikirim.', "success")
    return redirect(url_for("extras.akademik", tab="surat"))


# ---------------------------------------------------------------------------
# 2. RUANG KELAS (M49–M54: Daftar Kelas, Stream, Classwork, Gabung Kode)
# ---------------------------------------------------------------------------
@extras_bp.get("/kelas")
@extras_bp.get("/kelas/<int:course_id>")
@login_required
def ruang_kelas(course_id: int | None = None):
    semester = get_active_semester(current_user.id)
    courses = sorted(semester.courses, key=lambda c: c.name) if semester else []
    selected = next((c for c in courses if c.id == course_id), courses[0] if courses else None)
    tab = request.args.get("tab", "stream")

    posts = []
    class_tasks = []
    if selected:
        posts = ClassroomPost.query.filter_by(course_id=selected.id).order_by(ClassroomPost.created_at.desc()).all()
        class_tasks = Task.query.filter_by(user_id=current_user.id, course_id=selected.id).order_by(Task.due_date.asc()).all()

    return render_template(
        "extras/kelas.html",
        semesters=get_user_semesters(current_user.id),
        semester=semester,
        courses=courses,
        selected_course=selected,
        posts=posts,
        class_tasks=class_tasks,
        tab=tab,
    )


@extras_bp.post("/kelas/<int:course_id>/post")
@login_required
def create_class_post(course_id: int):
    course = Course.query.join(Semester).filter(Course.id == course_id, Semester.user_id == current_user.id).first()
    if not course:
        flash("Kelas tidak ditemukan.", "error")
        return redirect(url_for("extras.ruang_kelas"))
    title = (request.form.get("title") or "").strip()
    content = (request.form.get("content") or "").strip()
    post_type = (request.form.get("post_type") or "STREAM").strip()
    if len(title) < 2 or len(content) < 2:
        flash("Judul dan isi kiriman wajib diisi.", "error")
        return redirect(url_for("extras.ruang_kelas", course_id=course.id))

    db.session.add(
        ClassroomPost(
            course_id=course.id,
            author_id=current_user.id,
            post_type=post_type,
            title=title,
            content=content,
        )
    )
    db.session.commit()
    flash("Kiriman berhasil dibagikan ke forum kelas.", "success")
    return redirect(url_for("extras.ruang_kelas", course_id=course.id))


@extras_bp.post("/kelas/gabung")
@login_required
def join_class_by_code():
    class_code = (request.form.get("class_code") or "").strip().upper()
    class_name = (request.form.get("class_name") or "").strip()
    semester = get_active_semester(current_user.id)
    if not semester:
        semester = Semester(user_id=current_user.id, name="Ganjil 2026", is_archived=False)
        db.session.add(semester)
        db.session.flush()
    if len(class_code) < 3:
        flash("Masukkan kode kelas minimal 3 karakter.", "error")
        return redirect(url_for("extras.ruang_kelas"))

    course = Course(
        semester_id=semester.id,
        code=class_code[:20],
        name=class_name or f"Kelas {class_code}",
        credits=3,
        room="Ruang Kelas",
        lecturer="Dosen Pengampu",
        day_of_week=1,
        start_time=time(10, 0),
        end_time=time(12, 0),
    )
    db.session.add(course)
    db.session.commit()
    flash(f'Berhasil bergabung ke kelas "{course.name}" ({course.code}).', "success")
    return redirect(url_for("extras.ruang_kelas", course_id=course.id))


# ---------------------------------------------------------------------------
# 3. KALENDER KULIAH (M19)
# ---------------------------------------------------------------------------
@extras_bp.get("/kalender")
@login_required
def kalender():
    today = utcnow_naive().date()
    year = request.args.get("year", today.year, type=int)
    month = request.args.get("month", today.month, type=int)
    if month < 1:
        month, year = 12, year - 1
    elif month > 12:
        month, year = 1, year + 1

    semester = get_active_semester(current_user.id)
    courses = semester.courses if semester else []
    tasks = Task.query.filter_by(user_id=current_user.id).order_by(Task.due_date.asc()).all()

    cal = calendar.Calendar(firstweekday=0)  # Senin pertama
    weeks = []
    for week in cal.monthdatescalendar(year, month):
        row = []
        for d in week:
            day_courses = [c for c in courses if c.day_of_week == d.weekday() + 1] if d.month == month else []
            day_tasks = [t for t in tasks if t.due_date.date() == d]
            row.append(
                {
                    "date": d,
                    "in_month": d.month == month,
                    "is_today": d == today,
                    "courses": day_courses,
                    "tasks": day_tasks,
                }
            )
        weeks.append(row)

    prev_month, prev_year = (12, year - 1) if month == 1 else (month - 1, year)
    next_month, next_year = (1, year + 1) if month == 12 else (month + 1, year)

    return render_template(
        "extras/kalender.html",
        semesters=get_user_semesters(current_user.id),
        semester=semester,
        weeks=weeks,
        year=year,
        month=month,
        month_label=f"{MONTH_NAMES_ID[month]} {year}",
        prev_year=prev_year,
        prev_month=prev_month,
        next_year=next_year,
        next_month=next_month,
        upcoming_tasks=[t for t in tasks if t.status != "DONE"][:6],
    )


# ---------------------------------------------------------------------------
# 4. OBROLAN & DOSEN (M25 & M38)
# ---------------------------------------------------------------------------
@extras_bp.get("/obrolan")
@login_required
def obrolan():
    semester = get_active_semester(current_user.id)
    courses = sorted(semester.courses, key=lambda c: c.name) if semester else []
    channels = [
        {"key": "dosen:pa", "title": "Dosen Pembimbing Akademik", "subtitle": "Konsultasi KRS, Absen & Studi", "badge": "Dosen PA"}
    ]
    for c in courses:
        channels.append({"key": f"course:{c.id}", "title": c.name, "subtitle": c.lecturer, "badge": c.code})

    active_key = request.args.get("ch", channels[0]["key"])
    active_channel = next((ch for ch in channels if ch["key"] == active_key), channels[0])
    messages = ChatMessage.query.filter_by(user_id=current_user.id, channel_key=active_channel["key"]).order_by(ChatMessage.created_at.asc()).all()

    return render_template(
        "extras/obrolan.html",
        semesters=get_user_semesters(current_user.id),
        semester=semester,
        channels=channels,
        active_channel=active_channel,
        messages=messages,
    )


@extras_bp.post("/obrolan/kirim")
@login_required
def send_chat():
    channel_key = (request.form.get("channel_key") or "dosen:pa").strip()
    body = (request.form.get("body") or "").strip()
    if not body:
        return redirect(url_for("extras.obrolan", ch=channel_key))

    db.session.add(
        ChatMessage(
            user_id=current_user.id,
            channel_key=channel_key,
            sender_name=current_user.name,
            is_me=True,
            body=body,
        )
    )
    db.session.commit()
    return redirect(url_for("extras.obrolan", ch=channel_key))


# ---------------------------------------------------------------------------
# 5. FLASHCARD (M43 — terhubung ke Persiapan Ujian)
# ---------------------------------------------------------------------------
@extras_bp.post("/exam-prep/flashcards")
@login_required
def create_flashcard():
    front_text = (request.form.get("front_text") or "").strip()
    back_text = (request.form.get("back_text") or "").strip()
    course_id = request.form.get("course_id", type=int)
    if len(front_text) < 2 or len(back_text) < 2:
        flash("Pertanyaan dan jawaban kartu hafalan wajib diisi.", "error")
        return redirect(url_for("vault.exam_prep", mode="flashcard"))

    db.session.add(
        Flashcard(
            user_id=current_user.id,
            course_id=course_id,
            front_text=front_text,
            back_text=back_text,
        )
    )
    db.session.commit()
    flash("Kartu hafalan baru berhasil ditambahkan.", "success")
    return redirect(url_for("vault.exam_prep", mode="flashcard"))


@extras_bp.post("/exam-prep/flashcards/<int:card_id>/toggle")
@login_required
def toggle_flashcard(card_id: int):
    card = Flashcard.query.filter_by(id=card_id, user_id=current_user.id).first()
    if card:
        card.mastered = not card.mastered
        db.session.commit()
    return redirect(url_for("vault.exam_prep", mode="flashcard"))


# ---------------------------------------------------------------------------
# 6. PUSAT BANTUAN & PROFIL AKUN (M20, M23, M44)
# ---------------------------------------------------------------------------
@extras_bp.get("/bantuan")
@login_required
def bantuan():
    semester = get_active_semester(current_user.id)
    return render_template(
        "extras/bantuan.html",
        semesters=get_user_semesters(current_user.id),
        semester=semester,
    )


@extras_bp.post("/profil/update")
@login_required
def update_profile():
    name = (request.form.get("name") or "").strip()
    nim = (request.form.get("nim") or "").strip()
    program_study = (request.form.get("program_study") or "").strip()
    if len(name) >= 2:
        current_user.name = name
    current_user.nim = nim or current_user.nim
    current_user.program_study = program_study or current_user.program_study
    db.session.commit()
    flash("Profil akun berhasil diperbarui.", "success")
    return redirect(url_for("extras.bantuan"))
