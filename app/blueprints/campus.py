from flask import Blueprint, Response, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from pydantic import ValidationError

from app.extensions import db
from app.models import Attendance, Course, Semester
from app.models.academic import DAY_NAMES
from app.schemas import AttendancePayload, CourseCreatePayload, ScheduleChangePayload, SemesterCreatePayload
from app.services.campus_service import (
    SAMPLE_KRS_CSV,
    KrsImportError,
    SemesterArchivedError,
    ensure_semester_writable,
    get_active_semester,
    get_user_semesters,
    parse_and_import_krs_csv,
    parse_and_import_krs_ics,
    record_attendance,
    update_course_schedule,
)

campus_bp = Blueprint("campus", __name__)


@campus_bp.get("/campus")
@login_required
def index():
    semester_id = request.args.get("semester_id", type=int)
    semesters = get_user_semesters(current_user.id)
    semester = get_active_semester(current_user.id, semester_id)
    courses = sorted(semester.courses, key=lambda c: (c.day_of_week, c.start_time)) if semester else []

    schedule_by_day = {day: [] for day in range(1, 7)}
    for c in courses:
        schedule_by_day.setdefault(c.day_of_week, []).append(c)

    selected_id = request.args.get("course_id", type=int)
    selected_course = next((c for c in courses if c.id == selected_id), courses[0] if courses else None)
    attendance_map = {}
    if selected_course:
        attendance_map = {a.meeting_no: a.status for a in selected_course.attendances}

    return render_template(
        "campus/index.html",
        semesters=semesters,
        semester=semester,
        courses=courses,
        schedule_by_day=schedule_by_day,
        day_names=DAY_NAMES,
        selected_course=selected_course,
        attendance_map=attendance_map,
    )


@campus_bp.get("/archive")
@login_required
def archive_page():
    semesters = get_user_semesters(current_user.id)
    active_semester = get_active_semester(current_user.id)
    archived_semesters = [s for s in semesters if s.is_archived]
    return render_template(
        "campus/archive.html",
        semesters=semesters,
        active_semester=active_semester,
        archived_semesters=archived_semesters,
    )


@campus_bp.get("/campus/sample-krs.csv")
@login_required
def download_sample_csv():
    return Response(
        SAMPLE_KRS_CSV,
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=krs_ganjil_2026.csv"},
    )


@campus_bp.post("/api/v1/semesters")
@login_required
def api_create_semester():
    payload_raw = request.get_json(silent=True) or request.form.to_dict()
    try:
        data = SemesterCreatePayload.model_validate(payload_raw)
    except ValidationError as exc:
        return jsonify({"ok": False, "error": {"code": "VALIDATION_ERROR", "message": "Nama semester tidak valid", "details": exc.errors(include_context=False)}}), 422
    sem = Semester(user_id=current_user.id, name=data.name, is_archived=False)
    db.session.add(sem)
    db.session.commit()
    if not request.is_json:
        flash(f"Semester baru {sem.name} berhasil dibuat.", "success")
        return redirect(url_for("campus.index", semester_id=sem.id))
    return jsonify({"ok": True, "data": {"id": sem.id, "name": sem.name, "is_archived": sem.is_archived}}), 201


@campus_bp.post("/api/v1/semesters/<int:semester_id>/archive")
@login_required
def api_archive_semester(semester_id: int):
    sem = Semester.query.filter_by(id=semester_id, user_id=current_user.id).first()
    if not sem:
        return jsonify({"ok": False, "error": {"code": "NOT_FOUND", "message": "Semester tidak ditemukan"}}), 404
    sem.is_archived = True
    db.session.commit()
    if not request.is_json:
        flash(f"Semester {sem.name} telah diarsipkan menjadi mode Read-Only.", "success")
        return redirect(url_for("campus.archive_page"))
    return jsonify({"ok": True, "data": {"id": sem.id, "name": sem.name, "is_archived": True}})


@campus_bp.post("/api/v1/courses")
@login_required
def api_create_course():
    payload_raw = request.get_json(silent=True) or request.form.to_dict()
    try:
        data = CourseCreatePayload.model_validate(payload_raw)
    except ValidationError as exc:
        if not request.is_json:
            flash("Periksa kembali input mata kuliah (kode, nama, hari, jam mulai & selesai).", "error")
            return redirect(url_for("campus.index"))
        return jsonify({"ok": False, "error": {"code": "VALIDATION_ERROR", "message": "Data mata kuliah tidak valid", "details": exc.errors(include_context=False)}}), 422

    sem = Semester.query.filter_by(id=data.semester_id, user_id=current_user.id).first()
    if not sem:
        return jsonify({"ok": False, "error": {"code": "NOT_FOUND", "message": "Semester tidak ditemukan"}}), 404

    try:
        ensure_semester_writable(sem)
    except SemesterArchivedError as exc:
        return jsonify({"ok": False, "error": {"code": "SEMESTER_ARCHIVED", "message": str(exc)}}), 403

    course = Course(
        semester_id=sem.id,
        code=data.code,
        name=data.name,
        credits=data.credits,
        room=data.room,
        lecturer=data.lecturer,
        day_of_week=data.day_of_week,
        start_time=data.start_time,
        end_time=data.end_time,
        color_token="#7523C0",
    )
    db.session.add(course)
    db.session.commit()
    if not request.is_json:
        flash(f"Mata kuliah {course.name} berhasil ditambahkan.", "success")
        return redirect(url_for("campus.index", semester_id=sem.id, course_id=course.id))
    return jsonify({"ok": True, "data": {"id": course.id, "code": course.code, "name": course.name}}), 201


@campus_bp.patch("/api/v1/courses/<int:course_id>/schedule")
@campus_bp.post("/campus/courses/<int:course_id>/schedule")
@login_required
def api_update_schedule(course_id: int):
    course = Course.query.join(Semester).filter(Course.id == course_id, Semester.user_id == current_user.id).first()
    if not course:
        return jsonify({"ok": False, "error": {"code": "NOT_FOUND", "message": "Mata kuliah tidak ditemukan"}}), 404

    payload_raw = request.get_json(silent=True) or request.form.to_dict()
    try:
        data = ScheduleChangePayload.model_validate(payload_raw)
        log = update_course_schedule(course, data)
    except SemesterArchivedError as exc:
        return jsonify({"ok": False, "error": {"code": "SEMESTER_ARCHIVED", "message": str(exc)}}), 403
    except ValidationError as exc:
        return jsonify({"ok": False, "error": {"code": "VALIDATION_ERROR", "message": "Format jadwal tidak valid", "details": exc.errors(include_context=False)}}), 422

    if not request.is_json:
        flash(f"Perubahan jadwal {course.name} dicatat ke log.", "success")
        return redirect(url_for("campus.index", semester_id=course.semester_id, course_id=course.id))
    return jsonify({"ok": True, "data": {"log_id": log.id, "new_schedule": log.new_schedule, "new_room": log.new_room}})


@campus_bp.delete("/api/v1/courses/<int:course_id>")
@login_required
def api_delete_course(course_id: int):
    course = Course.query.join(Semester).filter(Course.id == course_id, Semester.user_id == current_user.id).first()
    if not course:
        return jsonify({"ok": False, "error": {"code": "NOT_FOUND", "message": "Mata kuliah tidak ditemukan"}}), 404
    try:
        ensure_semester_writable(course.semester)
    except SemesterArchivedError as exc:
        return jsonify({"ok": False, "error": {"code": "SEMESTER_ARCHIVED", "message": str(exc)}}), 403
    db.session.delete(course)
    db.session.commit()
    return jsonify({"ok": True, "data": {"deleted_id": course_id}})


@campus_bp.post("/api/v1/courses/import")
@login_required
def api_import_krs():
    semester_id = request.form.get("semester_id", type=int)
    sem = get_active_semester(current_user.id, semester_id)
    if not sem:
        sem = Semester(user_id=current_user.id, name="Ganjil 2026", is_archived=False)
        db.session.add(sem)
        db.session.commit()

    uploaded = request.files.get("file")
    if not uploaded or not uploaded.filename:
        return jsonify({"ok": False, "error": {"code": "FILE_REQUIRED", "message": "Pilih file KRS (.csv atau .ics) terlebih dahulu."}}), 400

    raw = uploaded.read()
    fname = uploaded.filename.lower()
    try:
        if fname.endswith(".ics"):
            created = parse_and_import_krs_ics(sem, raw)
        else:
            created = parse_and_import_krs_csv(sem, raw)
    except SemesterArchivedError as exc:
        return jsonify({"ok": False, "error": {"code": "SEMESTER_ARCHIVED", "message": str(exc)}}), 403
    except KrsImportError as exc:
        return jsonify(
            {
                "ok": False,
                "error": {
                    "code": "KRS_IMPORT_VALIDATION_ERROR",
                    "message": str(exc),
                    "details": exc.details,
                },
            }
        ), 422

    return jsonify(
        {
            "ok": True,
            "data": {
                "imported_count": len(created),
                "semester_id": sem.id,
                "courses": [{"id": c.id, "code": c.code, "name": c.name} for c in created],
            },
        }
    ), 201


@campus_bp.put("/api/v1/courses/<int:course_id>/attendance/<int:meeting_no>")
@campus_bp.post("/api/v1/courses/<int:course_id>/attendance/<int:meeting_no>")
@login_required
def api_record_attendance(course_id: int, meeting_no: int):
    course = Course.query.join(Semester).filter(Course.id == course_id, Semester.user_id == current_user.id).first()
    if not course:
        return jsonify({"ok": False, "error": {"code": "NOT_FOUND", "message": "Mata kuliah tidak ditemukan"}}), 404

    payload_raw = request.get_json(silent=True) or request.form.to_dict()
    try:
        data = AttendancePayload.model_validate(
            {"course_id": course_id, "meeting_no": meeting_no, "status": payload_raw.get("status")}
        )
        summary = record_attendance(course, data.meeting_no, data.status, current_user.id)
    except SemesterArchivedError as exc:
        return jsonify({"ok": False, "error": {"code": "SEMESTER_ARCHIVED", "message": str(exc)}}), 403
    except ValidationError as exc:
        return jsonify({"ok": False, "error": {"code": "VALIDATION_ERROR", "message": "Status presensi tidak valid", "details": exc.errors(include_context=False)}}), 422

    return jsonify({"ok": True, "data": summary})


@campus_bp.post("/api/attendance/checkin")
@login_required
def api_attendance_checkin_compat():
    """Endpoint kompatibilitas sesuai contoh kode Makalah Bab 2.3.3."""
    payload_raw = request.get_json(silent=True) or request.form.to_dict()
    try:
        data = AttendancePayload.model_validate(payload_raw)
    except ValidationError as exc:
        return jsonify({"ok": False, "error": exc.errors(include_context=False)}), 400

    course = Course.query.join(Semester).filter(Course.id == data.course_id, Semester.user_id == current_user.id).first()
    if not course:
        return jsonify({"ok": False, "error": "Mata kuliah tidak ditemukan"}), 404
    try:
        summary = record_attendance(course, data.meeting_no, data.status, current_user.id)
    except SemesterArchivedError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 403

    return jsonify({"ok": True, "ratio": summary["ratio"], "alert_uas": summary["alert_uas"], "data": summary}), 200


@campus_bp.get("/api/v1/courses/<int:course_id>/attendance")
@login_required
def api_get_attendance(course_id: int):
    course = Course.query.join(Semester).filter(Course.id == course_id, Semester.user_id == current_user.id).first()
    if not course:
        return jsonify({"ok": False, "error": {"code": "NOT_FOUND", "message": "Mata kuliah tidak ditemukan"}}), 404
    records = {a.meeting_no: a.status for a in Attendance.query.filter_by(course_id=course.id).all()}
    return jsonify({"ok": True, "data": {"summary": course.attendance_summary(), "records": records}})
