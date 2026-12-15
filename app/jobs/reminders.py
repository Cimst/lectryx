from app.extensions import db
from app.models import Notification, Task
from app.models.user import utcnow_naive


def check_deadline_reminders(app) -> int:
    """Scan active tasks and generate idempotent H-3, H-1, and Hari-H notifications."""
    created_count = 0
    with app.app_context():
        today = utcnow_naive().date()
        active_tasks = Task.query.filter(Task.status != "DONE").all()
        for task in active_tasks:
            delta_days = (task.due_date.date() - today).days
            if delta_days == 3:
                category = "DEADLINE_H3"
                label = "H-3"
            elif delta_days == 1:
                category = "DEADLINE_H1"
                label = "H-1 (Besok)"
            elif delta_days == 0:
                category = "DEADLINE_H0"
                label = "Hari-H"
            else:
                continue

            title = f"Pengingat {label}: {task.title}"
            exists = Notification.query.filter_by(
                user_id=task.user_id,
                category=category,
                title=title,
            ).first()
            if exists:
                continue

            db.session.add(
                Notification(
                    user_id=task.user_id,
                    category=category,
                    title=title,
                    message=f"Tugas [{task.source_label}] jatuh tempo pada {task.due_date.strftime('%d %b %Y %H:%M')}.",
                )
            )
            created_count += 1
        if created_count:
            db.session.commit()
    return created_count
