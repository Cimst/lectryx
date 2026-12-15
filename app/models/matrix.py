import secrets

from app.extensions import db
from app.models.user import utcnow_naive


class StudyTeam(db.Model):
    __tablename__ = "study_teams"

    id = db.Column(db.Integer, primary_key=True)
    semester_id = db.Column(db.Integer, db.ForeignKey("semesters.id", ondelete="CASCADE"), nullable=False, index=True)
    course_id = db.Column(db.Integer, db.ForeignKey("courses.id", ondelete="SET NULL"), nullable=True)
    name = db.Column(db.String(150), nullable=False)
    description = db.Column(db.Text, nullable=True)
    invite_token = db.Column(db.String(64), unique=True, nullable=False, index=True, default=lambda: secrets.token_urlsafe(12))
    docs_url = db.Column(db.String(512), nullable=True)
    github_url = db.Column(db.String(512), nullable=True)
    created_by = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow_naive, nullable=False)

    course = db.relationship("Course", lazy="joined")
    members = db.relationship("StudyTeamMember", backref="team", cascade="all, delete-orphan")
    subtasks = db.relationship("TeamSubtask", backref="team", cascade="all, delete-orphan", order_by="TeamSubtask.due_date.asc()")

    @property
    def progress_pct(self) -> int:
        subs = list(self.subtasks)
        if not subs:
            return 0
        total_weight = sum(max(1, s.weight) for s in subs)
        done_weight = sum(max(1, s.weight) for s in subs if s.is_done)
        return int(round((done_weight / total_weight) * 100)) if total_weight > 0 else 0

    @property
    def done_count(self) -> int:
        return sum(1 for s in self.subtasks if s.is_done)


class StudyTeamMember(db.Model):
    __tablename__ = "study_team_members"
    __table_args__ = (
        db.UniqueConstraint("team_id", "user_id", name="uq_team_user"),
    )

    id = db.Column(db.Integer, primary_key=True)
    team_id = db.Column(db.Integer, db.ForeignKey("study_teams.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    role = db.Column(db.String(16), nullable=False, default="MEMBER")  # OWNER | MEMBER
    joined_at = db.Column(db.DateTime, default=utcnow_naive, nullable=False)

    user = db.relationship("User", lazy="joined")


class TeamSubtask(db.Model):
    __tablename__ = "team_subtasks"

    id = db.Column(db.Integer, primary_key=True)
    team_id = db.Column(db.Integer, db.ForeignKey("study_teams.id", ondelete="CASCADE"), nullable=False, index=True)
    title = db.Column(db.String(200), nullable=False)
    pic_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    due_date = db.Column(db.DateTime, nullable=False)
    weight = db.Column(db.Integer, default=1, nullable=False)
    is_done = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow_naive, nullable=False)

    pic = db.relationship("User", foreign_keys=[pic_user_id], lazy="joined")
    synced_tasks = db.relationship("Task", backref="subtask", cascade="all, delete-orphan")
