from app.extensions import db
from app.models import Notification, Semester, StudyTeam, StudyTeamMember, Task, TeamSubtask, User
from app.services.campus_service import ensure_semester_writable


def is_team_member(team_id: int, user_id: int) -> bool:
    return StudyTeamMember.query.filter_by(team_id=team_id, user_id=user_id).first() is not None


def get_user_teams(user_id: int, semester_id: int | None = None) -> list[StudyTeam]:
    q = StudyTeam.query.join(StudyTeamMember).filter(StudyTeamMember.user_id == user_id)
    if semester_id:
        q = q.filter(StudyTeam.semester_id == semester_id)
    return q.order_by(StudyTeam.created_at.desc()).all()


def create_study_team(
    owner_id: int,
    semester: Semester,
    name: str,
    description: str = "",
    course_id: int | None = None,
    docs_url: str | None = None,
    github_url: str | None = None,
) -> StudyTeam:
    ensure_semester_writable(semester)
    if course_id is not None:
        from app.models import Course

        owned_course = Course.query.filter_by(id=course_id, semester_id=semester.id).first()
        if not owned_course:
            raise LookupError("Mata kuliah tidak ditemukan pada semester aktif Anda.")
    team = StudyTeam(
        semester_id=semester.id,
        course_id=course_id,
        name=name.strip(),
        description=(description or "").strip(),
        docs_url=(docs_url or "").strip() or None,
        github_url=(github_url or "").strip() or None,
        created_by=owner_id,
    )
    db.session.add(team)
    db.session.flush()
    db.session.add(StudyTeamMember(team_id=team.id, user_id=owner_id, role="OWNER"))
    db.session.commit()
    return team


def invite_member_by_email(team: StudyTeam, email: str) -> StudyTeamMember:
    ensure_semester_writable(team.semester)
    target = User.query.filter_by(email=email.strip().lower()).first()
    if not target:
        raise LookupError("Email mahasiswa belum terdaftar di Lectryx.")
    existing = StudyTeamMember.query.filter_by(team_id=team.id, user_id=target.id).first()
    if existing:
        return existing
    member = StudyTeamMember(team_id=team.id, user_id=target.id, role="MEMBER")
    db.session.add(member)
    db.session.add(
        Notification(
            user_id=target.id,
            category="TEAM_SYNC",
            title=f"Undangan Tim: {team.name}",
            message=f"Anda ditambahkan ke ruang kerja kelompok {team.name}.",
        )
    )
    db.session.commit()
    return member


def join_team_by_token(token: str, user_id: int) -> StudyTeam:
    team = StudyTeam.query.filter_by(invite_token=token).first()
    if not team:
        raise LookupError("Tautan undangan tim tidak ditemukan.")
    ensure_semester_writable(team.semester)
    if not is_team_member(team.id, user_id):
        db.session.add(StudyTeamMember(team_id=team.id, user_id=user_id, role="MEMBER"))
        db.session.commit()
    return team


def create_subtask_with_sync(team: StudyTeam, title: str, pic_user_id: int, due_date, weight: int = 1) -> TeamSubtask:
    ensure_semester_writable(team.semester)
    if not is_team_member(team.id, pic_user_id):
        raise ValueError("Penanggung jawab (PIC) harus merupakan anggota tim ini.")

    subtask = TeamSubtask(
        team_id=team.id,
        title=title.strip(),
        pic_user_id=pic_user_id,
        due_date=due_date,
        weight=weight,
        is_done=False,
    )
    db.session.add(subtask)
    db.session.flush()

    synced_task = Task(
        user_id=pic_user_id,
        course_id=team.course_id,
        title=f"[{team.name}] {subtask.title}",
        source="STUDY_MATRIX",
        status="TODO",
        due_date=due_date,
        subtask_id=subtask.id,
        revision_log=f"Disinkronkan otomatis dari Study Matrix ({team.name}), bobot {weight}.",
    )
    db.session.add(synced_task)
    db.session.add(
        Notification(
            user_id=pic_user_id,
            category="TEAM_SYNC",
            title=f"Sub-tugas Baru: {subtask.title}",
            message=f"Anda ditetapkan sebagai PIC di tim {team.name}. Tenggat sudah disinkronkan ke Deadline Radar.",
        )
    )
    db.session.commit()
    return subtask


def update_subtask_with_sync(subtask: TeamSubtask, is_done: bool | None = None, title: str | None = None, weight: int | None = None) -> TeamSubtask:
    ensure_semester_writable(subtask.team.semester)
    if title is not None:
        subtask.title = title.strip()
    if weight is not None:
        subtask.weight = weight
    if is_done is not None:
        subtask.is_done = is_done

    for task in subtask.synced_tasks:
        task.title = f"[{subtask.team.name}] {subtask.title}"
        if is_done is not None:
            task.status = "DONE" if is_done else "TODO"
    db.session.commit()
    return subtask
