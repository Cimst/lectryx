from datetime import datetime

from app.extensions import db
from app.models.user import utcnow_naive


class Task(db.Model):
    __tablename__ = "tasks"
    __table_args__ = (
        db.Index("ix_tasks_user_status_due", "user_id", "status", "due_date"),
    )

    id = db.Column(db.Integer, primary_key=True)
    course_id = db.Column(db.Integer, db.ForeignKey("courses.id", ondelete="SET NULL"), nullable=True, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    title = db.Column(db.String(200), nullable=False)
    source = db.Column(db.String(24), nullable=False, default="MANUAL")  # GCLASSROOM | STUDY_MATRIX | MANUAL
    status = db.Column(db.String(20), nullable=False, default="TODO")  # TODO | IN_PROGRESS | DONE
    due_date = db.Column(db.DateTime, nullable=False, index=True)
    revision_log = db.Column(db.Text, nullable=True)
    subtask_id = db.Column(db.Integer, db.ForeignKey("team_subtasks.id", ondelete="CASCADE"), nullable=True, index=True)
    external_id = db.Column(db.String(128), nullable=True)
    created_at = db.Column(db.DateTime, default=utcnow_naive, nullable=False)

    @property
    def source_label(self) -> str:
        mapping = {
            "GCLASSROOM": "Google Classroom",
            "STUDY_MATRIX": "Kerja Kelompok",
            "MANUAL": "Catat Sendiri",
        }
        return mapping.get(self.source, self.source)

    @property
    def days_left(self) -> int:
        now = utcnow_naive()
        delta = self.due_date.date() - now.date()
        return delta.days

    @property
    def due_badge(self) -> str:
        d = self.days_left
        if d < 0:
            return f"Terlambat {abs(d)}h"
        if d == 0:
            return "Hari Ini"
        if d == 1:
            return "Besok"
        return f"{d} Hari"

    @property
    def urgency_bucket(self) -> str:
        if self.status == "DONE":
            return "SELESAI"
        d = self.days_left
        if d <= 1:
            return "KRITIS"
        if d <= 3:
            return "DEKAT"
        return "TERJADWAL"

    def revision_entries(self) -> list[str]:
        if not self.revision_log:
            return []
        return [line.strip() for line in self.revision_log.splitlines() if line.strip()]
