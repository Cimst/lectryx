import calendar
import csv
import hashlib
import os
from datetime import datetime, time, timedelta, timezone as dt_timezone
from functools import wraps
from urllib.parse import urlparse

import bleach
import markdown as md
import requests
from allauth.socialaccount.models import SocialToken
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, get_user_model, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.password_validation import validate_password
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.validators import validate_ipv46_address
from django.db import transaction
from django.db.models import Avg, Count, Q
from django.http import FileResponse, Http404, HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from lms.models import (
    AcademicRequest,
    AssignmentSubmission,
    Attendance,
    AttendanceAuditLog,
    AttendanceSession,
    CampusFeedPost,
    ChatMessage,
    ClassAssignment,
    ClassroomPoll,
    ClassroomPost,
    Course,
    CourseSessionPlan,
    Flashcard,
    GuidanceLog,
    KRSPlan,
    LecturerEvaluation,
    MaterialProgress,
    Notification,
    PollVote,
    Quiz,
    Semester,
    StudentProfile,
    StudyTeam,
    Task,
    TeamSubtask,
    TuitionBill,
    VaultItem,
)
from lms.seed import ensure_demo_users_and_data

User = get_user_model()

ALLOWED_HTML_TAGS = [
    "p", "br", "strong", "em", "code", "pre", "blockquote",
    "ul", "ol", "li", "h1", "h2", "h3", "h4", "hr",
    "table", "thead", "tbody", "tr", "th", "td", "a",
]
ALLOWED_HTML_ATTRS = {"a": ["href", "title", "target", "rel"]}
DAYS_SHORT = ["Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min"]
MONTH_NAMES_ID = {
    1: "Januari", 2: "Februari", 3: "Maret", 4: "April",
    5: "Mei", 6: "Juni", 7: "Juli", 8: "Agustus",
    9: "September", 10: "Oktober", 11: "November", 12: "Desember",
}


def get_user_role(user) -> str:
    if not user or not user.is_authenticated:
        return "GUEST"
    if user.is_staff or user.is_superuser:
        return "ADMIN"
    prof = StudentProfile.objects.filter(user=user).first()
    if prof and prof.role in ("DOSEN", "WALI"):
        return prof.role
    return "MAHASISWA"


def staff_required(view_func):
    @wraps(view_func)
    @login_required(login_url="/auth/login/admin/")
    def _wrapped(request, *args, **kwargs):
        if get_user_role(request.user) != "ADMIN":
            return HttpResponseForbidden("Akses ditolak: fitur ini khusus peran Admin.")
        return view_func(request, *args, **kwargs)
    return _wrapped


def dosen_required(view_func):
    @wraps(view_func)
    @login_required(login_url="/auth/login/dosen/")
    def _wrapped(request, *args, **kwargs):
        if get_user_role(request.user) != "DOSEN":
            return HttpResponseForbidden("Akses ditolak: hanya Dosen yang dapat membuka sesi & menampilkan QR absensi.")
        return view_func(request, *args, **kwargs)
    return _wrapped


def mahasiswa_required(view_func):
    @wraps(view_func)
    @login_required
    def _wrapped(request, *args, **kwargs):
        if get_user_role(request.user) != "MAHASISWA":
            return HttpResponseForbidden("Akses ditolak: pemindaian presensi QR hanya untuk peran Mahasiswa.")
        return view_func(request, *args, **kwargs)
    return _wrapped


def render_safe_markdown(text: str) -> str:
    if not text:
        return ""
    html = md.markdown(text, extensions=["fenced_code", "tables", "nl2br"])
    return bleach.clean(html, tags=ALLOWED_HTML_TAGS, attributes=ALLOWED_HTML_ATTRS, strip=True)


def is_safe_http_url(url: str) -> bool:
    if not url:
        return True
    parsed = urlparse(url.strip())
    return parsed.scheme.lower() in ("http", "https") and bool(parsed.netloc)


def get_selected_semester(request):
    sem_id = request.GET.get("semester_id")
    if sem_id and sem_id.isdigit():
        sem = Semester.objects.filter(id=int(sem_id)).first()
        if sem:
            return sem
    return Semester.objects.filter(is_archived=False).first() or Semester.objects.first()


ALLOWED_PROOF_EXTS = {".pdf", ".jpg", ".jpeg", ".png", ".webp"}
MAX_PROOF_BYTES = 5 * 1024 * 1024  # 5 MB
ALLOWED_VAULT_EXTS = {
    ".pdf", ".ppt", ".pptx", ".doc", ".docx", ".xls", ".xlsx",
    ".txt", ".md", ".zip", ".jpg", ".jpeg", ".png", ".webp",
}
MAX_VAULT_BYTES = 15 * 1024 * 1024  # 15 MB
QR_SCAN_RATE_LIMIT = 15  # maks percobaan scan per menit per user
LOGIN_RATE_LIMIT = 10  # maks gagal login per menit per IP + akun


def get_client_ip(request) -> str | None:
    if getattr(settings, "TRUST_PROXY_HEADERS", False):
        xff = (request.META.get("HTTP_X_FORWARDED_FOR") or "").strip()
        raw = xff.split(",")[0].strip() if xff else (request.META.get("REMOTE_ADDR") or "").strip()
    else:
        raw = (request.META.get("REMOTE_ADDR") or "").strip()
    if not raw:
        return None
    try:
        validate_ipv46_address(raw)
        return raw
    except ValidationError:
        return None


def role_home_url(user) -> str:
    role = get_user_role(user)
    if role == "ADMIN":
        return "panel_admin"
    if role == "DOSEN":
        return "dosen_qr"
    if role == "WALI":
        return "wali_portal"
    return "dashboard"


def user_can_access_course(user, course) -> bool:
    role = get_user_role(user)
    if role == "ADMIN":
        return True
    if role == "DOSEN":
        return course.lecturer_id == user.id
    return course.students.filter(id=user.id).exists()


def safe_redirect_url(request, candidate: str | None, fallback: str):
    if candidate and url_has_allowed_host_and_scheme(
        url=candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(candidate)
    return redirect(fallback)


def record_attendance_change(student, course, meeting_no: int, new_status: str, actor, via: str, reason: str = "", extra_defaults: dict | None = None):
    existing = Attendance.objects.filter(student=student, course=course, meeting_no=meeting_no).first()
    old_status = existing.status if existing else ""
    defaults = {"status": new_status, "checked_in_via": via}
    if extra_defaults:
        defaults.update(extra_defaults)
    att, created = Attendance.objects.update_or_create(
        student=student,
        course=course,
        meeting_no=meeting_no,
        defaults=defaults,
    )
    if created or old_status != new_status or reason:
        AttendanceAuditLog.objects.create(
            attendance=att,
            student=student,
            course=course,
            meeting_no=meeting_no,
            changed_by=actor,
            old_status=old_status,
            new_status=new_status,
            reason=(reason or "")[:255],
        )
    return att, created


def compute_device_fingerprint(request, device_fp: str = "") -> tuple[str | None, str, str]:
    ip = get_client_ip(request)
    ua = (request.META.get("HTTP_USER_AGENT") or "").strip()[:255]
    fp = (device_fp or "").strip()[:64]
    raw_sig = f"{ip or ''}|{ua}|{fp}"
    digest = hashlib.sha256(raw_sig.encode("utf-8")).hexdigest() if raw_sig.strip("|") else ""
    return ip, ua, digest


def maybe_create_uas_alert(student, course) -> dict:
    summary = course.attendance_summary_for(student)
    if summary["alert_uas"]:
        Notification.objects.get_or_create(
            user=student,
            category="ATTENDANCE_ALERT",
            title=f"Peringatan Batas UAS (<75%): {course.name}",
            defaults={
                "message": f"Kehadiran {course.name} saat ini {summary['ratio']}% ({summary['hadir']} Hadir dari {summary['total']} pertemuan). Perhatikan syarat minimal 75% UAS."
            },
        )
    return summary


def csv_safe(value) -> str:
    text = "" if value is None else str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + text
    return text


def get_student_courses(user, semester):
    if not semester:
        return []
    role = get_user_role(user)
    if role == "ADMIN":
        qs = semester.courses.all()
    elif role == "DOSEN":
        qs = semester.courses.filter(lecturer=user)
    else:
        qs = semester.courses.filter(students=user)
    return sorted(qs, key=lambda c: (c.day_num, c.schedule_time))


def parse_dt_input(raw: str):
    raw = (raw or "").strip()
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(raw[:16], fmt)
            if fmt == "%Y-%m-%d":
                dt = dt.replace(hour=23, minute=59)
            return timezone.make_aware(dt, timezone.get_current_timezone())
        except ValueError:
            continue
    return timezone.now() + timedelta(days=2)


# ---------------------------------------------------------------------------
# PUBLIC & AUTH (W01–W02 + RBAC Admin vs Mahasiswa)
# ---------------------------------------------------------------------------
def landing(request):
    if request.user.is_authenticated:
        return redirect(role_home_url(request.user))
    return render(request, "auth/landing.html")


ROLE_LOGIN_INFO = {
    "ADMIN": ("Admin", "/auth/login/admin/"),
    "DOSEN": ("Dosen", "/auth/login/dosen/"),
    "MAHASISWA": ("Mahasiswa", "/auth/login/"),
    "WALI": ("Orang Tua / Wali", "/auth/login/wali/"),
}


def _handle_role_login(request, expected_role: str, template_name: str, default_redirect: str):
    if request.user.is_authenticated:
        return redirect(role_home_url(request.user))
    if request.method == "POST":
        ident = (request.POST.get("email") or "").strip().lower()
        password = request.POST.get("password") or ""
        ip = get_client_ip(request) or "unknown"
        rl_key = f"login_fail:{expected_role}:{hashlib.sha256(f'{ip}|{ident}'.encode('utf-8')).hexdigest()[:32]}"
        if cache.get(rl_key, 0) >= LOGIN_RATE_LIMIT:
            messages.error(request, "Terlalu banyak percobaan login gagal. Tunggu 1 menit lalu coba lagi.")
            return render(request, template_name, status=429)

        user_obj = User.objects.filter(Q(email__iexact=ident) | Q(username__iexact=ident)).first()
        user = authenticate(request, username=user_obj.username, password=password) if user_obj else None
        if user:
            actual_role = get_user_role(user)
            if actual_role != expected_role:
                actual_label, actual_url = ROLE_LOGIN_INFO[actual_role]
                expected_label, _ = ROLE_LOGIN_INFO[expected_role]
                messages.error(
                    request,
                    f"Halaman ini khusus login {expected_label}. Akun Anda terdaftar sebagai {actual_label} — silakan masuk melalui {actual_url}",
                )
                return render(request, template_name, status=403)
            cache.delete(rl_key)
            prof = StudentProfile.objects.filter(user=user).first()
            if prof and prof.totp_enabled and prof.totp_secret:
                request.session["pending_2fa_user_id"] = user.id
                request.session["pending_2fa_next"] = request.POST.get("next") or request.GET.get("next") or ""
                return redirect("verify_2fa_login")
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            next_url = request.POST.get("next") or request.GET.get("next")
            return safe_redirect_url(request, next_url, default_redirect)

        cache.set(rl_key, cache.get(rl_key, 0) + 1, timeout=60)
        messages.error(request, "Email/username atau kata sandi tidak sesuai.")
    return render(request, template_name)


def login_view(request):
    """Portal login khusus Mahasiswa."""
    return _handle_role_login(request, "MAHASISWA", "auth/login.html", "dashboard")


def dosen_login_view(request):
    """Portal login terpisah khusus Dosen (menampilkan QR absensi 10 detik)."""
    return _handle_role_login(request, "DOSEN", "auth/login_dosen.html", "dosen_qr")


def admin_login_view(request):
    """Portal login terpisah khusus Admin (membuat kelas & memasukkan mahasiswa ke kelas)."""
    return _handle_role_login(request, "ADMIN", "auth/login_admin.html", "panel_admin")


def privacy_view(request):
    return render(request, "legal/privacy.html")


def terms_view(request):
    return render(request, "legal/terms.html")


def forgot_password_view(request):
    """Halaman pemulihan kata sandi ramah pemula."""
    submitted_email = ""
    if request.method == "POST":
        submitted_email = (request.POST.get("email") or "").strip().lower()
        if not submitted_email:
            messages.error(request, "Masukkan alamat email kampus Anda terlebih dahulu.")
        else:
            messages.success(
                request,
                f"Permintaan reset kata sandi untuk {submitted_email} telah dicatat. Jika email belum terhubung ke layanan kirim otomatis, hubungi Admin Prodi untuk pemulihan cepat.",
            )
    return render(request, "auth/forgot_password.html", {"submitted_email": submitted_email})


def register_view(request):
    if request.user.is_authenticated:
        return redirect(role_home_url(request.user))
    if request.method == "POST":
        name = (request.POST.get("name") or "").strip()
        email = (request.POST.get("email") or "").strip().lower()
        nim = (request.POST.get("nim") or "").strip()
        prodi = (request.POST.get("program_study") or "Informatika").strip()
        password = request.POST.get("password") or ""

        if len(name) < 2 or "@" not in email or len(password) < 6:
            messages.error(request, "Lengkapi nama, email kampus valid, dan kata sandi minimal 6 karakter.")
            return render(request, "auth/register.html", status=400)
        try:
            validate_password(password)
        except ValidationError as exc:
            messages.error(request, " ".join(exc.messages))
            return render(request, "auth/register.html", status=400)
        if User.objects.filter(Q(email__iexact=email) | Q(username__iexact=email)).exists():
            messages.error(request, "Email sudah terdaftar. Silakan masuk.")
            return render(request, "auth/register.html", status=409)

        parts = name.split(" ", 1)
        user = User.objects.create_user(
            username=email,
            email=email,
            password=password,
            first_name=parts[0],
            last_name=parts[1] if len(parts) > 1 else "",
            is_staff=False,
        )
        StudentProfile.objects.create(user=user, role="MAHASISWA", nim=nim, program_study=prodi)
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        messages.success(request, f"Selamat datang di Lectryx, {name}! Admin akan memasukkan Anda ke kelas yang sesuai.")
        return redirect("dashboard")
    return render(request, "auth/register.html")


@require_POST
def demo_student_login(request):
    if not getattr(settings, "DEMO_LOGIN_ENABLED", False):
        return HttpResponseForbidden("Login demo dinonaktifkan pada mode produksi.")
    _, zaki = ensure_demo_users_and_data()
    login(request, zaki, backend="django.contrib.auth.backends.ModelBackend")
    messages.success(request, "Masuk sebagai Mahasiswa: Muhammad Zaki Mubarok (Semester Ganjil 2026).")
    next_url = request.POST.get("next") or request.GET.get("next")
    return safe_redirect_url(request, next_url, "dashboard")


@require_POST
def demo_admin_login(request):
    if not getattr(settings, "DEMO_LOGIN_ENABLED", False):
        return HttpResponseForbidden("Login demo dinonaktifkan pada mode produksi.")
    admin_user, _ = ensure_demo_users_and_data()
    login(request, admin_user, backend="django.contrib.auth.backends.ModelBackend")
    messages.success(request, "Masuk sebagai Admin Lectryx (Panel Admin & Kelola Kelas).")
    next_url = request.POST.get("next") or request.GET.get("next")
    return safe_redirect_url(request, next_url, "panel_admin")


@require_POST
def logout_view(request):
    logout(request)
    messages.info(request, "Anda telah keluar dari Lectryx.")
    return redirect("landing")


# ---------------------------------------------------------------------------
# W04 — BERANDA UTAMA (DASHBOARD)
# ---------------------------------------------------------------------------
@login_required
def dashboard(request):
    semesters = Semester.objects.all()
    semester = get_selected_semester(request)
    courses = get_student_courses(request.user, semester)

    course_cards = []
    risky_courses = []
    for c in courses:
        s = c.attendance_summary_for(request.user)
        course_cards.append({"course": c, "summary": s})
        if s["alert_uas"]:
            risky_courses.append({"course": c, "summary": s})

    attended_cards = [x for x in course_cards if x["summary"]["total"] > 0]
    avg_att = int(round(sum(x["summary"]["ratio"] for x in attended_cards) / len(attended_cards))) if attended_cards else 0
    has_attendance = bool(attended_cards)
    all_tasks = list(Task.objects.filter(student=request.user).select_related("course"))
    pending_tasks = [t for t in all_tasks if t.status != "DONE"]
    urgent_tasks = [t for t in pending_tasks if t.days_left <= 2]

    # Workload 7 hari
    today = timezone.localdate()
    workload_7d = []
    for offset in range(7):
        day = today + timedelta(days=offset)
        cnt = sum(1 for t in pending_tasks if timezone.localtime(t.due_date).date() == day)
        workload_7d.append({"label": DAYS_SHORT[day.weekday()], "date_str": day.strftime("%d %b"), "count": cnt})
    max_cnt = max((w["count"] for w in workload_7d), default=0)
    busiest = "Stabil"
    for w in workload_7d:
        w["height_px"] = 24 if max_cnt == 0 else max(24, int(round((w["count"] / max_cnt) * 116)))
        w["is_peak"] = max_cnt > 0 and w["count"] == max_cnt
        if w["is_peak"] and busiest == "Stabil":
            busiest = f"{w['label']} ({w['count']} tugas)"

    total_materials = VaultItem.objects.filter(course__in=courses).count() if courses else 0
    teams = list(StudyTeam.objects.filter(members=request.user))
    team_done = sum(tm.done_count for tm in teams)
    team_total = sum(tm.subtasks.count() for tm in teams)
    team_progress = int(round(sum(tm.progress_pct for tm in teams) / len(teams))) if teams else 0

    return render(
        request,
        "dashboard/index.html",
        {
            "semesters": semesters,
            "semester": semester,
            "course_cards": course_cards,
            "active_card": course_cards[0] if course_cards else None,
            "risky_courses": risky_courses,
            "upcoming_tasks": pending_tasks[:3],
            "workload_7d": workload_7d,
            "busiest_day": busiest,
            "teams": teams,
            "kpi": {
                "avg_attendance": avg_att,
                "has_attendance": has_attendance,
                "pending_tasks": len(pending_tasks),
                "urgent_tasks": len(urgent_tasks),
                "total_materials": total_materials,
                "team_progress": team_progress,
                "team_done": team_done,
                "team_total": team_total,
            },
        },
    )


# ---------------------------------------------------------------------------
# W05 — JADWAL & PRESENSI (GUARD 75% — Makalah Bab 2.3.3)
# ---------------------------------------------------------------------------
@login_required
def campus_schedule(request):
    semesters = Semester.objects.all()
    semester = get_selected_semester(request)
    courses = get_student_courses(request.user, semester)

    schedule_by_day = {day: [] for day in ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu"]}
    for c in courses:
        schedule_by_day.setdefault(c.schedule_day, []).append({"course": c, "summary": c.attendance_summary_for(request.user)})

    sel_id = request.GET.get("course_id")
    selected_course = next((c for c in courses if str(c.id) == str(sel_id)), courses[0] if courses else None)
    selected_summary = selected_course.attendance_summary_for(request.user) if selected_course else None
    attendance_rows = []
    if selected_course:
        amap = {a.meeting_no: a for a in Attendance.objects.filter(student=request.user, course=selected_course)}
        attendance_rows = [
            {
                "meeting_no": m,
                "status": amap[m].status if m in amap else "",
                "via": amap[m].checked_in_via if m in amap else "",
            }
            for m in range(1, 17)
        ]

    return render(
        request,
        "campus/index.html",
        {
            "semesters": semesters,
            "semester": semester,
            "courses": courses,
            "schedule_by_day": schedule_by_day,
            "selected_course": selected_course,
            "selected_summary": selected_summary,
            "attendance_rows": attendance_rows,
            "attendance_options": ["HADIR", "IZIN", "SAKIT", "ALPHA"],
        },
    )


@staff_required
@require_POST
def check_in_attendance(request, course_id):
    """Hanya Admin (is_staff=True) yang boleh mengubah status absensi secara manual."""
    course = get_object_or_404(Course, id=course_id)
    if course.semester.is_archived:
        return JsonResponse({"error": "Semester sudah diarsipkan (Read-Only)."}, status=403)

    student_id = request.POST.get("student_id")
    target_student = get_object_or_404(User, id=student_id) if student_id else request.user

    try:
        meeting_no = int(request.POST.get("meeting_no", 1))
    except (TypeError, ValueError):
        return JsonResponse({"error": "Nomor pertemuan tidak valid."}, status=400)
    status_val = (request.POST.get("status") or "HADIR").upper()
    if status_val not in {"HADIR", "IZIN", "SAKIT", "ALPHA"} or not (1 <= meeting_no <= 16):
        return JsonResponse({"error": "Data presensi tidak valid."}, status=400)

    record_attendance_change(
        student=target_student,
        course=course,
        meeting_no=meeting_no,
        new_status=status_val,
        actor=request.user,
        via="ADMIN",
        reason=(request.POST.get("reason") or "Perubahan manual via jadwal Admin").strip(),
    )
    summary = maybe_create_uas_alert(target_student, course)
    return JsonResponse({"ok": True, "ratio": summary["ratio_exact"], "alert_uas": summary["alert_uas"], "summary": summary})


# ---------------------------------------------------------------------------
# W06 — DAFTAR SEMUA TUGAS (DEADLINE RADAR + G-CLASSROOM SYNC)
# ---------------------------------------------------------------------------
@login_required
def radar_tasks(request):
    view_mode = request.GET.get("view", "kanban")
    if view_mode not in ("kanban", "timeline", "urgency"):
        view_mode = "kanban"
    source_filter = (request.GET.get("source") or "").upper()
    qs = Task.objects.filter(student=request.user).select_related("course")
    if source_filter in ("GCLASSROOM", "STUDY_MATRIX", "MANUAL"):
        qs = qs.filter(source=source_filter)
    tasks = list(qs)

    return render(
        request,
        "radar/index.html",
        {
            "view_mode": view_mode,
            "source_filter": source_filter,
            "status_options": ["TODO", "IN_PROGRESS", "DONE"],
            "tasks": tasks,
            "kanban": {
                "TODO": [t for t in tasks if t.status == "TODO"],
                "IN_PROGRESS": [t for t in tasks if t.status == "IN_PROGRESS"],
                "DONE": [t for t in tasks if t.status == "DONE"],
            },
            "urgency": {
                "KRITIS": [t for t in tasks if t.urgency_bucket == "KRITIS"],
                "DEKAT": [t for t in tasks if t.urgency_bucket == "DEKAT"],
                "TERJADWAL": [t for t in tasks if t.urgency_bucket == "TERJADWAL"],
                "SELESAI": [t for t in tasks if t.urgency_bucket == "SELESAI"],
            },
        },
    )


@login_required
@require_POST
def create_task(request):
    title = (request.POST.get("title") or "").strip()
    course_id = request.POST.get("course_id")
    source = (request.POST.get("source") or "MANUAL").upper()
    due_date = parse_dt_input(request.POST.get("due_date"))
    revision_log = (request.POST.get("revision_log") or "").strip()

    if len(title) < 2:
        messages.error(request, "Judul tugas minimal 2 karakter.")
        return redirect("radar")

    course = None
    if course_id and str(course_id).isdigit():
        course = Course.objects.filter(id=int(course_id)).first()
        if course and not user_can_access_course(request.user, course):
            return HttpResponseForbidden("Anda tidak terdaftar pada mata kuliah ini.")
        if course and course.semester.is_archived:
            return HttpResponseForbidden("Semester arsip tidak dapat diubah.")

    Task.objects.create(
        student=request.user,
        course=course,
        title=title,
        source=source if source in ("GCLASSROOM", "STUDY_MATRIX", "MANUAL") else "MANUAL",
        due_date=due_date,
        revision_log=revision_log,
    )
    messages.success(request, f'Tugas "{title}" ditambahkan ke Daftar Tugas.')
    return safe_redirect_url(request, request.META.get("HTTP_REFERER"), "radar")


@login_required
@require_POST
def update_task(request, task_id):
    task = get_object_or_404(Task, id=task_id, student=request.user)
    if task.course and task.course.semester.is_archived:
        return JsonResponse({"error": "Semester arsip bersifat Read-Only."}, status=403)

    new_status = (request.POST.get("status") or "").upper()
    append_rev = (request.POST.get("append_revision") or "").strip()
    if new_status in ("TODO", "IN_PROGRESS", "DONE"):
        task.status = new_status
        if task.subtask:
            task.subtask.is_done = new_status == "DONE"
            task.subtask.save()
    if append_rev:
        stamp = timezone.localtime().strftime("%d/%m %H:%M")
        entry = f"[{stamp}] {append_rev}"
        task.revision_log = f"{task.revision_log}\n{entry}".strip() if task.revision_log else entry
    task.save()
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse({"ok": True, "status": task.status})
    return safe_redirect_url(request, request.META.get("HTTP_REFERER"), "radar")


@login_required
@require_POST
def delete_task(request, task_id):
    task = get_object_or_404(Task, id=task_id, student=request.user)
    if task.course and task.course.semester.is_archived:
        return HttpResponseForbidden("Semester arsip bersifat Read-Only.")
    title = task.title
    task.delete()
    messages.success(request, f'Tugas "{title}" telah dihapus.')
    return safe_redirect_url(request, request.META.get("HTTP_REFERER"), "radar")


def _parse_gclassroom_due(due_date_obj, due_time_obj, fallback_dt):
    if not isinstance(due_date_obj, dict) or not {"year", "month", "day"}.issubset(due_date_obj.keys()):
        return fallback_dt
    try:
        h = int((due_time_obj or {}).get("hours", 16))  # default ~23:59 WIB
        m = int((due_time_obj or {}).get("minutes", 59))
        dt_utc = datetime(int(due_date_obj["year"]), int(due_date_obj["month"]), int(due_date_obj["day"]), h, m, tzinfo=dt_timezone.utc)
        return timezone.localtime(dt_utc)
    except (TypeError, ValueError):
        return fallback_dt


@login_required
@require_POST
def sync_google_classroom(request):
    semester = get_selected_semester(request)
    if semester and semester.is_archived:
        return HttpResponseForbidden("Semester arsip tidak dapat disinkronkan.")
    courses = get_student_courses(request.user, semester)
    c1 = courses[0] if courses else None
    now = timezone.now()
    created_cnt = 0

    # 1. Jika user punya token OAuth Google (django-allauth), tarik dari Google Classroom REST API sungguhan
    social_token = SocialToken.objects.filter(account__user=request.user, account__provider="google").exclude(token="").first()
    if social_token:
        headers = {"Authorization": f"Bearer {social_token.token}"}
        try:
            r_courses = requests.get(
                "https://classroom.googleapis.com/v1/courses",
                params={"courseStates": "ACTIVE", "pageSize": 10},
                headers=headers,
                timeout=8,
            )
            if r_courses.status_code == 401:
                messages.error(request, "Sesi Google OAuth sudah kedaluwarsa. Silakan login ulang dengan akun Google.")
                return redirect("radar")
            r_courses.raise_for_status()
            gc_courses = r_courses.json().get("courses", [])

            completed_cnt = 0
            for gc in gc_courses[:10]:
                gc_id = str(gc.get("id") or "")
                gc_name = (gc.get("name") or "").strip()
                if not gc_id:
                    continue
                matched_course = next(
                    (c for c in courses if c.name.lower() in gc_name.lower() or c.code.lower() in gc_name.lower()),
                    c1,
                )
                # Tarik status pengumpulan semua tugas di kelas ini dalam 1 request (wildcard "-")
                submission_states = {}
                r_sub = requests.get(
                    f"https://classroom.googleapis.com/v1/courses/{gc_id}/courseWork/-/studentSubmissions",
                    params={"userId": "me", "pageSize": 100},
                    headers=headers,
                    timeout=8,
                )
                if r_sub.status_code == 200:
                    for sub in r_sub.json().get("studentSubmissions", []):
                        sub_cw_id = str(sub.get("courseWorkId") or "")
                        if sub_cw_id:
                            submission_states[sub_cw_id] = str(sub.get("state") or "")

                r_cw = requests.get(
                    f"https://classroom.googleapis.com/v1/courses/{gc_id}/courseWork",
                    params={"courseWorkStates": "PUBLISHED", "pageSize": 20},
                    headers=headers,
                    timeout=8,
                )
                if r_cw.status_code != 200:
                    continue
                for cw in r_cw.json().get("courseWork", []):
                    cw_id = str(cw.get("id") or "")
                    cw_title = (cw.get("title") or "").strip()
                    if not cw_id or not cw_title:
                        continue
                    due_dt = _parse_gclassroom_due(cw.get("dueDate"), cw.get("dueTime"), now + timedelta(days=3))
                    sub_state = submission_states.get(cw_id, "")
                    is_turned_in = sub_state in ("TURNED_IN", "RETURNED")

                    ext_id = f"gcr-{gc_id}-{cw_id}"
                    existing = Task.objects.filter(student=request.user, external_id=ext_id).first()
                    if existing:
                        existing.course = matched_course
                        existing.title = cw_title[:200]
                        existing.due_date = due_dt
                        existing.revision_log = f"[Google Classroom] {gc_name or 'Kelas Google'}"
                        if is_turned_in and existing.status != "DONE":
                            existing.status = "DONE"
                            completed_cnt += 1
                        existing.save()
                    else:
                        Task.objects.create(
                            student=request.user,
                            external_id=ext_id,
                            course=matched_course,
                            title=cw_title[:200],
                            source="GCLASSROOM",
                            status="DONE" if is_turned_in else "TODO",
                            due_date=due_dt,
                            revision_log=f"[Google Classroom] {gc_name or 'Kelas Google'}",
                        )
                        created_cnt += 1
                        if is_turned_in:
                            completed_cnt += 1

            if created_cnt or completed_cnt:
                parts = []
                if created_cnt:
                    parts.append(f"{created_cnt} tugas baru ditarik")
                if completed_cnt:
                    parts.append(f"{completed_cnt} tugas sudah dikumpulkan di Classroom dan ditandai Selesai")
                summary_msg = ", ".join(parts) + "."
                Notification.objects.create(
                    user=request.user,
                    category="DEADLINE_H1",
                    title="Sinkronisasi Google Classroom Selesai",
                    message=summary_msg,
                )
                messages.success(request, f"Google Classroom tersinkron: {summary_msg}")
            else:
                messages.info(request, "Semua tugas Google Classroom sudah sesuai dan terbaru.")
            return redirect("radar")
        except requests.RequestException:
            messages.error(request, "Gagal menghubungi Google Classroom. Pastikan koneksi internet aktif dan coba lagi.")
            return redirect("radar")

    # 2. Fallback lokal gratis saat belum terhubung ke Google OAuth
    for ext_id, title, days in [
        (f"gcr-dj-{request.user.id}-1", "Makalah Analisis Studi Kasus", 1),
        (f"gcr-dj-{request.user.id}-2", "Ringkasan Materi Pertemuan 8", 2),
    ]:
        _, created = Task.objects.get_or_create(
            student=request.user,
            external_id=ext_id,
            defaults={
                "course": c1,
                "title": title,
                "source": "GCLASSROOM",
                "status": "TODO",
                "due_date": now + timedelta(days=days),
                "revision_log": "[Mode Demo Lokal] Hubungkan Google OAuth untuk sinkronisasi live.",
            },
        )
        if created:
            created_cnt += 1
    if created_cnt:
        Notification.objects.create(
            user=request.user,
            category="DEADLINE_H1",
            title="Sinkronisasi Google Classroom Selesai",
            message=f"{created_cnt} tugas baru ditarik ke Daftar Tugas (termasuk tenggat H-1).",
        )
        messages.success(request, f"Berhasil menarik {created_cnt} tugas (mode demo lokal).")
    else:
        messages.info(request, "Semua tugas Google Classroom sudah tersinkronisasi.")
    return redirect("radar")


# ---------------------------------------------------------------------------
# W07 & W09 — FOLDER MATERI (KNOWLEDGE VAULT) & PERSIAPAN UJIAN
# ---------------------------------------------------------------------------
@login_required
def vault_view(request, course_id=None):
    semester = get_selected_semester(request)
    courses = get_student_courses(request.user, semester)
    selected_course = next((c for c in courses if c.id == course_id), courses[0] if courses else None)
    meeting_no = request.GET.get("meeting_no")
    tag_filter = (request.GET.get("tag") or "").strip()

    items = []
    if selected_course:
        qs = VaultItem.objects.filter(course=selected_course)
        if meeting_no and meeting_no.isdigit():
            qs = qs.filter(meeting_no=int(meeting_no))
        items = list(qs)
        if tag_filter:
            items = [i for i in items if any(t.lower() == tag_filter.lower() for t in i.tag_list)]

    completed_ids = set(
        MaterialProgress.objects.filter(student=request.user, item__in=items).values_list("item_id", flat=True)
    ) if items else set()
    total_course_items = VaultItem.objects.filter(course=selected_course).count() if selected_course else 0
    done_course_items = (
        MaterialProgress.objects.filter(student=request.user, item__course=selected_course).count()
        if selected_course
        else 0
    )
    completion_pct = int(round((done_course_items / total_course_items) * 100)) if total_course_items else 0

    rendered_items = [
        {
            "item": i,
            "html": render_safe_markdown(i.markdown_content) if i.item_type == "MARKDOWN" else "",
            "is_completed": i.id in completed_ids,
        }
        for i in items
    ]
    return render(
        request,
        "vault/index.html",
        {
            "semester": semester,
            "courses": courses,
            "selected_course": selected_course,
            "meeting_no": int(meeting_no) if meeting_no and meeting_no.isdigit() else None,
            "tag_filter": tag_filter,
            "rendered_items": rendered_items,
            "meetings_range": range(1, 17),
            "completion_pct": completion_pct,
            "done_course_items": done_course_items,
            "total_course_items": total_course_items,
        },
    )


@login_required
@require_POST
def create_vault_item(request):
    course = get_object_or_404(Course.objects.select_related("semester"), id=request.POST.get("course_id"))
    if not user_can_access_course(request.user, course):
        return HttpResponseForbidden("Akses ditolak: Anda tidak terdaftar/mengampu mata kuliah ini.")
    if course.semester.is_archived:
        return HttpResponseForbidden("Semester arsip bersifat Read-Only.")

    item_type = (request.POST.get("item_type") or "MARKDOWN").upper()
    if item_type not in {"FILE", "MARKDOWN", "LINK"}:
        item_type = "MARKDOWN"
    title = (request.POST.get("title") or "").strip()
    try:
        meeting_no = max(1, min(16, int(request.POST.get("meeting_no") or 1)))
    except (TypeError, ValueError):
        meeting_no = 1
    tags = (request.POST.get("tags") or "").strip()
    ext_url = (request.POST.get("external_url") or "").strip()
    md_content = request.POST.get("markdown_content") or ""
    upload = request.FILES.get("file")

    if ext_url and not is_safe_http_url(ext_url):
        messages.error(request, "URL eksternal wajib memakai http:// atau https://.")
        return redirect("vault_course", course_id=course.id)

    if item_type == "FILE":
        if not upload:
            messages.error(request, "Pilih berkas yang ingin diunggah.")
            return redirect("vault_course", course_id=course.id)
        ext = os.path.splitext(upload.name)[1].lower()
        if ext not in ALLOWED_VAULT_EXTS:
            messages.error(request, "Format berkas tidak diizinkan (gunakan PDF, PPT/PPTX, DOC/DOCX, XLS/XLSX, TXT, MD, ZIP, atau gambar).")
            return redirect("vault_course", course_id=course.id)
        if upload.size > MAX_VAULT_BYTES:
            messages.error(request, "Ukuran berkas materi maksimal 15 MB.")
            return redirect("vault_course", course_id=course.id)

    VaultItem.objects.create(
        course=course,
        uploaded_by=request.user,
        meeting_no=meeting_no,
        title=title or (upload.name if upload else "Materi Kuliah"),
        item_type=item_type,
        file=upload if item_type == "FILE" else None,
        external_url=ext_url if item_type == "LINK" else "",
        markdown_content=md_content if item_type == "MARKDOWN" else "",
        tags=tags,
    )
    messages.success(request, "Materi berhasil disimpan ke Folder Materi.")
    return redirect("vault_course", course_id=course.id)


@login_required
def download_vault_file(request, item_id):
    """Unduh berkas materi Folder Vault (hanya anggota kelas, dosen pengampu, atau Admin)."""
    item = get_object_or_404(VaultItem.objects.select_related("course"), id=item_id)
    if not user_can_access_course(request.user, item.course):
        return HttpResponseForbidden("Akses ditolak: Anda tidak berhak mengakses berkas materi kelas ini.")
    if not item.file:
        raise Http404("Berkas materi tidak ditemukan.")
    if get_user_role(request.user) == "MAHASISWA":
        MaterialProgress.objects.get_or_create(item=item, student=request.user)
    try:
        return FileResponse(item.file.open("rb"), as_attachment=True, filename=item.file_name)
    except FileNotFoundError:
        raise Http404("Berkas materi tidak ditemukan di server.")


@login_required
@require_POST
def delete_vault_item(request, item_id):
    item = get_object_or_404(VaultItem.objects.select_related("course", "course__semester"), id=item_id)
    role = get_user_role(request.user)
    is_owner = item.uploaded_by_id == request.user.id
    is_lecturer = role == "DOSEN" and item.course.lecturer_id == request.user.id
    if not (is_owner or role == "ADMIN" or is_lecturer):
        return HttpResponseForbidden("Akses ditolak: Anda tidak berhak menghapus materi ini.")
    if item.course.semester.is_archived:
        return HttpResponseForbidden("Semester arsip bersifat Read-Only.")
    course_id = item.course_id
    title = item.title
    if item.file:
        item.file.delete(save=False)
    item.delete()
    messages.success(request, f'Materi "{title}" telah dihapus.')
    return redirect("vault_course", course_id=course_id)


@login_required
def exam_prep(request):
    semester = get_selected_semester(request)
    courses = get_student_courses(request.user, semester)
    tag_filter = (request.GET.get("tag") or "#UTS").strip()
    mode = request.GET.get("mode", "materi")
    course_id = request.GET.get("course_id")

    qs = VaultItem.objects.filter(course__in=courses) if courses else VaultItem.objects.none()
    if course_id and course_id.isdigit():
        qs = qs.filter(course_id=int(course_id))
    items = [i for i in qs if any(t.upper() == tag_filter.upper() for t in i.tag_list)]
    rendered_items = [{"item": i, "html": render_safe_markdown(i.markdown_content) if i.item_type == "MARKDOWN" else ""} for i in items]
    flashcards = Flashcard.objects.filter(user=request.user).select_related("course")

    return render(
        request,
        "vault/exam_prep.html",
        {
            "semester": semester,
            "courses": courses,
            "selected_course_id": int(course_id) if course_id and course_id.isdigit() else None,
            "tag_filter": tag_filter,
            "mode": mode,
            "rendered_items": rendered_items,
            "flashcards": flashcards,
        },
    )


# ---------------------------------------------------------------------------
# W08 — KERJA KELOMPOK (STUDY MATRIX + AUTO-SYNC RADAR)
# ---------------------------------------------------------------------------
@login_required
def teams_list(request):
    semester = get_selected_semester(request)
    courses = get_student_courses(request.user, semester)
    teams = StudyTeam.objects.filter(members=request.user).select_related("course")
    return render(request, "matrix/index.html", {"semester": semester, "courses": courses, "teams": teams})


@login_required
@require_POST
def create_team(request):
    semester = get_selected_semester(request)
    if not semester or semester.is_archived:
        return HttpResponseForbidden("Semester tidak aktif atau sudah diarsipkan.")
    name = (request.POST.get("name") or "").strip()
    docs_url = (request.POST.get("docs_url") or "").strip()
    github_url = (request.POST.get("github_url") or "").strip()
    if not is_safe_http_url(docs_url) or not is_safe_http_url(github_url):
        messages.error(request, "Tautan Google Docs / GitHub wajib memakai http:// atau https://.")
        return redirect("teams")
    course_id = request.POST.get("course_id")
    course = Course.objects.filter(id=int(course_id)).first() if course_id and course_id.isdigit() else None

    team = StudyTeam.objects.create(
        semester=semester,
        course=course,
        name=name,
        description=(request.POST.get("description") or "").strip(),
        docs_url=docs_url,
        github_url=github_url,
        created_by=request.user,
    )
    team.members.add(request.user)
    messages.success(request, f'Ruang kerja kelompok "{team.name}" dibuat.')
    return redirect("team_detail", team_id=team.id)


@login_required
def team_detail(request, team_id):
    team = get_object_or_404(StudyTeam, id=team_id)
    if not request.user.is_staff and not team.members.filter(id=request.user.id).exists():
        return HttpResponseForbidden("Anda bukan anggota ruang kerja kelompok ini.")
    return render(request, "matrix/detail.html", {"semester": team.semester, "team": team})


@login_required
@require_POST
def invite_team_member(request, team_id):
    team = get_object_or_404(StudyTeam, id=team_id)
    if not team.members.filter(id=request.user.id).exists():
        return HttpResponseForbidden("Akses ditolak.")
    email = (request.POST.get("email") or "").strip().lower()
    target = User.objects.filter(Q(email__iexact=email) | Q(username__iexact=email)).first()
    if not target:
        messages.error(request, "Email mahasiswa belum terdaftar di Lectryx.")
    else:
        team.members.add(target)
        messages.success(request, f"{target.get_full_name() or target.username} ditambahkan ke tim.")
    return redirect("team_detail", team_id=team.id)


@login_required
@require_POST
def create_subtask(request, team_id):
    team = get_object_or_404(StudyTeam, id=team_id)
    if team.semester.is_archived:
        return HttpResponseForbidden("Semester arsip tidak dapat diubah.")
    if not team.members.filter(id=request.user.id).exists():
        return HttpResponseForbidden("Akses ditolak.")

    title = (request.POST.get("title") or "").strip()
    pic = get_object_or_404(User, id=request.POST.get("pic_user_id"))
    due_date = parse_dt_input(request.POST.get("due_date"))
    weight = max(1, min(10, int(request.POST.get("weight") or 1)))

    sub = TeamSubtask.objects.create(team=team, title=title, pic=pic, due_date=due_date, weight=weight)
    Task.objects.create(
        student=pic,
        course=team.course,
        title=f"[{team.name}] {sub.title}",
        source="STUDY_MATRIX",
        status="TODO",
        due_date=due_date,
        subtask=sub,
    )
    Notification.objects.create(
        user=pic,
        category="TEAM_SYNC",
        title=f"Sub-tugas Baru: {sub.title}",
        message=f"Anda ditugaskan sebagai PIC di tim {team.name}.",
    )
    messages.success(request, f'Sub-tugas "{sub.title}" otomatis disinkronkan ke Daftar Tugas PIC.')
    return redirect("team_detail", team_id=team.id)


@login_required
@require_POST
def toggle_subtask(request, team_id, subtask_id):
    team = get_object_or_404(StudyTeam, id=team_id)
    if team.semester.is_archived:
        return HttpResponseForbidden("Semester arsip tidak dapat diubah.")
    if not team.members.filter(id=request.user.id).exists():
        return HttpResponseForbidden("Akses ditolak.")
    sub = get_object_or_404(TeamSubtask, id=subtask_id, team=team)
    sub.is_done = not sub.is_done
    sub.save()
    Task.objects.filter(subtask=sub).update(status="DONE" if sub.is_done else "TODO")
    return redirect("team_detail", team_id=team.id)


# ---------------------------------------------------------------------------
# GLOBAL SEARCH (Ctrl+K), NOTIFIKASI & ARSIP SEMESTER
# ---------------------------------------------------------------------------
@login_required
def api_search(request):
    q = (request.GET.get("q") or "").strip()
    courses = list(Course.objects.filter(Q(code__icontains=q) | Q(name__icontains=q) | Q(lecturer_name__icontains=q))[:8]) if q else []
    vault_items = list(VaultItem.objects.filter(Q(title__icontains=q) | Q(file__icontains=q) | Q(markdown_content__icontains=q) | Q(tags__icontains=q)).select_related("course")[:10]) if q else []
    tasks = list(Task.objects.filter(student=request.user).filter(Q(title__icontains=q) | Q(revision_log__icontains=q))[:8]) if q else []
    teams = list(StudyTeam.objects.filter(members=request.user, name__icontains=q)[:6]) if q else []

    if request.headers.get("HX-Request"):
        return render(request, "partials/search_results.html", {"query": q, "courses": courses, "vault_items": vault_items, "tasks": tasks, "teams": teams})
    return JsonResponse(
        {
            "ok": True,
            "data": {
                "courses": [{"id": c.id, "code": c.code, "name": c.name} for c in courses],
                "vault_items": [{"id": v.id, "title": v.title, "file_name": v.file_name, "tags": v.tag_list} for v in vault_items],
                "tasks": [{"id": t.id, "title": t.title, "status": t.status} for t in tasks],
                "teams": [{"id": tm.id, "name": tm.name} for tm in teams],
            },
        }
    )


@login_required
def notifications_view(request):
    items = Notification.objects.filter(user=request.user)[:50]
    return render(request, "dashboard/notifications.html", {"notifications": items})


@login_required
@require_POST
def mark_notification_read(request, notif_id):
    notif = get_object_or_404(Notification, id=notif_id, user=request.user)
    if not notif.is_read:
        notif.is_read = True
        notif.save(update_fields=["is_read"])
    return safe_redirect_url(request, request.META.get("HTTP_REFERER"), "notifications")


@login_required
@require_POST
def mark_all_notifications_read(request):
    Notification.objects.filter(user=request.user, is_read=False).update(is_read=True)
    messages.success(request, "Semua notifikasi ditandai sudah dibaca.")
    return redirect("notifications")


@login_required
def archive_view(request):
    semesters = Semester.objects.all()
    active_semester = Semester.objects.filter(is_archived=False).first()
    archived_semesters = Semester.objects.filter(is_archived=True)
    return render(request, "campus/archive.html", {"semesters": semesters, "active_semester": active_semester, "archived_semesters": archived_semesters})


@staff_required
@require_POST
def archive_semester(request, semester_id):
    sem = get_object_or_404(Semester, id=semester_id)
    sem.is_archived = True
    sem.is_active = False
    sem.save()
    messages.success(request, f"Semester {sem.name} berhasil diarsipkan menjadi mode Read-Only.")
    return redirect("archive")


# ---------------------------------------------------------------------------
# MENU LENGKAP FIGMA: AKADEMIK, RUANG KELAS, KALENDER, OBROLAN, BANTUAN & PANEL ADMIN
# ---------------------------------------------------------------------------
@login_required
def akademik_view(request):
    semester = get_selected_semester(request)
    courses = get_student_courses(request.user, semester)
    course_rows = [{"course": c, "summary": c.attendance_summary_for(request.user)} for c in courses]
    requests_list = AcademicRequest.objects.filter(user=request.user).select_related("course")
    student_profile = StudentProfile.objects.filter(user=request.user).first()
    edom_existing = {e.course_id: e for e in LecturerEvaluation.objects.filter(student=request.user, course__in=courses)}
    edom_rows = [
        {
            "course": c,
            "rating": edom_existing[c.id].rating if c.id in edom_existing else 5,
            "comment": edom_existing[c.id].comment if c.id in edom_existing else "",
            "saved": c.id in edom_existing,
        }
        for c in courses
    ]
    from lms.models import CourseGrade, KRSPlan

    grades = list(CourseGrade.objects.filter(student=request.user).select_related("course"))
    passed_credits = sum(g.course.credits for g in grades if g.grade_point > 0)
    if passed_credits > 0:
        ipk_value = round(sum(float(g.grade_point) * g.course.credits for g in grades) / passed_credits, 2)
    else:
        ipk_value = 0.0
    credits_pct = min(100, round((passed_credits / 144) * 100)) if passed_credits else 0
    krs_plan = KRSPlan.objects.filter(student=request.user, semester=semester).first() if semester else None
    krs_status_label = krs_plan.get_status_display() if krs_plan else "Belum Diajukan"

    return render(
        request,
        "extras/akademik.html",
        {
            "semester": semester,
            "course_rows": course_rows,
            "total_sks": sum(c.credits for c in courses),
            "active_tab": request.GET.get("tab", ""),
            "requests_list": requests_list,
            "student_profile": student_profile,
            "meetings_range": range(1, 17),
            "edom_rows": edom_rows,
            "ipk_value": ipk_value,
            "passed_credits": passed_credits,
            "credits_pct": credits_pct,
            "krs_status_label": krs_status_label,
        },
    )


@mahasiswa_required
@require_POST
def submit_edom(request):
    """Simpan evaluasi EDOM mahasiswa ke database (anonim di rekap Admin)."""
    semester = get_selected_semester(request)
    if semester and semester.is_archived:
        return HttpResponseForbidden("Semester arsip bersifat Read-Only.")
    enrolled = list(Course.objects.filter(students=request.user, semester__is_archived=False))
    saved_cnt = 0
    for c in enrolled:
        raw_rating = request.POST.get(f"rating_{c.id}")
        if raw_rating is None:
            continue
        try:
            rating = int(raw_rating)
        except (TypeError, ValueError):
            continue
        if not (1 <= rating <= 5):
            continue
        comment = (request.POST.get(f"comment_{c.id}") or "").strip()[:500]
        LecturerEvaluation.objects.update_or_create(
            student=request.user,
            course=c,
            defaults={"rating": rating, "comment": comment},
        )
        saved_cnt += 1
    if saved_cnt:
        messages.success(request, f"Evaluasi EDOM untuk {saved_cnt} mata kuliah berhasil disimpan secara anonim.")
    else:
        messages.info(request, "Tidak ada data evaluasi EDOM yang dikirim.")
    return redirect("/akademik/?tab=edom")


@login_required
@require_POST
def submit_academic_request(request):
    subject = (request.POST.get("subject") or "").strip()
    if len(subject) < 3:
        messages.error(request, "Perihal pengajuan minimal 3 karakter.")
        return redirect("/akademik/?tab=surat")

    req_type = (request.POST.get("req_type") or "SURAT_AKTIF").strip().upper()
    if req_type not in {"SURAT_AKTIF", "IZIN", "SAKIT", "IZIN_SAKIT", "LAINNYA"}:
        req_type = "SURAT_AKTIF"

    course = None
    meeting_no = None
    cid = (request.POST.get("course_id") or "").strip()
    if cid.isdigit():
        if get_user_role(request.user) == "ADMIN":
            course = Course.objects.filter(id=int(cid)).first()
        else:
            course = Course.objects.filter(id=int(cid), students=request.user).first()
        if not course:
            messages.error(request, "Mata kuliah yang dipilih tidak ditemukan atau Anda tidak terdaftar.")
            return redirect("/akademik/?tab=surat")

    raw_meeting = (request.POST.get("meeting_no") or "").strip()
    if raw_meeting.isdigit():
        m_val = int(raw_meeting)
        if 1 <= m_val <= 16:
            meeting_no = m_val

    attachment = request.FILES.get("attachment")
    if attachment:
        ext = os.path.splitext(attachment.name)[1].lower()
        if ext not in ALLOWED_PROOF_EXTS:
            messages.error(request, "Format lampiran harus PDF, JPG, JPEG, PNG, atau WEBP.")
            return redirect("/akademik/?tab=surat")
        if attachment.size > MAX_PROOF_BYTES:
            messages.error(request, "Ukuran lampiran maksimal 5 MB.")
            return redirect("/akademik/?tab=surat")

    AcademicRequest.objects.create(
        user=request.user,
        req_type=req_type,
        course=course,
        meeting_no=meeting_no,
        subject=subject,
        note=(request.POST.get("note") or "").strip(),
        attachment=attachment,
    )
    messages.success(request, f'Pengajuan "{subject}" berhasil dikirim.')
    return redirect("/akademik/?tab=surat")


@login_required
def download_academic_attachment(request, req_id):
    """Unduh lampiran bukti izin/sakit (hanya pemilik pengajuan atau Admin)."""
    req = get_object_or_404(AcademicRequest, id=req_id)
    if req.user_id != request.user.id and get_user_role(request.user) != "ADMIN":
        return HttpResponseForbidden("Akses ditolak: Anda tidak berhak mengunduh lampiran ini.")
    if not req.attachment:
        raise Http404("Lampiran tidak ditemukan.")
    try:
        return FileResponse(req.attachment.open("rb"), as_attachment=True, filename=req.attachment_name)
    except FileNotFoundError:
        raise Http404("File lampiran tidak ditemukan di server.")


@login_required
def ruang_kelas(request, course_id=None):
    semester = get_selected_semester(request)
    courses = get_student_courses(request.user, semester)
    selected = next((c for c in courses if c.id == course_id), courses[0] if courses else None)
    tab = request.GET.get("tab", "stream")
    posts = (
        ClassroomPost.objects.filter(course=selected)
        .select_related("author")
        .prefetch_related("comments__author", "comments__replies__author")
        if selected
        else []
    )
    class_tasks = Task.objects.filter(student=request.user, course=selected) if selected else []
    session_plans = list(CourseSessionPlan.objects.filter(course=selected)) if selected else []
    assignments = list(ClassAssignment.objects.filter(course=selected)) if selected else []
    my_subs = (
        {s.assignment_id: s for s in AssignmentSubmission.objects.filter(student=request.user, assignment__in=assignments)}
        if assignments
        else {}
    )
    assignment_cards = [{"assignment": a, "submission": my_subs.get(a.id)} for a in assignments]
    quizzes = list(Quiz.objects.filter(course=selected, is_published=True)) if selected else []
    polls = list(ClassroomPoll.objects.filter(course=selected).prefetch_related("votes")) if selected else []
    my_votes = (
        {v.poll_id: v.option_index for v in PollVote.objects.filter(voter=request.user, poll__in=polls)}
        if polls
        else {}
    )
    poll_cards = [{"poll": p, "results": p.results(), "my_vote": my_votes.get(p.id)} for p in polls]
    return render(
        request,
        "extras/kelas.html",
        {
            "semester": semester,
            "courses": courses,
            "selected_course": selected,
            "posts": posts,
            "class_tasks": class_tasks,
            "session_plans": session_plans,
            "assignment_cards": assignment_cards,
            "quizzes": quizzes,
            "poll_cards": poll_cards,
            "tab": tab,
        },
    )


@login_required
@require_POST
def create_class_post(request, course_id):
    course = get_object_or_404(Course.objects.select_related("semester"), id=course_id)
    if not user_can_access_course(request.user, course):
        return HttpResponseForbidden("Akses ditolak: Anda tidak terdaftar/mengampu mata kuliah ini.")
    if course.semester.is_archived:
        return HttpResponseForbidden("Semester arsip bersifat Read-Only.")
    title = (request.POST.get("title") or "").strip()
    content = (request.POST.get("content") or "").strip()
    if title and content:
        ClassroomPost.objects.create(course=course, author=request.user, title=title, content=content)
        messages.success(request, "Kiriman dibagikan ke forum kelas.")
    return redirect("ruang_kelas_detail", course_id=course.id)


@login_required
def kalender_view(request):
    today = timezone.localdate()
    try:
        year = int(request.GET.get("year") or today.year)
        if not (1970 <= year <= 2100):
            year = today.year
    except (TypeError, ValueError):
        year = today.year
    try:
        month = int(request.GET.get("month") or today.month)
        if not (1 <= month <= 12):
            month = today.month
    except (TypeError, ValueError):
        month = today.month
    semester = get_selected_semester(request)
    courses = get_student_courses(request.user, semester)
    tasks = list(Task.objects.filter(student=request.user))

    cal = calendar.Calendar(firstweekday=0)
    weeks = []
    for week in cal.monthdatescalendar(year, month):
        row = []
        for d in week:
            day_courses = [c for c in courses if c.day_num == d.weekday() + 1] if d.month == month else []
            day_tasks = [t for t in tasks if timezone.localtime(t.due_date).date() == d]
            row.append({"date": d, "in_month": d.month == month, "is_today": d == today, "courses": day_courses, "tasks": day_tasks})
        weeks.append(row)

    prev_month, prev_year = (12, year - 1) if month == 1 else (month - 1, year)
    next_month, next_year = (1, year + 1) if month == 12 else (month + 1, year)
    return render(
        request,
        "extras/kalender.html",
        {
            "weeks": weeks,
            "month_label": f"{MONTH_NAMES_ID[month]} {year}",
            "prev_year": prev_year,
            "prev_month": prev_month,
            "next_year": next_year,
            "next_month": next_month,
        },
    )


def user_can_access_chat_channel(user, channel_key: str) -> bool:
    if channel_key.startswith("course:") and channel_key.split(":", 1)[1].isdigit():
        course = Course.objects.filter(id=int(channel_key.split(":", 1)[1])).first()
        return bool(course and user_can_access_course(user, course))
    if channel_key.startswith("pa:") and channel_key.split(":", 1)[1].isdigit():
        stu_id = int(channel_key.split(":", 1)[1])
        return user.id == stu_id or get_user_role(user) in ("DOSEN", "ADMIN")
    if channel_key == "dosen:pa":
        return True
    return False


def get_chat_messages_for_channel(user, channel_key: str):
    if channel_key.startswith("course:"):
        return list(
            ChatMessage.objects.filter(channel_key=channel_key)
            .exclude(deleted_for=user)
            .select_related("user")
        )
    if channel_key.startswith("pa:") and channel_key.split(":", 1)[1].isdigit():
        stu_id = int(channel_key.split(":", 1)[1])
        return list(
            ChatMessage.objects.filter(
                Q(channel_key=channel_key) | Q(channel_key="dosen:pa", user_id=stu_id)
            )
            .exclude(deleted_for=user)
            .select_related("user")
        )
    return list(
        ChatMessage.objects.filter(user=user, channel_key=channel_key)
        .exclude(deleted_for=user)
        .select_related("user")
    )


@login_required
def obrolan_view(request):
    semester = get_selected_semester(request)
    courses = get_student_courses(request.user, semester)
    role = get_user_role(request.user)
    channels = []

    if role == "MAHASISWA":
        channels.append({
            "key": f"pa:{request.user.id}",
            "title": "Dosen Pembimbing Akademik",
            "subtitle": "Konsultasi 2 arah KRS, Absen & Studi",
            "badge": "Dosen PA",
        })
    elif role in ("DOSEN", "ADMIN"):
        # Kumpulkan mahasiswa yang pernah chat PA + mahasiswa di kelas yang diampu
        pa_keys = ChatMessage.objects.filter(channel_key__startswith="pa:").values_list("channel_key", flat=True).distinct()
        pa_student_ids = {int(k.split(":", 1)[1]) for k in pa_keys if k.split(":", 1)[1].isdigit()}
        course_student_ids = set(
            User.objects.filter(enrolled_courses__in=courses, is_staff=False)
            .exclude(profile__role__in=["DOSEN", "WALI"])
            .values_list("id", flat=True)
        )
        combined_ids = pa_student_ids | course_student_ids
        if not combined_ids:
            combined_ids = set(
                User.objects.filter(is_staff=False)
                .exclude(profile__role__in=["DOSEN", "WALI"])
                .values_list("id", flat=True)[:15]
            )
        pa_students = (
            User.objects.filter(id__in=combined_ids)
            .select_related("profile")
            .order_by("first_name", "username")[:25]
        )
        for stu in pa_students:
            nim_label = getattr(getattr(stu, "profile", None), "nim", "") or stu.username
            channels.append({
                "key": f"pa:{stu.id}",
                "title": f"PA — {stu.get_full_name() or stu.username}",
                "subtitle": f"Konsultasi Mahasiswa ({nim_label})",
                "badge": "PA",
            })

    for c in courses:
        channels.append({"key": f"course:{c.id}", "title": f"Grup {c.code} — {c.name}", "subtitle": c.lecturer.get_full_name() if c.lecturer else c.lecturer_name, "badge": c.code})

    if not channels:
        channels.append({"key": f"pa:{request.user.id}", "title": "Dosen Pembimbing Akademik", "subtitle": "Konsultasi KRS, Absen & Studi", "badge": "Dosen PA"})

    raw_key = request.GET.get("ch") or request.GET.get("channel") or channels[0]["key"]
    if raw_key == "dosen:pa" and role == "MAHASISWA":
        raw_key = f"pa:{request.user.id}"
    active_channel = next((ch for ch in channels if ch["key"] == raw_key), channels[0])
    msgs = get_chat_messages_for_channel(request.user, active_channel["key"])
    return render(request, "extras/obrolan.html", {"channels": channels, "active_channel": active_channel, "chat_messages": msgs})


@login_required
@require_POST
def send_chat(request):
    ch = (request.POST.get("channel_key") or "").strip()
    role = get_user_role(request.user)
    if not ch or (ch == "dosen:pa" and role == "MAHASISWA"):
        ch = f"pa:{request.user.id}"
    body = (request.POST.get("body") or "").strip()
    upload = request.FILES.get("attachment")
    if not user_can_access_chat_channel(request.user, ch):
        return HttpResponseForbidden("Anda tidak memiliki akses ke ruang obrolan ini.")
    if upload:
        ext = os.path.splitext(upload.name)[1].lower()
        if ext not in ALLOWED_VAULT_EXTS or upload.size > MAX_VAULT_BYTES:
            messages.error(request, "Format lampiran chat tidak didukung atau melebihi 15 MB.")
            return redirect(f"/obrolan/?ch={ch}")
    if body or upload:
        role_tag = " [Dosen]" if role == "DOSEN" else (" [Admin]" if role == "ADMIN" else "")
        ChatMessage.objects.create(
            user=request.user,
            channel_key=ch,
            sender_name=f"{request.user.get_full_name() or request.user.username}{role_tag}",
            is_me=True,
            body=body,
            attachment=upload,
        )
    return redirect(f"/obrolan/?ch={ch}")


@login_required
@require_POST
def edit_chat_message(request, msg_id):
    msg = get_object_or_404(ChatMessage, id=msg_id)
    if msg.user_id != request.user.id or msg.is_deleted_for_all:
        return HttpResponseForbidden("Anda hanya dapat mengedit pesan Anda sendiri.")
    new_body = (request.POST.get("body") or "").strip()
    if new_body:
        msg.body = new_body
        msg.is_edited = True
        msg.save(update_fields=["body", "is_edited"])
    return redirect(f"/obrolan/?ch={msg.channel_key}")


@login_required
@require_POST
def delete_chat_for_me(request, msg_id):
    msg = get_object_or_404(ChatMessage, id=msg_id)
    msg.deleted_for.add(request.user)
    return redirect(f"/obrolan/?ch={msg.channel_key}")


@login_required
@require_POST
def delete_chat_for_all(request, msg_id):
    msg = get_object_or_404(ChatMessage, id=msg_id)
    if msg.user_id != request.user.id and not request.user.is_staff:
        return HttpResponseForbidden("Anda hanya dapat menghapus pesan Anda sendiri untuk semua orang.")
    msg.is_deleted_for_all = True
    msg.body = ""
    if msg.attachment:
        msg.attachment.delete(save=False)
        msg.attachment = None
    msg.save(update_fields=["is_deleted_for_all", "body", "attachment"])
    return redirect(f"/obrolan/?ch={msg.channel_key}")


@login_required
@require_POST
def create_flashcard(request):
    front = (request.POST.get("front_text") or "").strip()
    back = (request.POST.get("back_text") or "").strip()
    cid = request.POST.get("course_id")
    course = Course.objects.filter(id=int(cid)).first() if cid and cid.isdigit() else None
    if front and back:
        Flashcard.objects.create(user=request.user, course=course, front_text=front, back_text=back)
    return redirect("/exam-prep/?mode=flashcard")


@login_required
@require_POST
def toggle_flashcard(request, card_id):
    card = get_object_or_404(Flashcard, id=card_id, user=request.user)
    card.mastered = not card.mastered
    card.save()
    return redirect("/exam-prep/?mode=flashcard")


@login_required
def bantuan_view(request):
    profile, _ = StudentProfile.objects.get_or_create(user=request.user)
    return render(request, "extras/bantuan.html", {"profile": profile})


@login_required
@require_POST
def update_profile(request):
    from django.contrib.auth import update_session_auth_hash

    name = (request.POST.get("name") or "").strip()
    if name:
        parts = name.split(" ", 1)
        request.user.first_name = parts[0]
        request.user.last_name = parts[1] if len(parts) > 1 else ""
        request.user.save()
    profile, _ = StudentProfile.objects.get_or_create(user=request.user)
    if "nim" in request.POST:
        profile.nim = (request.POST.get("nim") or "").strip()
    if "program_study" in request.POST:
        profile.program_study = (request.POST.get("program_study") or "").strip()
    profile.save()

    new_password = (request.POST.get("new_password") or "").strip()
    current_password = (request.POST.get("current_password") or "").strip()
    if new_password:
        if len(new_password) < 6:
            messages.error(request, "Kata sandi baru minimal 6 karakter.")
        elif current_password and not request.user.check_password(current_password):
            messages.error(request, "Kata sandi saat ini tidak sesuai.")
        else:
            request.user.set_password(new_password)
            request.user.save()
            update_session_auth_hash(request, request.user)
            messages.success(request, "Profil dan kata sandi berhasil diperbarui.")
            return safe_redirect_url(request, request.META.get("HTTP_REFERER"), "dashboard")

    messages.success(request, "Profil akun berhasil diperbarui.")
    return safe_redirect_url(request, request.META.get("HTTP_REFERER"), "dashboard")


# ---------------------------------------------------------------------------
# PANEL MONITORING ADMIN (Khusus is_staff=True — Tabel 3 & Tabel 8 Makalah)
# ---------------------------------------------------------------------------
@staff_required
def panel_admin(request):
    students = User.objects.filter(is_staff=False).exclude(profile__role__in=["DOSEN", "WALI"]).select_related("profile").order_by("first_name", "username")
    lecturers = User.objects.filter(profile__role="DOSEN").select_related("profile").order_by("first_name", "username")
    all_users = User.objects.select_related("profile").order_by("-is_staff", "profile__role", "first_name", "username")
    courses = Course.objects.select_related("semester", "lecturer").prefetch_related("students")
    requests_list = AcademicRequest.objects.select_related("user", "course")
    semesters = Semester.objects.all()
    active_semester = Semester.objects.filter(is_archived=False).first() or Semester.objects.first()
    active_qr_sessions = AttendanceSession.objects.select_related("course", "opened_by")[:12]
    recent_attendances = Attendance.objects.select_related("student", "course", "qr_session").order_by("-checked_at")[:30]
    suspicious_attendances = Attendance.objects.filter(is_suspicious=True).select_related("student", "course", "qr_session").order_by("-checked_at")[:20]
    audit_logs = AttendanceAuditLog.objects.select_related("student", "course", "changed_by")[:15]
    edom_summaries = (
        LecturerEvaluation.objects.values("course__code", "course__name", "course__lecturer_name")
        .annotate(avg_rating=Avg("rating"), total_votes=Count("id"))
        .order_by("course__code")
    )

    # Rekap monitoring presensi <75% seluruh mahasiswa
    low_attendance_logs = []
    for c in courses:
        for stu in c.students.all():
            s = c.attendance_summary_for(stu)
            if s["alert_uas"]:
                low_attendance_logs.append({"student": stu, "course": c, "summary": s})

    krs_plans = KRSPlan.objects.select_related("student", "semester").prefetch_related("courses")[:20]
    tuition_bills = TuitionBill.objects.select_related("student", "semester")[:20]
    pending_guidance_logs = GuidanceLog.objects.filter(is_verified=False).select_related("project", "project__student")[:15]

    return render(
        request,
        "extras/admin.html",
        {
            "students": students,
            "lecturers": lecturers,
            "all_users": all_users,
            "courses": courses,
            "requests_list": requests_list,
            "semesters": semesters,
            "active_semester": active_semester,
            "day_choices": [d[0] for d in Course.DAY_CHOICES],
            "low_attendance_logs": low_attendance_logs,
            "active_qr_sessions": active_qr_sessions,
            "recent_attendances": recent_attendances,
            "suspicious_attendances": suspicious_attendances,
            "audit_logs": audit_logs,
            "edom_summaries": edom_summaries,
            "attendance_statuses": ["HADIR", "IZIN", "SAKIT", "ALPHA"],
            "krs_plans": krs_plans,
            "tuition_bills": tuition_bills,
            "pending_guidance_logs": pending_guidance_logs,
        },
    )


def _parse_time_input(raw: str, fallback: time) -> time:
    raw = (raw or "").strip()
    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            return datetime.strptime(raw[:8], fmt).time()
        except ValueError:
            continue
    return fallback


@staff_required
@require_POST
def admin_create_course(request):
    """Admin membuat kelas baru dan menugaskan dosen pengampu."""
    semester_id = (request.POST.get("semester_id") or "").strip()
    if semester_id.isdigit():
        semester = get_object_or_404(Semester, id=int(semester_id))
    else:
        semester = Semester.objects.filter(is_archived=False).first()
        if not semester:
            semester = Semester.objects.create(name="Ganjil 2026", is_active=True, is_archived=False)

    if semester.is_archived:
        return HttpResponseForbidden("Tidak dapat menambah kelas pada semester yang sudah diarsipkan.")

    code = (request.POST.get("code") or "").strip().upper()[:20]
    name = (request.POST.get("name") or "").strip()[:120]
    room = (request.POST.get("room") or "Ruang Kelas").strip()[:40]
    schedule_day = (request.POST.get("schedule_day") or "Senin").strip()
    valid_days = {d[0] for d in Course.DAY_CHOICES}
    if schedule_day not in valid_days:
        schedule_day = "Senin"
    try:
        credits = max(1, min(6, int(request.POST.get("credits") or 3)))
    except (TypeError, ValueError):
        credits = 3

    schedule_time = _parse_time_input(request.POST.get("schedule_time") or "", time(8, 0))
    end_time = _parse_time_input(request.POST.get("end_time") or "", time(10, 30))

    if not code or not name:
        messages.error(request, "Kode mata kuliah dan nama kelas wajib diisi.")
        return redirect("panel_admin")
    if Course.objects.filter(code__iexact=code).exists():
        messages.error(request, f"Kode kelas {code} sudah terdaftar. Gunakan kode lain.")
        return redirect("panel_admin")

    # Validasi anti-bentrok ruangan pada semester, hari, dan jam yang tumpang-tindih
    room_clean = room or "Ruang Kelas"
    room_clash = Course.objects.filter(
        semester=semester,
        schedule_day=schedule_day,
        room__iexact=room_clean,
        schedule_time__lt=end_time,
        end_time__gt=schedule_time,
    ).first()
    if room_clash:
        messages.error(
            request,
            f"Bentrok ruangan: {room_clean} sudah dipakai oleh {room_clash.code} ({room_clash.name}) pada {schedule_day} {room_clash.time_range}.",
        )
        return redirect("panel_admin")

    lecturer = None
    lecturer_name = (request.POST.get("lecturer_name") or "").strip()[:100]
    lecturer_id = (request.POST.get("lecturer_id") or "").strip()
    if lecturer_id.isdigit():
        lecturer = User.objects.filter(id=int(lecturer_id), profile__role="DOSEN").first()
        if lecturer and not lecturer_name:
            lecturer_name = lecturer.get_full_name() or lecturer.username

    course = Course.objects.create(
        semester=semester,
        code=code,
        name=name,
        credits=credits,
        room=room or "Ruang Kelas",
        lecturer=lecturer,
        lecturer_name=lecturer_name or "Dosen Pengampu",
        schedule_day=schedule_day,
        schedule_time=schedule_time,
        end_time=end_time,
    )

    # Opsional: langsung masukkan mahasiswa yang dipilih saat pembuatan kelas
    student_ids = [int(sid) for sid in request.POST.getlist("student_ids") if sid.isdigit()]
    if student_ids:
        eligible = User.objects.filter(id__in=student_ids, is_staff=False).exclude(profile__role__in=["DOSEN", "WALI"])
        course.students.add(*eligible)

    from lms.enterprise_views import log_system_action
    log_system_action(request, "COURSE_CREATE", "Course", f"{course.code} - {course.name}", f"Ruang {course.room}, {course.schedule_day} {course.time_range}")
    messages.success(request, f"Kelas {course.code} — {course.name} berhasil dibuat ({course.students.count()} mahasiswa terdaftar).")
    return redirect("panel_admin")


@staff_required
@require_POST
def admin_manage_course_students(request, course_id):
    """Admin memasukkan atau mengeluarkan mahasiswa pada kelas yang sesuai."""
    course = get_object_or_404(Course.objects.select_related("semester"), id=course_id)
    if course.semester.is_archived:
        return HttpResponseForbidden("Semester arsip bersifat Read-Only.")

    action = (request.POST.get("action") or "add").strip().lower()
    raw_ids = request.POST.getlist("student_ids")
    single_id = (request.POST.get("student_id") or "").strip()
    if single_id:
        raw_ids.append(single_id)
    student_ids = [int(sid) for sid in raw_ids if sid.isdigit()]

    if not student_ids:
        messages.error(request, "Pilih minimal satu mahasiswa terlebih dahulu.")
        return redirect("panel_admin")

    eligible = list(User.objects.filter(id__in=student_ids, is_staff=False).exclude(profile__role__in=["DOSEN", "WALI"]))
    if not eligible:
        messages.error(request, "Akun yang dipilih bukan mahasiswa yang valid.")
        return redirect("panel_admin")

    if action == "remove":
        course.students.remove(*eligible)
        messages.info(request, f"{len(eligible)} mahasiswa dikeluarkan dari kelas {course.code} — {course.name}.")
    else:
        course.students.add(*eligible)
        messages.success(request, f"{len(eligible)} mahasiswa berhasil dimasukkan ke kelas {course.code} — {course.name}.")
    return redirect("panel_admin")


@staff_required
@require_POST
def admin_edit_course(request, course_id):
    """Admin mengubah jadwal, ruang, SKS, nama, atau dosen pengampu kelas."""
    course = get_object_or_404(Course.objects.select_related("semester"), id=course_id)
    if course.semester.is_archived:
        return HttpResponseForbidden("Semester arsip tidak dapat diubah.")

    code = (request.POST.get("code") or course.code).strip().upper()[:20]
    name = (request.POST.get("name") or course.name).strip()[:120]
    room = (request.POST.get("room") or course.room or "Ruang Kelas").strip()[:40]
    schedule_day = (request.POST.get("schedule_day") or course.schedule_day).strip()
    valid_days = {d[0] for d in Course.DAY_CHOICES}
    if schedule_day not in valid_days:
        schedule_day = course.schedule_day
    try:
        credits = max(1, min(6, int(request.POST.get("credits") or course.credits)))
    except (TypeError, ValueError):
        credits = course.credits

    schedule_time = _parse_time_input(request.POST.get("schedule_time") or "", course.schedule_time)
    end_time = _parse_time_input(request.POST.get("end_time") or "", course.end_time)

    if Course.objects.filter(code__iexact=code).exclude(id=course.id).exists():
        messages.error(request, f"Kode kelas {code} sudah dipakai kelas lain.")
        return redirect("/panel-admin/#kelola-kelas")

    room_clash = (
        Course.objects.filter(
            semester=course.semester,
            schedule_day=schedule_day,
            room__iexact=room,
            schedule_time__lt=end_time,
            end_time__gt=schedule_time,
        )
        .exclude(id=course.id)
        .first()
    )
    if room_clash:
        messages.error(
            request,
            f"Bentrok ruangan: {room} sudah dipakai {room_clash.code} ({room_clash.name}) pada {schedule_day} {room_clash.time_range}.",
        )
        return redirect("/panel-admin/#kelola-kelas")

    lecturer_id = (request.POST.get("lecturer_id") or "").strip()
    if lecturer_id.isdigit():
        lecturer = User.objects.filter(id=int(lecturer_id), profile__role="DOSEN").first()
        course.lecturer = lecturer
        if lecturer:
            course.lecturer_name = lecturer.get_full_name() or lecturer.username
    elif lecturer_id == "":
        course.lecturer = None

    course.code = code
    course.name = name
    course.room = room
    course.schedule_day = schedule_day
    course.schedule_time = schedule_time
    course.end_time = end_time
    course.credits = credits
    course.save()

    from lms.enterprise_views import log_system_action
    log_system_action(request, "COURSE_EDIT", "Course", f"{course.code} - {course.name}", f"Ruang {course.room}, {course.schedule_day} {course.time_range}")
    messages.success(request, f"Perubahan kelas {course.code} — {course.name} berhasil disimpan.")
    return redirect("/panel-admin/#kelola-kelas")


@staff_required
@require_POST
def admin_delete_course(request, course_id):
    """Admin menghapus kelas pada semester aktif."""
    course = get_object_or_404(Course.objects.select_related("semester"), id=course_id)
    if course.semester.is_archived:
        return HttpResponseForbidden("Kelas pada semester arsip tidak dapat dihapus.")
    label = f"{course.code} — {course.name}"
    course.delete()
    from lms.enterprise_views import log_system_action
    log_system_action(request, "COURSE_DELETE", "Course", label, "Dihapus oleh Admin")
    messages.info(request, f"Kelas {label} berhasil dihapus.")
    return redirect("/panel-admin/#kelola-kelas")


@staff_required
@require_POST
def admin_create_semester(request):
    """Admin membuat semester baru dan opsional menjadikannya aktif."""
    name = (request.POST.get("name") or "").strip()[:60]
    set_active = request.POST.get("is_active") == "on"
    if not name:
        messages.error(request, "Nama semester wajib diisi (contoh: Genap 2027).")
        return redirect("/panel-admin/#kelola-kelas")
    if Semester.objects.filter(name__iexact=name).exists():
        messages.error(request, f"Semester {name} sudah terdaftar.")
        return redirect("/panel-admin/#kelola-kelas")
    if set_active:
        Semester.objects.filter(is_active=True).update(is_active=False)
    Semester.objects.create(name=name, is_active=set_active, is_archived=False)
    messages.success(request, f"Semester {name} berhasil ditambahkan.")
    return redirect("/panel-admin/#kelola-kelas")


@staff_required
@require_POST
def admin_activate_semester(request, semester_id):
    """Admin mengganti semester aktif."""
    sem = get_object_or_404(Semester, id=semester_id)
    if sem.is_archived:
        messages.error(request, "Semester yang sudah diarsipkan tidak dapat diaktifkan kembali.")
        return redirect("/panel-admin/#kelola-kelas")
    Semester.objects.filter(is_active=True).update(is_active=False)
    sem.is_active = True
    sem.save(update_fields=["is_active"])
    messages.success(request, f"Semester aktif diubah ke {sem.name}.")
    return redirect("/panel-admin/#kelola-kelas")


@staff_required
@require_POST
def admin_create_user(request):
    """Admin membuat akun baru (Mahasiswa, Dosen, atau Admin)."""
    username = (request.POST.get("username") or "").strip().lower()[:60]
    email = (request.POST.get("email") or "").strip().lower()[:150]
    full_name = (request.POST.get("full_name") or "").strip()[:120]
    role = (request.POST.get("role") or "MAHASISWA").strip().upper()
    nim = (request.POST.get("nim") or "").strip()[:32]
    program_study = (request.POST.get("program_study") or "Informatika").strip()[:80]
    password = (request.POST.get("password") or "").strip()

    if role not in ("MAHASISWA", "DOSEN", "ADMIN"):
        role = "MAHASISWA"
    if not username or len(password) < 6:
        messages.error(request, "Username wajib diisi dan kata sandi minimal 6 karakter.")
        return redirect("/panel-admin/#kelola-akun")
    if User.objects.filter(username__iexact=username).exists():
        messages.error(request, f"Username '{username}' sudah digunakan.")
        return redirect("/panel-admin/#kelola-akun")
    if email and User.objects.filter(email__iexact=email).exists():
        messages.error(request, f"Email '{email}' sudah terdaftar.")
        return redirect("/panel-admin/#kelola-akun")

    parts = full_name.split(" ", 1) if full_name else [username, ""]
    new_user = User.objects.create_user(
        username=username,
        email=email,
        password=password,
        first_name=parts[0],
        last_name=parts[1] if len(parts) > 1 else "",
        is_staff=(role == "ADMIN"),
    )
    StudentProfile.objects.update_or_create(
        user=new_user,
        defaults={
            "role": role,
            "nim": nim,
            "program_study": program_study or "Informatika",
        },
    )
    from lms.enterprise_views import log_system_action
    log_system_action(request, "USER_CREATE", "User", f"{new_user.username} ({role})", f"Email: {email or '-'}")
    messages.success(request, f"Akun {new_user.get_full_name() or new_user.username} ({role}) berhasil dibuat.")
    return redirect("/panel-admin/#kelola-akun")


@staff_required
@require_POST
def admin_update_user(request, user_id):
    """Admin mengubah peran (role), NIM/NIDN, atau mereset kata sandi akun."""
    target = get_object_or_404(User, id=user_id)
    role = (request.POST.get("role") or get_user_role(target)).strip().upper()
    if role not in ("MAHASISWA", "DOSEN", "ADMIN"):
        messages.error(request, "Peran tidak valid.")
        return redirect("/panel-admin/#kelola-akun")
    if target.id == request.user.id and role != "ADMIN":
        messages.error(request, "Anda tidak dapat menurunkan peran akun Admin Anda sendiri.")
        return redirect("/panel-admin/#kelola-akun")

    target.is_staff = role == "ADMIN"
    new_password = (request.POST.get("new_password") or "").strip()
    if new_password:
        if len(new_password) < 6:
            messages.error(request, "Kata sandi baru minimal 6 karakter.")
            return redirect("/panel-admin/#kelola-akun")
        target.set_password(new_password)
    target.save()

    profile, _ = StudentProfile.objects.get_or_create(user=target)
    profile.role = role
    if "nim" in request.POST:
        profile.nim = (request.POST.get("nim") or "").strip()[:32]
    profile.save()

    from lms.enterprise_views import log_system_action
    detail = f"Role -> {role}" + (", sandi direset" if new_password else "")
    log_system_action(request, "USER_UPDATE", "User", target.username, detail)
    messages.success(request, f"Akun {target.get_full_name() or target.username} diperbarui ({detail}).")
    return redirect("/panel-admin/#kelola-akun")


@staff_required
@require_POST
def admin_toggle_user_active(request, user_id):
    """Admin mengaktifkan atau menonaktifkan akun user."""
    target = get_object_or_404(User, id=user_id)
    if target.id == request.user.id:
        messages.error(request, "Anda tidak dapat menonaktifkan akun Anda sendiri.")
        return redirect("/panel-admin/#kelola-akun")
    target.is_active = not target.is_active
    target.save(update_fields=["is_active"])
    status_label = "diaktifkan" if target.is_active else "dinonaktifkan"
    messages.info(request, f"Akun {target.get_full_name() or target.username} {status_label}.")
    return redirect("/panel-admin/#kelola-akun")


@staff_required
@require_POST
def admin_update_attendance(request):
    """Hanya Admin yang boleh mengubah/mengelola data absensi mahasiswa secara langsung."""
    student_id = request.POST.get("student_id")
    course_id = request.POST.get("course_id")
    try:
        meeting_no = max(1, min(16, int(request.POST.get("meeting_no") or 1)))
    except (TypeError, ValueError):
        return JsonResponse({"ok": False, "error": "Nomor pertemuan tidak valid."}, status=400)
    status = (request.POST.get("status") or "HADIR").upper()
    if status not in ("HADIR", "IZIN", "SAKIT", "ALPHA"):
        return JsonResponse({"ok": False, "error": "Status absensi tidak valid."}, status=400)

    student = get_object_or_404(User, id=student_id)
    course = get_object_or_404(Course, id=course_id)
    if course.semester.is_archived:
        return HttpResponseForbidden("Semester arsip bersifat Read-Only.")

    record_attendance_change(
        student=student,
        course=course,
        meeting_no=meeting_no,
        new_status=status,
        actor=request.user,
        via="ADMIN",
        reason=(request.POST.get("reason") or "Diperbarui melalui Panel Admin").strip(),
        extra_defaults={"is_suspicious": False, "suspicious_reason": ""},
    )
    maybe_create_uas_alert(student, course)
    messages.success(request, f"Absensi {student.get_full_name() or student.username} ({course.code} P{meeting_no}) diperbarui menjadi {status}.")
    if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.accepts("application/json") and not request.accepts("text/html"):
        return JsonResponse({"ok": True, "status": status})
    return redirect("panel_admin")


@staff_required
@require_POST
def admin_clear_attendance_flag(request, att_id):
    """Admin menandai log absensi mencurigakan sebagai valid (menghapus flag)."""
    att = get_object_or_404(Attendance, id=att_id)
    att.is_suspicious = False
    att.suspicious_reason = ""
    att.save(update_fields=["is_suspicious", "suspicious_reason"])
    messages.success(request, f"Flag indikasi curang untuk {att.student.get_full_name() or att.student.username} ({att.course.code} P{att.meeting_no}) dihapus.")
    return redirect("panel_admin")


@staff_required
def admin_export_attendance_csv(request):
    """Export rekap absensi seluruh mahasiswa ke CSV UTF-8 BOM (khusus Admin)."""
    qs = Attendance.objects.select_related("student", "student__profile", "course", "course__semester").order_by(
        "course__code", "student__username", "meeting_no"
    )
    semester_id = (request.GET.get("semester_id") or "").strip()
    course_id = (request.GET.get("course_id") or "").strip()
    if semester_id.isdigit():
        qs = qs.filter(course__semester_id=int(semester_id))
    if course_id.isdigit():
        qs = qs.filter(course_id=int(course_id))

    response = HttpResponse(content_type="text/csv; charset=utf-8-sig")
    response["Content-Disposition"] = 'attachment; filename="rekap_absensi_lectryx.csv"'
    writer = csv.writer(response)
    writer.writerow([
        "Semester", "NIM", "Nama Mahasiswa", "Kode MK", "Mata Kuliah",
        "Pertemuan", "Status", "Sumber", "Indikasi Titip Absen",
        "Alasan", "IP Address", "Waktu Tercatat", "Rasio Kehadiran (%)", "Status UAS (>=75%)",
    ])

    summary_cache = {}
    for att in qs:
        key = (att.student_id, att.course_id)
        if key not in summary_cache:
            summary_cache[key] = att.course.attendance_summary_for(att.student)
        summ = summary_cache[key]
        prof = getattr(att.student, "profile", None)
        nim = prof.nim if prof else ""
        full_name = att.student.get_full_name() or att.student.username
        writer.writerow([
            csv_safe(att.course.semester.name),
            csv_safe(nim),
            csv_safe(full_name),
            csv_safe(att.course.code),
            csv_safe(att.course.name),
            att.meeting_no,
            att.status,
            att.checked_in_via,
            "YA" if att.is_suspicious else "TIDAK",
            csv_safe(att.suspicious_reason),
            csv_safe(att.ip_address or ""),
            timezone.localtime(att.checked_at).strftime("%Y-%m-%d %H:%M:%S") if att.checked_at else "",
            summ["ratio_exact"],
            "WASPADA (<75%)" if summ["alert_uas"] else "LAYAK",
        ])
    return response


@staff_required
@require_POST
def approve_request(request, req_id):
    req = get_object_or_404(AcademicRequest.objects.select_related("course", "course__semester", "user"), id=req_id)
    req.status = "SELESAI"
    req.save(update_fields=["status"])

    override = (request.POST.get("sync_status") or "").strip().upper()
    if override in ("IZIN", "SAKIT"):
        target_status = override
    elif req.req_type == "SAKIT":
        target_status = "SAKIT"
    elif req.req_type in ("IZIN", "IZIN_SAKIT"):
        target_status = "IZIN"
    else:
        target_status = None

    synced_note = ""
    if target_status and req.course and req.meeting_no:
        if req.course.semester.is_archived:
            synced_note = " (absensi tidak diubah karena semester sudah diarsipkan)"
        else:
            record_attendance_change(
                student=req.user,
                course=req.course,
                meeting_no=req.meeting_no,
                new_status=target_status,
                actor=request.user,
                via="ADMIN",
                reason=f"Persetujuan pengajuan #{req.id}: {req.subject[:120]}",
                extra_defaults={"is_suspicious": False, "suspicious_reason": ""},
            )
            maybe_create_uas_alert(req.user, req.course)
            synced_note = f" — absensi {req.course.code} P{req.meeting_no} otomatis diperbarui menjadi {target_status}"

    Notification.objects.create(
        user=req.user,
        category="ACADEMIC_APPROVED",
        title=f"Pengajuan Disetujui: {req.subject}",
        message=f'Pengajuan "{req.subject}" telah disetujui oleh Admin{synced_note}.',
    )
    messages.success(request, f'Pengajuan "{req.subject}" telah disetujui{synced_note}.')
    return redirect("panel_admin")


@staff_required
@require_POST
def reject_request(request, req_id):
    req = get_object_or_404(AcademicRequest.objects.select_related("user"), id=req_id)
    reason = (request.POST.get("reason") or "").strip()[:500]
    req.status = "DITOLAK"
    req.rejection_reason = reason
    req.save(update_fields=["status", "rejection_reason"])
    detail = f" Alasan: {reason}" if reason else ""
    Notification.objects.create(
        user=req.user,
        category="ACADEMIC_REJECTED",
        title=f"Pengajuan Ditolak: {req.subject}",
        message=f'Pengajuan "{req.subject}" ditolak oleh Admin.{detail}',
    )
    messages.info(request, f'Pengajuan "{req.subject}" ditandai DITOLAK.')
    return redirect("panel_admin")


# ---------------------------------------------------------------------------
# SISTEM ABSENSI QR DINAMIS 10 DETIK (RBAC: DOSEN = BUKA QR, MAHASISWA = SCAN)
# ---------------------------------------------------------------------------
@require_POST
def demo_dosen_login(request):
    if not getattr(settings, "DEMO_LOGIN_ENABLED", False):
        return HttpResponseForbidden("Login demo dinonaktifkan pada mode produksi.")
    ensure_demo_users_and_data()
    user = User.objects.filter(username="dosen").first()
    if user:
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        messages.success(request, "Masuk sebagai Demo Dosen — Anda dapat membuka sesi dan menampilkan QR dinamis 10 detik.")
    return redirect("dosen_qr")


@dosen_required
def dosen_qr_view(request):
    """Halaman khusus Dosen: buka sesi perkuliahan (hanya MK yang diampu) & tampilkan QR dinamis 10 detik."""
    semester = get_selected_semester(request)
    qs = semester.courses.filter(lecturer=request.user) if semester else Course.objects.filter(lecturer=request.user)
    courses = list(qs)
    active_session = (
        AttendanceSession.objects.filter(opened_by=request.user, course__lecturer=request.user, is_active=True)
        .select_related("course")
        .first()
    )
    token_payload = active_session.generate_dynamic_token() if active_session else None
    scanned_count = active_session.checkins.filter(checked_in_via="QR", status="HADIR").count() if active_session else 0
    enrolled_count = active_session.course.students.count() if active_session else 0
    return render(
        request,
        "attendance/dosen_qr.html",
        {
            "semester": semester,
            "courses": courses,
            "active_session": active_session,
            "token_payload": token_payload,
            "scanned_count": scanned_count,
            "enrolled_count": enrolled_count,
            "meetings_range": range(1, 17),
        },
    )


@dosen_required
@require_POST
def api_qr_open_session(request):
    """Dosen membuka sesi perkuliahan baru & mengaktifkan QR dinamis 10 detik (hanya MK yang diampu)."""
    course_id = request.POST.get("course_id")
    wants_json = request.headers.get("Accept", "").startswith("application/json")
    try:
        meeting_no = max(1, min(16, int(request.POST.get("meeting_no") or 1)))
    except (TypeError, ValueError):
        return JsonResponse({"ok": False, "error": "Nomor pertemuan tidak valid."}, status=400)
    course = get_object_or_404(Course, id=course_id)
    if course.lecturer_id != request.user.id:
        if wants_json:
            return JsonResponse({"ok": False, "error": "Akses ditolak: Anda bukan dosen pengampu mata kuliah ini."}, status=403)
        return HttpResponseForbidden("Akses ditolak: Anda bukan dosen pengampu mata kuliah ini.")
    if course.semester.is_archived:
        if wants_json:
            return JsonResponse({"ok": False, "error": "Semester sudah diarsipkan (Read-Only)."}, status=403)
        return HttpResponseForbidden("Semester sudah diarsipkan (Read-Only).")

    # Tutup sesi aktif sebelumnya milik dosen ini agar hanya 1 sesi aktif di layar (tanpa auto-alpha paksa)
    AttendanceSession.objects.filter(opened_by=request.user, is_active=True).update(
        is_active=False, closed_at=timezone.now()
    )
    session = AttendanceSession.objects.create(
        course=course,
        meeting_no=meeting_no,
        opened_by=request.user,
        token_ttl_seconds=10,
        is_active=True,
    )
    payload = session.generate_dynamic_token()
    if wants_json:
        return JsonResponse({"ok": True, "session": payload})
    messages.success(request, f"Sesi QR {course.code} — Pertemuan {meeting_no} dibuka (token diperbarui tiap 10 detik).")
    return redirect("dosen_qr")


@dosen_required
def api_qr_get_token(request, session_id):
    """Endpoint polling tiap 10 detik untuk mengambil token QR terbaru (khusus Dosen pengampu pemilik sesi)."""
    session = get_object_or_404(AttendanceSession.objects.select_related("course"), id=session_id, opened_by=request.user)
    if session.course.lecturer_id != request.user.id:
        return JsonResponse({"ok": False, "error": "Akses ditolak: Anda bukan dosen pengampu kelas ini."}, status=403)
    if not session.is_active:
        return JsonResponse({"ok": False, "error": "Sesi sudah ditutup."}, status=410)
    payload = session.generate_dynamic_token()
    payload["scanned_count"] = session.checkins.filter(checked_in_via="QR", status="HADIR").count()
    payload["enrolled_count"] = session.course.students.count()
    return JsonResponse({"ok": True, "data": payload})


@dosen_required
@require_POST
def api_qr_close_session(request, session_id):
    """Dosen menutup sesi perkuliahan & otomatis mencatat ALPHA bagi mahasiswa terdaftar yang belum presensi."""
    session = get_object_or_404(AttendanceSession.objects.select_related("course", "course__semester"), id=session_id, opened_by=request.user)
    wants_json = request.headers.get("Accept", "").startswith("application/json")
    if session.course.lecturer_id != request.user.id:
        if wants_json:
            return JsonResponse({"ok": False, "error": "Akses ditolak: Anda bukan dosen pengampu kelas ini."}, status=403)
        return HttpResponseForbidden("Akses ditolak: Anda bukan dosen pengampu kelas ini.")

    auto_alpha_count = 0
    with transaction.atomic():
        locked = AttendanceSession.objects.select_for_update().get(id=session.id)
        if locked.is_active:
            locked.is_active = False
            locked.closed_at = timezone.now()
            locked.save(update_fields=["is_active", "closed_at"])

            if not session.course.semester.is_archived:
                existing_ids = set(
                    Attendance.objects.filter(course=session.course, meeting_no=session.meeting_no).values_list("student_id", flat=True)
                )
                absent_students = session.course.students.exclude(id__in=existing_ids)
                for stu in absent_students:
                    Attendance.objects.create(
                        student=stu,
                        course=session.course,
                        meeting_no=session.meeting_no,
                        status="ALPHA",
                        qr_session=session,
                        checked_in_via="SYSTEM",
                    )
                    maybe_create_uas_alert(stu, session.course)
                    auto_alpha_count += 1

    if wants_json:
        return JsonResponse({"ok": True, "closed": True, "auto_alpha_count": auto_alpha_count})
    messages.success(
        request,
        f"Sesi QR {session.course.code} Pertemuan {session.meeting_no} ditutup. {auto_alpha_count} mahasiswa yang belum scan otomatis dicatat ALPHA.",
    )
    return redirect("dosen_qr")


@mahasiswa_required
def student_qr_scan_view(request):
    """Halaman khusus Mahasiswa: pindai QR Code dinamis dari layar dosen."""
    recent_qr_logs = Attendance.objects.filter(student=request.user, checked_in_via="QR").select_related("course").order_by("-checked_at")[:10]
    return render(request, "attendance/student_scan.html", {"recent_qr_logs": recent_qr_logs})


@mahasiswa_required
@require_POST
def api_qr_scan(request):
    """Validasi ketat token QR dinamis 10 detik oleh Mahasiswa + rate limit + deteksi titip HP."""
    rl_key = f"qr_scan_rl:{request.user.id}"
    attempts = cache.get(rl_key, 0) + 1
    cache.set(rl_key, attempts, timeout=60)
    if attempts > QR_SCAN_RATE_LIMIT:
        return JsonResponse({"ok": False, "error": "Terlalu banyak percobaan scan. Tunggu 1 menit lalu coba lagi."}, status=429)

    token_str = (request.POST.get("token") or "").strip()
    parts = token_str.split(".")
    if len(parts) != 4 or parts[0] != "LTXQR" or not parts[1].isdigit():
        return JsonResponse({"ok": False, "error": "Format kode QR tidak dikenali."}, status=400)

    session = AttendanceSession.objects.filter(id=int(parts[1])).select_related("course", "course__semester").first()
    if not session:
        return JsonResponse({"ok": False, "error": "Sesi perkuliahan tidak ditemukan."}, status=404)
    if session.course.semester.is_archived:
        return JsonResponse({"ok": False, "error": "Semester sudah diarsipkan (Read-Only)."}, status=403)
    if not session.course.students.filter(id=request.user.id).exists():
        return JsonResponse({"ok": False, "error": "Anda tidak terdaftar pada mata kuliah ini."}, status=403)

    valid, reason = session.verify_dynamic_token(token_str)
    if not valid:
        status_code = 410 if "kedaluwarsa" in reason.lower() or "ditutup" in reason.lower() else 400
        return JsonResponse({"ok": False, "expired": status_code == 410, "error": reason}, status=status_code)

    # Opsional: Validasi GPS Geofencing jika kelas mengaktifkan radius lokasi kampus
    lat_val = None
    lng_val = None
    raw_lat = (request.POST.get("latitude") or "").strip()
    raw_lng = (request.POST.get("longitude") or "").strip()
    if raw_lat and raw_lng:
        try:
            lat_val = float(raw_lat)
            lng_val = float(raw_lng)
        except ValueError:
            lat_val = lng_val = None

    course = session.course
    if course.geofence_radius_m and course.geofence_lat is not None and course.geofence_lng is not None:
        if lat_val is None or lng_val is None:
            return JsonResponse({"ok": False, "error": "Kelas ini memerlukan izin lokasi GPS untuk presensi."}, status=403)
        from lms.advanced_views import haversine_distance_m
        dist_m = haversine_distance_m(lat_val, lng_val, course.geofence_lat, course.geofence_lng)
        if dist_m > course.geofence_radius_m:
            return JsonResponse(
                {"ok": False, "error": f"Lokasi Anda di luar radius kelas ({int(dist_m)}m > batas {course.geofence_radius_m}m)."},
                status=403,
            )

    selfie = request.FILES.get("selfie_proof")
    if selfie:
        ext = os.path.splitext(selfie.name)[1].lower()
        if ext not in {".jpg", ".jpeg", ".png", ".webp"} or selfie.size > MAX_PROOF_BYTES:
            return JsonResponse({"ok": False, "error": "Foto selfie harus JPG/PNG/WEBP maksimal 5 MB."}, status=400)

    ip_addr, user_agent, device_hash = compute_device_fingerprint(request, request.POST.get("device_fp") or "")

    with transaction.atomic():
        att_defaults = {
            "status": "HADIR",
            "qr_session": session,
            "checked_in_via": "QR",
            "ip_address": ip_addr,
            "user_agent": user_agent,
            "device_hash": device_hash,
            "latitude": lat_val,
            "longitude": lng_val,
        }
        if selfie:
            att_defaults["selfie_proof"] = selfie
        att, created = Attendance.objects.update_or_create(
            student=request.user,
            course=session.course,
            meeting_no=session.meeting_no,
            defaults=att_defaults,
        )

        is_suspicious = False
        if device_hash:
            duplicates = list(
                Attendance.objects.filter(qr_session=session, device_hash=device_hash, checked_in_via="QR")
                .exclude(student=request.user)
                .select_related("student")
            )
            if duplicates:
                is_suspicious = True
                other_names = ", ".join(d.student.get_full_name() or d.student.username for d in duplicates[:3])
                reason_cur = f"Perangkat/browser identik dengan akun lain ({other_names}) pada sesi QR ini."
                att.is_suspicious = True
                att.suspicious_reason = reason_cur
                att.save(update_fields=["is_suspicious", "suspicious_reason"])

                me_name = request.user.get_full_name() or request.user.username
                for dup in duplicates:
                    if not dup.is_suspicious:
                        dup.is_suspicious = True
                        dup.suspicious_reason = f"Perangkat/browser identik dengan akun lain ({me_name}) pada sesi QR ini."
                        dup.save(update_fields=["is_suspicious", "suspicious_reason"])

    summary = session.course.attendance_summary_for(request.user)
    return JsonResponse(
        {
            "ok": True,
            "message": f"Presensi {session.course.name} (Pertemuan {session.meeting_no}) berhasil dicatat via QR Dinamis!",
            "course_name": session.course.name,
            "meeting_no": session.meeting_no,
            "status": att.status,
            "already_recorded": not created,
            "suspicious": is_suspicious,
            "ratio": summary["ratio_exact"],
        }
    )


# ---------------------------------------------------------------------------
# PWA & HEALTH
# ---------------------------------------------------------------------------
def manifest_view(request):
    return FileResponse(open(settings.BASE_DIR / "static" / "manifest.json", "rb"), content_type="application/manifest+json")


def sw_view(request):
    resp = FileResponse(open(settings.BASE_DIR / "static" / "sw.js", "rb"), content_type="application/javascript")
    resp["Service-Worker-Allowed"] = "/"
    resp["Cache-Control"] = "no-cache"
    return resp


def offline_view(request):
    return render(request, "pwa/offline.html")


def health_view(request):
    return JsonResponse({"ok": True, "status": "healthy", "framework": "Django 5"})
