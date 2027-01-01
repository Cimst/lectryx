import hashlib
import hmac
import secrets
import time as time_mod
from datetime import time

from django.conf import settings
from django.db import models
from django.utils import timezone


class Faculty(models.Model):
    code = models.CharField(max_length=16, unique=True)
    name = models.CharField(max_length=120)

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} — {self.name}"


class StudyProgram(models.Model):
    faculty = models.ForeignKey(Faculty, on_delete=models.CASCADE, related_name="programs")
    code = models.CharField(max_length=16, unique=True)
    name = models.CharField(max_length=120)

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} — {self.name}"


class StudentProfile(models.Model):
    ROLE_CHOICES = [
        ("ADMIN", "Admin"),
        ("DOSEN", "Dosen"),
        ("MAHASISWA", "Mahasiswa"),
        ("WALI", "Orang Tua / Wali"),
    ]
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    role = models.CharField(max_length=16, choices=ROLE_CHOICES, default="MAHASISWA")
    nim = models.CharField(max_length=32, blank=True, default="")
    program_study = models.CharField(max_length=120, blank=True, default="Informatika — FTI UNU Yogyakarta")
    study_program = models.ForeignKey(StudyProgram, on_delete=models.SET_NULL, null=True, blank=True, related_name="profiles")
    ward_student = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="guardian_profiles",
    )
    totp_secret = models.CharField(max_length=64, blank=True, default="")
    totp_enabled = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.user.get_full_name() or self.user.username} [{self.role}] ({self.nim or '-'})"


class Semester(models.Model):
    name = models.CharField(max_length=64)
    is_active = models.BooleanField(default=True)
    is_archived = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["is_archived", "-created_at"]

    def __str__(self):
        return f"{self.name}{' (Arsip)' if self.is_archived else ''}"


DAY_ORDER = {
    "Senin": 1,
    "Selasa": 2,
    "Rabu": 3,
    "Kamis": 4,
    "Jumat": 5,
    "Sabtu": 6,
}


class Course(models.Model):
    DAY_CHOICES = [(d, d) for d in DAY_ORDER.keys()]

    semester = models.ForeignKey(Semester, on_delete=models.CASCADE, related_name="courses")
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=120)
    credits = models.PositiveSmallIntegerField(default=3)
    room = models.CharField(max_length=40, default="Ruang Kelas")
    lecturer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="taught_courses",
    )
    lecturer_name = models.CharField(max_length=100, default="Dosen Pengampu")
    schedule_day = models.CharField(max_length=16, choices=DAY_CHOICES, default="Senin")
    schedule_time = models.TimeField(default=time(8, 0))
    end_time = models.TimeField(default=time(10, 30))
    study_program = models.ForeignKey(StudyProgram, on_delete=models.SET_NULL, null=True, blank=True, related_name="courses")
    prerequisites = models.ManyToManyField("self", symmetrical=False, blank=True, related_name="unlocks_courses")
    geofence_lat = models.FloatField(null=True, blank=True)
    geofence_lng = models.FloatField(null=True, blank=True)
    geofence_radius_m = models.PositiveIntegerField(default=0)  # 0 = nonaktif
    students = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="enrolled_courses", blank=True)

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} - {self.name}"

    @property
    def day_num(self) -> int:
        return DAY_ORDER.get(self.schedule_day, 1)

    @property
    def time_range(self) -> str:
        return f"{self.schedule_time.strftime('%H:%M')}–{self.end_time.strftime('%H:%M')}"

    def attendance_summary_for(self, user) -> dict:
        logs = self.attendances.filter(student=user)
        total = logs.count()
        hadir = logs.filter(status="HADIR").count()
        alpha = logs.filter(status="ALPHA").count()
        ratio = round((hadir / total) * 100, 1) if total else 100.0
        alert_uas = total > 0 and ratio < 75.0
        return {
            "total": total,
            "hadir": hadir,
            "alpha": alpha,
            "ratio": int(round(ratio)),
            "ratio_exact": ratio,
            "alert_uas": alert_uas,
            "status_label": "Waspada" if alert_uas else "Aman",
        }


def generate_qr_secret():
    return secrets.token_hex(32)


class AttendanceSession(models.Model):
    """Sesi perkuliahan yang dibuka Dosen untuk menampilkan QR Code dinamis (berubah tiap 10 detik)."""

    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="qr_sessions")
    meeting_no = models.PositiveSmallIntegerField(default=1)
    opened_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="opened_qr_sessions")
    secret_key = models.CharField(max_length=64, default=generate_qr_secret)
    token_ttl_seconds = models.PositiveSmallIntegerField(default=10)
    is_active = models.BooleanField(default=True)
    opened_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-opened_at"]

    def __str__(self):
        state = "AKTIF" if self.is_active else "DITUTUP"
        return f"Sesi QR {self.course.code} P{self.meeting_no} ({state})"

    def _sign_bucket(self, bucket: int) -> str:
        msg = f"{self.id}:{self.course_id}:{self.meeting_no}:{bucket}".encode("utf-8")
        return hmac.new(self.secret_key.encode("utf-8"), msg, hashlib.sha256).hexdigest()[:24]

    def generate_dynamic_token(self, now_ts: float | None = None) -> dict:
        ts = time_mod.time() if now_ts is None else now_ts
        ttl = max(1, int(self.token_ttl_seconds))
        bucket = int(ts // ttl)
        expires_at = (bucket + 1) * ttl
        remaining = max(1, int(expires_at - ts))
        sig = self._sign_bucket(bucket)
        token = f"LTXQR.{self.id}.{bucket}.{sig}"
        return {
            "token": token,
            "session_id": self.id,
            "course_code": self.course.code,
            "course_name": self.course.name,
            "meeting_no": self.meeting_no,
            "bucket": bucket,
            "ttl_seconds": ttl,
            "expires_at": expires_at,
            "remaining_seconds": remaining,
        }

    def verify_dynamic_token(self, token_str: str, now_ts: float | None = None) -> tuple[bool, str]:
        if not self.is_active:
            return False, "Sesi absensi perkuliahan ini sudah ditutup oleh dosen."
        parts = (token_str or "").strip().split(".")
        if len(parts) != 4 or parts[0] != "LTXQR":
            return False, "Format kode QR tidak valid."
        try:
            sid = int(parts[1])
            bucket = int(parts[2])
        except ValueError:
            return False, "Format token QR tidak valid."
        sig = parts[3]
        if sid != self.id:
            return False, "Token QR tidak cocok dengan sesi perkuliahan ini."

        ts = time_mod.time() if now_ts is None else now_ts
        ttl = max(1, int(self.token_ttl_seconds))
        current_bucket = int(ts // ttl)
        # Ketat 10 detik: token dari bucket sebelumnya langsung kedaluwarsa (anti titip absen)
        if bucket != current_bucket:
            return False, "Token QR sudah kedaluwarsa (melewati batas 10 detik). Pindai QR terbaru di layar dosen."

        expected = self._sign_bucket(bucket)
        if not hmac.compare_digest(expected, sig):
            return False, "Tanda tangan kriptografi token QR tidak valid."
        return True, "OK"


class Attendance(models.Model):
    STATUS_CHOICES = [
        ("HADIR", "Hadir"),
        ("IZIN", "Izin"),
        ("SAKIT", "Sakit"),
        ("ALPHA", "Alpha"),
    ]
    VIA_CHOICES = [
        ("QR", "Scan QR Dinamis"),
        ("ADMIN", "Kelola Admin"),
        ("SYSTEM", "Auto-Alpha Sistem"),
        ("MANUAL", "Manual"),
    ]
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="attendances")
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="attendances")
    meeting_no = models.PositiveSmallIntegerField()
    status = models.CharField(max_length=16, choices=STATUS_CHOICES)
    qr_session = models.ForeignKey(AttendanceSession, on_delete=models.SET_NULL, null=True, blank=True, related_name="checkins")
    checked_in_via = models.CharField(max_length=16, choices=VIA_CHOICES, default="MANUAL")
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, blank=True, default="")
    device_hash = models.CharField(max_length=64, blank=True, default="", db_index=True)
    is_suspicious = models.BooleanField(default=False)
    suspicious_reason = models.CharField(max_length=255, blank=True, default="")
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    selfie_proof = models.FileField(upload_to="attendance_selfies/", null=True, blank=True)
    checked_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("student", "course", "meeting_no")
        ordering = ["course", "meeting_no"]

    def __str__(self):
        return f"{self.student.username} | {self.course.code} P{self.meeting_no}: {self.status} ({self.checked_in_via})"


def generate_invite_token():
    return secrets.token_urlsafe(12)


class StudyTeam(models.Model):
    semester = models.ForeignKey(Semester, on_delete=models.CASCADE, related_name="study_teams")
    course = models.ForeignKey(Course, on_delete=models.SET_NULL, null=True, blank=True, related_name="study_teams")
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True, default="")
    invite_token = models.CharField(max_length=64, unique=True, default=generate_invite_token)
    docs_url = models.URLField(blank=True, default="")
    github_url = models.URLField(blank=True, default="")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="created_teams")
    members = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="study_teams", blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name

    @property
    def progress_pct(self) -> int:
        subs = list(self.subtasks.all())
        if not subs:
            return 0
        total_w = sum(max(1, s.weight) for s in subs)
        done_w = sum(max(1, s.weight) for s in subs if s.is_done)
        return int(round((done_w / total_w) * 100)) if total_w else 0

    @property
    def done_count(self) -> int:
        return self.subtasks.filter(is_done=True).count()


class TeamSubtask(models.Model):
    team = models.ForeignKey(StudyTeam, on_delete=models.CASCADE, related_name="subtasks")
    title = models.CharField(max_length=200)
    pic = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="assigned_subtasks")
    due_date = models.DateTimeField()
    weight = models.PositiveSmallIntegerField(default=1)
    is_done = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["due_date"]

    def __str__(self):
        return f"{self.team.name} — {self.title}"


class Task(models.Model):
    SOURCE_CHOICES = [
        ("GCLASSROOM", "Google Classroom"),
        ("STUDY_MATRIX", "Kerja Kelompok"),
        ("MANUAL", "Catat Sendiri"),
    ]
    STATUS_CHOICES = [
        ("TODO", "Belum Dikerjakan"),
        ("IN_PROGRESS", "Sedang Dikerjakan"),
        ("DONE", "Selesai"),
    ]
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="tasks")
    course = models.ForeignKey(Course, on_delete=models.SET_NULL, null=True, blank=True, related_name="tasks")
    title = models.CharField(max_length=200)
    source = models.CharField(max_length=24, choices=SOURCE_CHOICES, default="MANUAL")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="TODO")
    due_date = models.DateTimeField()
    revision_log = models.TextField(blank=True, default="")
    subtask = models.ForeignKey(TeamSubtask, on_delete=models.CASCADE, null=True, blank=True, related_name="synced_tasks")
    external_id = models.CharField(max_length=128, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["due_date"]

    def __str__(self):
        return self.title

    @property
    def source_label(self) -> str:
        return dict(self.SOURCE_CHOICES).get(self.source, self.source)

    @property
    def days_left(self) -> int:
        return (timezone.localtime(self.due_date).date() - timezone.localdate()).days

    @property
    def due_badge(self) -> str:
        if self.status == "DONE":
            return "Selesai"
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


class VaultItem(models.Model):
    TYPE_CHOICES = [
        ("FILE", "File"),
        ("LINK", "Tautan"),
        ("MARKDOWN", "Catatan Markdown"),
    ]
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="vault_items")
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    meeting_no = models.PositiveSmallIntegerField(default=1)
    title = models.CharField(max_length=200)
    item_type = models.CharField(max_length=16, choices=TYPE_CHOICES, default="MARKDOWN")
    file = models.FileField(upload_to="vault/", blank=True, null=True)
    external_url = models.URLField(blank=True, default="")
    markdown_content = models.TextField(blank=True, default="")
    tags = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["meeting_no", "-created_at"]

    def __str__(self):
        return f"{self.course.code} P{self.meeting_no} — {self.title}"

    @property
    def tag_list(self) -> list[str]:
        return [t.strip() for t in (self.tags or "").split(",") if t.strip()]

    @property
    def file_name(self) -> str:
        return self.file.name.split("/")[-1] if self.file else ""


class Notification(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    category = models.CharField(max_length=32, default="DEADLINE_H1")
    title = models.CharField(max_length=200)
    message = models.TextField()
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def category_label(self):
        labels = {
            "ATTENDANCE_ALERT": "Kehadiran <75%",
            "DEADLINE_H1": "Pengingat Tugas",
            "TASK_REMINDER": "Pengingat Tugas",
            "INFO": "Info Kampus",
            "ADMIN": "Info Admin",
            "SYSTEM": "Info Sistem",
        }
        return labels.get(self.category, self.category.replace("_", " ").title())

    class Meta:
        ordering = ["-created_at"]


class ClassroomPost(models.Model):
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="posts")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    title = models.CharField(max_length=180)
    content = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class ChatMessage(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    channel_key = models.CharField(max_length=80)
    sender_name = models.CharField(max_length=120)
    is_me = models.BooleanField(default=True)
    body = models.TextField(blank=True, default="")
    attachment = models.FileField(upload_to="chat_attachments/", null=True, blank=True)
    is_edited = models.BooleanField(default=False)
    is_deleted_for_all = models.BooleanField(default=False)
    deleted_for = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="hidden_chat_messages", blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    @property
    def attachment_name(self) -> str:
        return self.attachment.name.split("/")[-1] if self.attachment else ""


class Flashcard(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    course = models.ForeignKey(Course, on_delete=models.SET_NULL, null=True, blank=True)
    front_text = models.CharField(max_length=260)
    back_text = models.TextField()
    mastered = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class AttendanceAuditLog(models.Model):
    """Jejak audit setiap perubahan status absensi oleh Admin/sistem untuk transparansi akademik."""

    attendance = models.ForeignKey(Attendance, on_delete=models.SET_NULL, null=True, blank=True, related_name="audit_logs")
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="attendance_audit_logs")
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="attendance_audit_logs")
    meeting_no = models.PositiveSmallIntegerField()
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="performed_attendance_audits")
    old_status = models.CharField(max_length=16, blank=True, default="")
    new_status = models.CharField(max_length=16)
    reason = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.course.code} P{self.meeting_no} {self.student.username}: {self.old_status or 'BARU'} -> {self.new_status}"


class LecturerEvaluation(models.Model):
    """Evaluasi Dosen oleh Mahasiswa (EDOM) tersimpan di database (1 penilaian per mahasiswa per MK)."""

    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="edom_evaluations")
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="edom_evaluations")
    rating = models.PositiveSmallIntegerField(default=5)
    comment = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("student", "course")
        ordering = ["-updated_at"]

    def __str__(self):
        return f"EDOM {self.course.code} ({self.rating}/5)"


class AcademicRequest(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    req_type = models.CharField(max_length=40, default="SURAT_AKTIF")
    course = models.ForeignKey(Course, on_delete=models.SET_NULL, null=True, blank=True, related_name="academic_requests")
    meeting_no = models.PositiveSmallIntegerField(null=True, blank=True)
    subject = models.CharField(max_length=180)
    note = models.TextField(blank=True, default="")
    attachment = models.FileField(upload_to="academic_proofs/", null=True, blank=True)
    status = models.CharField(max_length=24, default="DIPROSES")
    rejection_reason = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    @property
    def attachment_name(self) -> str:
        return self.attachment.name.split("/")[-1] if self.attachment else ""


# ---------------------------------------------------------------------------
# MODUL SIAKAD & ADMINISTRASI KAMPUS (SETARA EDLINK)
# ---------------------------------------------------------------------------
class KRSPlan(models.Model):
    STATUS_CHOICES = [
        ("DRAFT", "Draft"),
        ("DIAJUKAN", "Diajukan ke PA/Admin"),
        ("DISETUJUI", "Disetujui"),
        ("DITOLAK", "Ditolak"),
    ]
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="krs_plans")
    semester = models.ForeignKey(Semester, on_delete=models.CASCADE, related_name="krs_plans")
    courses = models.ManyToManyField(Course, related_name="krs_plans", blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="DRAFT")
    max_credits = models.PositiveSmallIntegerField(default=24)
    advisor_note = models.TextField(blank=True, default="")
    submitted_at = models.DateTimeField(null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="approved_krs_plans"
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("student", "semester")
        ordering = ["-updated_at"]

    @property
    def total_credits(self) -> int:
        return sum(c.credits for c in self.courses.all())

    def detect_schedule_conflicts(self) -> list[str]:
        items = list(self.courses.all())
        conflicts = []
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                a, b = items[i], items[j]
                if a.schedule_day == b.schedule_day:
                    if a.schedule_time < b.end_time and b.schedule_time < a.end_time:
                        conflicts.append(
                            f"Bentrok {a.schedule_day}: {a.code} ({a.time_range}) & {b.code} ({b.time_range})"
                        )
        return conflicts

    def __str__(self):
        return f"KRS {self.student.username} — {self.semester.name} ({self.status})"


def compute_letter_and_point(score: float) -> tuple[str, float]:
    if score >= 85:
        return "A", 4.0
    if score >= 80:
        return "A-", 3.7
    if score >= 75:
        return "B+", 3.3
    if score >= 70:
        return "B", 3.0
    if score >= 65:
        return "B-", 2.7
    if score >= 60:
        return "C+", 2.3
    if score >= 55:
        return "C", 2.0
    if score >= 45:
        return "D", 1.0
    return "E", 0.0


class CourseGrade(models.Model):
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="course_grades")
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="grades")
    tugas_score = models.FloatField(default=0.0)
    uts_score = models.FloatField(default=0.0)
    uas_score = models.FloatField(default=0.0)
    kehadiran_score = models.FloatField(default=100.0)
    final_score = models.FloatField(default=0.0)
    letter_grade = models.CharField(max_length=4, default="E")
    grade_point = models.FloatField(default=0.0)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="graded_courses"
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("student", "course")
        ordering = ["course__semester", "course__code"]

    def save(self, *args, **kwargs):
        self.final_score = round(
            0.25 * float(self.tugas_score)
            + 0.30 * float(self.uts_score)
            + 0.35 * float(self.uas_score)
            + 0.10 * float(self.kehadiran_score),
            2,
        )
        self.letter_grade, self.grade_point = compute_letter_and_point(self.final_score)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.student.username} | {self.course.code}: {self.letter_grade} ({self.final_score})"


class TuitionBill(models.Model):
    STATUS_CHOICES = [
        ("BELUM_LUNAS", "Belum Lunas"),
        ("MENUNGGU_VERIFIKASI", "Menunggu Verifikasi"),
        ("LUNAS", "Lunas"),
    ]
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="tuition_bills")
    semester = models.ForeignKey(Semester, on_delete=models.CASCADE, related_name="tuition_bills")
    title = models.CharField(max_length=160, default="UKT Semester")
    amount = models.PositiveIntegerField(default=3500000)
    virtual_account = models.CharField(max_length=40, default="88010251111070")
    due_date = models.DateField()
    status = models.CharField(max_length=24, choices=STATUS_CHOICES, default="BELUM_LUNAS")
    payment_proof = models.FileField(upload_to="tuition_proofs/", null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="verified_bills"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    @property
    def proof_name(self) -> str:
        return self.payment_proof.name.split("/")[-1] if self.payment_proof else ""

    def __str__(self):
        return f"{self.student.username} — {self.title} ({self.status})"


class ThesisProject(models.Model):
    TYPE_CHOICES = [
        ("SKRIPSI", "Skripsi / Tugas Akhir"),
        ("MAGANG", "Magang Industri"),
        ("KKN", "Kuliah Kerja Nyata (KKN)"),
    ]
    STATUS_CHOICES = [
        ("PENGAJUAN", "Pengajuan Judul"),
        ("BIMBINGAN", "Proses Bimbingan"),
        ("SEMINAR", "Seminar Proposal"),
        ("SIDANG", "Sidang Akhir"),
        ("LULUS", "Lulus / Siap Yudisium"),
    ]
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="thesis_projects")
    project_type = models.CharField(max_length=16, choices=TYPE_CHOICES, default="SKRIPSI")
    title = models.CharField(max_length=240)
    advisor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="advised_projects"
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="BIMBINGAN")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        return f"[{self.project_type}] {self.student.username}: {self.title[:40]}"


class GuidanceLog(models.Model):
    project = models.ForeignKey(ThesisProject, on_delete=models.CASCADE, related_name="guidance_logs")
    meeting_date = models.DateField(default=timezone.localdate)
    topic = models.CharField(max_length=200)
    notes = models.TextField(blank=True, default="")
    advisor_feedback = models.TextField(blank=True, default="")
    is_verified = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-meeting_date", "-created_at"]

    def __str__(self):
        return f"{self.project.student.username} — {self.topic}"


# ---------------------------------------------------------------------------
# MODUL LMS KELAS LENGKAP (RPS/BAP, LIVE MEET, TUGAS, CBT, FORUM, POLL, PROGRESS)
# ---------------------------------------------------------------------------
class CourseSessionPlan(models.Model):
    """RPS, tautan kelas video conference, & Berita Acara Perkuliahan (BAP) per pertemuan 1-16."""

    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="session_plans")
    meeting_no = models.PositiveSmallIntegerField()
    topic = models.CharField(max_length=200)
    rps_objectives = models.TextField(blank=True, default="")
    meeting_url = models.URLField(blank=True, default="")
    bap_summary = models.TextField(blank=True, default="")
    bap_filled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="filled_baps"
    )
    bap_filled_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("course", "meeting_no")
        ordering = ["course", "meeting_no"]

    def __str__(self):
        return f"{self.course.code} P{self.meeting_no}: {self.topic}"


class ClassAssignment(models.Model):
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="assignments")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True, default="")
    due_date = models.DateTimeField()
    max_score = models.PositiveSmallIntegerField(default=100)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["due_date"]

    def __str__(self):
        return f"{self.course.code} — {self.title}"


class AssignmentSubmission(models.Model):
    assignment = models.ForeignKey(ClassAssignment, on_delete=models.CASCADE, related_name="submissions")
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="assignment_submissions")
    answer_text = models.TextField(blank=True, default="")
    attachment = models.FileField(upload_to="assignment_submissions/", null=True, blank=True)
    score = models.FloatField(null=True, blank=True)
    rubric_scores = models.JSONField(default=dict, blank=True)
    feedback = models.TextField(blank=True, default="")
    graded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="graded_submissions"
    )
    submitted_at = models.DateTimeField(auto_now=True)
    graded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = ("assignment", "student")
        ordering = ["-submitted_at"]

    @property
    def attachment_name(self) -> str:
        return self.attachment.name.split("/")[-1] if self.attachment else ""

    def __str__(self):
        return f"{self.student.username} -> {self.assignment.title}"


class Quiz(models.Model):
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="quizzes")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True, default="")
    duration_minutes = models.PositiveSmallIntegerField(default=20)
    shuffle_questions = models.BooleanField(default=True)
    max_attempts = models.PositiveSmallIntegerField(default=1)
    start_at = models.DateTimeField(null=True, blank=True)
    end_at = models.DateTimeField(null=True, blank=True)
    is_published = models.BooleanField(default=True)
    due_date = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    @property
    def total_points(self) -> int:
        return sum(q.points for q in self.questions.all())

    def __str__(self):
        return f"CBT {self.course.code}: {self.title}"


class QuizQuestion(models.Model):
    TYPE_CHOICES = [
        ("PG", "Pilihan Ganda"),
        ("ESAI", "Esai"),
    ]
    quiz = models.ForeignKey(Quiz, on_delete=models.CASCADE, related_name="questions")
    q_type = models.CharField(max_length=8, choices=TYPE_CHOICES, default="PG")
    prompt = models.TextField()
    image = models.FileField(upload_to="cbt_images/", null=True, blank=True)
    option_a = models.CharField(max_length=255, blank=True, default="")
    option_b = models.CharField(max_length=255, blank=True, default="")
    option_c = models.CharField(max_length=255, blank=True, default="")
    option_d = models.CharField(max_length=255, blank=True, default="")
    correct_option = models.CharField(max_length=2, blank=True, default="A")
    points = models.PositiveSmallIntegerField(default=10)
    order = models.PositiveSmallIntegerField(default=1)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return f"Q{self.order} ({self.q_type}): {self.prompt[:40]}"


class QuizAttempt(models.Model):
    quiz = models.ForeignKey(Quiz, on_delete=models.CASCADE, related_name="attempts")
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="quiz_attempts")
    started_at = models.DateTimeField(auto_now_add=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    score = models.FloatField(default=0.0)
    max_score = models.FloatField(default=0.0)
    answers_json = models.JSONField(default=dict, blank=True)
    essay_scores_json = models.JSONField(default=dict, blank=True)
    tab_switch_count = models.PositiveSmallIntegerField(default=0)
    is_graded = models.BooleanField(default=False)

    class Meta:
        ordering = ["-started_at"]

    def __str__(self):
        return f"{self.student.username} | {self.quiz.title} ({self.score}/{self.max_score})"


class ClassroomComment(models.Model):
    post = models.ForeignKey(ClassroomPost, on_delete=models.CASCADE, related_name="comments")
    parent = models.ForeignKey("self", on_delete=models.CASCADE, null=True, blank=True, related_name="replies")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    content = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.author.username} on {self.post.title[:30]}"


class ClassroomPoll(models.Model):
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="polls")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    question = models.CharField(max_length=240)
    options_json = models.JSONField(default=list)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def results(self) -> list[dict]:
        total = self.votes.count()
        counts = {idx: 0 for idx in range(len(self.options_json))}
        for v in self.votes.all():
            if v.option_index in counts:
                counts[v.option_index] += 1
        out = []
        for idx, label in enumerate(self.options_json):
            c = counts[idx]
            pct = int(round((c / total) * 100)) if total else 0
            out.append({"index": idx, "label": label, "count": c, "pct": pct})
        return out

    def __str__(self):
        return f"Poll {self.course.code}: {self.question[:40]}"


class PollVote(models.Model):
    poll = models.ForeignKey(ClassroomPoll, on_delete=models.CASCADE, related_name="votes")
    voter = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    option_index = models.PositiveSmallIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("poll", "voter")


class MaterialProgress(models.Model):
    item = models.ForeignKey(VaultItem, on_delete=models.CASCADE, related_name="completions")
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="completed_materials")
    completed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("item", "student")
        ordering = ["-completed_at"]


class CampusFeedPost(models.Model):
    CATEGORY_CHOICES = [
        ("PENGUMUMAN", "Pengumuman Kampus"),
        ("BEASISWA", "Info Beasiswa"),
        ("LOMBA", "Info Lomba"),
        ("MAGANG", "Magang & Karier"),
    ]
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="campus_feed_posts")
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES, default="PENGUMUMAN")
    title = models.CharField(max_length=200)
    body = models.TextField()
    external_url = models.URLField(blank=True, default="")
    likes = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="liked_feed_posts", blank=True)
    is_pinned = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-is_pinned", "-created_at"]

    def __str__(self):
        return f"[{self.category}] {self.title}"


# ---------------------------------------------------------------------------
# MODUL LANJUTAN: DOKUMEN PDF RESMI BER-QR & KOMUNITAS UKM/HIMPUNAN
# ---------------------------------------------------------------------------
def generate_doc_token():
    return secrets.token_hex(8).upper()


class IssuedDocument(models.Model):
    DOC_TYPES = [
        ("KHS", "Kartu Hasil Studi (KHS)"),
        ("TRANSKRIP", "Transkrip Nilai Akademik"),
        ("KARTU_UJIAN", "Kartu Ujian (UTS/UAS)"),
        ("SURAT_AKTIF", "Surat Keterangan Mahasiswa Aktif"),
        ("SKPI", "Surat Keterangan Pendamping Ijazah (SKPI)"),
    ]
    verify_code = models.CharField(max_length=32, unique=True, default=generate_doc_token)
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="issued_documents")
    semester = models.ForeignKey(Semester, on_delete=models.SET_NULL, null=True, blank=True)
    doc_type = models.CharField(max_length=24, choices=DOC_TYPES, default="KHS")
    title = models.CharField(max_length=200)
    snapshot_summary = models.TextField(blank=True, default="")
    issued_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="signed_documents"
    )
    issued_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-issued_at"]

    def __str__(self):
        return f"{self.verify_code} | {self.doc_type} — {self.student.username}"


class CampusCommunity(models.Model):
    CATEGORY_CHOICES = [
        ("UKM", "Unit Kegiatan Mahasiswa"),
        ("HIMPUNAN", "Himpunan Mahasiswa Prodi"),
        ("BEM", "BEM / Organisasi Kampus"),
        ("STUDI", "Klub Belajar & Riset"),
    ]
    name = models.CharField(max_length=140, unique=True)
    category = models.CharField(max_length=16, choices=CATEGORY_CHOICES, default="UKM")
    description = models.TextField(blank=True, default="")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="created_communities")
    members = models.ManyToManyField(settings.AUTH_USER_MODEL, related_name="communities", blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"[{self.category}] {self.name}"


class CommunityPost(models.Model):
    community = models.ForeignKey(CampusCommunity, on_delete=models.CASCADE, related_name="posts")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    title = models.CharField(max_length=180)
    content = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.community.name}: {self.title[:40]}"


# ---------------------------------------------------------------------------
# MODUL ENTERPRISE GRATIS: OBE (CPL/CPMK), MBKM, SKPI, E-LIBRARY & SYSTEM AUDIT
# ---------------------------------------------------------------------------
class CPLOutcome(models.Model):
    code = models.CharField(max_length=16, unique=True)
    description = models.TextField()
    study_program = models.ForeignKey(StudyProgram, on_delete=models.SET_NULL, null=True, blank=True, related_name="cpls")

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} — {self.description[:40]}"


class CourseCPMK(models.Model):
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="cpmks")
    cpl = models.ForeignKey(CPLOutcome, on_delete=models.CASCADE, related_name="cpmks")
    code = models.CharField(max_length=24)
    description = models.TextField()
    weight_pct = models.PositiveSmallIntegerField(default=100)

    class Meta:
        ordering = ["course__code", "code"]

    def __str__(self):
        return f"{self.course.code} {self.code} -> {self.cpl.code}"


class MBKMApplication(models.Model):
    PROGRAM_CHOICES = [
        ("PERTUKARAN", "Pertukaran Pelajar"),
        ("STUDI_INDEPENDEN", "Studi Independen Bersertifikat"),
        ("MAGANG_MBKM", "Magang MBKM"),
        ("MENGAJAR", "Kampus Mengajar"),
    ]
    STATUS_CHOICES = [
        ("DIAJUKAN", "Diajukan"),
        ("DISETUJUI", "Disetujui & Dikonversi"),
        ("DITOLAK", "Ditolak"),
    ]
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="mbkm_applications")
    semester = models.ForeignKey(Semester, on_delete=models.CASCADE, related_name="mbkm_applications")
    program_type = models.CharField(max_length=24, choices=PROGRAM_CHOICES, default="STUDI_INDEPENDEN")
    partner_org = models.CharField(max_length=160)
    title = models.CharField(max_length=200)
    target_course = models.ForeignKey(Course, on_delete=models.SET_NULL, null=True, blank=True, related_name="mbkm_conversions")
    converted_credits = models.PositiveSmallIntegerField(default=3)
    converted_score = models.FloatField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="DIAJUKAN")
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="reviewed_mbkm")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"[MBKM] {self.student.username}: {self.title[:40]} ({self.status})"


class SKPIActivity(models.Model):
    CATEGORY_CHOICES = [
        ("LOMBA", "Prestasi & Lomba"),
        ("SEMINAR", "Seminar & Workshop"),
        ("ORGANISASI", "Organisasi & Kepanitiaan"),
        ("SERTIFIKASI", "Sertifikasi Kompetensi"),
    ]
    STATUS_CHOICES = [
        ("MENUNGGU", "Menunggu Verifikasi"),
        ("TERVERIFIKASI", "Terverifikasi"),
        ("DITOLAK", "Ditolak"),
    ]
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="skpi_activities")
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES, default="SEMINAR")
    title = models.CharField(max_length=200)
    organizer = models.CharField(max_length=160, blank=True, default="")
    points = models.PositiveSmallIntegerField(default=20)
    certificate = models.FileField(upload_to="skpi_certificates/", null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="MENUNGGU")
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="verified_skpi")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"[SKPI] {self.student.username}: {self.title[:40]} ({self.points} pts)"


class LibraryBook(models.Model):
    isbn = models.CharField(max_length=32, unique=True)
    title = models.CharField(max_length=200)
    author = models.CharField(max_length=160)
    category = models.CharField(max_length=80, default="Informatika")
    total_copies = models.PositiveSmallIntegerField(default=3)
    available_copies = models.PositiveSmallIntegerField(default=3)
    ebook_url = models.URLField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["title"]

    def __str__(self):
        return f"{self.title} ({self.available_copies}/{self.total_copies})"


class LibraryLoan(models.Model):
    STATUS_CHOICES = [
        ("DIPINJAM", "Dipinjam"),
        ("DIKEMBALIKAN", "Dikembalikan"),
    ]
    book = models.ForeignKey(LibraryBook, on_delete=models.CASCADE, related_name="loans")
    borrower = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="library_loans")
    borrowed_at = models.DateTimeField(auto_now_add=True)
    due_date = models.DateField()
    returned_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="DIPINJAM")

    class Meta:
        ordering = ["-borrowed_at"]

    def __str__(self):
        return f"{self.borrower.username} -> {self.book.title} ({self.status})"


class SystemAuditLog(models.Model):
    """Jejak audit sistem menyeluruh untuk seluruh aksi penting Admin, Dosen & Keamanan."""

    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="system_audit_logs")
    action = models.CharField(max_length=80)
    target_type = models.CharField(max_length=60, blank=True, default="")
    target_repr = models.CharField(max_length=200, blank=True, default="")
    detail = models.TextField(blank=True, default="")
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"[{self.action}] {self.actor} -> {self.target_repr}"
