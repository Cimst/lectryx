import csv
import io
from datetime import time
from typing import Any

from icalendar import Calendar
from pydantic import ValidationError

from app.extensions import db
from app.models import Attendance, Course, Notification, ScheduleChangeLog, Semester
from app.models.academic import DAY_NAMES
from app.schemas import KrsRowImportSchema, ScheduleChangePayload

SAMPLE_KRS_CSV = """code,name,credits,day_of_week,start_time,end_time,room,lecturer
IF301,Manajemen Proyek,3,Senin,09:30,12:00,Ruang 204,Dr. Ahmad Fauzi
IF302,Statistika Dasar,3,Selasa,08:00,10:30,Ruang 102,Bu Siti Rahma
IF303,Jaringan Komputer,3,Rabu,13:00,15:30,Lab Jaringan 1,Pak Budi Santoso
IF304,Pemrograman Web,3,Kamis,08:00,10:30,Lab Komputer 2,Pak Hendra Wijaya
IF305,Basis Data Lanjut,3,Kamis,13:00,15:30,Ruang 301,Bu Dewi Lestari
IF306,Rekayasa Perangkat Lunak,3,Jumat,08:30,11:00,Ruang 205,Dr. Rina Kartika
IF307,Kecerdasan Buatan,3,Sabtu,09:00,11:30,Ruang 304,Pak Agus Pratama
"""


class SemesterArchivedError(PermissionError):
    pass


class KrsImportError(ValueError):
    def __init__(self, message: str, details: list[dict[str, Any]]):
        super().__init__(message)
        self.details = details


def ensure_semester_writable(semester: Semester) -> None:
    if semester.is_archived:
        raise SemesterArchivedError("Semester ini sudah diarsipkan (Mode Read-Only). Tidak dapat melakukan perubahan.")


def get_user_semesters(user_id: int) -> list[Semester]:
    return Semester.query.filter_by(user_id=user_id).order_by(Semester.is_archived.asc(), Semester.created_at.desc()).all()


def get_active_semester(user_id: int, semester_id: int | None = None) -> Semester | None:
    if semester_id:
        sem = Semester.query.filter_by(id=semester_id, user_id=user_id).first()
        if sem:
            return sem
    active = Semester.query.filter_by(user_id=user_id, is_archived=False).order_by(Semester.created_at.desc()).first()
    if active:
        return active
    return Semester.query.filter_by(user_id=user_id).order_by(Semester.created_at.desc()).first()


def _normalize_csv_row(raw_row: dict[str, Any]) -> dict[str, Any]:
    lowered = {str(k or "").strip().lower(): (v.strip() if isinstance(v, str) else v) for k, v in raw_row.items()}
    return {
        "code": lowered.get("code") or lowered.get("kode") or lowered.get("kode_mk") or "",
        "name": lowered.get("name") or lowered.get("nama") or lowered.get("mata_kuliah") or "",
        "credits": lowered.get("credits") or lowered.get("sks") or 3,
        "room": lowered.get("room") or lowered.get("ruang") or "Ruang Kelas",
        "lecturer": lowered.get("lecturer") or lowered.get("dosen") or "Dosen Pengampu",
        "day_of_week": lowered.get("day_of_week") or lowered.get("hari") or lowered.get("day") or "",
        "start_time": lowered.get("start_time") or lowered.get("jam_mulai") or lowered.get("mulai") or "",
        "end_time": lowered.get("end_time") or lowered.get("jam_selesai") or lowered.get("selesai") or "",
        "color_token": lowered.get("color_token") or "#7523C0",
    }


def parse_and_import_krs_csv(semester: Semester, raw_bytes: bytes) -> list[Course]:
    ensure_semester_writable(semester)
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw_bytes.decode("latin-1")

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise KrsImportError("File CSV kosong atau tidak memiliki header kolom.", [{"row": 1, "field": "header", "message": "Header CSV tidak ditemukan"}])

    validated_rows: list[KrsRowImportSchema] = []
    errors: list[dict[str, Any]] = []

    for idx, raw_row in enumerate(reader, start=2):
        if not any(str(v or "").strip() for v in raw_row.values()):
            continue
        normalized = _normalize_csv_row(raw_row)
        try:
            validated_rows.append(KrsRowImportSchema.model_validate(normalized))
        except ValidationError as exc:
            for err in exc.errors():
                field = ".".join(str(loc) for loc in err.get("loc", [])) or "row"
                errors.append({"row": idx, "field": field, "message": err.get("msg", "Data tidak valid")})

    if errors:
        raise KrsImportError("Impor dibatalkan karena terdapat kesalahan pada file KRS.", errors)
    if not validated_rows:
        raise KrsImportError("Tidak ada baris mata kuliah yang ditemukan pada file CSV.", [{"row": 2, "field": "file", "message": "Baris data kosong"}])

    created: list[Course] = []
    for item in validated_rows:
        course = Course(
            semester_id=semester.id,
            code=item.code,
            name=item.name,
            credits=item.credits,
            room=item.room,
            lecturer=item.lecturer,
            day_of_week=item.day_of_week,
            start_time=item.start_time,
            end_time=item.end_time,
            color_token="#7523C0",
        )
        db.session.add(course)
        created.append(course)
    db.session.commit()
    return created


def parse_and_import_krs_ics(semester: Semester, raw_bytes: bytes) -> list[Course]:
    ensure_semester_writable(semester)
    try:
        cal = Calendar.from_ical(raw_bytes)
    except Exception as exc:
        raise KrsImportError("File iCal (.ics) rusak atau tidak dapat dibaca.", [{"row": 1, "field": "ics", "message": str(exc)}]) from exc

    validated_rows: list[KrsRowImportSchema] = []
    errors: list[dict[str, Any]] = []
    idx = 0

    for component in cal.walk("VEVENT"):
        idx += 1
        summary = str(component.get("summary", "")).strip()
        location = str(component.get("location", "Ruang Kelas")).strip() or "Ruang Kelas"
        description = str(component.get("description", "Dosen Pengampu")).strip() or "Dosen Pengampu"
        dtstart = component.get("dtstart")
        dtend = component.get("dtend")

        if not dtstart or not dtend:
            errors.append({"row": idx, "field": "dtstart", "message": "Event iCal tidak memiliki waktu mulai/selesai"})
            continue

        start_dt = dtstart.dt
        end_dt = dtend.dt
        weekday = getattr(start_dt, "weekday", lambda: 0)() + 1
        if weekday > 6:
            weekday = 6
        start_t = start_dt.time() if hasattr(start_dt, "time") else time(8, 0)
        end_t = end_dt.time() if hasattr(end_dt, "time") else time(10, 0)

        code = f"MK{idx:02d}"
        name = summary
        if " - " in summary:
            parts = summary.split(" - ", 1)
            code, name = parts[0].strip()[:20], parts[1].strip()

        try:
            validated_rows.append(
                KrsRowImportSchema.model_validate(
                    {
                        "code": code,
                        "name": name,
                        "credits": 3,
                        "room": location[:64],
                        "lecturer": description[:120],
                        "day_of_week": weekday,
                        "start_time": start_t,
                        "end_time": end_t,
                    }
                )
            )
        except ValidationError as exc:
            for err in exc.errors():
                field = ".".join(str(loc) for loc in err.get("loc", [])) or "event"
                errors.append({"row": idx, "field": field, "message": err.get("msg", "Event tidak valid")})

    if errors:
        raise KrsImportError("Impor iCal dibatalkan karena ada event tidak valid.", errors)
    if not validated_rows:
        raise KrsImportError("Tidak ada jadwal VEVENT pada file .ics.", [{"row": 1, "field": "ics", "message": "VEVENT kosong"}])

    created: list[Course] = []
    for item in validated_rows:
        course = Course(
            semester_id=semester.id,
            code=item.code,
            name=item.name,
            credits=item.credits,
            room=item.room,
            lecturer=item.lecturer,
            day_of_week=item.day_of_week,
            start_time=item.start_time,
            end_time=item.end_time,
            color_token="#7523C0",
        )
        db.session.add(course)
        created.append(course)
    db.session.commit()
    return created


def record_attendance(course: Course, meeting_no: int, status: str, user_id: int) -> dict[str, Any]:
    ensure_semester_writable(course.semester)
    existing = Attendance.query.filter_by(course_id=course.id, meeting_no=meeting_no).first()
    if existing:
        existing.status = status
    else:
        db.session.add(Attendance(course_id=course.id, meeting_no=meeting_no, status=status))
    db.session.commit()

    db.session.refresh(course)
    summary = course.attendance_summary()
    if summary["alert_uas"]:
        title = f"Peringatan Batas UAS (<75%): {course.name}"
        msg = f"Kehadiran {course.name} saat ini {summary['ratio']}% ({summary['hadir']} Hadir dari {summary['total']} pertemuan). Perhatikan syarat minimal 75% UAS."
        recent = Notification.query.filter_by(user_id=user_id, category="ATTENDANCE_ALERT", title=title, message=msg).first()
        if not recent:
            db.session.add(Notification(user_id=user_id, category="ATTENDANCE_ALERT", title=title, message=msg))
            db.session.commit()
    return summary


def update_course_schedule(course: Course, payload: ScheduleChangePayload) -> ScheduleChangeLog:
    ensure_semester_writable(course.semester)
    old_schedule = f"{course.day_name}, {course.time_range}"
    old_room = course.room

    if payload.day_of_week is not None:
        course.day_of_week = payload.day_of_week
    if payload.start_time is not None:
        course.start_time = payload.start_time
    if payload.end_time is not None:
        course.end_time = payload.end_time
    if payload.room is not None and payload.room.strip():
        course.room = payload.room.strip()

    new_schedule = f"{DAY_NAMES.get(course.day_of_week, 'Senin')}, {course.time_range}"
    log = ScheduleChangeLog(
        course_id=course.id,
        old_schedule=old_schedule,
        new_schedule=new_schedule,
        old_room=old_room,
        new_room=course.room,
        note=(payload.note or "").strip() or "Perubahan jadwal/ruang kelas",
    )
    db.session.add(log)
    db.session.commit()
    return log
