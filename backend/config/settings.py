from datetime import timedelta
from pathlib import Path

import environ
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parents[2]
env = environ.Env(
    DJANGO_DEBUG=(bool, False),
    DB_SSL_REQUIRE=(bool, True),
    SIMULATED_OTP_ENABLED=(bool, False),
    DEVICE_TELEMETRY_INTERVAL_SECONDS=(int, 5),
    DEVICE_OFFLINE_AFTER_SECONDS=(int, 20),
    MOCK_PAYMENTS_ENABLED=(bool, False),
    LAN_HTTPS_MODE=(bool, False),
)
environ.Env.read_env(BASE_DIR / ".env", overwrite=False)
SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = env("DJANGO_DEBUG")
LAN_HTTPS_MODE = env("LAN_HTTPS_MODE")
MOCK_PAYMENTS_ENABLED = env("MOCK_PAYMENTS_ENABLED")
MOCK_PAYMENT_SECRET = env("MOCK_PAYMENT_SECRET", default="")
if MOCK_PAYMENTS_ENABLED and (
    not (DEBUG or LAN_HTTPS_MODE)
    or len(MOCK_PAYMENT_SECRET) < 32
    or MOCK_PAYMENT_SECRET.startswith("replace-")
    or MOCK_PAYMENT_SECRET == SECRET_KEY
):
    raise ImproperlyConfigured(
        "Mock payments require local DEBUG or LAN HTTPS prototype mode and a separate secret "
        "of at least 32 characters."
    )
DEVICE_TELEMETRY_INTERVAL_SECONDS = env("DEVICE_TELEMETRY_INTERVAL_SECONDS")
DEVICE_OFFLINE_AFTER_SECONDS = env("DEVICE_OFFLINE_AFTER_SECONDS")
if (
    DEVICE_TELEMETRY_INTERVAL_SECONDS < 1
    or DEVICE_OFFLINE_AFTER_SECONDS < DEVICE_TELEMETRY_INTERVAL_SECONDS
):
    raise ImproperlyConfigured(
        "Device offline threshold must be at least the positive reporting interval."
    )
SIMULATED_OTP_ENABLED = env("SIMULATED_OTP_ENABLED")
if SIMULATED_OTP_ENABLED and not (DEBUG or LAN_HTTPS_MODE):
    raise ImproperlyConfigured("Simulated OTP requires local DEBUG or LAN HTTPS prototype mode.")
if not DEBUG and (len(SECRET_KEY) < 50 or SECRET_KEY.startswith("replace-")):
    raise ImproperlyConfigured("Set a strong DJANGO_SECRET_KEY.")
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])
if LAN_HTTPS_MODE and DEBUG:
    raise ImproperlyConfigured("LAN HTTPS mode requires DJANGO_DEBUG=False.")
if LAN_HTTPS_MODE and ("*" in ALLOWED_HOSTS or not ALLOWED_HOSTS):
    raise ImproperlyConfigured("LAN HTTPS requires explicit allowed hosts.")
CORS_ALLOWED_ORIGINS = env.list("CLIENT_ORIGINS", default=[])
CSRF_TRUSTED_ORIGINS = CORS_ALLOWED_ORIGINS
CORS_ALLOW_CREDENTIALS = False  # Application clients use explicit Bearer tokens.
CORS_URLS_REGEX = r"^/api/.*$"
CORS_EXPOSE_HEADERS = ["X-Request-ID", "X-Export-Row-Count", "Content-Disposition", "Retry-After"]
CORS_ALLOW_HEADERS = ["authorization", "content-type", "idempotency-key", "x-request-id"]
if LAN_HTTPS_MODE and any(not origin.startswith("https://") for origin in CORS_ALLOWED_ORIGINS):
    raise ImproperlyConfigured("LAN client origins must use trusted HTTPS.")
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "corsheaders",
    "rest_framework_simplejwt.token_blacklist",
    "drf_spectacular",
    "apps.accounts",
    "apps.devices",
    "apps.telemetry",
    "apps.billing",
    "apps.operations",
    "apps.notifications",
    "apps.incidents",
    "apps.portal",
]
MIDDLEWARE = [
    "common.middleware.RequestContextMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]
DATABASES = {"default": env.db()}
if DATABASES["default"]["ENGINE"] != "django.db.backends.postgresql":
    raise ImproperlyConfigured("CashWater requires PostgreSQL.")
DATABASES["default"]["OPTIONS"] = {
    "connect_timeout": 3,
    "sslmode": "require" if env("DB_SSL_REQUIRE") else "prefer",
}
AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
        "OPTIONS": {"user_attributes": ["phone", "display_name"]},
    },
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_TZ = True
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["apps.accounts.authentication.SessionJWTAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["apps.accounts.permissions.IsVerifiedActive"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_PAGINATION_CLASS": "common.pagination.StandardPagination",
    "EXCEPTION_HANDLER": "common.errors.exception_handler",
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": "60/min",
        "user": "300/min",
        "auth": "30/min",
        "claims": "10/min",
        "device": "120/min",
        "device_auth": "120/min",
        "mock_callback": "120/min",
    },
    "NUM_PROXIES": 0,
    "TEST_REQUEST_DEFAULT_FORMAT": "json",
}
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=5),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=1),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": False,
    "CHECK_REVOKE_TOKEN": True,
}
SPECTACULAR_SETTINGS = {
    "TITLE": "CashWater API",
    "VERSION": "1.0.0",
    "DESCRIPTION": "CashWater prototype API. Implemented contracts are documented in docs/api/.",
    "ENUM_NAME_OVERRIDES": {
        "CreditGrantStateEnum": [
            ("issued", "Issued"),
            ("applied", "Applied"),
            ("exception", "Exception"),
        ],
        "SupplyCommandStateEnum": [
            ("pending", "Pending"),
            ("applied", "Applied"),
            ("rejected", "Rejected"),
            ("expired", "Expired"),
            ("superseded", "Superseded"),
        ],
        "DeviceConfigurationStateEnum": [
            (s, s) for s in ["pending", "applied", "rejected", "superseded"]
        ],
    },
    "SERVE_INCLUDE_SCHEMA": False,
    "SERVE_PERMISSIONS": ["apps.accounts.permissions.IsVerifiedActive"],
}
SECURE_SSL_REDIRECT = LAN_HTTPS_MODE or not DEBUG
SESSION_COOKIE_SECURE = LAN_HTTPS_MODE or not DEBUG
CSRF_COOKIE_SECURE = LAN_HTTPS_MODE or not DEBUG
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https") if LAN_HTTPS_MODE else None
SECURE_HSTS_SECONDS = 0  # Configure after HTTPS deployment is validated.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"json": {"()": "common.logging.SafeJSONFormatter"}},
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "json"},
        "null": {"class": "logging.NullHandler"},
    },
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {
        "django": {"handlers": ["console"], "propagate": False, "level": "INFO"},
        "django.server": {"handlers": ["null"], "propagate": False},
        "django.request": {"handlers": ["null"], "propagate": False},
    },
}
