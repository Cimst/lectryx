from django.shortcuts import redirect

from lms.models import StudentProfile

DOSEN_ALLOWED_PREFIXES = (
    "/absen-qr/dosen/",
    "/api/qr/sessions/",
    "/dosen/",
    "/cbt/",
    "/kelas/",
    "/vault/",
    "/obrolan/",
    "/kampus-feed/",
    "/komunitas/",
    "/enterprise/",
    "/keamanan/",
    "/auth/2fa-verify/",
    "/siakad/ta/log/",
    "/auth/logout/",
    "/static/",
    "/manifest.json",
    "/sw.js",
    "/offline/",
    "/health/",
)

# Endpoint dengan RBAC 403 sendiri tetap dibiarkan sampai ke view agar status 403 terjaga
DOSEN_PASSTHROUGH_403_PREFIXES = (
    "/panel-admin/",
    "/admin/",
    "/absen-qr/scan/",
    "/api/qr/scan/",
    "/api/attendance/",
)


class DosenQROnlyMiddleware:
    """Membatasi akun Dosen hanya pada fitur QR 10 detik & pengelolaan kelas yang diampunya."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user and user.is_authenticated and not (user.is_staff or user.is_superuser):
            is_dosen = StudentProfile.objects.filter(user=user, role="DOSEN").exists()
            if is_dosen:
                path = request.path
                if not path.startswith(DOSEN_ALLOWED_PREFIXES) and not path.startswith(DOSEN_PASSTHROUGH_403_PREFIXES):
                    return redirect("dosen_qr")
        return self.get_response(request)
