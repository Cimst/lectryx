from sqlalchemy import or_

from app.models import Course, Semester, StudyTeam, StudyTeamMember, Task, VaultItem


def global_search(user_id: int, query: str, limit: int = 20) -> dict[str, list[dict]]:
    q = (query or "").strip()
    if not q:
        return {"courses": [], "vault_items": [], "tasks": [], "teams": []}

    like = f"%{q}%"

    courses = (
        Course.query.join(Semester)
        .filter(Semester.user_id == user_id)
        .filter(or_(Course.code.ilike(like), Course.name.ilike(like), Course.lecturer.ilike(like), Course.room.ilike(like)))
        .limit(limit)
        .all()
    )

    vault_items = (
        VaultItem.query.join(Course)
        .join(Semester)
        .filter(Semester.user_id == user_id)
        .filter(
            or_(
                VaultItem.title.ilike(like),
                VaultItem.file_name.ilike(like),
                VaultItem.markdown_content.ilike(like),
                VaultItem.tags.ilike(like),
            )
        )
        .limit(limit)
        .all()
    )

    tasks = (
        Task.query.filter(Task.user_id == user_id)
        .filter(or_(Task.title.ilike(like), Task.revision_log.ilike(like)))
        .limit(limit)
        .all()
    )

    teams = (
        StudyTeam.query.join(StudyTeamMember)
        .filter(StudyTeamMember.user_id == user_id)
        .filter(or_(StudyTeam.name.ilike(like), StudyTeam.description.ilike(like)))
        .limit(limit)
        .all()
    )

    return {
        "courses": [
            {
                "id": c.id,
                "code": c.code,
                "name": c.name,
                "subtitle": f"{c.semester.name} • {c.day_name} {c.time_range}",
                "archived": c.semester.is_archived,
                "url": f"/campus?semester_id={c.semester_id}#course-{c.id}",
            }
            for c in courses
        ],
        "vault_items": [
            {
                "id": v.id,
                "title": v.title,
                "file_name": v.file_name,
                "item_type": v.item_type,
                "tags": v.tag_list,
                "subtitle": f"{v.course.name} • Pertemuan {v.meeting_no}",
                "archived": v.course.semester.is_archived,
                "url": f"/vault/course/{v.course_id}?meeting_no={v.meeting_no}",
            }
            for v in vault_items
        ],
        "tasks": [
            {
                "id": t.id,
                "title": t.title,
                "source": t.source_label,
                "due_badge": t.due_badge,
                "status": t.status,
                "url": "/radar",
            }
            for t in tasks
        ],
        "teams": [
            {
                "id": tm.id,
                "name": tm.name,
                "progress_pct": tm.progress_pct,
                "url": f"/teams/{tm.id}",
            }
            for tm in teams
        ],
    }
