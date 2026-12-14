from apps.accounts.admin import staff_admin_site
from apps.accounts.authentication import SessionJWTAuthentication
from common.errors import bad_request, not_found, server_error
from common.health import HealthView, ReadinessView
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework.authentication import SessionAuthentication

documentation_auth = [SessionJWTAuthentication, SessionAuthentication]

urlpatterns = [
    path("api/v1/", include("apps.portal.urls")),
    path("api/v1/", include("apps.incidents.urls")),
    path("api/v1/", include("apps.notifications.urls")),
    path("api/v1/", include("apps.operations.urls")),
    path("admin/", staff_admin_site.urls),
    path("api/v1/auth/", include("apps.accounts.urls")),
    path("api/v1/", include("apps.devices.urls")),
    path("api/v1/", include("apps.telemetry.urls")),
    path("api/v1/", include("apps.billing.urls")),
    path("api/v1/health/", HealthView.as_view(), name="health"),
    path("api/v1/ready/", ReadinessView.as_view(), name="ready"),
    path(
        "api/v1/schema/",
        SpectacularAPIView.as_view(authentication_classes=documentation_auth),
        name="schema",
    ),
    path(
        "api/v1/docs/",
        SpectacularSwaggerView.as_view(
            url_name="schema", authentication_classes=documentation_auth
        ),
        name="docs",
    ),
]
handler400 = bad_request
handler404 = not_found
handler500 = server_error
