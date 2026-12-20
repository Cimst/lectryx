import csv
import hashlib
import hmac
import io
import json
import math
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404, HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from lms.models import (
    CampusCommunity,
    ChatMessage,
    CommunityPost,
    Course,
    CourseGrade,
    Faculty,
    IssuedDocument,
    KRSPlan,
    Notification,
    QuizQuestion,
    Semester,
    StudentProfile,
    StudyProgram,
    TuitionBill,
)
from lms.views import (
    _handle_role_login,
    csv_safe,
    get_selected_semester,
    get_user_role,
    staff_required,
    user_can_access_course,
)

User = get_user_model()


# ---------------------------------------------------------------------------
# HELPER: HAVERSINE GPS GEOFENCING & PURE-PYTHON PDF 1.4 GENERATOR
# ---------------------------------------------------------------------------
def haversine_distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    return 2.0 * r * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def _pdf_escape(text: str) -> str:
    clean = "".join(ch if 32 <= ord(ch) <= 126 else " " for ch in str(text))
    return clean.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_official_pdf_bytes(title: str, lines: list[str]) -> bytes:
    """Generator PDF 1.4 resmi zero-dependency (100% gratis, ber-kop surat + kode verifikasi)."""
    stream_cmds = ["BT", "/F1 14 Tf", "50 790 Td", f"({_pdf_escape(title)}) Tj", "/F1 10 Tf", "0 -22 Td"]
    for ln in lines[:42]:
        stream_cmds.append(f"({_pdf_escape(ln[:95])}) Tj")
        stream_cmds.append("0 -15 Td")
    stream_cmds.append("ET")
    content = "\n".join(stream_cmds).encode("latin-1", errors="ignore")

    objs = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n",
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        f"5 0 obj\n<< /Length {len(content)} >>\nstream\n".encode("ascii") + content + b"\nendstream\nendobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii"))
    return bytes(out)


# ---------------------------------------------------------------------------
# 1. MULTI-PRODI/FAKULTAS, IMPOR CSV MASSAL & EKSPOR PDDIKTI NEO FEEDER
# ---------------------------------------------------------------------------
@staff_required
@require_POST
def admin_create_program(request):
    fac_code = (request.POST.get("faculty_code") or "FTI").strip().upper()[:16]
    fac_name = (request.POST.get("faculty_name") or "Fakultas Teknologi Informasi").strip()[:120]
    prodi_code = (request.POST.get("program_code") or "").strip().upper()[:16]
    prodi_name = (request.POST.get("program_name") or "").strip()[:120]
    if not prodi_code or not prodi_name:
        messages.error(request, "Kode dan nama program studi wajib diisi.")
        return redirect("panel_admin")
    fac, _ = Faculty.objects.get_or_create(code=fac_code, defaults={"name": fac_name})
    StudyProgram.objects.update_or_create(code=prodi_code, defaults={"faculty": fac, "name": prodi_name})
    messages.success(request, f"Program Studi {prodi_code} — {prodi_name} ({fac.code}) tersimpan.")
    return redirect("panel_admin")


@staff_required
@require_POST
def admin_import_students_csv(request):
    """Impor massal mahasiswa dari CSV (username,email,full_name,nim,program_study,password)."""
    f = request.FILES.get("csv_file")
    if not f:
        messages.error(request, "Pilih file CSV mahasiswa terlebih dahulu.")
        return redirect("panel_admin")
    try:
        text = f.read().decode("utf-8-sig")
    except UnicodeDecodeError:
        messages.error(request, "File CSV harus berformat UTF-8.")
        return redirect("panel_admin")

    reader = csv.DictReader(io.StringIO(text))
    created_cnt = 0
    for row in reader:
        username = (row.get("username") or "").strip().lower()
        email = (row.get("email") or "").strip().lower()
        if not username or not email:
            continue
        if User.objects.filter(username=username).exists():
            continue
        full_name = (row.get("full_name") or username).strip()
        parts = full_name.split(" ", 1)
        pwd = (row.get("password") or "lectryx2026").strip()
        u = User.objects.create_user(
            username=username,
            email=email,
            password=pwd,
            first_name=parts[0],
            last_name=parts[1] if len(parts) > 1 else "",
            is_staff=False,
        )
        StudentProfile.objects.create(
            user=u,
            role="MAHASISWA",
            nim=(row.get("nim") or "").strip()[:32],
            program_study=(row.get("program_study") or "Informatika — FTI UNU Yogyakarta").strip()[:120],
        )
        created_cnt += 1
    messages.success(request, f"{created_cnt} akun mahasiswa berhasil diimpor dari CSV.")
    return redirect("panel_admin")


@staff_required
@require_POST
def admin_import_grades_csv(request):
    """Impor massal nilai KHS dari CSV (username,course_code,tugas,uts,uas,kehadiran)."""
    f = request.FILES.get("csv_file")
    if not f:
        messages.error(request, "Pilih file CSV nilai terlebih dahulu.")
        return redirect("panel_admin")
    try:
        text = f.read().decode("utf-8-sig")
    except UnicodeDecodeError:
        messages.error(request, "File CSV harus berformat UTF-8.")
        return redirect("panel_admin")

    reader = csv.DictReader(io.StringIO(text))
    updated_cnt = 0
    for row in reader:
        uname = (row.get("username") or "").strip()
        ccode = (row.get("course_code") or "").strip().upper()
        stu = User.objects.filter(username__iexact=uname).first()
        course = Course.objects.filter(code__iexact=ccode).first()
        if not stu or not course or course.semester.is_archived:
            continue
        try:
            tugas = float(row.get("tugas") or 0)
            uts = float(row.get("uts") or 0)
            uas = float(row.get("uas") or 0)
            hadir = float(row.get("kehadiran") or 100)
        except ValueError:
            continue
        CourseGrade.objects.update_or_create(
            student=stu,
            course=course,
            defaults={
                "tugas_score": max(0.0, min(100.0, tugas)),
                "uts_score": max(0.0, min(100.0, uts)),
                "uas_score": max(0.0, min(100.0, uas)),
                "kehadiran_score": max(0.0, min(100.0, hadir)),
                "updated_by": request.user,
            },
        )
        updated_cnt += 1
    messages.success(request, f"{updated_cnt} data nilai KHS berhasil diimpor dari CSV.")
    return redirect("panel_admin")


@staff_required
def admin_export_pddikti_csv(request):
    """Ekspor data standar pelaporan PDDikti / Neo Feeder CSV (dataset=mahasiswa|krs|nilai)."""
    dataset = (request.GET.get("dataset") or "nilai").strip().lower()
    response = HttpResponse(content_type="text/csv; charset=utf-8-sig")
    response["Content-Disposition"] = f'attachment; filename="pddikti_neofeeder_{dataset}.csv"'
    writer = csv.writer(response)

    if dataset == "mahasiswa":
        writer.writerow(["NIM", "Nama_Mahasiswa", "Email", "Program_Studi", "Status"])
        for u in User.objects.filter(is_staff=False).exclude(profile__role__in=["DOSEN", "WALI"]).select_related("profile"):
            prof = getattr(u, "profile", None)
            writer.writerow([
                csv_safe(prof.nim if prof else ""),
                csv_safe(u.get_full_name() or u.username),
                csv_safe(u.email),
                csv_safe(prof.program_study if prof else ""),
                "AKTIF",
            ])
    elif dataset == "krs":
        writer.writerow(["Semester", "NIM", "Nama_Mahasiswa", "Kode_MK", "Nama_MK", "SKS", "Status_KRS"])
        for plan in KRSPlan.objects.select_related("student", "student__profile", "semester").prefetch_related("courses"):
            prof = getattr(plan.student, "profile", None)
            for c in plan.courses.all():
                writer.writerow([
                    csv_safe(plan.semester.name),
                    csv_safe(prof.nim if prof else ""),
                    csv_safe(plan.student.get_full_name() or plan.student.username),
                    csv_safe(c.code),
                    csv_safe(c.name),
                    c.credits,
                    plan.status,
                ])
    else:
        writer.writerow(["Semester", "NIM", "Nama_Mahasiswa", "Kode_MK", "Nama_MK", "SKS", "Nilai_Angka", "Nilai_Huruf", "Nilai_Indeks"])
        for g in CourseGrade.objects.select_related("student", "student__profile", "course", "course__semester"):
            prof = getattr(g.student, "profile", None)
            writer.writerow([
                csv_safe(g.course.semester.name),
                csv_safe(prof.nim if prof else ""),
                csv_safe(g.student.get_full_name() or g.student.username),
                csv_safe(g.course.code),
                csv_safe(g.course.name),
                g.course.credits,
                g.final_score,
                g.letter_grade,
                g.grade_point,
            ])
    return response


# ---------------------------------------------------------------------------
# 2. DOKUMEN PDF RESMI BER-KOP SURAT & QR VERIFIKASI KEASLIAN
# ---------------------------------------------------------------------------
@login_required
def issue_official_document_pdf(request, doc_type: str):
    """Menerbitkan dokumen resmi PDF (KHS / TRANSKRIP / KARTU_UJIAN / SURAT_AKTIF) + kode QR verifikasi."""
    dtype = (doc_type or "KHS").strip().upper()
    if dtype not in ("KHS", "TRANSKRIP", "KARTU_UJIAN", "SURAT_AKTIF", "SKPI"):
        raise Http404("Jenis dokumen tidak dikenali.")

    semester = get_selected_semester(request)
    prof, _ = StudentProfile.objects.get_or_create(user=request.user)
    full_name = request.user.get_full_name() or request.user.username

    doc = IssuedDocument.objects.create(
        student=request.user,
        semester=semester,
        doc_type=dtype,
        title=f"{dict(IssuedDocument.DOC_TYPES)[dtype]} — {full_name}",
        issued_by=request.user,
    )
    verify_url = request.build_absolute_uri(f"/verifikasi-dokumen/{doc.verify_code}/")

    lines = [
        "UNIVERSITAS NAHDLATUL ULAMA YOGYAKARTA — FAKULTAS TEKNOLOGI INFORMASI",
        "======================================================================",
        f"Dokumen       : {dict(IssuedDocument.DOC_TYPES)[dtype]}",
        f"Nama Mahasiswa: {full_name}",
        f"NIM           : {prof.nim or '-'}",
        f"Program Studi : {prof.program_study}",
        f"Semester      : {semester.name if semester else '-'}",
        f"Kode Verif QR : {doc.verify_code}",
        f"URL Verifikasi: {verify_url}",
        "----------------------------------------------------------------------",
    ]
    if dtype in ("KHS", "TRANSKRIP"):
        grades = list(CourseGrade.objects.filter(student=request.user).select_related("course"))
        total_sks = sum(g.course.credits for g in grades)
        total_bobot = sum(g.grade_point * g.course.credits for g in grades)
        ipk = round(total_bobot / total_sks, 2) if total_sks else 0.0
        lines.append(f"Ringkasan     : Total {total_sks} SKS | IPK Kumulatif: {ipk:.2f}")
        for g in grades:
            lines.append(f"  - {g.course.code} {g.course.name[:35]} ({g.course.credits} SKS) : {g.final_score:.1f} [{g.letter_grade}]")
        doc.snapshot_summary = f"Total {total_sks} SKS, IPK {ipk:.2f}"
    elif dtype == "KARTU_UJIAN":
        courses = list(semester.courses.filter(students=request.user)) if semester else []
        unpaid = TuitionBill.objects.filter(student=request.user).exclude(status="LUNAS").exists()
        lines.append(f"Status UKT    : {'BELUM LUNAS' if unpaid else 'LUNAS (SAH)'}")
        for c in courses:
            summ = c.attendance_summary_for(request.user)
            status_txt = "LAYAK" if (not summ["alert_uas"] and not unpaid) else "TIDAK LAYAK"
            lines.append(f"  - {c.code} {c.name[:35]} | Hadir {summ['ratio']}% | {status_txt}")
        doc.snapshot_summary = f"Kartu Ujian {len(courses)} MK, UKT={'Belum Lunas' if unpaid else 'Lunas'}"
    elif dtype == "SKPI":
        from lms.models import SKPIActivity
        acts = list(SKPIActivity.objects.filter(student=request.user, status="TERVERIFIKASI"))
        tot_pts = sum(a.points for a in acts)
        lines.append(f"Total Poin TAK/SKPI: {tot_pts} poin ({len(acts)} kegiatan terverifikasi)")
        for a in acts:
            lines.append(f"  - [{a.category}] {a.title[:45]} ({a.points} poin)")
        doc.snapshot_summary = f"SKPI {len(acts)} kegiatan terverifikasi ({tot_pts} poin)"
    else:
        lines.append("Menerangkan bahwa mahasiswa tersebut benar berstatus AKTIF pada semester ini.")
        doc.snapshot_summary = f"Mahasiswa Aktif Semester {semester.name if semester else '-'}"

    doc.save(update_fields=["snapshot_summary"])
    lines.append("----------------------------------------------------------------------")
    lines.append(f"Diterbitkan secara digital oleh Lectryx pada {timezone.localtime(doc.issued_at).strftime('%d-%m-%Y %H:%M')} WIB")

    pdf_bytes = build_official_pdf_bytes(f"LECTRYX OFFICIAL DOCUMENT — {dtype}", lines)
    resp = HttpResponse(pdf_bytes, content_type="application/pdf")
    resp["Content-Disposition"] = f'attachment; filename="Lectryx_{dtype}_{doc.verify_code}.pdf"'
    return resp


def verify_document_view(request, verify_code: str):
    """Halaman verifikasi publik QR keaslian dokumen PDF resmi Lectryx."""
    doc = IssuedDocument.objects.filter(verify_code__iexact=verify_code.strip()).select_related("student", "student__profile", "semester").first()
    return render(request, "siakad/verify_doc.html", {"doc": doc, "verify_code": verify_code})


# ---------------------------------------------------------------------------
# 3. WEBHOOK PAYMENT GATEWAY VA OTOMATIS (HMAC-SHA256) + SIMULASI LOKAL
# ---------------------------------------------------------------------------
@csrf_exempt
@require_POST
def api_va_payment_webhook(request):
    """Callback otomatis Payment Gateway VA (validasi tanda tangan HMAC-SHA256)."""
    raw_body = request.body
    sig = (request.headers.get("X-Lectryx-Signature") or "").strip()
    expected = hmac.new(settings.SECRET_KEY.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    if not sig or not hmac.compare_digest(expected, sig):
        return JsonResponse({"ok": False, "error": "Tanda tangan webhook tidak valid."}, status=403)

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"ok": False, "error": "Payload JSON tidak valid."}, status=400)

    va = (payload.get("virtual_account") or "").strip()
    amount = int(payload.get("amount") or 0)
    bill = TuitionBill.objects.filter(virtual_account=va).exclude(status="LUNAS").first()
    if not bill:
        return JsonResponse({"ok": False, "error": "Tagihan VA aktif tidak ditemukan."}, status=404)
    if amount < bill.amount:
        return JsonResponse({"ok": False, "error": "Nominal pembayaran kurang dari jumlah tagihan."}, status=400)

    bill.status = "LUNAS"
    bill.paid_at = timezone.now()
    bill.save(update_fields=["status", "paid_at"])
    Notification.objects.create(
        user=bill.student,
        category="UKT_VERIFIED",
        title=f"Pembayaran VA Otomatis Lunas: {bill.title}",
        message=f"Transfer VA {bill.virtual_account} sebesar Rp {amount} terverifikasi otomatis.",
    )
    return JsonResponse({"ok": True, "bill_id": bill.id, "status": bill.status})


@login_required
@require_POST
def simulate_va_payment(request, bill_id):
    """Simulasi pembayaran VA otomatis (khusus mode lokal DEMO_LOGIN_ENABLED=True)."""
    if not getattr(settings, "DEMO_LOGIN_ENABLED", False):
        return HttpResponseForbidden("Simulasi VA hanya aktif pada mode lokal.")
    bill = get_object_or_404(TuitionBill, id=bill_id, student=request.user)
    bill.status = "LUNAS"
    bill.paid_at = timezone.now()
    bill.save(update_fields=["status", "paid_at"])
    Notification.objects.create(
        user=bill.student,
        category="UKT_VERIFIED",
        title=f"VA Lunas Otomatis: {bill.title}",
        message=f"Simulasi pembayaran VA {bill.virtual_account} berhasil diverifikasi otomatis.",
    )
    messages.success(request, f"Pembayaran VA {bill.virtual_account} berhasil diverifikasi LUNAS otomatis!")
    return redirect("/siakad/?tab=ukt")


# ---------------------------------------------------------------------------
# 4. PORTAL ORANG TUA / WALI MAHASISWA (READ-ONLY)
# ---------------------------------------------------------------------------
def wali_login_view(request):
    """Portal login terpisah khusus Orang Tua / Wali Mahasiswa."""
    return _handle_role_login(request, "WALI", "auth/login_wali.html", "wali_portal")


@login_required
def wali_portal_view(request):
    """Dashboard Read-Only Orang Tua / Wali: pantau presensi, IPK/KHS & status UKT anak."""
    if get_user_role(request.user) != "WALI":
        return HttpResponseForbidden("Akses ditolak: halaman ini khusus Portal Orang Tua / Wali.")

    prof = StudentProfile.objects.filter(user=request.user).select_related("ward_student", "ward_student__profile").first()
    ward = prof.ward_student if prof else None
    semester = get_selected_semester(request)
    att_rows = []
    grades = []
    ipk = 0.0
    bills = []

    if ward:
        courses = list(semester.courses.filter(students=ward)) if semester else []
        for c in courses:
            att_rows.append({"course": c, "summary": c.attendance_summary_for(ward)})
        grades = list(CourseGrade.objects.filter(student=ward).select_related("course", "course__semester"))
        tot_sks = sum(g.course.credits for g in grades)
        tot_bobot = sum(g.grade_point * g.course.credits for g in grades)
        ipk = round(tot_bobot / tot_sks, 2) if tot_sks else 0.0
        bills = list(TuitionBill.objects.filter(student=ward).select_related("semester"))

    return render(
        request,
        "wali/portal.html",
        {"ward": ward, "semester": semester, "att_rows": att_rows, "grades": grades, "ipk": ipk, "bills": bills},
    )


# ---------------------------------------------------------------------------
# 5. RUANG KOMUNITAS / UKM / HIMPUNAN & LAMPIRAN CHAT/CBT
# ---------------------------------------------------------------------------
@login_required
def communities_view(request, comm_id=None):
    communities = list(CampusCommunity.objects.prefetch_related("members", "posts__author"))
    selected = next((c for c in communities if c.id == comm_id), communities[0] if communities else None)
    my_comm_ids = set(CampusCommunity.objects.filter(members=request.user).values_list("id", flat=True))
    return render(
        request,
        "communities/index.html",
        {
            "communities": communities,
            "selected": selected,
            "my_comm_ids": my_comm_ids,
            "categories": CampusCommunity.CATEGORY_CHOICES,
        },
    )


@login_required
@require_POST
def create_community(request):
    name = (request.POST.get("name") or "").strip()[:140]
    cat = (request.POST.get("category") or "UKM").strip().upper()
    if cat not in ("UKM", "HIMPUNAN", "BEM", "STUDI"):
        cat = "UKM"
    desc = (request.POST.get("description") or "").strip()
    if not name:
        messages.error(request, "Nama komunitas/UKM wajib diisi.")
        return redirect("communities")
    if CampusCommunity.objects.filter(name__iexact=name).exists():
        messages.error(request, "Nama komunitas sudah terdaftar.")
        return redirect("communities")
    comm = CampusCommunity.objects.create(name=name, category=cat, description=desc, created_by=request.user)
    comm.members.add(request.user)
    messages.success(request, f'Komunitas "{comm.name}" berhasil dibuat.')
    return redirect("community_detail", comm_id=comm.id)


@login_required
@require_POST
def toggle_community_membership(request, comm_id):
    comm = get_object_or_404(CampusCommunity, id=comm_id)
    if comm.members.filter(id=request.user.id).exists():
        comm.members.remove(request.user)
        messages.info(request, f'Anda keluar dari komunitas "{comm.name}".')
    else:
        comm.members.add(request.user)
        messages.success(request, f'Anda bergabung ke komunitas "{comm.name}".')
    return redirect("community_detail", comm_id=comm.id)


@login_required
@require_POST
def create_community_post(request, comm_id):
    comm = get_object_or_404(CampusCommunity, id=comm_id)
    if not comm.members.filter(id=request.user.id).exists() and get_user_role(request.user) != "ADMIN":
        return HttpResponseForbidden("Bergabunglah terlebih dahulu untuk memposting di komunitas ini.")
    title = (request.POST.get("title") or "").strip()[:180]
    content = (request.POST.get("content") or "").strip()
    if title and content:
        CommunityPost.objects.create(community=comm, author=request.user, title=title, content=content)
        messages.success(request, "Kiriman komunitas berhasil dipublikasikan.")
    return redirect("community_detail", comm_id=comm.id)


@login_required
def download_chat_attachment(request, msg_id):
    msg = get_object_or_404(ChatMessage, id=msg_id)
    if not msg.attachment:
        raise Http404("Lampiran chat tidak ditemukan.")
    if msg.channel_key.startswith("course:") and msg.channel_key.split(":", 1)[1].isdigit():
        course = get_object_or_404(Course, id=int(msg.channel_key.split(":", 1)[1]))
        if not user_can_access_course(request.user, course):
            return HttpResponseForbidden("Anda tidak berhak mengunduh lampiran grup kelas ini.")
    elif msg.user_id != request.user.id and get_user_role(request.user) != "ADMIN":
        return HttpResponseForbidden("Akses ditolak.")
    return FileResponse(msg.attachment.open("rb"), as_attachment=True, filename=msg.attachment_name)


@login_required
def serve_cbt_question_image(request, question_id):
    q = get_object_or_404(QuizQuestion.objects.select_related("quiz__course"), id=question_id)
    if not q.image:
        raise Http404("Gambar soal tidak ditemukan.")
    if not user_can_access_course(request.user, q.quiz.course):
        return HttpResponseForbidden("Akses ditolak.")
    return FileResponse(q.image.open("rb"))
