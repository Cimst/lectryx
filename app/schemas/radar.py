from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator


def parse_due_datetime(v) -> datetime:
    if isinstance(v, datetime):
        return v.replace(tzinfo=None)
    raw = str(v or "").strip()
    if not raw:
        raise ValueError("Tenggat waktu wajib diisi")
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(raw[:19], fmt)
            if fmt == "%Y-%m-%d":
                dt = dt.replace(hour=23, minute=59)
            return dt
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError as exc:
        raise ValueError("Format tenggat waktu tidak valid (gunakan YYYY-MM-DD atau YYYY-MM-DDTHH:MM)") from exc


class TaskCreatePayload(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    course_id: Optional[int] = Field(default=None, gt=0)
    source: Literal["GCLASSROOM", "STUDY_MATRIX", "MANUAL"] = "MANUAL"
    status: Literal["TODO", "IN_PROGRESS", "DONE"] = "TODO"
    due_date: datetime
    revision_log: Optional[str] = Field(default=None, max_length=2000)

    @field_validator("title")
    @classmethod
    def clean_title(cls, v: str) -> str:
        s = v.strip()
        if len(s) < 2:
            raise ValueError("Judul tugas minimal 2 karakter")
        return s

    @field_validator("course_id", mode="before")
    @classmethod
    def empty_course_to_none(cls, v):
        if v in (None, "", "0", 0):
            return None
        return int(v)

    @field_validator("due_date", mode="before")
    @classmethod
    def validate_due(cls, v):
        return parse_due_datetime(v)


class TaskPatchPayload(BaseModel):
    title: Optional[str] = Field(default=None, min_length=2, max_length=200)
    status: Optional[Literal["TODO", "IN_PROGRESS", "DONE"]] = None
    due_date: Optional[datetime] = None
    revision_log: Optional[str] = Field(default=None, max_length=2000)
    append_revision: Optional[str] = Field(default=None, max_length=500)

    @field_validator("due_date", mode="before")
    @classmethod
    def validate_due(cls, v):
        if v is None or v == "":
            return None
        return parse_due_datetime(v)
