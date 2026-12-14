from django.urls import path

from . import views

urlpatterns = [
    path("incidents/", views.IncidentList.as_view(), name="incidents"),
    path("incidents/reports/", views.ReportCreate.as_view(), name="incident-report"),
    path("incidents/technicians/", views.TechnicianList.as_view()),
    path("incidents/rules/", views.RuleList.as_view()),
    path("incidents/<uuid:incident_id>/", views.IncidentDetail.as_view(), name="incident-detail"),
    path("incidents/<uuid:incident_id>/actions/", views.ActionView.as_view()),
    path("incidents/<uuid:incident_id>/events/", views.EventList.as_view()),
    path("incidents/<uuid:incident_id>/observations/", views.ObservationList.as_view()),
    path("incidents/<uuid:incident_id>/reports/", views.ReportList.as_view()),
    path("incidents/<uuid:incident_id>/evidence/", views.EvidenceList.as_view()),
    path("incidents/<uuid:incident_id>/evidence/add/", views.EvidenceCreate.as_view()),
    path("incidents/<uuid:incident_id>/reopen-requests/", views.ReopenList.as_view()),
    path("incidents/<uuid:incident_id>/attachments/", views.AttachmentList.as_view()),
    path(
        "incidents/<uuid:incident_id>/attachments/<uuid:attachment_id>/content/",
        views.AttachmentContent.as_view(),
        name="incident-attachment",
    ),
]
