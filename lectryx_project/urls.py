from django.contrib import admin
from django.urls import include, path

admin.site.site_header = "Lectryx — Panel Manajemen Admin LMS"
admin.site.site_title = "Lectryx Admin"
admin.site.index_title = "Kelola Master Data Semester, Kelas, Mahasiswa & Presensi"

# Catatan keamanan: folder media/ TIDAK diekspos secara publik agar lampiran izin
# dan berkas materi hanya dapat diunduh melalui endpoint terproteksi RBAC.
urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/", include("allauth.urls")),
    path("", include("lms.urls")),
]
