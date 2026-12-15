from datetime import timedelta

from app.extensions import db
from app.models import Course, Notification, Semester, Task, TeamSubtask
from app.models.user import utcnow_naive
from app.services.campus_service import ensure_semester_writable

INDONESIAN_DAYS_SHORT = ["Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min"]


def create_task(
    user_id: int,
    title: str,
    due_date,
    course_id: int | None = None,
    source: str = "MANUAL",
    status: str = "TODO",
    revision_log: str | None = None,
) -> Task:
    if course_id:
        course = Course.query.join(Semester).filter(Course.id == course_id, Semester.user_id == user_id).first()
        if not course:
            raise LookupError("Mata kuliah tidak ditemukan atau bukan milik akun Anda.")
        ensure_semester_writable(course.semester)
    task = Task(
        user_id=user_id,
        course_id=course_id,
        title=title,
        source=source,
        status=status,
        due_date=due_date,
        revision_log=revision_log,
    )
    db.session.add(task)
    db.session.commit()
    return task


def update_task(task: Task, title=None, status=None, due_date=None, revision_log=None, append_revision=None) -> Task:
    if task.course:
        ensure_semester_writable(task.course.semester)
    if title is not None:
        task.title = title
    if status is not None:
        task.status = status
        if task.subtask_id:
            subtask = db.session.get(TeamSubtask, task.subtask_id)
            if subtask:
                subtask.is_done = status == "DONE"
    if due_date is not None:
        task.due_date = due_date
    if revision_log is not None:
        task.revision_log = revision_log
    if append_revision:
        stamp = utcnow_naive().strftime("%d/%m %H:%M")
        entry = f"[{stamp}] {append_revision.strip()}"
        task.revision_log = f"{task.revision_log}\n{entry}".strip() if task.revision_log else entry
    db.session.commit()
    return task


def sync_google_classroom_local(user_id: int, semester: Semester | None) -> list[Task]:
    if semester:
        ensure_semester_writable(semester)
    courses = semester.courses if semester else []
    first_course_id = courses[0].id if courses else None
    second_course_id = courses[1].id if len(courses) > 1 else first_course_id
    now = utcnow_naive()

    sample_items = [
        {
            "external_id": f"gcr-{user_id}-1",
            "title": "Makalah Analisis Usaha & Studi Kasus",
            "course_id": first_course_id,
            "due_date": now + timedelta(days=1),
            "revision_log": "[Google Classroom] Tambahkan lampiran diagram alir di halaman akhir.",
        },
        {
            "external_id": f"gcr-{user_id}-2",
            "title": "Rangkuman Bab 4 Arsitektur Jaringan",
            "course_id": second_course_id,
            "due_date": now + timedelta(days=2),
            "revision_log": "[Google Classroom] Format PDF maksimal 5 halaman.",
        },
    ]

    created: list[Task] = []
    for item in sample_items:
        exists = Task.query.filter_by(user_id=user_id, external_id=item["external_id"]).first()
        if exists:
            continue
        t = Task(
            user_id=user_id,
            course_id=item["course_id"],
            title=item["title"],
            source="GCLASSROOM",
            status="TODO",
            due_date=item["due_date"],
            revision_log=item["revision_log"],
            external_id=item["external_id"],
        )
        db.session.add(t)
        created.append(t)

    if created:
        db.session.add(
            Notification(
                user_id=user_id,
                category="DEADLINE_H1",
                title="Sinkronisasi Google Classroom Selesai",
                message=f"{len(created)} tugas baru ditarik ke Unified Deadline Radar.",
            )
        )
        db.session.commit()
    return created


def compute_workload_7d(tasks: list[Task]) -> tuple[list[dict], str]:
    today = utcnow_naive().date()
    buckets = []
    for offset in range(7):
        day = today + timedelta(days=offset)
        count = sum(1 for t in tasks if t.status != "DONE" and t.due_date.date() == day)
        buckets.append(
            {
                "label": INDONESIAN_DAYS_SHORT[day.weekday()],
                "date_str": day.strftime("%d %b"),
                "count": count,
            }
        )
    max_count = max((b["count"] for b in buckets), default=0)
    busiest = "Stabil"
    for b in buckets:
        if max_count == 0:
            b["height_px"] = 24
            b["is_peak"] = False
        else:
            b["height_px"] = max(24, int(round((b["count"] / max_count) * 116)))
            b["is_peak"] = b["count"] == max_count and b["count"] > 0
            if b["is_peak"] and busiest == "Stabil":
                busiest = f"{b['label']} ({b['count']} tugas)"
    return buckets, busiest
