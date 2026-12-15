from app.extensions import db
from app.models.user import utcnow_naive


class VaultItem(db.Model):
    __tablename__ = "vault_items"
    __table_args__ = (
        db.Index("ix_vault_course_meeting", "course_id", "meeting_no"),
    )

    id = db.Column(db.Integer, primary_key=True)
    course_id = db.Column(db.Integer, db.ForeignKey("courses.id", ondelete="CASCADE"), nullable=False, index=True)
    meeting_no = db.Column(db.Integer, nullable=False, default=1)
    title = db.Column(db.String(200), nullable=False)
    item_type = db.Column(db.String(16), nullable=False)  # FILE | LINK | MARKDOWN
    file_path = db.Column(db.String(512), nullable=True)
    file_name = db.Column(db.String(255), nullable=True)
    external_url = db.Column(db.String(512), nullable=True)
    markdown_content = db.Column(db.Text, nullable=True)
    tags = db.Column(db.String(255), default="", nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow_naive, nullable=False)
    updated_at = db.Column(db.DateTime, default=utcnow_naive, onupdate=utcnow_naive, nullable=False)

    @property
    def tag_list(self) -> list[str]:
        return [t.strip() for t in (self.tags or "").split(",") if t.strip()]
