from django.conf import settings

from lms.models import Notification, Semester, StudentProfile


def lectryx_globals(request):
    unread_count = 0
    quick_courses = []
    active_semester = Semester.objects.filter(is_archived=False).first() or Semester.objects.first()
    user_role = "MAHASISWA"

    if request.user.is_authenticated:
        if request.user.is_staff or request.user.is_superuser:
            user_role = "ADMIN"
        else:
            prof = StudentProfile.objects.filter(user=request.user).first()
            if prof and prof.role in ("DOSEN", "WALI"):
                user_role = prof.role
        unread_count = Notification.objects.filter(user=request.user, is_read=False).count()
        if active_semester:
            quick_courses = list(active_semester.courses.filter(students=request.user))

    user_initials = "LX"
    if request.user.is_authenticated:
        full = (request.user.get_full_name() or request.user.username).split()
        user_initials = (full[0][0] + full[1][0]).upper() if len(full) >= 2 else (full[0][:2]).upper()

    return {
        "unread_notifications": unread_count,
        "quick_courses": quick_courses,
        "global_semester": active_semester,
        "user_initials": user_initials,
        "user_role": user_role,
        "demo_login_enabled": settings.DEMO_LOGIN_ENABLED,
        "google_oauth_enabled": bool(getattr(settings, "GOOGLE_CLIENT_ID", "") and getattr(settings, "GOOGLE_CLIENT_SECRET", "")),
    }
