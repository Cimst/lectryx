import csv
import io
import os
import random
from datetime import date, timedelta

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import FileResponse, Http404, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from lms.models import (
    AssignmentSubmission,
    CampusFeedPost,
    ChatMessage,
    ClassAssignment,
    ClassroomComment,
    ClassroomPoll,
    ClassroomPost,
    Course,
    CourseGrade,
    CourseSessionPlan,
    GuidanceLog,
    KRSPlan,
    MaterialProgress,
    Notification,
    PollVote,
    Quiz,
    QuizAttempt,
    QuizQuestion,
    Semester,
    StudentProfile,
    ThesisProject,
    TuitionBill,
    VaultItem,
)
from lms.views import (
    ALLOWED_PROOF_EXTS,
    ALLOWED_VAULT_EXTS,
    MAX_PROOF_BYTES,
    MAX_VAULT_BYTES,
    get_selected_semester,
    get_user_role,
    is_safe_http_url,
    mahasiswa_required,
    parse_dt_input,
    staff_required,
    user_can_access_course,
)

User = get_user_model()


def _dosen_or_admin_for_course(user, course: Course) -> bool:
    role = get_user_role(user)
    if role == "ADMIN":
        return True
    if role == "DOSEN":
        return course.lecturer_id == user.id
    return False


# ---------------------------------------------------------------------------
# 1. MODUL SIAKAD & ADMINISTRASI KAMPUS (KRS, KHS/IPK, UKT, KTM/KARTU UJIAN, TA)
# ---------------------------------------------------------------------------
@login_required
def siakad_hub(request):
    """Portal SIAKAD terpadu untuk Mahasiswa (KRS, KHS/IPK, UKT, Kartu Ujian & KTM, Skripsi/Yudisium)."""
    role = get_user_role(request.user)
    tab = (request.GET.get("tab") or "krs").strip().lower()
    if tab not in ("krs", "khs", "ukt", "kartu", "ta"):
        tab = "krs"

    semester = get_selected_semester(request)
    all_semesters = list(Semester.objects.all())
    profile, _ = StudentProfile.objects.get_or_create(user=request.user)

    # 1) KRS Online & Perwalian
    krs_plan = None
    available_courses = []
    krs_conflicts = []
    if semester:
        available_courses = list(semester.courses.select_related("lecturer").all())
        if role == "MAHASISWA":
            krs_plan, _ = KRSPlan.objects.get_or_create(student=request.user, semester=semester)
            if krs_plan.courses.count() == 0 and krs_plan.status == "DRAFT":
                enrolled = list(semester.courses.filter(students=request.user))
                if enrolled:
                    krs_plan.courses.set(enrolled)
            krs_conflicts = krs_plan.detect_schedule_conflicts()

    # 2) KHS, IPS & IPK + Grafik Tren
    grades = list(
        CourseGrade.objects.filter(student=request.user)
        .select_related("course", "course__semester")
        .order_by("course__semester__created_at", "course__code")
    )
    sem_buckets: dict[int, dict] = {}
    for g in grades:
        sid = g.course.semester_id
        if sid not in sem_buckets:
            sem_buckets[sid] = {"semester": g.course.semester, "grades": [], "sks": 0, "bobot": 0.0}
        sem_buckets[sid]["grades"].append(g)
        sem_buckets[sid]["sks"] += g.course.credits
        sem_buckets[sid]["bobot"] += g.grade_point * g.course.credits

    khs_semesters = []
    total_sks_all = 0
    total_bobot_all = 0.0
    for b in sem_buckets.values():
        ips = round(b["bobot"] / b["sks"], 2) if b["sks"] else 0.0
        b["ips"] = ips
        b["bar_pct"] = int(round((ips / 4.0) * 100))
        khs_semesters.append(b)
        total_sks_all += b["sks"]
        total_bobot_all += b["bobot"]
    ipk = round(total_bobot_all / total_sks_all, 2) if total_sks_all else 0.0

    # 3) Keuangan / Tagihan UKT
    bills = list(TuitionBill.objects.filter(student=request.user).select_related("semester"))
    ukt_all_paid = bool(bills) and all(b.status == "LUNAS" for b in bills)
    has_unpaid_bill = any(b.status != "LUNAS" for b in bills)

    # 4) Kartu Ujian (UTS/UAS) & KTM Digital
    enrolled_courses = list(semester.courses.filter(students=request.user)) if semester else []
    exam_card_rows = []
    for c in enrolled_courses:
        summ = c.attendance_summary_for(request.user)
        eligible = (not summ["alert_uas"]) and (not has_unpaid_bill)
        exam_card_rows.append({"course": c, "summary": summ, "eligible": eligible})

    # 5) Skripsi / Magang / KKN & Yudisium
    projects = list(ThesisProject.objects.filter(student=request.user).select_related("advisor").prefetch_related("guidance_logs"))
    lecturers = list(User.objects.filter(profile__role="DOSEN").order_by("first_name", "username"))
    total_guidance_verified = sum(
        p.guidance_logs.filter(is_verified=True).count() for p in projects
    )
    yudisium_checks = [
        {"label": "Status Keuangan UKT Lunas", "ok": ukt_all_paid or not bills, "detail": "Lunas" if (ukt_all_paid or not bills) else "Ada tagihan belum lunas"},
        {"label": "IPK Kumulatif >= 2.75", "ok": ipk >= 2.75, "detail": f"IPK saat ini: {ipk:.2f}"},
        {"label": "Bimbingan Terverifikasi >= 4x", "ok": total_guidance_verified >= 4, "detail": f"{total_guidance_verified} kali terverifikasi"},
        {"label": "Status Tugas Akhir / Skripsi", "ok": any(p.status in ("SIDANG", "LULUS") for p in projects), "detail": projects[0].get_status_display() if projects else "Belum ada pengajuan"},
    ]

    return render(
        request,
        "siakad/index.html",
        {
            "tab": tab,
            "semester": semester,
            "all_semesters": all_semesters,
            "profile": profile,
            "krs_plan": krs_plan,
            "krs_selected_ids": set(krs_plan.courses.values_list("id", flat=True)) if krs_plan else set(),
            "available_courses": available_courses,
            "krs_conflicts": krs_conflicts,
            "khs_semesters": khs_semesters,
            "ipk": ipk,
            "total_sks_all": total_sks_all,
            "bills": bills,
            "ukt_all_paid": ukt_all_paid,
            "has_unpaid_bill": has_unpaid_bill,
            "exam_card_rows": exam_card_rows,
            "projects": projects,
            "lecturers": lecturers,
            "yudisium_checks": yudisium_checks,
        },
    )


@mahasiswa_required
@require_POST
def krs_save_or_submit(request):
    semester = get_selected_semester(request)
    if not semester:
        messages.error(request, "Belum ada semester aktif.")
        return redirect("/siakad/?tab=krs")
    if semester.is_archived:
        return HttpResponseForbidden("Semester arsip bersifat Read-Only.")

    plan, _ = KRSPlan.objects.get_or_create(student=request.user, semester=semester)
    if plan.status == "DISETUJUI":
        messages.error(request, "KRS sudah disetujui dan terkunci.")
        return redirect("/siakad/?tab=krs")

    course_ids = [int(cid) for cid in request.POST.getlist("course_ids") if cid.isdigit()]
    chosen = list(semester.courses.filter(id__in=course_ids))
    total_sks = sum(c.credits for c in chosen)
    if total_sks > plan.max_credits:
        messages.error(request, f"Total SKS ({total_sks}) melebihi batas maksimal ({plan.max_credits} SKS).")
        return redirect("/siakad/?tab=krs")

    plan.courses.set(chosen)
    conflicts = plan.detect_schedule_conflicts()

    # Validasi prasyarat mata kuliah (mahasiswa harus sudah lulus MK prasyarat dengan grade_point >= 1.0)
    passed_ids = set(
        CourseGrade.objects.filter(student=request.user, grade_point__gte=1.0).values_list("course_id", flat=True)
    )
    missing_prereqs = []
    for c in chosen:
        for pre in c.prerequisites.all():
            if pre.id not in passed_ids:
                missing_prereqs.append(f"{c.code} memerlukan prasyarat lulus {pre.code} ({pre.name})")

    action = (request.POST.get("action") or "draft").strip().lower()
    if action == "submit":
        if not chosen:
            messages.error(request, "Pilih minimal satu mata kuliah sebelum mengajukan KRS.")
            return redirect("/siakad/?tab=krs")
        if conflicts:
            messages.error(request, f"KRS tidak dapat diajukan karena jadwal bentrok: {conflicts[0]}")
            return redirect("/siakad/?tab=krs")
        if missing_prereqs:
            messages.error(request, f"KRS ditolak — prasyarat mata kuliah belum terpenuhi: {missing_prereqs[0]}")
            return redirect("/siakad/?tab=krs")
        plan.status = "DIAJUKAN"
        plan.submitted_at = timezone.now()
        plan.save(update_fields=["status", "submitted_at"])
        messages.success(request, f"KRS ({total_sks} SKS) berhasil diajukan untuk persetujuan PA/Admin.")
    else:
        plan.status = "DRAFT"
        plan.save(update_fields=["status"])
        if conflicts:
            messages.error(request, f"Draft tersimpan, namun terdeteksi bentrok jadwal: {conflicts[0]}")
        else:
            messages.success(request, f"Draft KRS ({total_sks} SKS) berhasil disimpan.")
    return redirect("/siakad/?tab=krs")


@staff_required
@require_POST
def admin_review_krs(request, krs_id):
    plan = get_object_or_404(KRSPlan.objects.select_related("student", "semester"), id=krs_id)
    if plan.semester.is_archived:
        return HttpResponseForbidden("Semester arsip bersifat Read-Only.")

    decision = (request.POST.get("decision") or "approve").strip().lower()
    note = (request.POST.get("advisor_note") or "").strip()[:400]
    plan.advisor_note = note
    if decision == "approve":
        conflicts = plan.detect_schedule_conflicts()
        if conflicts:
            messages.error(request, f"KRS gagal disetujui karena bentrok jadwal: {conflicts[0]}")
            return redirect("panel_admin")
        plan.status = "DISETUJUI"
        plan.approved_at = timezone.now()
        plan.approved_by = request.user
        plan.save(update_fields=["status", "approved_at", "approved_by", "advisor_note"])
        # Sinkronkan enrollment mahasiswa pada semester tersebut sesuai KRS disetujui
        for c in plan.courses.all():
            c.students.add(plan.student)
        Notification.objects.create(
            user=plan.student,
            category="KRS_APPROVED",
            title=f"KRS {plan.semester.name} Disetujui",
            message=f"KRS Anda ({plan.total_credits} SKS) telah disetujui dan kelas aktif di jadwal.",
        )
        messages.success(request, f"KRS {plan.student.get_full_name() or plan.student.username} disetujui & kelas disinkronkan.")
    else:
        plan.status = "DITOLAK"
        plan.save(update_fields=["status", "advisor_note"])
        Notification.objects.create(
            user=plan.student,
            category="KRS_REJECTED",
            title=f"KRS {plan.semester.name} Perlu Revisi",
            message=f"KRS Anda ditolak. Catatan: {note or 'Silakan perbaiki pilihan kelas Anda.'}",
        )
        messages.info(request, f"KRS {plan.student.get_full_name() or plan.student.username} ditandai perlu revisi.")
    return redirect("panel_admin")


@mahasiswa_required
@require_POST
def ukt_upload_proof(request, bill_id):
    bill = get_object_or_404(TuitionBill, id=bill_id, student=request.user)
    proof = request.FILES.get("payment_proof")
    if not proof:
        messages.error(request, "Pilih file bukti transfer terlebih dahulu.")
        return redirect("/siakad/?tab=ukt")
    ext = os.path.splitext(proof.name)[1].lower()
    if ext not in ALLOWED_PROOF_EXTS or proof.size > MAX_PROOF_BYTES:
        messages.error(request, "Bukti bayar harus berformat PDF/JPG/PNG/WEBP maksimal 5 MB.")
        return redirect("/siakad/?tab=ukt")
    bill.payment_proof = proof
    bill.status = "MENUNGGU_VERIFIKASI"
    bill.save(update_fields=["payment_proof", "status"])
    messages.success(request, f"Bukti pembayaran {bill.title} berhasil diunggah dan menunggu verifikasi Admin.")
    return redirect("/siakad/?tab=ukt")


@staff_required
@require_POST
def admin_create_bill(request):
    student = get_object_or_404(User, id=request.POST.get("student_id"))
    semester = get_object_or_404(Semester, id=request.POST.get("semester_id"))
    title = (request.POST.get("title") or f"UKT {semester.name}").strip()[:160]
    try:
        amount = max(0, int(request.POST.get("amount") or 3500000))
    except (TypeError, ValueError):
        amount = 3500000
    due_raw = (request.POST.get("due_date") or "").strip()
    try:
        due_date = date.fromisoformat(due_raw)
    except ValueError:
        due_date = timezone.localdate() + timedelta(days=14)
    prof = StudentProfile.objects.filter(user=student).first()
    va = (request.POST.get("virtual_account") or f"88010{(prof.nim if prof and prof.nim else student.id)}").strip()[:40]
    TuitionBill.objects.create(
        student=student, semester=semester, title=title, amount=amount, virtual_account=va, due_date=due_date
    )
    messages.success(request, f"Tagihan {title} untuk {student.get_full_name() or student.username} berhasil dibuat.")
    return redirect("panel_admin")


@staff_required
@require_POST
def admin_verify_bill(request, bill_id):
    bill = get_object_or_404(TuitionBill.objects.select_related("student"), id=bill_id)
    action = (request.POST.get("action") or "lunas").strip().lower()
    if action == "lunas":
        bill.status = "LUNAS"
        bill.paid_at = timezone.now()
        bill.verified_by = request.user
        bill.save(update_fields=["status", "paid_at", "verified_by"])
        Notification.objects.create(
            user=bill.student,
            category="UKT_VERIFIED",
            title=f"Pembayaran Lunas: {bill.title}",
            message="Tagihan UKT Anda telah diverifikasi LUNAS oleh Admin. Kartu Ujian kini dapat dicetak.",
        )
        messages.success(request, f"Tagihan {bill.title} ditandai LUNAS.")
    else:
        bill.status = "BELUM_LUNAS"
        bill.save(update_fields=["status"])
        messages.info(request, f"Verifikasi {bill.title} dikembalikan ke BELUM LUNAS.")
    return redirect("panel_admin")


@mahasiswa_required
@require_POST
def thesis_create(request):
    ptype = (request.POST.get("project_type") or "SKRIPSI").strip().upper()
    if ptype not in ("SKRIPSI", "MAGANG", "KKN"):
        ptype = "SKRIPSI"
    title = (request.POST.get("title") or "").strip()[:240]
    if len(title) < 5:
        messages.error(request, "Judul Skripsi/Magang/KKN minimal 5 karakter.")
        return redirect("/siakad/?tab=ta")
    advisor = None
    advisor_id = (request.POST.get("advisor_id") or "").strip()
    if advisor_id.isdigit():
        advisor = User.objects.filter(id=int(advisor_id), profile__role="DOSEN").first()
    ThesisProject.objects.create(student=request.user, project_type=ptype, title=title, advisor=advisor, status="BIMBINGAN")
    messages.success(request, f"Pengajuan {ptype} berhasil disimpan.")
    return redirect("/siakad/?tab=ta")


@mahasiswa_required
@require_POST
def thesis_add_log(request, project_id):
    project = get_object_or_404(ThesisProject, id=project_id, student=request.user)
    topic = (request.POST.get("topic") or "").strip()[:200]
    notes = (request.POST.get("notes") or "").strip()
    if not topic:
        messages.error(request, "Topik bimbingan wajib diisi.")
        return redirect("/siakad/?tab=ta")
    GuidanceLog.objects.create(project=project, topic=topic, notes=notes)
    messages.success(request, "Catatan logbook bimbingan berhasil ditambahkan.")
    return redirect("/siakad/?tab=ta")


@login_required
@require_POST
def verify_guidance_log(request, log_id):
    log = get_object_or_404(GuidanceLog.objects.select_related("project"), id=log_id)
    role = get_user_role(request.user)
    if role != "ADMIN" and not (role == "DOSEN" and log.project.advisor_id == request.user.id):
        return HttpResponseForbidden("Hanya Admin atau Dosen Pembimbing yang dapat memverifikasi bimbingan.")
    log.is_verified = True
    log.advisor_feedback = (request.POST.get("advisor_feedback") or "Disetujui untuk lanjut ke tahap berikutnya.").strip()[:400]
    log.save(update_fields=["is_verified", "advisor_feedback"])
    new_status = (request.POST.get("project_status") or "").strip().upper()
    if new_status in ("PENGAJUAN", "BIMBINGAN", "SEMINAR", "SIDANG", "LULUS"):
        log.project.status = new_status
        log.project.save(update_fields=["status"])
    messages.success(request, "Logbook bimbingan diverifikasi.")
    return redirect("panel_admin" if role == "ADMIN" else "dosen_workspace")


# ---------------------------------------------------------------------------
# 2. MODUL LMS LENGKAP: RPS/BAP/LIVE, TUGAS & GRADING, CBT, FORUM REPLY & POLL, PROGRESS
# ---------------------------------------------------------------------------
@login_required
def dosen_workspace(request):
    """Pusat Kelola Kelas Dosen (RPS/BAP + Link Meet, Tugas & Grading, Kuis CBT, Input Nilai KHS)."""
    role = get_user_role(request.user)
    if role not in ("DOSEN", "ADMIN"):
        return HttpResponseForbidden("Halaman ini khusus Dosen atau Admin.")

    semester = get_selected_semester(request)
    if role == "ADMIN":
        courses = list(semester.courses.select_related("lecturer").prefetch_related("students") if semester else Course.objects.all())
    else:
        courses = list(
            (semester.courses.filter(lecturer=request.user) if semester else Course.objects.filter(lecturer=request.user))
            .prefetch_related("students")
        )

    selected_id = (request.GET.get("course_id") or "").strip()
    active_course = None
    if selected_id.isdigit():
        active_course = next((c for c in courses if c.id == int(selected_id)), None)
    if not active_course and courses:
        active_course = courses[0]

    sessions = list(active_course.session_plans.all()) if active_course else []
    assignments = (
        list(active_course.assignments.prefetch_related("submissions__student")) if active_course else []
    )
    quizzes = list(active_course.quizzes.prefetch_related("questions", "attempts__student")) if active_course else []
    grades = (
        {g.student_id: g for g in CourseGrade.objects.filter(course=active_course)}
        if active_course
        else {}
    )
    enrolled_students = list(active_course.students.select_related("profile")) if active_course else []
    student_grade_rows = [
        {"student": s, "grade": grades.get(s.id), "att": active_course.attendance_summary_for(s)}
        for s in enrolled_students
    ]
    vault_items = list(active_course.vault_items.prefetch_related("completions__student")) if active_course else []
    advised_logs = list(
        GuidanceLog.objects.filter(project__advisor=request.user, is_verified=False).select_related("project", "project__student")
    ) if role == "DOSEN" else []

    return render(
        request,
        "dosen/workspace.html",
        {
            "courses": courses,
            "active_course": active_course,
            "sessions": sessions,
            "assignments": assignments,
            "quizzes": quizzes,
            "student_grade_rows": student_grade_rows,
            "vault_items": vault_items,
            "advised_logs": advised_logs,
            "meetings_range": range(1, 17),
        },
    )


@login_required
@require_POST
def save_session_plan(request, course_id):
    """Dosen/Admin menyimpan RPS, tautan Video Conference (Zoom/Meet), dan Berita Acara Perkuliahan (BAP)."""
    course = get_object_or_404(Course.objects.select_related("semester"), id=course_id)
    if not _dosen_or_admin_for_course(request.user, course):
        return HttpResponseForbidden("Anda tidak berhak mengelola RPS/BAP kelas ini.")
    if course.semester.is_archived:
        return HttpResponseForbidden("Semester arsip bersifat Read-Only.")

    try:
        meeting_no = max(1, min(16, int(request.POST.get("meeting_no") or 1)))
    except (TypeError, ValueError):
        meeting_no = 1
    topic = (request.POST.get("topic") or f"Pertemuan {meeting_no}").strip()[:200]
    rps_objectives = (request.POST.get("rps_objectives") or "").strip()
    meeting_url = (request.POST.get("meeting_url") or "").strip()
    bap_summary = (request.POST.get("bap_summary") or "").strip()

    if meeting_url and not is_safe_http_url(meeting_url):
        messages.error(request, "Tautan video conference harus berupa URL http:// atau https:// yang valid.")
        return redirect(f"/dosen/kelas/?course_id={course.id}")

    defaults = {
        "topic": topic,
        "rps_objectives": rps_objectives,
        "meeting_url": meeting_url,
        "bap_summary": bap_summary,
    }
    if bap_summary:
        defaults["bap_filled_by"] = request.user
        defaults["bap_filled_at"] = timezone.now()

    CourseSessionPlan.objects.update_or_create(course=course, meeting_no=meeting_no, defaults=defaults)
    messages.success(request, f"RPS & BAP {course.code} Pertemuan {meeting_no} berhasil disimpan.")
    return redirect(f"/dosen/kelas/?course_id={course.id}")


@login_required
@require_POST
def create_class_assignment(request, course_id):
    course = get_object_or_404(Course.objects.select_related("semester"), id=course_id)
    if not _dosen_or_admin_for_course(request.user, course):
        return HttpResponseForbidden("Hanya Dosen pengampu atau Admin yang dapat membuat tugas kelas.")
    if course.semester.is_archived:
        return HttpResponseForbidden("Semester arsip bersifat Read-Only.")

    title = (request.POST.get("title") or "").strip()[:200]
    description = (request.POST.get("description") or "").strip()
    due_date = parse_dt_input(request.POST.get("due_date") or "")
    if not title:
        messages.error(request, "Judul tugas wajib diisi.")
        return redirect(f"/dosen/kelas/?course_id={course.id}")

    ClassAssignment.objects.create(
        course=course, created_by=request.user, title=title, description=description, due_date=due_date
    )
    messages.success(request, f'Tugas "{title}" berhasil diterbitkan untuk kelas {course.code}.')
    return redirect(f"/dosen/kelas/?course_id={course.id}")


@mahasiswa_required
@require_POST
def submit_class_assignment(request, assignment_id):
    assignment = get_object_or_404(ClassAssignment.objects.select_related("course", "course__semester"), id=assignment_id)
    if assignment.course.semester.is_archived:
        return HttpResponseForbidden("Semester arsip bersifat Read-Only.")
    if not assignment.course.students.filter(id=request.user.id).exists():
        return HttpResponseForbidden("Anda tidak terdaftar pada kelas ini.")

    answer_text = (request.POST.get("answer_text") or "").strip()
    upload = request.FILES.get("attachment")
    if upload:
        ext = os.path.splitext(upload.name)[1].lower()
        if ext not in ALLOWED_VAULT_EXTS or upload.size > MAX_VAULT_BYTES:
            messages.error(request, "Format lampiran tidak didukung atau melebihi 15 MB.")
            return redirect(f"/kelas/{assignment.course_id}/")
    if not answer_text and not upload:
        messages.error(request, "Isi jawaban teks atau unggah file tugas Anda.")
        return redirect(f"/kelas/{assignment.course_id}/")

    defaults = {"answer_text": answer_text}
    if upload:
        defaults["attachment"] = upload
    AssignmentSubmission.objects.update_or_create(assignment=assignment, student=request.user, defaults=defaults)
    messages.success(request, f'Jawaban tugas "{assignment.title}" berhasil dikumpulkan.')
    return redirect(f"/kelas/{assignment.course_id}/")


@login_required
def download_submission_file(request, sub_id):
    sub = get_object_or_404(AssignmentSubmission.objects.select_related("assignment__course"), id=sub_id)
    if not sub.attachment:
        raise Http404("Lampiran tidak ditemukan.")
    if sub.student_id != request.user.id and not _dosen_or_admin_for_course(request.user, sub.assignment.course):
        return HttpResponseForbidden("Anda tidak berhak mengunduh lampiran tugas ini.")
    return FileResponse(sub.attachment.open("rb"), as_attachment=True, filename=sub.attachment_name)


@login_required
@require_POST
def grade_assignment_submission(request, sub_id):
    sub = get_object_or_404(AssignmentSubmission.objects.select_related("assignment", "assignment__course", "student"), id=sub_id)
    course = sub.assignment.course
    if not _dosen_or_admin_for_course(request.user, course):
        return HttpResponseForbidden("Hanya Dosen pengampu atau Admin yang dapat menilai tugas.")

    # Mendukung penilaian rubrik multi-kriteria (Konten 40%, Kerapian 30%, Ketepatan 30%) atau nilai langsung
    r_konten = (request.POST.get("rubric_konten") or "").strip()
    r_kerapian = (request.POST.get("rubric_kerapian") or "").strip()
    r_ketepatan = (request.POST.get("rubric_ketepatan") or "").strip()
    rubric_scores = {}
    if r_konten and r_kerapian and r_ketepatan:
        try:
            k = max(0.0, min(100.0, float(r_konten)))
            r = max(0.0, min(100.0, float(r_kerapian)))
            t = max(0.0, min(100.0, float(r_ketepatan)))
            score = round(0.40 * k + 0.30 * r + 0.30 * t, 2)
            rubric_scores = {"konten": k, "kerapian": r, "ketepatan": t}
        except (TypeError, ValueError):
            messages.error(request, "Nilai rubrik harus berupa angka 0–100.")
            return redirect(f"/dosen/kelas/?course_id={course.id}")
    else:
        try:
            score = max(0.0, min(100.0, float(request.POST.get("score") or 0)))
        except (TypeError, ValueError):
            messages.error(request, "Nilai harus berupa angka 0–100.")
            return redirect(f"/dosen/kelas/?course_id={course.id}")

    sub.score = score
    sub.rubric_scores = rubric_scores
    sub.feedback = (request.POST.get("feedback") or "").strip()[:500]
    sub.graded_by = request.user
    sub.graded_at = timezone.now()
    sub.save(update_fields=["score", "rubric_scores", "feedback", "graded_by", "graded_at"])

    Notification.objects.create(
        user=sub.student,
        category="ASSIGNMENT_GRADED",
        title=f"Tugas Dinilai: {sub.assignment.title}",
        message=f"Nilai Anda: {score:.1f}/100. Catatan: {sub.feedback or 'Bagus!'}",
    )
    messages.success(request, f"Nilai {score:.1f} tersimpan untuk {sub.student.get_full_name() or sub.student.username}.")
    return redirect(f"/dosen/kelas/?course_id={course.id}")


@login_required
@require_POST
def save_course_grade(request, course_id):
    """Dosen pengampu / Admin input nilai KHS (Tugas, UTS, UAS, Kehadiran -> otomatis huruf & bobot IPK)."""
    course = get_object_or_404(Course.objects.select_related("semester"), id=course_id)
    if not _dosen_or_admin_for_course(request.user, course):
        return HttpResponseForbidden("Hanya Dosen pengampu atau Admin yang dapat menginput nilai KHS.")
    if course.semester.is_archived:
        return HttpResponseForbidden("Semester arsip bersifat Read-Only.")

    student = get_object_or_404(User, id=request.POST.get("student_id"))

    def _f(key: str, default: float = 0.0) -> float:
        try:
            return max(0.0, min(100.0, float(request.POST.get(key) or default)))
        except (TypeError, ValueError):
            return default

    att_ratio = course.attendance_summary_for(student)["ratio_exact"]
    grade, _ = CourseGrade.objects.update_or_create(
        student=student,
        course=course,
        defaults={
            "tugas_score": _f("tugas_score", 0.0),
            "uts_score": _f("uts_score", 0.0),
            "uas_score": _f("uas_score", 0.0),
            "kehadiran_score": _f("kehadiran_score", att_ratio),
            "updated_by": request.user,
        },
    )
    messages.success(
        request,
        f"Nilai KHS {student.get_full_name() or student.username} ({course.code}): {grade.final_score} ({grade.letter_grade}).",
    )
    return redirect(f"/dosen/kelas/?course_id={course.id}")


# ---------------------------------------------------------------------------
# KUIS & UJIAN ONLINE (CBT)
# ---------------------------------------------------------------------------
@login_required
def cbt_list(request):
    role = get_user_role(request.user)
    semester = get_selected_semester(request)
    if role == "ADMIN":
        courses = list(semester.courses.all() if semester else Course.objects.all())
    elif role == "DOSEN":
        courses = list(semester.courses.filter(lecturer=request.user) if semester else Course.objects.filter(lecturer=request.user))
    else:
        courses = list(semester.courses.filter(students=request.user) if semester else Course.objects.filter(students=request.user))

    quizzes = list(
        Quiz.objects.filter(course__in=courses)
        .select_related("course")
        .prefetch_related("questions", "attempts")
    )
    attempts_by_quiz = {}
    if role == "MAHASISWA":
        for att in QuizAttempt.objects.filter(student=request.user, quiz__in=quizzes):
            attempts_by_quiz[att.quiz_id] = att

    quiz_cards = [{"quiz": q, "my_attempt": attempts_by_quiz.get(q.id)} for q in quizzes]
    return render(request, "cbt/index.html", {"quiz_cards": quiz_cards, "courses": courses, "user_role": role})


@login_required
@require_POST
def cbt_create_quiz(request, course_id):
    course = get_object_or_404(Course.objects.select_related("semester"), id=course_id)
    if not _dosen_or_admin_for_course(request.user, course):
        return HttpResponseForbidden("Hanya Dosen pengampu atau Admin yang dapat membuat kuis CBT.")
    title = (request.POST.get("title") or "").strip()[:200]
    description = (request.POST.get("description") or "").strip()
    try:
        duration = max(5, min(180, int(request.POST.get("duration_minutes") or 20)))
    except (TypeError, ValueError):
        duration = 20
    try:
        max_attempts = max(1, min(10, int(request.POST.get("max_attempts") or 1)))
    except (TypeError, ValueError):
        max_attempts = 1
    shuffle = request.POST.get("shuffle_questions") == "on"
    start_raw = (request.POST.get("start_at") or "").strip()
    end_raw = (request.POST.get("end_at") or "").strip()
    start_at = parse_dt_input(start_raw) if start_raw else None
    end_at = parse_dt_input(end_raw) if end_raw else None
    if not title:
        messages.error(request, "Judul kuis wajib diisi.")
        return redirect(f"/dosen/kelas/?course_id={course.id}")
    Quiz.objects.create(
        course=course, created_by=request.user, title=title, description=description,
        duration_minutes=duration, shuffle_questions=shuffle, max_attempts=max_attempts,
        start_at=start_at, end_at=end_at,
    )
    messages.success(request, f'Kuis CBT "{title}" berhasil dibuat (maks {max_attempts}x percobaan).')
    return redirect(f"/dosen/kelas/?course_id={course.id}")


@login_required
@require_POST
def cbt_add_question(request, quiz_id):
    quiz = get_object_or_404(Quiz.objects.select_related("course"), id=quiz_id)
    if not _dosen_or_admin_for_course(request.user, quiz.course):
        return HttpResponseForbidden("Hanya Dosen pengampu atau Admin yang dapat menambah soal.")
    prompt = (request.POST.get("prompt") or "").strip()
    q_type = (request.POST.get("q_type") or "PG").strip().upper()
    if q_type not in ("PG", "ESAI"):
        q_type = "PG"
    if not prompt:
        messages.error(request, "Pertanyaan soal wajib diisi.")
        return redirect(f"/dosen/kelas/?course_id={quiz.course_id}")
    try:
        points = max(1, min(100, int(request.POST.get("points") or 10)))
    except (TypeError, ValueError):
        points = 10
    img = request.FILES.get("image")
    if img:
        ext = os.path.splitext(img.name)[1].lower()
        if ext not in {".jpg", ".jpeg", ".png", ".webp"} or img.size > MAX_PROOF_BYTES:
            messages.error(request, "Gambar soal harus JPG/PNG/WEBP maksimal 5 MB.")
            return redirect(f"/dosen/kelas/?course_id={quiz.course_id}")
    QuizQuestion.objects.create(
        quiz=quiz,
        q_type=q_type,
        prompt=prompt,
        image=img,
        option_a=(request.POST.get("option_a") or "").strip()[:255],
        option_b=(request.POST.get("option_b") or "").strip()[:255],
        option_c=(request.POST.get("option_c") or "").strip()[:255],
        option_d=(request.POST.get("option_d") or "").strip()[:255],
        correct_option=(request.POST.get("correct_option") or "A").strip().upper()[:1],
        points=points,
        order=quiz.questions.count() + 1,
    )
    messages.success(request, f'Soal baru ditambahkan ke kuis "{quiz.title}".')
    return redirect(f"/dosen/kelas/?course_id={quiz.course_id}")


@login_required
@require_POST
def cbt_import_csv(request, quiz_id):
    """Impor soal CBT massal via CSV (q_type,prompt,option_a,option_b,option_c,option_d,correct_option,points)."""
    quiz = get_object_or_404(Quiz.objects.select_related("course"), id=quiz_id)
    if not _dosen_or_admin_for_course(request.user, quiz.course):
        return HttpResponseForbidden("Hanya Dosen pengampu atau Admin yang dapat mengimpor soal.")
    f = request.FILES.get("csv_file")
    if not f:
        messages.error(request, "Pilih file CSV soal terlebih dahulu.")
        return redirect(f"/dosen/kelas/?course_id={quiz.course_id}")
    try:
        text = f.read().decode("utf-8-sig")
    except UnicodeDecodeError:
        messages.error(request, "File CSV harus berformat UTF-8.")
        return redirect(f"/dosen/kelas/?course_id={quiz.course_id}")
    reader = csv.DictReader(io.StringIO(text))
    added = 0
    order_start = quiz.questions.count()
    for row in reader:
        prompt = (row.get("prompt") or "").strip()
        if not prompt:
            continue
        q_type = (row.get("q_type") or "PG").strip().upper()
        if q_type not in ("PG", "ESAI"):
            q_type = "PG"
        try:
            pts = max(1, min(100, int(row.get("points") or 10)))
        except (TypeError, ValueError):
            pts = 10
        order_start += 1
        QuizQuestion.objects.create(
            quiz=quiz,
            q_type=q_type,
            prompt=prompt,
            option_a=(row.get("option_a") or "").strip()[:255],
            option_b=(row.get("option_b") or "").strip()[:255],
            option_c=(row.get("option_c") or "").strip()[:255],
            option_d=(row.get("option_d") or "").strip()[:255],
            correct_option=(row.get("correct_option") or "A").strip().upper()[:1],
            points=pts,
            order=order_start,
        )
        added += 1
    messages.success(request, f'{added} soal berhasil diimpor ke kuis "{quiz.title}".')
    return redirect(f"/dosen/kelas/?course_id={quiz.course_id}")


@login_required
@require_POST
def cbt_grade_essay(request, attempt_id):
    """Dosen/Admin menilai jawaban esai pada QuizAttempt & menjumlahkan ke skor akhir."""
    attempt = get_object_or_404(QuizAttempt.objects.select_related("quiz", "quiz__course", "student"), id=attempt_id)
    if not _dosen_or_admin_for_course(request.user, attempt.quiz.course):
        return HttpResponseForbidden("Hanya Dosen pengampu atau Admin yang dapat mengoreksi esai.")

    questions = list(attempt.quiz.questions.all())
    pg_score = 0.0
    essay_score = 0.0
    essay_map = dict(attempt.essay_scores_json or {})
    for q in questions:
        if q.q_type == "PG":
            ans = (attempt.answers_json or {}).get(str(q.id), "")
            if ans.upper() == (q.correct_option or "").upper():
                pg_score += q.points
        else:
            raw = request.POST.get(f"essay_{q.id}")
            if raw is not None and raw.strip() != "":
                try:
                    val = max(0.0, min(float(q.points), float(raw)))
                except (TypeError, ValueError):
                    val = 0.0
                essay_map[str(q.id)] = val
            essay_score += float(essay_map.get(str(q.id), 0.0))

    attempt.essay_scores_json = essay_map
    attempt.score = round(pg_score + essay_score, 2)
    attempt.is_graded = True
    attempt.save(update_fields=["essay_scores_json", "score", "is_graded"])
    Notification.objects.create(
        user=attempt.student,
        category="CBT_GRADED",
        title=f"Hasil Ujian CBT: {attempt.quiz.title}",
        message=f"Skor akhir Anda (PG + Esai): {attempt.score:.1f} / {attempt.max_score:.1f}.",
    )
    messages.success(request, f"Koreksi esai tersimpan. Skor akhir: {attempt.score:.1f}/{attempt.max_score:.1f}.")
    return redirect(f"/dosen/kelas/?course_id={attempt.quiz.course_id}")


@mahasiswa_required
def cbt_take_quiz(request, quiz_id):
    quiz = get_object_or_404(Quiz.objects.select_related("course"), id=quiz_id, is_published=True)
    if not quiz.course.students.filter(id=request.user.id).exists():
        return HttpResponseForbidden("Anda tidak terdaftar pada mata kuliah ini.")

    now = timezone.now()
    if quiz.start_at and now < quiz.start_at:
        messages.error(request, f'Ujian "{quiz.title}" belum dibuka.')
        return redirect("cbt_list")
    if quiz.end_at and now > quiz.end_at:
        messages.error(request, f'Waktu pengerjaan ujian "{quiz.title}" sudah berakhir.')
        return redirect("cbt_list")

    attempts_count = QuizAttempt.objects.filter(quiz=quiz, student=request.user).count()
    existing = QuizAttempt.objects.filter(quiz=quiz, student=request.user).first()
    if attempts_count >= quiz.max_attempts:
        messages.error(request, f'Anda sudah mencapai batas maksimal {quiz.max_attempts}x percobaan untuk "{quiz.title}".')
        return redirect("cbt_list")

    questions = list(quiz.questions.all())

    if request.method == "POST":
        answers = {}
        earned = 0.0
        max_pts = 0.0
        has_essay = False
        for q in questions:
            max_pts += q.points
            ans = (request.POST.get(f"q_{q.id}") or "").strip()
            answers[str(q.id)] = ans
            if q.q_type == "PG":
                if ans.upper() == (q.correct_option or "").upper():
                    earned += q.points
            else:
                has_essay = True

        try:
            tab_switches = max(0, min(999, int(request.POST.get("tab_switch_count") or 0)))
        except (TypeError, ValueError):
            tab_switches = 0

        with transaction.atomic():
            attempt = QuizAttempt.objects.create(
                quiz=quiz,
                student=request.user,
                submitted_at=timezone.now(),
                score=round(earned, 2),
                max_score=round(max_pts, 2),
                answers_json=answers,
                tab_switch_count=tab_switches,
                is_graded=not has_essay,
            )
        msg = f'Kuis "{quiz.title}" selesai! Skor sementara: {attempt.score:.0f} / {attempt.max_score:.0f}.'
        if tab_switches > 0:
            msg += f" (Tercatat {tab_switches}x pindah tab layar)."
        messages.success(request, msg)
        return redirect("cbt_list")

    if quiz.shuffle_questions and len(questions) > 1:
        rng = random.Random(f"{quiz.id}:{request.user.id}")
        rng.shuffle(questions)

    return render(
        request,
        "cbt/take.html",
        {"quiz": quiz, "questions": questions, "existing": existing},
    )


# ---------------------------------------------------------------------------
# FORUM DISKUSI BERTINGKAT, POLLING KELAS & COMPLETION TRACKING MATERI
# ---------------------------------------------------------------------------
@login_required
@require_POST
def create_post_comment(request, post_id):
    post = get_object_or_404(ClassroomPost.objects.select_related("course", "course__semester"), id=post_id)
    if post.course.semester.is_archived:
        return HttpResponseForbidden("Semester arsip bersifat Read-Only.")
    if not user_can_access_course(request.user, post.course):
        return HttpResponseForbidden("Anda tidak terdaftar pada kelas ini.")
    content = (request.POST.get("content") or "").strip()
    if not content:
        return redirect(f"/kelas/{post.course_id}/")
    parent = None
    parent_id = (request.POST.get("parent_id") or "").strip()
    if parent_id.isdigit():
        parent = ClassroomComment.objects.filter(id=int(parent_id), post=post).first()
    ClassroomComment.objects.create(post=post, parent=parent, author=request.user, content=content)
    messages.success(request, "Balasan komentar berhasil dikirim.")
    return redirect(f"/kelas/{post.course_id}/")


@login_required
@require_POST
def create_class_poll(request, course_id):
    course = get_object_or_404(Course.objects.select_related("semester"), id=course_id)
    if course.semester.is_archived:
        return HttpResponseForbidden("Semester arsip bersifat Read-Only.")
    if not user_can_access_course(request.user, course):
        return HttpResponseForbidden("Anda tidak terdaftar pada kelas ini.")
    question = (request.POST.get("question") or "").strip()[:240]
    raw_opts = [o.strip()[:120] for o in (request.POST.get("options") or "").splitlines() if o.strip()]
    if not question or len(raw_opts) < 2:
        messages.error(request, "Isi pertanyaan polling dan minimal 2 pilihan (pisahkan per baris).")
        return redirect(f"/kelas/{course.id}/")
    ClassroomPoll.objects.create(course=course, author=request.user, question=question, options_json=raw_opts[:6])
    messages.success(request, "Polling kelas berhasil diterbitkan.")
    return redirect(f"/kelas/{course.id}/")


@login_required
@require_POST
def vote_class_poll(request, poll_id):
    poll = get_object_or_404(ClassroomPoll.objects.select_related("course"), id=poll_id, is_active=True)
    if not user_can_access_course(request.user, poll.course):
        return HttpResponseForbidden("Anda tidak terdaftar pada kelas ini.")
    try:
        idx = int(request.POST.get("option_index"))
    except (TypeError, ValueError):
        return redirect(f"/kelas/{poll.course_id}/")
    if 0 <= idx < len(poll.options_json):
        PollVote.objects.update_or_create(poll=poll, voter=request.user, defaults={"option_index": idx})
        messages.success(request, "Suara polling Anda tercatat.")
    return redirect(f"/kelas/{poll.course_id}/")


@login_required
@require_POST
def toggle_material_progress(request, item_id):
    item = get_object_or_404(VaultItem.objects.select_related("course"), id=item_id)
    if not user_can_access_course(request.user, item.course):
        return HttpResponseForbidden("Anda tidak terdaftar pada kelas ini.")
    existing = MaterialProgress.objects.filter(item=item, student=request.user).first()
    if existing:
        existing.delete()
        completed = False
    else:
        MaterialProgress.objects.create(item=item, student=request.user)
        completed = True
    if request.headers.get("Accept", "").startswith("application/json"):
        return JsonResponse({"ok": True, "completed": completed})
    return redirect(f"/vault/course/{item.course_id}/")


# ---------------------------------------------------------------------------
# 3. EKOSISTEM: FEED SOSIAL KAMPUS & INFO BEASISWA + CHAT GRUP REAL-TIME POLLING
# ---------------------------------------------------------------------------
@login_required
def campus_feed_view(request):
    cat = (request.GET.get("category") or "ALL").strip().upper()
    qs = CampusFeedPost.objects.select_related("author").prefetch_related("likes")
    if cat in ("PENGUMUMAN", "BEASISWA", "LOMBA", "MAGANG"):
        qs = qs.filter(category=cat)
    posts = list(qs[:40])
    liked_ids = set(
        CampusFeedPost.objects.filter(likes=request.user).values_list("id", flat=True)
    )
    return render(
        request,
        "feed/index.html",
        {
            "posts": posts,
            "active_category": cat,
            "liked_ids": liked_ids,
            "categories": CampusFeedPost.CATEGORY_CHOICES,
        },
    )


@login_required
@require_POST
def create_campus_feed_post(request):
    role = get_user_role(request.user)
    if role not in ("ADMIN", "DOSEN"):
        return HttpResponseForbidden("Hanya Admin atau Dosen yang dapat menerbitkan pengumuman/info kampus.")
    category = (request.POST.get("category") or "PENGUMUMAN").strip().upper()
    if category not in ("PENGUMUMAN", "BEASISWA", "LOMBA", "MAGANG"):
        category = "PENGUMUMAN"
    title = (request.POST.get("title") or "").strip()[:200]
    body = (request.POST.get("body") or "").strip()
    external_url = (request.POST.get("external_url") or "").strip()
    if external_url and not is_safe_http_url(external_url):
        messages.error(request, "Tautan eksternal harus berupa URL http:// atau https://.")
        return redirect("campus_feed")
    if not title or not body:
        messages.error(request, "Judul dan isi informasi wajib diisi.")
        return redirect("campus_feed")
    CampusFeedPost.objects.create(
        author=request.user,
        category=category,
        title=title,
        body=body,
        external_url=external_url,
        is_pinned=(request.POST.get("is_pinned") == "on" and role == "ADMIN"),
    )
    messages.success(request, "Informasi berhasil dipublikasikan ke Feed Kampus.")
    return redirect("campus_feed")


@login_required
@require_POST
def toggle_feed_like(request, post_id):
    post = get_object_or_404(CampusFeedPost, id=post_id)
    if post.likes.filter(id=request.user.id).exists():
        post.likes.remove(request.user)
    else:
        post.likes.add(request.user)
    return redirect("campus_feed")


@login_required
def chat_messages_partial(request):
    """Endpoint HTMX polling tiap 3 detik untuk Chat Grup Kelas bersama (tanpa broker berbayar)."""
    channel = (request.GET.get("channel") or "dosen:pa").strip()
    if channel.startswith("course:") and channel.split(":", 1)[1].isdigit():
        cid = int(channel.split(":", 1)[1])
        course = get_object_or_404(Course, id=cid)
        if not user_can_access_course(request.user, course):
            return HttpResponseForbidden("Anda tidak terdaftar pada grup kelas ini.")
        msgs = list(ChatMessage.objects.filter(channel_key=channel).exclude(deleted_for=request.user).select_related("user"))
    else:
        msgs = list(ChatMessage.objects.filter(user=request.user, channel_key=channel).exclude(deleted_for=request.user).select_related("user"))
    return render(request, "partials/chat_messages.html", {"messages_list": msgs})
