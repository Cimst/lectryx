from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request
from flask_login import current_user

from app.config import Config
from app.extensions import csrf, db, login_manager, migrate, scheduler


def create_app(config_class=Config) -> Flask:
    load_dotenv()
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(config_class)

    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    Path(app.config["UPLOAD_FOLDER"]).mkdir(parents=True, exist_ok=True)

    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    csrf.init_app(app)

    from app import models  # noqa: F401
    from app.blueprints.auth import auth_bp
    from app.blueprints.campus import campus_bp
    from app.blueprints.dashboard import dashboard_bp
    from app.blueprints.extras import extras_bp
    from app.blueprints.matrix import matrix_bp
    from app.blueprints.pwa import pwa_bp
    from app.blueprints.radar import radar_bp
    from app.blueprints.vault import vault_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(campus_bp)
    app.register_blueprint(radar_bp)
    app.register_blueprint(vault_bp)
    app.register_blueprint(matrix_bp)
    app.register_blueprint(pwa_bp)
    app.register_blueprint(extras_bp)

    with app.app_context():
        db.create_all()

    @app.context_processor
    def inject_globals():
        unread_count = 0
        nav_courses = []
        if current_user.is_authenticated:
            from app.models import Notification
            from app.services.campus_service import get_active_semester

            unread_count = Notification.query.filter_by(user_id=current_user.id, is_read=False).count()
            active_sem = get_active_semester(current_user.id)
            nav_courses = active_sem.courses if active_sem else []
        return {
            "unread_notifications": unread_count,
            "quick_courses": nav_courses,
        }

    @app.errorhandler(403)
    def forbidden(_err):
        if request.path.startswith("/api/"):
            return jsonify({"ok": False, "error": {"code": "FORBIDDEN", "message": "Akses ditolak."}}), 403
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found(_err):
        if request.path.startswith("/api/"):
            return jsonify({"ok": False, "error": {"code": "NOT_FOUND", "message": "Data tidak ditemukan."}}), 404
        return render_template("errors/404.html"), 404

    if app.config.get("ENABLE_SCHEDULER") and not app.config.get("TESTING"):
        from app.jobs.reminders import check_deadline_reminders

        if not scheduler.running:
            scheduler.add_job(
                id="lectryx_deadline_reminders",
                func=check_deadline_reminders,
                args=[app],
                trigger="interval",
                minutes=30,
                replace_existing=True,
            )
            scheduler.start()

    return app
