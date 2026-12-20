import base64
import hashlib
import hmac
import os
import re
import secrets
import struct
import time as time_mod
from datetime import timedelta
from urllib.parse import quote

from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from lms.models import (
    AssignmentSubmission,
    ClassAssignment,
    Course,
    CourseCPMK,
    CourseGrade,
    CPLOutcome,
    LibraryBook,
    LibraryLoan,
    MBKMApplication,
    Notification,
    Semester,
    SKPIActivity,
    StudentProfile,
    StudyProgram,
    SystemAuditLog,
)
from lms.views import (
    ALLOWED_PROOF_EXTS,
    MAX_PROOF_BYTES,
    get_client_ip,
    get_selected_semester,
    get_user_role,
    is_safe_http_url,
    mahasiswa_required,
    role_home_url,
    safe_redirect_url,
    staff_required,
)

User = get_user_model()


# ---------------------------------------------------------------------------
# HELPER: SYSTEM AUDIT LOG, RFC 6238 TOTP 2FA & INTERNAL PLAGIARISM CHECKER
# ---------------------------------------------------------------------------
def log_system_action(request, action: str, target_type: str = "", target_repr: str = "", detail: str = ""):
    actor = request.user if getattr(request, "user", None) and request.user.is_authenticated else None
    SystemAuditLog.objects.create(
        actor=actor,
        action=action[:80],
        target_type=target_type[:60],
        target_repr=target_repr[:200],
        detail=detail[:500],
        ip_address=get_client_ip(request),
    )


def generate_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def totp_code_at(secret: str, for_time: float | None = None, step: int = 30) -> str:
    padded = secret.upper() + "=" * ((8 - len(secret) % 8) % 8)
    key = base64.b32decode(padded, casefold=True)
    counter = int((time_mod.time() if for_time is None else for_time) // step)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % 1000000
    return f"{code_int:06d}"


def verify_totp(secret: str, code: str, for_time: float | None = None) -> bool:
    clean = re.sub(r"\D", "", code or "")
    if len(clean) != 6 or not secret:
        return False
    now = time_mod.time() if for_time is None else for_time
    for drift in (-30, 0, 30):
        if hmac.compare_digest(totp_code_at(secret, now + drift), clean):
            return True
    return False


def compute_text_similarity(text_a: str, text_b: str) -> float:
    """Deteksi kemiripan teks internal (gabungan 2-word shingle Jaccard & token overlap, 0-100%)."""
    toks_a = re.findall(r"[a-z0-9]+", (text_a or "").lower())
    toks_b = re.findall(r"[a-z0-9]+", (text_b or "").lower())
    if not toks_a or not toks_b:
        return 0.0
    set_a = set(toks_a)
    set_b = set(toks_b)
    jacc_uni = len(set_a & set_b) / max(1, len(set_a | set_b))
    if len(toks_a) >= 2 and len(toks_b) >= 2:
        bi_a = {f"{toks_a[i]} {toks_a[i+1]}" for i in range(len(toks_a) - 1)}
        bi_b = {f"{toks_b[i]} {toks_b[i+1]}" for i in range(len(toks_b) - 1)}
        jacc_bi = len(bi_a & bi_b) / max(1, len(bi_a | bi_b))
        return round((0.45 * jacc_uni + 0.55 * jacc_bi) * 100.0, 1)
    return round(jacc_uni * 100.0, 1)


# ---------------------------------------------------------------------------
# 1. PORTAL ENTERPRISE TERPADU: OBE, MBKM, SKPI, E-LIBRARY, BKD & AUDIT LOG
# ---------------------------------------------------------------------------
@login_required
def enterprise_hub(request):
    role = get_user_role(request.user)
    tab = (request.GET.get("tab") or "obe").strip().lower()
    if tab not in ("obe", "mbkm", "skpi", "library", "bkd", "audit"):
        tab = "obe"
    if tab in ("bkd", "audit") and role not in ("ADMIN", "DOSEN"):
        tab = "obe"

    semester = get_selected_semester(request)
    courses = list(semester.courses.select_related("lecturer").all()) if semester else list(Course.objects.all())

    # 1) OBE: CPL & CPMK + pencapaian CPL mahasiswa
    cpls = list(CPLOutcome.objects.select_related("study_program").prefetch_related("cpmks__course"))
    my_grades = {g.course_id: g.final_score for g in CourseGrade.objects.filter(student=request.user)}
    cpl_cards = []
    for cpl in cpls:
        mapped = list(cpl.cpmks.all())
        scores = [my_grades[m.course_id] for m in mapped if m.course_id in my_grades]
        avg_score = round(sum(scores) / len(scores), 1) if scores else None
        cpl_cards.append({"cpl": cpl, "cpmks": mapped, "avg_score": avg_score})

    # 2) MBKM & Konversi SKS
    if role == "ADMIN":
        mbkm_list = list(MBKMApplication.objects.select_related("student", "semester", "target_course"))
    else:
        mbkm_list = list(MBKMApplication.objects.filter(student=request.user).select_related("semester", "target_course"))

    # 3) SKPI & Poin Keaktifan (TAK/SKP)
    if role == "ADMIN":
        skpi_list = list(SKPIActivity.objects.select_related("student"))
    else:
        skpi_list = list(SKPIActivity.objects.filter(student=request.user))
    verified_skpi_points = sum(a.points for a in skpi_list if a.status == "TERVERIFIKASI" and (role != "ADMIN" or a.student_id == request.user.id))
    skpi_target = 100
    skpi_pct = min(100, int(round((verified_skpi_points / skpi_target) * 100)))

    # 4) E-Library
    q_book = (request.GET.get("q") or "").strip()
    books_qs = LibraryBook.objects.all()
    if q_book:
        books_qs = books_qs.filter(title__icontains=q_book) | books_qs.filter(author__icontains=q_book) | books_qs.filter(category__icontains=q_book)
    books = list(books_qs[:40])
    my_loans = list(LibraryLoan.objects.filter(borrower=request.user).select_related("book"))

    # 5) BKD (Beban Kerja Dosen)
    bkd_rows = []
    if role in ("ADMIN", "DOSEN"):
        lecturers = User.objects.filter(profile__role="DOSEN").select_related("profile").order_by("first_name", "username")
        for lec in lecturers:
            taught = [c for c in courses if c.lecturer_id == lec.id]
            total_sks = sum(c.credits for c in taught)
            status_bkd = "Beban Berlebih (>16 SKS)" if total_sks > 16 else ("Memenuhi (≥3 SKS)" if total_sks >= 3 else "Belum Ada Kelas")
            bkd_rows.append({"lecturer": lec, "courses": taught, "total_sks": total_sks, "status": status_bkd})

    # 6) Audit Log Sistem Penuh
    system_logs = list(SystemAuditLog.objects.select_related("actor")[:40]) if role == "ADMIN" else []

    return render(
        request,
        "enterprise/index.html",
        {
            "tab": tab,
            "semester": semester,
            "courses": courses,
            "study_programs": StudyProgram.objects.all(),
            "cpl_cards": cpl_cards,
            "mbkm_list": mbkm_list,
            "mbkm_types": MBKMApplication.PROGRAM_CHOICES,
            "skpi_list": skpi_list,
            "skpi_categories": SKPIActivity.CATEGORY_CHOICES,
            "verified_skpi_points": verified_skpi_points,
            "skpi_target": skpi_target,
            "skpi_pct": skpi_pct,
            "books": books,
            "q_book": q_book,
            "my_loans": my_loans,
            "bkd_rows": bkd_rows,
            "system_logs": system_logs,
        },
    )


# ---------------------------------------------------------------------------
# 2. OBE (CPL & CPMK)
# ---------------------------------------------------------------------------
@login_required
@require_POST
def create_cpl_cpmk(request):
    if get_user_role(request.user) not in ("ADMIN", "DOSEN"):
        return HttpResponseForbidden("Hanya Admin atau Dosen yang dapat mengelola pemetaan OBE.")
    cpl_code = (request.POST.get("cpl_code") or "").strip().upper()[:16]
    cpl_desc = (request.POST.get("cpl_desc") or "").strip()
    course_id = (request.POST.get("course_id") or "").strip()
    cpmk_code = (request.POST.get("cpmk_code") or "CPMK-1").strip().upper()[:24]
    cpmk_desc = (request.POST.get("cpmk_desc") or cpl_desc).strip()
    if not cpl_code or not cpl_desc:
        messages.error(request, "Kode dan deskripsi CPL wajib diisi.")
        return redirect("/enterprise/?tab=obe")
    cpl, _ = CPLOutcome.objects.update_or_create(code=cpl_code, defaults={"description": cpl_desc})
    if course_id.isdigit():
        course = get_object_or_404(Course, id=int(course_id))
        CourseCPMK.objects.update_or_create(
            course=course, cpl=cpl, code=cpmk_code, defaults={"description": cpmk_desc}
        )
    log_system_action(request, "OBE_MAP", "CPLOutcome", cpl.code, f"Pemetaan {cpmk_code} -> {cpl.code}")
    messages.success(request, f"Pemetaan OBE {cpl.code} berhasil disimpan.")
    return redirect("/enterprise/?tab=obe")


# ---------------------------------------------------------------------------
# 3. MBKM & KONVERSI SKS
# ---------------------------------------------------------------------------
@mahasiswa_required
@require_POST
def submit_mbkm(request):
    semester = get_selected_semester(request)
    if not semester:
        messages.error(request, "Belum ada semester aktif.")
        return redirect("/enterprise/?tab=mbkm")
    ptype = (request.POST.get("program_type") or "STUDI_INDEPENDEN").strip().upper()
    if ptype not in dict(MBKMApplication.PROGRAM_CHOICES):
        ptype = "STUDI_INDEPENDEN"
    partner = (request.POST.get("partner_org") or "").strip()[:160]
    title = (request.POST.get("title") or "").strip()[:200]
    if not partner or not title:
        messages.error(request, "Nama mitra dan judul program MBKM wajib diisi.")
        return redirect("/enterprise/?tab=mbkm")
    target_course = None
    cid = (request.POST.get("target_course_id") or "").strip()
    if cid.isdigit():
        target_course = Course.objects.filter(id=int(cid)).first()
    try:
        sks = max(1, min(20, int(request.POST.get("converted_credits") or (target_course.credits if target_course else 3))))
    except (TypeError, ValueError):
        sks = 3
    MBKMApplication.objects.create(
        student=request.user,
        semester=semester,
        program_type=ptype,
        partner_org=partner,
        title=title,
        target_course=target_course,
        converted_credits=sks,
    )
    messages.success(request, f'Pengajuan MBKM "{title}" ({sks} SKS) berhasil dikirim ke Admin.')
    return redirect("/enterprise/?tab=mbkm")


@staff_required
@require_POST
def review_mbkm(request, app_id):
    app = get_object_or_404(MBKMApplication.objects.select_related("student", "target_course"), id=app_id)
    decision = (request.POST.get("decision") or "approve").strip().lower()
    if decision == "approve":
        try:
            score = max(0.0, min(100.0, float(request.POST.get("converted_score") or 90.0)))
        except (TypeError, ValueError):
            score = 90.0
        app.status = "DISETUJUI"
        app.converted_score = score
        app.reviewed_by = request.user
        app.save(update_fields=["status", "converted_score", "reviewed_by"])
        if app.target_course and not app.target_course.semester.is_archived:
            app.target_course.students.add(app.student)
            CourseGrade.objects.update_or_create(
                student=app.student,
                course=app.target_course,
                defaults={
                    "tugas_score": score,
                    "uts_score": score,
                    "uas_score": score,
                    "kehadiran_score": 100.0,
                    "updated_by": request.user,
                },
            )
        Notification.objects.create(
            user=app.student,
            category="MBKM_APPROVED",
            title=f"MBKM Disetujui & Dikonversi: {app.title}",
            message=f"Program MBKM Anda disetujui dengan nilai konversi {score:.1f}.",
        )
        log_system_action(request, "MBKM_APPROVE", "MBKMApplication", app.title, f"Nilai konversi {score}")
        messages.success(request, f'MBKM "{app.title}" disetujui & nilai konversi tercatat di KHS.')
    else:
        app.status = "DITOLAK"
        app.reviewed_by = request.user
        app.save(update_fields=["status", "reviewed_by"])
        log_system_action(request, "MBKM_REJECT", "MBKMApplication", app.title, "Ditolak Admin")
        messages.info(request, f'Pengajuan MBKM "{app.title}" ditolak.')
    return redirect("/enterprise/?tab=mbkm")


# ---------------------------------------------------------------------------
# 4. SKPI & POIN KEAKTIFAN (TAK/SKP)
# ---------------------------------------------------------------------------
@mahasiswa_required
@require_POST
def submit_skpi(request):
    cat = (request.POST.get("category") or "SEMINAR").strip().upper()
    if cat not in dict(SKPIActivity.CATEGORY_CHOICES):
        cat = "SEMINAR"
    title = (request.POST.get("title") or "").strip()[:200]
    organizer = (request.POST.get("organizer") or "").strip()[:160]
    try:
        pts = max(5, min(100, int(request.POST.get("points") or 20)))
    except (TypeError, ValueError):
        pts = 20
    cert = request.FILES.get("certificate")
    if cert:
        ext = os.path.splitext(cert.name)[1].lower()
        if ext not in ALLOWED_PROOF_EXTS or cert.size > MAX_PROOF_BYTES:
            messages.error(request, "Sertifikat harus PDF/JPG/PNG/WEBP maksimal 5 MB.")
            return redirect("/enterprise/?tab=skpi")
    if not title:
        messages.error(request, "Nama kegiatan/prestasi wajib diisi.")
        return redirect("/enterprise/?tab=skpi")
    SKPIActivity.objects.create(
        student=request.user, category=cat, title=title, organizer=organizer, points=pts, certificate=cert
    )
    messages.success(request, f'Kegiatan SKPI "{title}" ({pts} poin) diajukan untuk verifikasi Admin.')
    return redirect("/enterprise/?tab=skpi")


@staff_required
@require_POST
def verify_skpi(request, act_id):
    act = get_object_or_404(SKPIActivity.objects.select_related("student"), id=act_id)
    decision = (request.POST.get("decision") or "approve").strip().lower()
    act.status = "TERVERIFIKASI" if decision == "approve" else "DITOLAK"
    act.verified_by = request.user
    act.save(update_fields=["status", "verified_by"])
    log_system_action(request, f"SKPI_{act.status}", "SKPIActivity", act.title, f"{act.points} poin")
    messages.success(request, f'Kegiatan SKPI "{act.title}" ditandai {act.status}.')
    return redirect("/enterprise/?tab=skpi")


# ---------------------------------------------------------------------------
# 5. DETEKSI KEMIRIPAN / PLAGIARISME INTERNAL TUGAS
# ---------------------------------------------------------------------------
@login_required
def check_assignment_plagiarism(request, assignment_id):
    """Membandingkan kemiripan teks antar jawaban mahasiswa dalam satu tugas kelas (100% gratis)."""
    asg = get_object_or_404(ClassAssignment.objects.select_related("course"), id=assignment_id)
    role = get_user_role(request.user)
    if role != "ADMIN" and not (role == "DOSEN" and asg.course.lecturer_id == request.user.id):
        return HttpResponseForbidden("Hanya Dosen pengampu atau Admin yang dapat memeriksa kemiripan jawaban.")

    subs = list(AssignmentSubmission.objects.filter(assignment=asg).select_related("student"))
    pairs = []
    for i in range(len(subs)):
        for j in range(i + 1, len(subs)):
            sim = compute_text_similarity(subs[i].answer_text, subs[j].answer_text)
            pairs.append(
                {
                    "student_a": subs[i].student.get_full_name() or subs[i].student.username,
                    "student_b": subs[j].student.get_full_name() or subs[j].student.username,
                    "similarity_pct": sim,
                    "flagged": sim >= 50.0,
                }
            )
    pairs.sort(key=lambda x: x["similarity_pct"], reverse=True)
    if request.headers.get("Accept", "").startswith("application/json"):
        return JsonResponse({"ok": True, "assignment": asg.title, "pairs": pairs})
    return render(request, "dosen/plagiarism.html", {"assignment": asg, "pairs": pairs})


# ---------------------------------------------------------------------------
# 6. PERPUSTAKAAN DIGITAL / E-LIBRARY
# ---------------------------------------------------------------------------
@staff_required
@require_POST
def create_library_book(request):
    isbn = (request.POST.get("isbn") or "").strip()[:32]
    title = (request.POST.get("title") or "").strip()[:200]
    author = (request.POST.get("author") or "").strip()[:160]
    category = (request.POST.get("category") or "Informatika").strip()[:80]
    ebook_url = (request.POST.get("ebook_url") or "").strip()
    try:
        copies = max(1, min(100, int(request.POST.get("total_copies") or 3)))
    except (TypeError, ValueError):
        copies = 3
    if ebook_url and not is_safe_http_url(ebook_url):
        messages.error(request, "URL e-book harus http:// atau https://.")
        return redirect("/enterprise/?tab=library")
    if not isbn or not title or not author:
        messages.error(request, "ISBN, judul, dan penulis wajib diisi.")
        return redirect("/enterprise/?tab=library")
    LibraryBook.objects.update_or_create(
        isbn=isbn,
        defaults={
            "title": title,
            "author": author,
            "category": category,
            "total_copies": copies,
            "available_copies": copies,
            "ebook_url": ebook_url,
        },
    )
    log_system_action(request, "LIBRARY_ADD", "LibraryBook", title, f"ISBN {isbn} ({copies} eks)")
    messages.success(request, f'Koleksi buku "{title}" berhasil ditambahkan ke E-Library.')
    return redirect("/enterprise/?tab=library")


@login_required
@require_POST
def borrow_library_book(request, book_id):
    with transaction.atomic():
        book = get_object_or_404(LibraryBook.objects.select_for_update(), id=book_id)
        if book.available_copies <= 0:
            messages.error(request, f'Stok buku "{book.title}" sedang habis.')
            return redirect("/enterprise/?tab=library")
        if LibraryLoan.objects.filter(book=book, borrower=request.user, status="DIPINJAM").exists():
            messages.info(request, f'Anda masih meminjam buku "{book.title}".')
            return redirect("/enterprise/?tab=library")
        book.available_copies -= 1
        book.save(update_fields=["available_copies"])
        LibraryLoan.objects.create(
            book=book,
            borrower=request.user,
            due_date=timezone.localdate() + timedelta(days=7),
            status="DIPINJAM",
        )
    messages.success(request, f'Berhasil meminjam "{book.title}" (tenggat kembali 7 hari).')
    return redirect("/enterprise/?tab=library")


@login_required
@require_POST
def return_library_book(request, loan_id):
    with transaction.atomic():
        loan = get_object_or_404(LibraryLoan.objects.select_related("book"), id=loan_id, borrower=request.user)
        if loan.status == "DIPINJAM":
            loan.status = "DIKEMBALIKAN"
            loan.returned_at = timezone.now()
            loan.save(update_fields=["status", "returned_at"])
            book = LibraryBook.objects.select_for_update().get(id=loan.book_id)
            book.available_copies = min(book.total_copies, book.available_copies + 1)
            book.save(update_fields=["available_copies"])
    messages.success(request, f'Buku "{loan.book.title}" telah dikembalikan.')
    return redirect("/enterprise/?tab=library")


# ---------------------------------------------------------------------------
# 7. KEAMANAN LANJUTAN: 2FA TOTP (GOOGLE AUTHENTICATOR / AUTHY)
# ---------------------------------------------------------------------------
@login_required
def security_2fa_view(request):
    profile, _ = StudentProfile.objects.get_or_create(user=request.user)
    if not profile.totp_secret:
        profile.totp_secret = generate_totp_secret()
        profile.save(update_fields=["totp_secret"])

    if request.method == "POST":
        action = (request.POST.get("action") or "enable").strip().lower()
        if action == "disable":
            profile.totp_enabled = False
            profile.save(update_fields=["totp_enabled"])
            log_system_action(request, "2FA_DISABLE", "User", request.user.username, "2FA TOTP dinonaktifkan")
            messages.info(request, "Autentikasi 2 Langkah (2FA TOTP) dinonaktifkan.")
            return redirect("security_2fa")
        code = (request.POST.get("otp_code") or "").strip()
        if verify_totp(profile.totp_secret, code):
            profile.totp_enabled = True
            profile.save(update_fields=["totp_enabled"])
            log_system_action(request, "2FA_ENABLE", "User", request.user.username, "2FA TOTP diaktifkan")
            messages.success(request, "Autentikasi 2 Langkah (2FA TOTP) berhasil diaktifkan!")
            return redirect("security_2fa")
        messages.error(request, "Kode OTP 6 digit tidak sesuai. Pastikan jam perangkat sinkron.")

    issuer = quote("Lectryx UNU Jogja")
    acct = quote(request.user.email or request.user.username)
    otpauth_uri = f"otpauth://totp/{issuer}:{acct}?secret={profile.totp_secret}&issuer={issuer}"
    return render(
        request,
        "auth/security_2fa.html",
        {"profile": profile, "otpauth_uri": otpauth_uri},
    )


def verify_2fa_login_view(request):
    uid = request.session.get("pending_2fa_user_id")
    if not uid:
        return redirect("login")
    user = User.objects.filter(id=uid).first()
    if not user:
        request.session.pop("pending_2fa_user_id", None)
        return redirect("login")

    if request.method == "POST":
        code = (request.POST.get("otp_code") or "").strip()
        prof = StudentProfile.objects.filter(user=user).first()
        if prof and verify_totp(prof.totp_secret, code):
            next_url = request.session.pop("pending_2fa_next", None)
            request.session.pop("pending_2fa_user_id", None)
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            return safe_redirect_url(request, next_url, role_home_url(user))
        messages.error(request, "Kode 2FA (6 digit) tidak valid atau sudah kedaluwarsa.")
    return render(request, "auth/verify_2fa.html", {"pending_user": user})
