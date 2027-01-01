import os
import sys
from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "lectryx_project.settings")
application = get_wsgi_application()

# Auto-migrate & seed otomatis di Vercel jika tabel database (SQLite / Neon PostgreSQL) belum ada
if os.getenv("VERCEL") or os.getenv("VERCEL_URL"):
    try:
        from django.db import connection
        existing_tables = connection.introspection.table_names()
        if (
            "lms_semester" not in existing_tables
            or "django_session" not in existing_tables
            or "lms_chatmessage_deleted_for" not in existing_tables
        ):
            from django.core.management import call_command
            print("[Lectryx] Running initial migrate on Vercel...", file=sys.stderr)
            call_command("migrate", interactive=False, verbosity=1)
            print("[Lectryx] Initial migrate completed.", file=sys.stderr)
        from lms.models import StudentProfile
        if StudentProfile.objects.filter(role="DOSEN").count() < 7:
            try:
                from lms.seed import ensure_demo_users_and_data
                ensure_demo_users_and_data()
                print("[Lectryx] Demo seed completed.", file=sys.stderr)
            except Exception as seed_exc:
                print(f"[Lectryx] Seed warning: {seed_exc!r}", file=sys.stderr)
    except Exception as exc:
        print(f"[Lectryx] Auto-migrate error: {exc!r}", file=sys.stderr)

app = application
