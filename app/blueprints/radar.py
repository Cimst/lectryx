from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from pydantic import ValidationError

from app.extensions import db
from app.models import Task
from app.schemas import TaskCreatePayload, TaskPatchPayload
from app.services.campus_service import SemesterArchivedError, get_active_semester, get_user_semesters
from app.services.radar_service import create_task, sync_google_classroom_local, update_task

radar_bp = Blueprint("radar", __name__)


@radar_bp.get("/radar")
@login_required
def index():
    view_mode = request.args.get("view", "kanban")
    if view_mode not in ("kanban", "timeline", "urgency"):
        view_mode = "kanban"
    source_filter = request.args.get("source", "").upper()
    course_id = request.args.get("course_id", type=int)

    semester = get_active_semester(current_user.id)
    courses = semester.courses if semester else []

    q = Task.query.filter_by(user_id=current_user.id)
    if source_filter in ("GCLASSROOM", "STUDY_MATRIX", "MANUAL"):
        q = q.filter_by(source=source_filter)
    if course_id:
        q = q.filter_by(course_id=course_id)
    tasks = q.order_by(Task.due_date.asc()).all()

    kanban = {
        "TODO": [t for t in tasks if t.status == "TODO"],
        "IN_PROGRESS": [t for t in tasks if t.status == "IN_PROGRESS"],
        "DONE": [t for t in tasks if t.status == "DONE"],
    }
    urgency = {
        "KRITIS": [t for t in tasks if t.urgency_bucket == "KRITIS"],
        "DEKAT": [t for t in tasks if t.urgency_bucket == "DEKAT"],
        "TERJADWAL": [t for t in tasks if t.urgency_bucket == "TERJADWAL"],
        "SELESAI": [t for t in tasks if t.urgency_bucket == "SELESAI"],
    }

    return render_template(
        "radar/index.html",
        semesters=get_user_semesters(current_user.id),
        semester=semester,
        courses=courses,
        tasks=tasks,
        kanban=kanban,
        urgency=urgency,
        view_mode=view_mode,
        source_filter=source_filter,
        course_id=course_id,
    )


@radar_bp.get("/api/v1/tasks")
@login_required
def api_list_tasks():
    status = request.args.get("status", "").upper()
    source = request.args.get("source", "").upper()
    q = Task.query.filter_by(user_id=current_user.id)
    if status in ("TODO", "IN_PROGRESS", "DONE"):
        q = q.filter_by(status=status)
    if source in ("GCLASSROOM", "STUDY_MATRIX", "MANUAL"):
        q = q.filter_by(source=source)
    tasks = q.order_by(Task.due_date.asc()).all()
    return jsonify(
        {
            "ok": True,
            "data": [
                {
                    "id": t.id,
                    "title": t.title,
                    "source": t.source,
                    "status": t.status,
                    "due_date": t.due_date.isoformat(),
                    "due_badge": t.due_badge,
                    "revision_log": t.revision_log,
                    "course_id": t.course_id,
                }
                for t in tasks
            ],
        }
    )


@radar_bp.post("/api/v1/tasks")
@login_required
def api_create_task():
    payload_raw = request.get_json(silent=True) or request.form.to_dict()
    try:
        data = TaskCreatePayload.model_validate(payload_raw)
        task = create_task(
            user_id=current_user.id,
            title=data.title,
            due_date=data.due_date,
            course_id=data.course_id,
            source=data.source,
            status=data.status,
            revision_log=data.revision_log,
        )
    except LookupError as exc:
        return jsonify({"ok": False, "error": {"code": "NOT_FOUND", "message": str(exc)}}), 404
    except SemesterArchivedError as exc:
        return jsonify({"ok": False, "error": {"code": "SEMESTER_ARCHIVED", "message": str(exc)}}), 403
    except ValidationError as exc:
        if not request.is_json:
            flash("Judul tugas dan tenggat waktu wajib diisi dengan benar.", "error")
            return redirect(request.referrer or url_for("radar.index"))
        return jsonify({"ok": False, "error": {"code": "VALIDATION_ERROR", "message": "Data tugas tidak valid", "details": exc.errors(include_context=False)}}), 422

    if not request.is_json:
        flash(f'Tugas "{task.title}" ditambahkan ke Deadline Radar.', "success")
        return redirect(request.referrer or url_for("radar.index"))
    return jsonify({"ok": True, "data": {"id": task.id, "title": task.title, "source": task.source, "status": task.status}}), 201


@radar_bp.patch("/api/v1/tasks/<int:task_id>")
@radar_bp.post("/radar/tasks/<int:task_id>/update")
@login_required
def api_patch_task(task_id: int):
    task = Task.query.filter_by(id=task_id, user_id=current_user.id).first()
    if not task:
        return jsonify({"ok": False, "error": {"code": "NOT_FOUND", "message": "Tugas tidak ditemukan"}}), 404

    payload_raw = request.get_json(silent=True) or request.form.to_dict()
    try:
        data = TaskPatchPayload.model_validate(payload_raw)
        update_task(
            task,
            title=data.title,
            status=data.status,
            due_date=data.due_date,
            revision_log=data.revision_log,
            append_revision=data.append_revision,
        )
    except LookupError as exc:
        return jsonify({"ok": False, "error": {"code": "NOT_FOUND", "message": str(exc)}}), 404
    except SemesterArchivedError as exc:
        return jsonify({"ok": False, "error": {"code": "SEMESTER_ARCHIVED", "message": str(exc)}}), 403
    except ValidationError as exc:
        return jsonify({"ok": False, "error": {"code": "VALIDATION_ERROR", "message": "Perubahan tugas tidak valid", "details": exc.errors(include_context=False)}}), 422

    if not request.is_json:
        flash(f'Status/catatan tugas "{task.title}" diperbarui.', "success")
        return redirect(request.referrer or url_for("radar.index"))
    return jsonify({"ok": True, "data": {"id": task.id, "status": task.status, "revision_log": task.revision_log}})


@radar_bp.delete("/api/v1/tasks/<int:task_id>")
@login_required
def api_delete_task(task_id: int):
    task = Task.query.filter_by(id=task_id, user_id=current_user.id).first()
    if not task:
        return jsonify({"ok": False, "error": {"code": "NOT_FOUND", "message": "Tugas tidak ditemukan"}}), 404
    if task.course:
        from app.services.campus_service import ensure_semester_writable

        try:
            ensure_semester_writable(task.course.semester)
        except SemesterArchivedError as exc:
            return jsonify({"ok": False, "error": {"code": "SEMESTER_ARCHIVED", "message": str(exc)}}), 403
    db.session.delete(task)
    db.session.commit()
    return jsonify({"ok": True, "data": {"deleted_id": task_id}})


@radar_bp.post("/api/v1/radar/sync-classroom")
@login_required
def api_sync_classroom():
    semester = get_active_semester(current_user.id)
    try:
        created = sync_google_classroom_local(current_user.id, semester)
    except LookupError as exc:
        return jsonify({"ok": False, "error": {"code": "NOT_FOUND", "message": str(exc)}}), 404
    except SemesterArchivedError as exc:
        return jsonify({"ok": False, "error": {"code": "SEMESTER_ARCHIVED", "message": str(exc)}}), 403

    if not request.is_json:
        if created:
            flash(f"Sinkronisasi Google Classroom (Mode Lokal): {len(created)} tugas ditambahkan.", "success")
        else:
            flash("Semua tugas Google Classroom sudah tersinkronisasi.", "info")
        return redirect(url_for("radar.index"))
    return jsonify({"ok": True, "data": {"synced_count": len(created), "task_ids": [t.id for t in created]}})
