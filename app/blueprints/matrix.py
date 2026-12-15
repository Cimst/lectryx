from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from pydantic import ValidationError

from app.extensions import db
from app.models import Semester, StudyTeam, TeamSubtask
from app.schemas import StudyTeamCreatePayload, TeamLinksPayload, TeamSubtaskCreatePayload, TeamSubtaskPatchPayload
from app.services.campus_service import SemesterArchivedError, ensure_semester_writable, get_active_semester, get_user_semesters
from app.services.matrix_service import (
    create_study_team,
    create_subtask_with_sync,
    get_user_teams,
    invite_member_by_email,
    is_team_member,
    join_team_by_token,
    update_subtask_with_sync,
)

matrix_bp = Blueprint("matrix", __name__)


@matrix_bp.get("/teams")
@login_required
def index():
    semester = get_active_semester(current_user.id)
    teams = get_user_teams(current_user.id)
    courses = semester.courses if semester else []
    return render_template(
        "matrix/index.html",
        semesters=get_user_semesters(current_user.id),
        semester=semester,
        teams=teams,
        courses=courses,
    )


@matrix_bp.get("/teams/<int:team_id>")
@login_required
def detail(team_id: int):
    team = db.session.get(StudyTeam, team_id)
    if not team:
        abort(404)
    if not is_team_member(team.id, current_user.id):
        abort(403)
    return render_template(
        "matrix/detail.html",
        semesters=get_user_semesters(current_user.id),
        semester=team.semester,
        team=team,
    )


@matrix_bp.get("/teams/join/<string:invite_token>")
@matrix_bp.post("/api/v1/teams/join/<string:invite_token>")
@login_required
def join_team(invite_token: str):
    try:
        team = join_team_by_token(invite_token, current_user.id)
    except LookupError as exc:
        return jsonify({"ok": False, "error": {"code": "NOT_FOUND", "message": str(exc)}}), 404
    except LookupError as exc:
        return jsonify({"ok": False, "error": {"code": "NOT_FOUND", "message": str(exc)}}), 404
    except SemesterArchivedError as exc:
        return jsonify({"ok": False, "error": {"code": "SEMESTER_ARCHIVED", "message": str(exc)}}), 403

    if request.method == "GET" or not request.is_json:
        flash(f'Anda berhasil bergabung ke tim "{team.name}".', "success")
        return redirect(url_for("matrix.detail", team_id=team.id))
    return jsonify({"ok": True, "data": {"team_id": team.id, "name": team.name}})


@matrix_bp.post("/api/v1/teams")
@login_required
def api_create_team():
    payload_raw = request.get_json(silent=True) or request.form.to_dict()
    try:
        data = StudyTeamCreatePayload.model_validate(payload_raw)
    except ValidationError as exc:
        if not request.is_json:
            flash("Nama proyek kelompok minimal 2 karakter.", "error")
            return redirect(url_for("matrix.index"))
        return jsonify({"ok": False, "error": {"code": "VALIDATION_ERROR", "message": "Data tim tidak valid", "details": exc.errors(include_context=False)}}), 422

    sem = Semester.query.filter_by(id=data.semester_id, user_id=current_user.id).first()
    if not sem:
        return jsonify({"ok": False, "error": {"code": "NOT_FOUND", "message": "Semester tidak ditemukan"}}), 404

    try:
        team = create_study_team(
            owner_id=current_user.id,
            semester=sem,
            name=data.name,
            description=data.description or "",
            course_id=data.course_id,
            docs_url=data.docs_url,
            github_url=data.github_url,
        )
    except LookupError as exc:
        return jsonify({"ok": False, "error": {"code": "NOT_FOUND", "message": str(exc)}}), 404
    except SemesterArchivedError as exc:
        return jsonify({"ok": False, "error": {"code": "SEMESTER_ARCHIVED", "message": str(exc)}}), 403

    if not request.is_json:
        flash(f'Ruang kerja kelompok "{team.name}" berhasil dibuat.', "success")
        return redirect(url_for("matrix.detail", team_id=team.id))
    return jsonify({"ok": True, "data": {"id": team.id, "name": team.name, "invite_token": team.invite_token}}), 201


@matrix_bp.post("/api/v1/teams/<int:team_id>/invite")
@login_required
def api_invite_member(team_id: int):
    team = db.session.get(StudyTeam, team_id)
    if not team:
        return jsonify({"ok": False, "error": {"code": "NOT_FOUND", "message": "Tim tidak ditemukan"}}), 404
    if not is_team_member(team.id, current_user.id):
        return jsonify({"ok": False, "error": {"code": "FORBIDDEN", "message": "Akses ditolak: Anda bukan anggota tim ini."}}), 403

    payload_raw = request.get_json(silent=True) or request.form.to_dict()
    email = (payload_raw.get("email") or "").strip().lower()
    if "@" not in email:
        return jsonify({"ok": False, "error": {"code": "VALIDATION_ERROR", "message": "Format email tidak valid"}}), 422

    try:
        member = invite_member_by_email(team, email)
    except LookupError as exc:
        return jsonify({"ok": False, "error": {"code": "NOT_FOUND", "message": str(exc)}}), 404
    except SemesterArchivedError as exc:
        return jsonify({"ok": False, "error": {"code": "SEMESTER_ARCHIVED", "message": str(exc)}}), 403
    except LookupError as exc:
        if not request.is_json:
            flash(str(exc), "error")
            return redirect(url_for("matrix.detail", team_id=team.id))
        return jsonify({"ok": False, "error": {"code": "NOT_FOUND", "message": str(exc)}}), 404

    if not request.is_json:
        flash(f"{member.user.name} berhasil ditambahkan ke tim.", "success")
        return redirect(url_for("matrix.detail", team_id=team.id))
    return jsonify({"ok": True, "data": {"user_id": member.user_id, "name": member.user.name}})


@matrix_bp.patch("/api/v1/teams/<int:team_id>/links")
@matrix_bp.post("/teams/<int:team_id>/links")
@login_required
def api_update_links(team_id: int):
    team = db.session.get(StudyTeam, team_id)
    if not team:
        return jsonify({"ok": False, "error": {"code": "NOT_FOUND", "message": "Tim tidak ditemukan"}}), 404
    if not is_team_member(team.id, current_user.id):
        return jsonify({"ok": False, "error": {"code": "FORBIDDEN", "message": "Akses ditolak"}}), 403

    payload_raw = request.get_json(silent=True) or request.form.to_dict()
    try:
        ensure_semester_writable(team.semester)
        data = TeamLinksPayload.model_validate(payload_raw)
    except LookupError as exc:
        return jsonify({"ok": False, "error": {"code": "NOT_FOUND", "message": str(exc)}}), 404
    except SemesterArchivedError as exc:
        return jsonify({"ok": False, "error": {"code": "SEMESTER_ARCHIVED", "message": str(exc)}}), 403
    except ValidationError as exc:
        return jsonify({"ok": False, "error": {"code": "VALIDATION_ERROR", "message": "Tautan tidak valid", "details": exc.errors(include_context=False)}}), 422

    team.docs_url = (data.docs_url or "").strip() or None
    team.github_url = (data.github_url or "").strip() or None
    db.session.commit()
    if not request.is_json:
        flash("Tautan Google Docs & GitHub tim diperbarui.", "success")
        return redirect(url_for("matrix.detail", team_id=team.id))
    return jsonify({"ok": True, "data": {"docs_url": team.docs_url, "github_url": team.github_url}})


@matrix_bp.post("/api/v1/teams/<int:team_id>/subtasks")
@login_required
def api_create_subtask(team_id: int):
    team = db.session.get(StudyTeam, team_id)
    if not team:
        return jsonify({"ok": False, "error": {"code": "NOT_FOUND", "message": "Tim tidak ditemukan"}}), 404
    if not is_team_member(team.id, current_user.id):
        return jsonify({"ok": False, "error": {"code": "FORBIDDEN", "message": "Akses ditolak"}}), 403

    payload_raw = request.get_json(silent=True) or request.form.to_dict()
    try:
        data = TeamSubtaskCreatePayload.model_validate(payload_raw)
        subtask = create_subtask_with_sync(team, data.title, data.pic_user_id, data.due_date, data.weight)
    except LookupError as exc:
        return jsonify({"ok": False, "error": {"code": "NOT_FOUND", "message": str(exc)}}), 404
    except SemesterArchivedError as exc:
        return jsonify({"ok": False, "error": {"code": "SEMESTER_ARCHIVED", "message": str(exc)}}), 403
    except (ValidationError, ValueError) as exc:
        if not request.is_json:
            flash("Periksa judul sub-tugas, PIC, dan tenggat waktu.", "error")
            return redirect(url_for("matrix.detail", team_id=team.id))
        return jsonify({"ok": False, "error": {"code": "VALIDATION_ERROR", "message": str(exc)}}), 422

    if not request.is_json:
        flash(f'Sub-tugas "{subtask.title}" dibuat & otomatis masuk Deadline Radar PIC.', "success")
        return redirect(url_for("matrix.detail", team_id=team.id))
    return jsonify(
        {
            "ok": True,
            "data": {
                "id": subtask.id,
                "title": subtask.title,
                "pic_user_id": subtask.pic_user_id,
                "team_progress_pct": team.progress_pct,
            },
        }
    ), 201


@matrix_bp.patch("/api/v1/teams/<int:team_id>/subtasks/<int:subtask_id>")
@matrix_bp.post("/teams/<int:team_id>/subtasks/<int:subtask_id>/toggle")
@login_required
def api_patch_subtask(team_id: int, subtask_id: int):
    team = db.session.get(StudyTeam, team_id)
    if not team:
        return jsonify({"ok": False, "error": {"code": "NOT_FOUND", "message": "Tim tidak ditemukan"}}), 404
    if not is_team_member(team.id, current_user.id):
        return jsonify({"ok": False, "error": {"code": "FORBIDDEN", "message": "Akses ditolak"}}), 403

    subtask = TeamSubtask.query.filter_by(id=subtask_id, team_id=team.id).first()
    if not subtask:
        return jsonify({"ok": False, "error": {"code": "NOT_FOUND", "message": "Sub-tugas tidak ditemukan"}}), 404

    payload_raw = request.get_json(silent=True)
    if payload_raw is None:
        is_done = not subtask.is_done
        try:
            update_subtask_with_sync(subtask, is_done=is_done)
        except SemesterArchivedError as exc:
            flash(str(exc), "error")
            return redirect(url_for("matrix.detail", team_id=team.id))
        return redirect(url_for("matrix.detail", team_id=team.id))

    try:
        data = TeamSubtaskPatchPayload.model_validate(payload_raw)
        update_subtask_with_sync(subtask, is_done=data.is_done, title=data.title, weight=data.weight)
    except LookupError as exc:
        return jsonify({"ok": False, "error": {"code": "NOT_FOUND", "message": str(exc)}}), 404
    except SemesterArchivedError as exc:
        return jsonify({"ok": False, "error": {"code": "SEMESTER_ARCHIVED", "message": str(exc)}}), 403
    except ValidationError as exc:
        return jsonify({"ok": False, "error": {"code": "VALIDATION_ERROR", "message": "Data tidak valid", "details": exc.errors(include_context=False)}}), 422

    return jsonify(
        {
            "ok": True,
            "data": {
                "id": subtask.id,
                "is_done": subtask.is_done,
                "team_progress_pct": team.progress_pct,
            },
        }
    )
