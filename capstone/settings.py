"""Settings for the persistent local app and hosted deployment."""

import os
from hashlib import sha512
from pathlib import Path
from urllib.parse import unquote, urlparse

from django.core.exceptions import ImproperlyConfigured


ROOT = Path(__file__).resolve().parent.parent
ARCHIVAL_PILOT_OWNER = os.environ.get("ARCHIVAL_PILOT_OWNER", "")
ARCHIVAL_PILOT_TOKEN = os.environ.get("ARCHIVAL_PILOT_TOKEN", "")
PRODUCTION = os.environ.get("ARCHIVAL_ENV") == "production"
hosted_sqlite = os.environ.get("ARCHIVAL_SQLITE_PATH")
SECRET_KEY = os.environ.get("SECRET_KEY", "")
if not SECRET_KEY and (secret_seed := os.environ.get("ARCHIVAL_SECRET_SEED")) and len(secret_seed) >= 43:
    SECRET_KEY = sha512(secret_seed.encode("utf-8")).hexdigest()
if PRODUCTION and len(SECRET_KEY) < 50:
    raise ImproperlyConfigured("Configure a strong SECRET_KEY or a generated ARCHIVAL_SECRET_SEED.")
if not SECRET_KEY:
    SECRET_KEY = "development-only-archival-lab-key"
DEBUG = not PRODUCTION
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "[::1]"] if not PRODUCTION else []
ALLOWED_HOSTS += [host.strip() for host in os.environ.get("ARCHIVAL_HOSTS", "").split(",") if host.strip()]
if host := os.environ.get("RENDER_EXTERNAL_HOSTNAME"):
    ALLOWED_HOSTS.append(host)
if PRODUCTION and not ALLOWED_HOSTS:
    raise ImproperlyConfigured("Configure the public deployment hostname.")

INSTALLED_APPS = [
    "django.contrib.auth", "django.contrib.contenttypes", "django.contrib.sessions", "capstone",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware", "django.middleware.common.CommonMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware", "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware", "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "capstone.urls"
CSRF_FAILURE_VIEW = "capstone.views.csrf_failure"
WSGI_APPLICATION = "capstone.wsgi.application"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
TIME_ZONE = "UTC"
DATA_UPLOAD_MAX_MEMORY_SIZE = 16 * 1024 * 1024
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = PRODUCTION
CSRF_COOKIE_SECURE = PRODUCTION
# The PythonAnywhere deployment forces HTTPS at the hosting edge.
SECURE_SSL_REDIRECT = PRODUCTION and not hosted_sqlite
SECURE_REDIRECT_EXEMPT = [r"^healthz$"]
SECURE_HSTS_SECONDS = 3600 if PRODUCTION else 0
SECURE_REFERRER_POLICY = "same-origin"
# Render terminates HTTPS at its trusted load balancer.
if PRODUCTION and not hosted_sqlite:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
if PRODUCTION:
    if hosted_sqlite:
        CSRF_TRUSTED_ORIGINS = [f"https://{host}" for host in ALLOWED_HOSTS]
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.db.DatabaseCache", "LOCATION": "archival_cache"}}

database_url = os.environ.get("DATABASE_URL")
if hosted_sqlite and (database_url or not Path(hosted_sqlite).is_absolute()):
    raise ImproperlyConfigured("Use an absolute ARCHIVAL_SQLITE_PATH without DATABASE_URL.")
if database_url:
    database = urlparse(database_url)
    if database.scheme not in {"postgres", "postgresql"} or not database.hostname:
        raise ImproperlyConfigured("DATABASE_URL must identify a PostgreSQL database.")
    DATABASES = {"default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": unquote(database.path.lstrip("/")),
        "USER": unquote(database.username or ""),
        "PASSWORD": unquote(database.password or ""),
        "HOST": database.hostname,
        "PORT": database.port or 5432,
        "OPTIONS": {"sslmode": os.environ.get("ARCHIVAL_DB_SSLMODE", "require")},
        "CONN_MAX_AGE": 60,
        "CONN_HEALTH_CHECKS": True,
    }}
elif hosted_sqlite:
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": Path(hosted_sqlite)}}
elif PRODUCTION:
    raise ImproperlyConfigured("Set DATABASE_URL or ARCHIVAL_SQLITE_PATH for production.")
else:
    output = ROOT / "output"
    output.mkdir(exist_ok=True)
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": output / "archival.sqlite3"}}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": f"django.contrib.auth.password_validation.{validator}",
     **({"OPTIONS": {"min_length": 12}} if validator == "MinimumLengthValidator" else {})}
    for validator in (
        "UserAttributeSimilarityValidator", "MinimumLengthValidator",
        "CommonPasswordValidator", "NumericPasswordValidator",
    )
]
