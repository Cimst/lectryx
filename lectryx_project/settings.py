import importlib.util
import os
import shutil
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
IS_VERCEL = bool(os.getenv("VERCEL") or os.getenv("VERCEL_URL"))

SECRET_KEY = os.getenv("SECRET_KEY", "django-insecure-lectryx-local-dev-key-change-me")
DEBUG = os.getenv("DEBUG", "true").lower() == "true"
ALLOWED_HOSTS = [h.strip() for h in os.getenv("ALLOWED_HOSTS", "127.0.0.1,localhost,testserver").split(",") if h.strip()]
if IS_VERCEL:
    for host in (".vercel.app", os.getenv("VERCEL_URL", "").strip()):
        if host and host not in ALLOWED_HOSTS:
            ALLOWED_HOSTS.append(host)

# Keamanan & fitur berbasis environment (default aman saat DEBUG=false)
DEMO_LOGIN_ENABLED = os.getenv("DEMO_LOGIN_ENABLED", "true" if DEBUG else "false").lower() == "true"
TRUST_PROXY_HEADERS = os.getenv("TRUST_PROXY_HEADERS", "true" if IS_VERCEL else "false").lower() == "true"
CSRF_TRUSTED_ORIGINS = [
    o.strip() for o in os.getenv("CSRF_TRUSTED_ORIGINS", "").split(",") if o.strip()
]
if IS_VERCEL and "https://*.vercel.app" not in CSRF_TRUSTED_ORIGINS:
    CSRF_TRUSTED_ORIGINS.append("https://*.vercel.app")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.sites",
    "allauth",
    "allauth.account",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.google",
    "lms",
]

SITE_ID = 1

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
]
if importlib.util.find_spec("whitenoise") is not None:
    MIDDLEWARE.append("whitenoise.middleware.WhiteNoiseMiddleware")
MIDDLEWARE += [
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "lms.middleware.DosenQROnlyMiddleware",
]

ROOT_URLCONF = "lectryx_project.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "lms.context_processors.lectryx_globals",
            ],
        },
    },
]

WSGI_APPLICATION = "lectryx_project.wsgi.application"


def _parse_database_url(url: str) -> dict:
    parsed = urlparse(url)
    scheme = parsed.scheme.lower()
    if scheme in ("postgres", "postgresql", "pgsql"):
        query = parse_qs(parsed.query)
        options = {}
        if "sslmode" in query and query["sslmode"]:
            options["sslmode"] = query["sslmode"][0]
        if IS_VERCEL:
            # Wajib untuk psycopg v3 di atas Neon PgBouncer transaction pooler
            options["prepare_threshold"] = None
        return {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": unquote(parsed.path.lstrip("/")),
            "USER": unquote(parsed.username or ""),
            "PASSWORD": unquote(parsed.password or ""),
            "HOST": parsed.hostname or "localhost",
            "PORT": str(parsed.port or 5432),
            "CONN_MAX_AGE": 0 if IS_VERCEL else int(os.getenv("DB_CONN_MAX_AGE", "600")),
            "DISABLE_SERVER_SIDE_CURSORS": IS_VERCEL,
            "OPTIONS": options,
        }
    if scheme == "sqlite":
        path = unquote(parsed.path or "")
        if path in ("", "/:memory:"):
            name = ":memory:"
        elif path.startswith("/") and len(path) >= 3 and path[2] == ":":
            name = path[1:]  # Windows path sqlite:///D:/path/db.sqlite3
        else:
            name = path
        return {"ENGINE": "django.db.backends.sqlite3", "NAME": name}
    raise ValueError(f"Skema DATABASE_URL tidak didukung: {scheme}")


DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
if DATABASE_URL:
    DATABASES = {"default": _parse_database_url(DATABASE_URL)}
else:
    _sqlite_path = BASE_DIR / "db.sqlite3"
    if IS_VERCEL:
        _tmp_db = Path("/tmp/lectryx_db.sqlite3")
        if not _tmp_db.exists() and _sqlite_path.exists():
            shutil.copy2(_sqlite_path, _tmp_db)
        _sqlite_path = _tmp_db
        # Gunakan signed cookies di Vercel saat memakai SQLite /tmp agar sesi login tidak terputus antar-container
        SESSION_ENGINE = "django.contrib.sessions.backends.signed_cookies"
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": _sqlite_path,
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 6}},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]

LOGIN_URL = "/auth/login/"
LOGIN_REDIRECT_URL = "/dashboard/"
LOGOUT_REDIRECT_URL = "/"

# Django Allauth (Google OAuth 2.0 + Read-Only Classroom Scope siap pakai via .env)
ACCOUNT_EMAIL_VERIFICATION = "none"
ACCOUNT_DEFAULT_HTTP_PROTOCOL = "https" if not DEBUG else "http"
SOCIALACCOUNT_LOGIN_ON_GET = True
SOCIALACCOUNT_AUTO_SIGNUP = True
SOCIALACCOUNT_EMAIL_AUTHENTICATION = True
SOCIALACCOUNT_EMAIL_AUTHENTICATION_AUTO_CONNECT = True
SOCIALACCOUNT_STORE_TOKENS = True
SESSION_COOKIE_SAMESITE = "Lax"
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip()
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
SOCIALACCOUNT_PROVIDERS = {
    "google": {
        "SCOPE": [
            "profile",
            "email",
            "https://www.googleapis.com/auth/classroom.courses.readonly",
            "https://www.googleapis.com/auth/classroom.coursework.me.readonly",
        ],
        "AUTH_PARAMS": {"access_type": "offline", "prompt": "consent"},
        **(
            {"APP": {"client_id": GOOGLE_CLIENT_ID, "secret": GOOGLE_CLIENT_SECRET, "key": ""}}
            if GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET
            else {}
        ),
    }
}

LANGUAGE_CODE = "id"
TIME_ZONE = "Asia/Jakarta"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
if IS_VERCEL and not STATIC_ROOT.exists():
    STATIC_ROOT = BASE_DIR / "static"

BLOB_READ_WRITE_TOKEN = os.getenv("BLOB_READ_WRITE_TOKEN", "").strip()
_default_storage_backend = (
    "lms.storage.VercelBlobStorage"
    if BLOB_READ_WRITE_TOKEN
    else "django.core.files.storage.FileSystemStorage"
)

if importlib.util.find_spec("whitenoise") is not None:
    STORAGES = {
        "default": {"BACKEND": _default_storage_backend},
        "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
    }
elif BLOB_READ_WRITE_TOKEN:
    STORAGES = {
        "default": {"BACKEND": _default_storage_backend},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }

# Email SMTP opsional lewat Environment Variables (fallback console jika belum diisi)
EMAIL_HOST = os.getenv("EMAIL_HOST", "").strip()
if EMAIL_HOST:
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))
    EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "").strip()
    EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "").strip()
    EMAIL_USE_TLS = os.getenv("EMAIL_USE_TLS", "true").lower() == "true"
    DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", EMAIL_HOST_USER or "noreply@lectryx.id")
else:
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"

MEDIA_URL = "/media/"
if IS_VERCEL:
    MEDIA_ROOT = Path("/tmp/lectryx_media")
    MEDIA_ROOT.mkdir(parents=True, exist_ok=True)
else:
    MEDIA_ROOT = BASE_DIR / "media"
DATA_UPLOAD_MAX_MEMORY_SIZE = 16 * 1024 * 1024  # 16 MB
FILE_UPLOAD_MAX_MEMORY_SIZE = 16 * 1024 * 1024

# Hardening HTTPS otomatis saat DEBUG=false (produksi)
if TRUST_PROXY_HEADERS:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

if not DEBUG:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SESSION_COOKIE_HTTPONLY = True
    CSRF_COOKIE_HTTPONLY = False  # agar JS scanner dapat membaca token dari form/cookie bila perlu
    SECURE_CONTENT_TYPE_NOSNIFF = True
    X_FRAME_OPTIONS = "DENY"
    SECURE_REFERRER_POLICY = "same-origin"
    SECURE_SSL_REDIRECT = os.getenv("SECURE_SSL_REDIRECT", "true").lower() == "true"
    SECURE_HSTS_SECONDS = int(os.getenv("SECURE_HSTS_SECONDS", "31536000"))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = False

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
