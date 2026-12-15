from app.extensions import db
from app.models.user import utcnow_naive


class ClassroomPost(db.Model):
    __tablename__ = "classroom_posts"

    id = db.Column(db.Integer, primary_key=True)
    course_id = db.Column(db.Integer, db.ForeignKey("courses.id", ondelete="CASCADE"), nullable=False, index=True)
    author_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    post_type = db.Column(db.String(20), nullable=False, default="STREAM")  # STREAM | MATERIAL | ANNOUNCEMENT
    title = db.Column(db.String(180), nullable=False)
    content = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow_naive, nullable=False)

    course = db.relationship("Course", lazy="joined")
    author = db.relationship("User", lazy="joined")


class ChatMessage(db.Model):
    __tablename__ = "chat_messages"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    channel_key = db.Column(db.String(80), nullable=False, index=True)  # e.g. "course:1" or "dosen:pa"
    sender_name = db.Column(db.String(120), nullable=False)
    is_me = db.Column(db.Boolean, default=True, nullable=False)
    body = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow_naive, nullable=False)


class Flashcard(db.Model):
    __tablename__ = "flashcards"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    course_id = db.Column(db.Integer, db.ForeignKey("courses.id", ondelete="SET NULL"), nullable=True)
    front_text = db.Column(db.String(260), nullable=False)
    back_text = db.Column(db.Text, nullable=False)
    mastered = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow_naive, nullable=False)

    course = db.relationship("Course", lazy="joined")


class AcademicRequest(db.Model):
    __tablename__ = "academic_requests"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    req_type = db.Column(db.String(40), nullable=False)  # SURAT_AKTIF | IZIN_SAKIT | TRANSKRIP | LAINNYA
    subject = db.Column(db.String(180), nullable=False)
    note = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(24), nullable=False, default="DIPROSES")  # DIPROSES | SELESAI
    created_at = db.Column(db.DateTime, default=utcnow_naive, nullable=False)
