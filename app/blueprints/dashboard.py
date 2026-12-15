from flask import Blueprint, jsonify, render_template, request
from flask_login import current_user, login_required

from app.extensions import db
from app.models import Course, Notification, Task, VaultItem
from app.services.campus_service import get_active_semester, get_user_semesters
from app.services.matrix_service import get_user_teams
from app.services.radar_service import compute_workload_7d
from app.services.search_service import global_search

dashboard_bp = Blueprint("dashboard", __name__)


def _build_dashboard_context(user, semester_id=None):
    semesters = get_user_semesters(user.id)
    semester = get_active_semester(user.id, semester_id)
    courses = sorted(semester.courses, key=lambda c: (c.day_of_week, c.start_time)) if semester else []

    summaries = [c.attendance_summary() for c in courses]
    avg_attendance = int(round(sum(s["ratio"] for s in summaries) / len(summaries))) if summaries else 100
    risky_courses = [
        {"course": c, "summary": s}
        for c, s in zip(courses, summaries)
        if s["alert_uas"]
    ]

    all_tasks = Task.query.filter_by(user_id=user.id).order_by(Task.due_date.asc()).all()
    pending_tasks = [t for t in all_tasks if t.status != "DONE"]
    urgent_tasks = [t for t in pending_tasks if t.days_left <= 2]
    upcoming_tasks = pending_tasks[:3]
    workload_7d, busiest_day = compute_workload_7d(all_tasks)

    course_ids = [c.id for c in courses]
    total_materials = VaultItem.query.filter(VaultItem.course_id.in_(course_ids)).count() if course_ids else 0

    teams = get_user_teams(user.id, semester.id if semester else None)
    team_done = sum(tm.done_count for tm in teams)
    team_total = sum(len(tm.subtasks) for tm in teams)
    team_progress = int(round(sum(tm.progress_pct for tm in teams) / len(teams))) if teams else 0

    active_course = courses[0] if courses else None
    active_course_summary = active_course.attendance_summary() if active_course else None

    return {
        "semesters": semesters,
        "semester": semester,
        "courses": courses,
        "active_course": active_course,
        "active_course_summary": active_course_summary,
        "risky_courses": risky_courses,
        "upcoming_tasks": upcoming_tasks,
        "workload_7d": workload_7d,
        "busiest_day": busiest_day,
        "teams": teams,
        "kpi": {
            "avg_attendance": avg_attendance,
            "pending_tasks": len(pending_tasks),
            "urgent_tasks": len(urgent_tasks),
            "total_materials": total_materials,
            "team_progress": team_progress,
            "team_done": team_done,
            "team_total": team_total,
        },
    }


@dashboard_bp.get("/dashboard")
@login_required
def index():
    semester_id = request.args.get("semester_id", type=int)
    ctx = _build_dashboard_context(current_user, semester_id)
    return render_template("dashboard/index.html", **ctx)


@dashboard_bp.get("/notifications")
@login_required
def notifications_page():
    items = Notification.query.filter_by(user_id=current_user.id).order_by(Notification.created_at.desc()).limit(50).all()
    return render_template("dashboard/notifications.html", notifications=items)


@dashboard_bp.get("/api/v1/dashboard/summary")
@login_required
def api_summary():
    semester_id = request.args.get("semester_id", type=int)
    ctx = _build_dashboard_context(current_user, semester_id)
    return jsonify(
        {
            "ok": True,
            "data": {
                "semester": ctx["semester"].name if ctx["semester"] else None,
                "kpi": ctx["kpi"],
                "risky_courses": [
                    {"id": item["course"].id, "name": item["course"].name, "ratio": item["summary"]["ratio"]}
                    for item in ctx["risky_courses"]
                ],
                "workload_7d": ctx["workload_7d"],
            },
        }
    )


@dashboard_bp.get("/api/v1/search")
@login_required
def api_search():
    q = request.args.get("q", "").strip()
    limit = min(request.args.get("limit", 20, type=int), 50)
    results = global_search(current_user.id, q, limit=limit)
    if request.headers.get("HX-Request"):
        return render_template("partials/search_results.html", query=q, results=results)
    return jsonify({"ok": True, "data": results})


@dashboard_bp.get("/api/v1/notifications")
@login_required
def api_notifications():
    unread_only = request.args.get("unread_only", "false").lower() == "true"
    q = Notification.query.filter_by(user_id=current_user.id)
    if unread_only:
        q = q.filter_by(is_read=False)
    items = q.order_by(Notification.created_at.desc()).limit(30).all()
    return jsonify(
        {
            "ok": True,
            "data": [
                {
                    "id": n.id,
                    "category": n.category,
                    "title": n.title,
                    "message": n.message,
                    "is_read": n.is_read,
                    "created_at": n.created_at.isoformat(),
                }
                for n in items
            ],
        }
    )


@dashboard_bp.patch("/api/v1/notifications/<int:notif_id>/read")
@login_required
def api_mark_notification_read(notif_id: int):
    notif = Notification.query.filter_by(id=notif_id, user_id=current_user.id).first()
    if not notif:
        return jsonify({"ok": False, "error": {"code": "NOT_FOUND", "message": "Notifikasi tidak ditemukan"}}), 404
    notif.is_read = True
    db.session.commit()
    return jsonify({"ok": True, "data": {"id": notif.id, "is_read": True}})
