import os

from flask import Blueprint, flash, jsonify, redirect, render_template, request, send_file, url_for
from flask_login import current_user, login_required
from pydantic import ValidationError

from app.extensions import db
from app.models import Course, Semester, VaultItem
from app.schemas import VaultItemCreatePayload, VaultItemPatchPayload
from app.services.campus_service import SemesterArchivedError, ensure_semester_writable, get_active_semester, get_user_semesters
from app.services.vault_service import create_vault_item, delete_vault_item, query_exam_prep_items, render_safe_markdown

vault_bp = Blueprint("vault", __name__)


@vault_bp.get("/vault")
@vault_bp.get("/vault/course/<int:course_id>")
@login_required
def index(course_id: int | None = None):
    semester_id = request.args.get("semester_id", type=int)
    meeting_no = request.args.get("meeting_no", type=int)
    tag_filter = request.args.get("tag", "").strip()

    semesters = get_user_semesters(current_user.id)
    selected_course = None
    if course_id:
        selected_course = Course.query.join(Semester).filter(Course.id == course_id, Semester.user_id == current_user.id).first()
        semester = selected_course.semester if selected_course else get_active_semester(current_user.id, semester_id)
    else:
        semester = get_active_semester(current_user.id, semester_id)
        if semester and semester.courses:
            selected_course = semester.courses[0]

    courses = semester.courses if semester else []
    items = []
    if selected_course:
        q = VaultItem.query.filter_by(course_id=selected_course.id)
        if meeting_no and 1 <= meeting_no <= 16:
            q = q.filter_by(meeting_no=meeting_no)
        items = q.order_by(VaultItem.meeting_no.asc(), VaultItem.created_at.desc()).all()
        if tag_filter:
            items = [i for i in items if any(t.lower() == tag_filter.lower() for t in i.tag_list)]

    rendered_markdown = {i.id: render_safe_markdown(i.markdown_content) for i in items if i.item_type == "MARKDOWN"}

    return render_template(
        "vault/index.html",
        semesters=semesters,
        semester=semester,
        courses=courses,
        selected_course=selected_course,
        meeting_no=meeting_no,
        tag_filter=tag_filter,
        items=items,
        rendered_markdown=rendered_markdown,
    )


@vault_bp.get("/exam-prep")
@login_required
def exam_prep():
    from app.models import Flashcard

    semester_id = request.args.get("semester_id", type=int)
    tag_filter = request.args.get("tag", "#UTS").strip() or "#UTS"
    course_id = request.args.get("course_id", type=int)
    mode = request.args.get("mode", "materi")

    semesters = get_user_semesters(current_user.id)
    semester = get_active_semester(current_user.id, semester_id)
    courses = semester.courses if semester else []
    items = query_exam_prep_items(semester.id, tag_filter=tag_filter, course_id=course_id) if semester else []
    rendered_markdown = {i.id: render_safe_markdown(i.markdown_content) for i in items if i.item_type == "MARKDOWN"}
    flashcards = Flashcard.query.filter_by(user_id=current_user.id).order_by(Flashcard.created_at.desc()).all()

    return render_template(
        "vault/exam_prep.html",
        semesters=semesters,
        semester=semester,
        courses=courses,
        selected_course_id=course_id,
        tag_filter=tag_filter,
        mode=mode,
        items=items,
        rendered_markdown=rendered_markdown,
        flashcards=flashcards,
    )


@vault_bp.post("/api/v1/vault/items")
@login_required
def api_create_vault_item():
    payload_raw = request.get_json(silent=True) or request.form.to_dict()
    try:
        data = VaultItemCreatePayload.model_validate(payload_raw)
    except ValidationError as exc:
        if not request.is_json:
            flash("Periksa kembali judul, mata kuliah, dan isi materi.", "error")
            return redirect(request.referrer or url_for("vault.index"))
        return jsonify({"ok": False, "error": {"code": "VALIDATION_ERROR", "message": "Data materi tidak valid", "details": exc.errors(include_context=False)}}), 422

    course = Course.query.join(Semester).filter(Course.id == data.course_id, Semester.user_id == current_user.id).first()
    if not course:
        return jsonify({"ok": False, "error": {"code": "NOT_FOUND", "message": "Mata kuliah tidak ditemukan"}}), 404

    try:
        item = create_vault_item(
            course=course,
            meeting_no=data.meeting_no,
            title=data.title,
            item_type=data.item_type,
            tags=data.tags,
            file_storage=request.files.get("file"),
            external_url=data.external_url,
            markdown_content=data.markdown_content,
        )
    except SemesterArchivedError as exc:
        return jsonify({"ok": False, "error": {"code": "SEMESTER_ARCHIVED", "message": str(exc)}}), 403
    except ValueError as exc:
        if not request.is_json:
            flash(str(exc), "error")
            return redirect(url_for("vault.index", course_id=course.id, meeting_no=data.meeting_no))
        return jsonify({"ok": False, "error": {"code": "INVALID_INPUT", "message": str(exc)}}), 422

    if not request.is_json:
        flash(f'Materi "{item.title}" disimpan ke Pertemuan {item.meeting_no}.', "success")
        return redirect(url_for("vault.index", course_id=course.id, meeting_no=item.meeting_no))
    return jsonify({"ok": True, "data": {"id": item.id, "title": item.title, "file_name": item.file_name, "tags": item.tag_list}}), 201


@vault_bp.patch("/api/v1/vault/items/<int:item_id>")
@login_required
def api_patch_vault_item(item_id: int):
    item = VaultItem.query.join(Course).join(Semester).filter(VaultItem.id == item_id, Semester.user_id == current_user.id).first()
    if not item:
        return jsonify({"ok": False, "error": {"code": "NOT_FOUND", "message": "Materi tidak ditemukan"}}), 404
    try:
        ensure_semester_writable(item.course.semester)
        data = VaultItemPatchPayload.model_validate(request.get_json(silent=True) or {})
    except SemesterArchivedError as exc:
        return jsonify({"ok": False, "error": {"code": "SEMESTER_ARCHIVED", "message": str(exc)}}), 403
    except ValidationError as exc:
        return jsonify({"ok": False, "error": {"code": "VALIDATION_ERROR", "message": "Data tidak valid", "details": exc.errors(include_context=False)}}), 422

    if data.title is not None:
        item.title = data.title
    if data.meeting_no is not None:
        item.meeting_no = data.meeting_no
    if data.external_url is not None:
        item.external_url = data.external_url
    if data.markdown_content is not None:
        item.markdown_content = data.markdown_content
    if data.tags is not None:
        item.tags = data.tags
    db.session.commit()
    return jsonify({"ok": True, "data": {"id": item.id, "title": item.title, "tags": item.tag_list}})


@vault_bp.delete("/api/v1/vault/items/<int:item_id>")
@vault_bp.post("/vault/items/<int:item_id>/delete")
@login_required
def api_delete_vault_item(item_id: int):
    item = VaultItem.query.join(Course).join(Semester).filter(VaultItem.id == item_id, Semester.user_id == current_user.id).first()
    if not item:
        return jsonify({"ok": False, "error": {"code": "NOT_FOUND", "message": "Materi tidak ditemukan"}}), 404
    course_id = item.course_id
    try:
        delete_vault_item(item)
    except SemesterArchivedError as exc:
        return jsonify({"ok": False, "error": {"code": "SEMESTER_ARCHIVED", "message": str(exc)}}), 403
    if not request.is_json:
        flash("Materi berhasil dihapus.", "info")
        return redirect(url_for("vault.index", course_id=course_id))
    return jsonify({"ok": True, "data": {"deleted_id": item_id}})


@vault_bp.get("/vault/files/<int:item_id>")
@login_required
def download_file(item_id: int):
    item = VaultItem.query.join(Course).join(Semester).filter(VaultItem.id == item_id, Semester.user_id == current_user.id).first()
    if not item or not item.file_path or not os.path.exists(item.file_path):
        return jsonify({"ok": False, "error": {"code": "NOT_FOUND", "message": "Berkas tidak ditemukan"}}), 404
    return send_file(item.file_path, download_name=item.file_name or "materi", as_attachment=False)
