from datetime import time

from app.extensions import db
from app.models.user import utcnow_naive

DAY_NAMES = {
    1: "Senin",
    2: "Selasa",
    3: "Rabu",
    4: "Kamis",
    5: "Jumat",
    6: "Sabtu",
}


class Semester(db.Model):
    __tablename__ = "semesters"
    __table_args__ = (
        db.Index("ix_semesters_user_archived", "user_id", "is_archived"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name = db.Column(db.String(80), nullable=False)
    is_archived = db.Column(db.Boolean, default=False, nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=utcnow_naive, nullable=False)

    courses = db.relationship("Course", backref="semester", cascade="all, delete-orphan")
    study_teams = db.relationship("StudyTeam", backref="semester", cascade="all, delete-orphan")


class Course(db.Model):
    __tablename__ = "courses"
    __table_args__ = (
        db.Index("ix_courses_semester_schedule", "semester_id", "day_of_week", "start_time"),
    )

    id = db.Column(db.Integer, primary_key=True)
    semester_id = db.Column(db.Integer, db.ForeignKey("semesters.id", ondelete="CASCADE"), nullable=False, index=True)
    code = db.Column(db.String(32), nullable=False)
    name = db.Column(db.String(150), nullable=False)
    credits = db.Column(db.Integer, default=3, nullable=False)
    room = db.Column(db.String(64), nullable=False, default="Ruang Kelas")
    lecturer = db.Column(db.String(120), nullable=False, default="Dosen Pengampu")
    day_of_week = db.Column(db.Integer, nullable=False, default=1)  # 1=Senin .. 6=Sabtu
    start_time = db.Column(db.Time, nullable=False, default=lambda: time(8, 0))
    end_time = db.Column(db.Time, nullable=False, default=lambda: time(10, 0))
    color_token = db.Column(db.String(16), default="#7523C0", nullable=False)

    attendances = db.relationship("Attendance", backref="course", cascade="all, delete-orphan")
    tasks = db.relationship("Task", backref="course", cascade="all, delete-orphan")
    vault_items = db.relationship("VaultItem", backref="course", cascade="all, delete-orphan")
    schedule_logs = db.relationship(
        "ScheduleChangeLog",
        backref="course",
        cascade="all, delete-orphan",
        order_by="ScheduleChangeLog.changed_at.desc()",
    )

    @property
    def day_name(self) -> str:
        return DAY_NAMES.get(self.day_of_week, "Senin")

    @property
    def time_range(self) -> str:
        return f"{self.start_time.strftime('%H:%M')}–{self.end_time.strftime('%H:%M')}"

    def attendance_summary(self) -> dict:
        logs = list(self.attendances)
        total = len(logs)
        hadir = sum(1 for item in logs if item.status == "HADIR")
        izin = sum(1 for item in logs if item.status == "IZIN")
        sakit = sum(1 for item in logs if item.status == "SAKIT")
        alpha = sum(1 for item in logs if item.status == "ALPHA")
        ratio = int(round((hadir / total) * 100)) if total > 0 else 100
        alert_uas = total > 0 and ratio < 75
        return {
            "total": total,
            "hadir": hadir,
            "izin": izin,
            "sakit": sakit,
            "alpha": alpha,
            "ratio": ratio,
            "alert_uas": alert_uas,
            "status_label": "Waspada" if alert_uas else "Aman",
        }


class Attendance(db.Model):
    __tablename__ = "attendances"
    __table_args__ = (
        db.UniqueConstraint("course_id", "meeting_no", name="uq_course_meeting"),
    )

    id = db.Column(db.Integer, primary_key=True)
    course_id = db.Column(db.Integer, db.ForeignKey("courses.id", ondelete="CASCADE"), nullable=False, index=True)
    meeting_no = db.Column(db.Integer, nullable=False)
    status = db.Column(db.String(16), nullable=False)  # HADIR | IZIN | SAKIT | ALPHA
    checked_at = db.Column(db.DateTime, default=utcnow_naive, nullable=False)


class ScheduleChangeLog(db.Model):
    __tablename__ = "schedule_change_logs"

    id = db.Column(db.Integer, primary_key=True)
    course_id = db.Column(db.Integer, db.ForeignKey("courses.id", ondelete="CASCADE"), nullable=False, index=True)
    old_schedule = db.Column(db.String(80), nullable=False)
    new_schedule = db.Column(db.String(80), nullable=False)
    old_room = db.Column(db.String(64), nullable=True)
    new_room = db.Column(db.String(64), nullable=True)
    note = db.Column(db.Text, nullable=True)
    changed_at = db.Column(db.DateTime, default=utcnow_naive, nullable=False)
