from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user

from app.extensions import db
from app.models import Semester, User
from app.services.campus_service import KrsImportError, get_active_semester, parse_and_import_krs_csv, parse_and_import_krs_ics
from app.services.seed_service import ensure_demo_data

auth_bp = Blueprint("auth", __name__)


@auth_bp.get("/")
def landing():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.index"))
    return render_template("auth/landing.html")


@auth_bp.route("/auth/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.index"))
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        user = User.query.filter_by(email=email).first()
        if user and user.check_password(password):
            login_user(user, remember=bool(request.form.get("remember")))
            if not user.onboarding_completed:
                return redirect(url_for("auth.onboarding"))
            return redirect(url_for("dashboard.index"))
        flash("Email atau kata sandi tidak sesuai. Silakan periksa kembali.", "error")
    return render_template("auth/login.html")


@auth_bp.route("/auth/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.index"))
    if request.method == "POST":
        name = (request.form.get("name") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        nim = (request.form.get("nim") or "").strip()
        program_study = (request.form.get("program_study") or "").strip()
        password = request.form.get("password") or ""

        if len(name) < 2 or "@" not in email or len(password) < 6:
            flash("Lengkapi nama, email kampus yang valid, dan kata sandi minimal 6 karakter.", "error")
            return render_template("auth/register.html"), 400

        if User.query.filter_by(email=email).first():
            flash("Email sudah terdaftar. Silakan masuk ke akun Anda.", "error")
            return render_template("auth/register.html"), 409

        user = User(
            name=name,
            email=email,
            nim=nim or None,
            program_study=program_study or None,
            onboarding_completed=False,
        )
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        login_user(user)
        return redirect(url_for("auth.onboarding"))
    return render_template("auth/register.html")


@auth_bp.post("/auth/demo")
def demo_login():
    user = ensure_demo_data()
    login_user(user)
    flash("Masuk sebagai akun demo Muhammad Zaki Mubarok (Semester Ganjil 2026).", "success")
    return redirect(url_for("dashboard.index"))


@auth_bp.post("/auth/logout")
@login_required
def logout():
    logout_user()
    flash("Anda telah keluar dari Lectryx.", "info")
    return redirect(url_for("auth.landing"))


@auth_bp.route("/onboarding", methods=["GET", "POST"])
@login_required
def onboarding():
    import_errors = []
    if request.method == "POST":
        sem_name = (request.form.get("semester_name") or "Ganjil 2026").strip()
        prodi = (request.form.get("program_study") or "").strip()
        if prodi:
            current_user.program_study = prodi

        semester = get_active_semester(current_user.id)
        if not semester or semester.is_archived:
            semester = Semester(user_id=current_user.id, name=sem_name or "Ganjil 2026", is_archived=False)
            db.session.add(semester)
            db.session.commit()
        else:
            semester.name = sem_name or semester.name
            db.session.commit()

        uploaded = request.files.get("krs_file")
        if uploaded and uploaded.filename:
            raw = uploaded.read()
            fname = uploaded.filename.lower()
            try:
                if fname.endswith(".ics"):
                    created = parse_and_import_krs_ics(semester, raw)
                else:
                    created = parse_and_import_krs_csv(semester, raw)
                current_user.onboarding_completed = True
                db.session.commit()
                flash(f"Berhasil mengimpor {len(created)} mata kuliah ke {semester.name}!", "success")
                return redirect(url_for("dashboard.index"))
            except KrsImportError as exc:
                import_errors = exc.details
                flash(str(exc), "error")
                return render_template("auth/onboarding.html", import_errors=import_errors, semester_name=sem_name), 422

        current_user.onboarding_completed = True
        db.session.commit()
        flash(f"Semester {semester.name} siap digunakan!", "success")
        return redirect(url_for("dashboard.index"))

    return render_template("auth/onboarding.html", import_errors=import_errors, semester_name="Ganjil 2026")
