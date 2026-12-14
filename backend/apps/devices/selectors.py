from django.db.models import Exists, OuterRef, Prefetch

from apps.accounts.models import User
from apps.operations.models import ReconciliationCase
from apps.portal.scope import branch_scope
from apps.telemetry.models import ReconciliationIssue

from .models import Device, Installation, MeterClaim


def meters_for(user):
    queryset = Device.objects.select_related("telemetry_snapshot").annotate(
        reconciliation_required=Exists(
            ReconciliationIssue.objects.filter(device_id=OuterRef("pk"), resolved_at__isnull=True)
        )
        | Exists(
            ReconciliationCase.objects.filter(device_id=OuterRef("pk"), resolved_at__isnull=True)
        )
    )
    if user.role == User.Role.CUSTOMER:
        queryset = queryset.filter(
            installations__customer=user, installations__valid_to__isnull=True
        )
    current = Installation.objects.filter(valid_to__isnull=True).select_related("customer")
    return (
        branch_scope(queryset, user)
        .prefetch_related(
            Prefetch("installations", queryset=current, to_attr="current_installations")
        )
        .order_by("meter_id")
    )


def claims_for(user):
    queryset = MeterClaim.objects.all()
    if user.role == User.Role.CUSTOMER:
        queryset = queryset.filter(customer=user)
    return branch_scope(queryset, user, "device__branch_id").order_by("-submitted_at", "-id")


def installations_for(user):
    queryset = Installation.objects.all()
    if user.role == User.Role.CUSTOMER:
        queryset = queryset.filter(customer=user)
    return branch_scope(queryset, user, "device__branch_id").order_by("-valid_from", "-id")
