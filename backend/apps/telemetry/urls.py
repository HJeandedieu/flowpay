from django.urls import path

from . import views

urlpatterns = [
    path("device/telemetry/", views.TelemetryView.as_view(), name="device-telemetry"),
    path("device/commands/", views.PollView.as_view(), name="device-poll"),
    path("meters/<str:meter_id>/telemetry/", views.HistoryView.as_view(), name="telemetry-history"),
    path(
        "meters/<str:meter_id>/telemetry-issues/",
        views.IssueListView.as_view(),
        name="telemetry-issues",
    ),
    path(
        "meters/<str:meter_id>/connection-events/",
        views.ConnectionListView.as_view(),
        name="connection-events",
    ),
]
