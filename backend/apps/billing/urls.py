from django.urls import path

from . import views

urlpatterns = [
    path("tariffs/", views.TariffListView.as_view(), name="tariffs"),
    path("tariffs/current/", views.CurrentTariffView.as_view(), name="current-tariff"),
    path("payments/preview/", views.PreviewView.as_view(), name="payment-preview"),
    path("payments/mock/", views.CreatePaymentView.as_view(), name="payment-create"),
    path("payments/webhook/", views.CallbackView.as_view(), name="payment-webhook"),
    path("payments/", views.PaymentListView.as_view(), name="payments"),
    path("payments/<uuid:payment_id>/", views.PaymentDetailView.as_view(), name="payment-detail"),
    path(
        "payments/<uuid:payment_id>/checkout/",
        views.PaymentDetailView.as_view(),
        name="payment-checkout",
    ),
    path(
        "payments/<uuid:payment_id>/receipt/", views.ReceiptView.as_view(), name="payment-receipt"
    ),
    path("meters/<str:meter_id>/credit/", views.PendingCreditView.as_view(), name="pending-credit"),
    path("billing/ledger/", views.LedgerView.as_view(), name="billing-ledger"),
    path("billing/callbacks/", views.EventView.as_view(), name="billing-callbacks"),
    path("billing/anomalies/", views.AnomalyView.as_view(), name="billing-anomalies"),
    path("billing/exceptions/", views.ExceptionView.as_view(), name="billing-exceptions"),
]
