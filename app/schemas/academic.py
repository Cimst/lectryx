from datetime import time
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

DAY_MAP = {
    "1": 1, "senin": 1, "mon": 1, "monday": 1,
    "2": 2, "selasa": 2, "tue": 2, "tuesday": 2,
    "3": 3, "rabu": 3, "wed": 3, "wednesday": 3,
    "4": 4, "kamis": 4, "thu": 4, "thursday": 4,
    "5": 5, "jumat": 5, "jum'at": 5, "fri": 5, "friday": 5,
    "6": 6, "sabtu": 6, "sat": 6, "saturday": 6,
}


def parse_day_of_week(v) -> int:
    if isinstance(v, int):
        if 1 <= v <= 6:
            return v
        raise ValueError("Hari harus bernilai 1–6 (Senin–Sabtu)")
    key = str(v or "").strip().lower()
    if key in DAY_MAP:
        return DAY_MAP[key]
    raise ValueError("Hari tidak valid (gunakan Senin–Sabtu atau angka 1–6)")


def parse_hhmm(v) -> time:
    if isinstance(v, time):
        return v
    raw = str(v or "").strip()
    if not raw:
        raise ValueError("Jam wajib diisi (format HH:MM)")
    parts = raw.split(":")
    if len(parts) not in (2, 3):
        raise ValueError(f'Format jam "{raw}" tidak valid (gunakan HH:MM, mis. 08:00)')
    try:
        h = int(parts[0])
        m = int(parts[1])
        return time(hour=h, minute=m)
    except ValueError as exc:
        raise ValueError(f'Format jam "{raw}" tidak valid (gunakan HH:MM)') from exc


class SemesterCreatePayload(BaseModel):
    name: str = Field(min_length=2, max_length=80)

    @field_validator("name")
    @classmethod
    def clean_name(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 2:
            raise ValueError("Nama semester minimal 2 karakter")
        return cleaned


class CourseCreatePayload(BaseModel):
    semester_id: int = Field(gt=0)
    code: str = Field(min_length=2, max_length=32)
    name: str = Field(min_length=2, max_length=150)
    credits: int = Field(default=3, ge=1, le=6)
    room: str = Field(default="Ruang Kelas", max_length=64)
    lecturer: str = Field(default="Dosen Pengampu", max_length=120)
    day_of_week: int = Field(default=1)
    start_time: time
    end_time: time
    color_token: str = Field(default="#7523C0", max_length=16)

    @field_validator("code", "name", "room", "lecturer")
    @classmethod
    def strip_text(cls, v: str) -> str:
        return v.strip()

    @field_validator("day_of_week", mode="before")
    @classmethod
    def validate_day(cls, v):
        return parse_day_of_week(v)

    @field_validator("start_time", "end_time", mode="before")
    @classmethod
    def validate_time(cls, v):
        return parse_hhmm(v)

    @model_validator(mode="after")
    def validate_time_order(self):
        if self.end_time <= self.start_time:
            raise ValueError("Jam selesai harus lebih besar dari jam mulai")
        return self


class KrsRowImportSchema(BaseModel):
    code: str = Field(min_length=2, max_length=32)
    name: str = Field(min_length=2, max_length=150)
    credits: int = Field(default=3, ge=1, le=6)
    room: str = Field(default="Ruang Kelas", max_length=64)
    lecturer: str = Field(default="Dosen Pengampu", max_length=120)
    day_of_week: int
    start_time: time
    end_time: time
    color_token: str = Field(default="#7523C0", max_length=16)

    @field_validator("code")
    @classmethod
    def validate_code(cls, v: str) -> str:
        s = (v or "").strip()
        if len(s) < 2:
            raise ValueError("Kode mata kuliah wajib diisi (min. 2 karakter)")
        return s

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        s = (v or "").strip()
        if len(s) < 2:
            raise ValueError("Nama mata kuliah wajib diisi")
        return s

    @field_validator("room", "lecturer", mode="before")
    @classmethod
    def default_optional(cls, v):
        s = str(v or "").strip()
        return s or "Belum ditentukan"

    @field_validator("credits", mode="before")
    @classmethod
    def validate_credits(cls, v):
        if v is None or str(v).strip() == "":
            return 3
        return int(str(v).strip())

    @field_validator("day_of_week", mode="before")
    @classmethod
    def validate_day(cls, v):
        return parse_day_of_week(v)

    @field_validator("start_time", "end_time", mode="before")
    @classmethod
    def validate_time(cls, v):
        return parse_hhmm(v)

    @model_validator(mode="after")
    def validate_time_order(self):
        if self.end_time <= self.start_time:
            raise ValueError("Jam selesai harus lebih besar dari jam mulai")
        return self


class AttendancePayload(BaseModel):
    course_id: int = Field(gt=0)
    meeting_no: int = Field(ge=1, le=16)
    status: Literal["HADIR", "IZIN", "SAKIT", "ALPHA"]


class ScheduleChangePayload(BaseModel):
    day_of_week: Optional[int] = None
    start_time: Optional[time] = None
    end_time: Optional[time] = None
    room: Optional[str] = Field(default=None, max_length=64)
    note: Optional[str] = Field(default=None, max_length=500)

    @field_validator("day_of_week", mode="before")
    @classmethod
    def validate_day(cls, v):
        if v is None or v == "":
            return None
        return parse_day_of_week(v)

    @field_validator("start_time", "end_time", mode="before")
    @classmethod
    def validate_time(cls, v):
        if v is None or v == "":
            return None
        return parse_hhmm(v)
