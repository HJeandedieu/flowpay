from django.urls import path

from . import views

urlpatterns = [
    path("devices/provision/", views.ProvisionView.as_view(), name="device-provision"),
    path("devices/claim/", views.SubmitClaimView.as_view(), name="device-claim"),
    path("devices/<str:meter_id>/claim-code/", views.ClaimCodeView.as_view(), name="claim-code"),
    path(
        "devices/<str:meter_id>/credential/rotate/",
        views.CredentialView.as_view(),
        name="device-credential",
    ),
    path(
        "devices/<str:meter_id>/lifecycle/", views.LifecycleView.as_view(), name="device-lifecycle"
    ),
    path("claims/", views.ClaimListView.as_view(), name="claims"),
    path("claims/<uuid:claim_id>/", views.ClaimDetailView.as_view(), name="claim-detail"),
    path("claims/<uuid:claim_id>/decision/", views.DecisionView.as_view(), name="claim-decision"),
    path("meters/", views.MeterListView.as_view(), name="meters"),
    path("meters/<str:meter_id>/", views.MeterDetailView.as_view(), name="meter-detail"),
    path("meters/<str:meter_id>/events/", views.EventListView.as_view(), name="meter-events"),
    path("installations/", views.InstallationListView.as_view(), name="installations"),
    path(
        "installations/<uuid:installation_id>/",
        views.InstallationDetailView.as_view(),
        name="installation-detail",
    ),
    path("fleet/map/", views.MapView.as_view(), name="fleet-map"),
]
