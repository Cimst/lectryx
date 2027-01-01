import os
from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "lectryx_project.settings")
application = get_wsgi_application()

# Auto-migrate & seed otomatis di Vercel jika tabel database (SQLite / Neon PostgreSQL) belum ada
if os.getenv("VERCEL") or os.getenv("VERCEL_URL"):
    try:
        from django.db import connection
        existing_tables = connection.introspection.table_names()
        if "lms_semester" not in existing_tables or "django_session" not in existing_tables:
            from django.core.management import call_command
            from lms.seed import ensure_demo_users_and_data
            call_command("migrate", interactive=False, verbosity=0)
            ensure_demo_users_and_data()
    except Exception:
        pass

app = application
