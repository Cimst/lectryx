import os
import secrets
from pathlib import Path

import bleach
import markdown as md
from flask import current_app
from werkzeug.utils import secure_filename

from app.extensions import db
from app.models import Course, VaultItem
from app.services.campus_service import ensure_semester_writable

ALLOWED_HTML_TAGS = [
    "p", "br", "strong", "em", "code", "pre", "blockquote",
    "ul", "ol", "li", "h1", "h2", "h3", "h4", "hr",
    "table", "thead", "tbody", "tr", "th", "td", "a", "input",
]
ALLOWED_HTML_ATTRS = {
    "a": ["href", "title", "target", "rel"],
    "input": ["type", "checked", "disabled"],
}


def render_safe_markdown(raw_text: str | None) -> str:
    if not raw_text:
        return ""
    html = md.markdown(
        raw_text,
        extensions=["fenced_code", "tables", "nl2br"],
    )
    return bleach.clean(html, tags=ALLOWED_HTML_TAGS, attributes=ALLOWED_HTML_ATTRS, strip=True)


def save_uploaded_file(file_storage) -> tuple[str, str]:
    original_name = secure_filename(file_storage.filename or "")
    if not original_name or "." not in original_name:
        raise ValueError("Nama berkas tidak valid atau tidak memiliki ekstensi.")
    ext = original_name.rsplit(".", 1)[1].lower()
    allowed = current_app.config.get("ALLOWED_EXTENSIONS", {"pdf", "ppt", "pptx", "doc", "docx"})
    if ext not in allowed:
        raise ValueError(f"Format .{ext} tidak didukung. Gunakan PDF, PPT/PPTX, DOC/DOCX, atau gambar.")

    upload_dir = Path(current_app.config["UPLOAD_FOLDER"])
    upload_dir.mkdir(parents=True, exist_ok=True)
    stored_name = f"{secrets.token_hex(8)}_{original_name}"
    full_path = upload_dir / stored_name
    file_storage.save(str(full_path))
    return str(full_path), original_name


def create_vault_item(
    course: Course,
    meeting_no: int,
    title: str,
    item_type: str,
    tags: str = "",
    file_storage=None,
    external_url: str | None = None,
    markdown_content: str | None = None,
) -> VaultItem:
    ensure_semester_writable(course.semester)
    file_path = None
    file_name = None
    if item_type == "FILE":
        if not file_storage or not getattr(file_storage, "filename", ""):
            raise ValueError("Berkas wajib dipilih untuk tipe FILE.")
        file_path, file_name = save_uploaded_file(file_storage)
    elif item_type == "LINK":
        if not external_url or not external_url.strip():
            raise ValueError("Tautan eksternal wajib diisi untuk tipe LINK.")
    elif item_type == "MARKDOWN":
        if not markdown_content or not markdown_content.strip():
            raise ValueError("Isi catatan Markdown wajib diisi.")

    item = VaultItem(
        course_id=course.id,
        meeting_no=meeting_no,
        title=title,
        item_type=item_type,
        file_path=file_path,
        file_name=file_name,
        external_url=external_url.strip() if external_url else None,
        markdown_content=markdown_content,
        tags=tags,
    )
    db.session.add(item)
    db.session.commit()
    return item


def delete_vault_item(item: VaultItem) -> None:
    ensure_semester_writable(item.course.semester)
    if item.file_path and os.path.exists(item.file_path):
        try:
            os.remove(item.file_path)
        except OSError:
            pass
    db.session.delete(item)
    db.session.commit()


def query_exam_prep_items(semester_id: int, tag_filter: str = "#UTS", course_id: int | None = None) -> list[VaultItem]:
    q = VaultItem.query.join(Course).filter(Course.semester_id == semester_id)
    if course_id:
        q = q.filter(VaultItem.course_id == course_id)
    items = q.order_by(Course.name.asc(), VaultItem.meeting_no.asc()).all()
    if tag_filter:
        target = tag_filter.upper()
        items = [i for i in items if any(t.upper() == target for t in i.tag_list)]
    return items
