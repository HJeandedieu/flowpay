from django.db.models import Exists, OuterRef

from .models import LedgerEntry, Payment, PaymentException


def payments_for(user):
    queryset = Payment.objects.select_related("tariff", "grant").annotate(
        money_received=Exists(
            LedgerEntry.objects.filter(payment_id=OuterRef("pk"), kind="payment_received")
        ),
        review_required=Exists(
            PaymentException.objects.filter(payment_id=OuterRef("pk"), resolved_at__isnull=True)
        ),
    )
    if user.role == "customer":
        queryset = queryset.filter(customer=user)
    from apps.portal.scope import branch_scope

    return branch_scope(queryset, user, "device__branch_id").order_by("-created_at", "-id")
