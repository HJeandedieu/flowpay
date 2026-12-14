from django.urls import path

from . import views

urlpatterns = [
    path("portal/alert-policies/", views.AlertPolicies.as_view()),
    path("portal/metrics/", views.FleetMetrics.as_view()),
    path("portal/meters/", views.Registry.as_view()),
    path("portal/meters/<str:meter_id>/", views.MeterDetail.as_view()),
    path("portal/map/", views.MapRecords.as_view()),
    path("portal/incidents/", views.PortalIncidents.as_view()),
    path("portal/payment-exceptions/", views.ExceptionQueue.as_view()),
    path("portal/grants/", views.GrantQueue.as_view()),
    path("portal/audit/", views.AuditHistory.as_view()),
    path("portal/branches/", views.Branches.as_view()),
    path("portal/staff/<uuid:user_id>/", views.StaffChange.as_view()),
    path("portal/meters/<str:meter_id>/configuration/", views.Configuration.as_view()),
    path("portal/exports/<str:resource>/", views.Export.as_view()),
]
