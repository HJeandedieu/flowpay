from django.urls import path

from . import views

urlpatterns = [
    path("meters/<str:meter_id>/summary/", views.SummaryView.as_view()),
    path("meters/<str:meter_id>/usage/", views.UsageView.as_view()),
    path("notifications/", views.NotificationListView.as_view()),
    path("notifications/unread-count/", views.UnreadView.as_view()),
    path("notifications/<uuid:notification_id>/read/", views.ReadView.as_view()),
    path("customer/privacy/", views.PrivacyView.as_view()),
]
