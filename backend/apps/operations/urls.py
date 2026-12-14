from django.urls import path

from .views import AckView, ControlView, ReconciliationView

urlpatterns = [
    path("device/ack/", AckView.as_view()),
    path("meters/<str:meter_id>/control/", ControlView.as_view()),
    path("meters/<str:meter_id>/reconciliation/", ReconciliationView.as_view()),
]
