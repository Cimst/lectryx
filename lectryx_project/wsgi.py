import os
from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "lectryx_project.settings")
application = get_wsgi_application()

# Auto-migrate SQLite /tmp pada cold start Vercel bila tidak memakai DATABASE_URL eksternal
if (os.getenv("VERCEL") or os.getenv("VERCEL_URL")) and not os.getenv("DATABASE_URL"):
    try:
        from django.core.management import call_command
        from lms.seed import ensure_demo_users_and_data
        call_command("migrate", interactive=False, verbosity=0)
        ensure_demo_users_and_data()
    except Exception:
        pass

app = application
