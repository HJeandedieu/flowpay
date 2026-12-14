from datetime import timedelta

from django.conf import settings
from django.db.models import Exists, OuterRef, Q, Sum
from django.utils import timezone

from apps.billing.models import CreditGrant, LedgerEntry, Payment, PaymentException
from apps.devices.models import Installation
from apps.devices.selectors import meters_for
from apps.incidents.models import ACTIVE, Incident

from .scope import branch_scope


def registry(actor, values):
    result = meters_for(actor)
    if values.get("meter_id"):
        result = result.filter(pk=values["meter_id"])
    if values.get("branch_id"):
        result = result.filter(branch_id=values["branch_id"])
    if values.get("activation"):
        result = result.filter(activation=values["activation"])
    if values.get("search"):
        term = values["search"]
        current = Installation.objects.filter(
            device_id=OuterRef("pk"), valid_to__isnull=True
        ).filter(
            Q(customer__phone__icontains=term)
            | Q(customer__display_name__icontains=term)
            | Q(address__icontains=term)
        )
        result = result.filter(
            Q(meter_id__icontains=term) | Q(serial_number__icontains=term) | Exists(current)
        )
    cutoff = timezone.now() - timedelta(seconds=settings.DEVICE_OFFLINE_AFTER_SECONDS)
    if values.get("district"):
        result = result.filter(
            Exists(
                Installation.objects.filter(
                    device_id=OuterRef("pk"),
                    valid_to__isnull=True,
                    district__iexact=values["district"],
                )
            )
        )
    fresh = Q(
        last_seen_at__gt=cutoff,
        telemetry_snapshot__received_at__gt=cutoff,
        telemetry_snapshot__recorded_at__gt=cutoff,
        telemetry_snapshot__recorded_at__lte=timezone.now() + timedelta(seconds=5),
    )
    if values.get("supply"):
        enabled = fresh & Q(telemetry_snapshot__pump_observed=True)
        disabled = fresh & Q(telemetry_snapshot__pump_observed=False)
        result = result.filter(
            enabled
            if values["supply"] == "enabled"
            else disabled
            if values["supply"] == "disabled"
            else ~(enabled | disabled)
        )
    if values.get("fault"):
        result = (
            result.filter(telemetry_snapshot__fault__isnull=True)
            if values["fault"] == "none"
            else result.filter(telemetry_snapshot__fault=values["fault"])
        )
    if values.get("connectivity") == "online":
        result = result.filter(last_seen_at__gt=cutoff)
    elif values.get("connectivity") == "offline":
        result = result.filter(last_seen_at__lte=cutoff)
    elif values.get("connectivity") == "unknown":
        result = result.filter(last_seen_at__isnull=True)
    return result


def device_scope(queryset, actor, values, path="device__branch_id", meter_path="device_id"):
    result = branch_scope(queryset, actor, path)
    if values.get("branch_id"):
        result = result.filter(**{path: values["branch_id"]})
    if values.get("meter_id"):
        result = result.filter(**{meter_path: values["meter_id"]})
    return result


def metrics(actor, values):
    devices = registry(actor, values)
    payments = device_scope(Payment.objects.all(), actor, values).filter(
        created_at__gte=values["created_from"], created_at__lt=values["created_to"]
    )
    grants = device_scope(CreditGrant.objects.all(), actor, values).filter(
        issued_at__gte=values["created_from"], issued_at__lt=values["created_to"]
    )
    ledger = device_scope(
        LedgerEntry.objects.all(), actor, values, "payment__device__branch_id", "payment__device_id"
    ).filter(
        created_at__gte=values["created_from"],
        created_at__lt=values["created_to"],
        kind="payment_received",
    )
    incidents = device_scope(Incident.objects.all(), actor, values)
    cutoff = timezone.now() - timedelta(seconds=settings.DEVICE_OFFLINE_AFTER_SECONDS)
    return {
        "generated_at": timezone.now(),
        "window": {"start": values["created_from"], "end": values["created_to"]},
        "fleet": {
            "total": devices.count(),
            "active": devices.filter(activation="active").count(),
            "pending": devices.filter(activation="pending").count(),
            "suspended": devices.filter(activation="suspended").count(),
            "retired": devices.filter(activation="retired").count(),
            "online": devices.filter(last_seen_at__gt=cutoff).count(),
            "offline": devices.filter(last_seen_at__lte=cutoff).count(),
            "unknown": devices.filter(last_seen_at__isnull=True).count(),
        },
        "finance": {
            "payment_count": payments.count(),
            "money_received_rwf": ledger.aggregate(total=Sum("amount_rwf"))["total"] or 0,
            "issued_volume_ml": grants.aggregate(total=Sum("amount_ml"))["total"] or 0,
            "pending_credit_ml": grants.filter(state="issued").aggregate(total=Sum("amount_ml"))[
                "total"
            ]
            or 0,
            "applied_grant_count": grants.filter(state="applied").count(),
            "exception_grant_count": grants.filter(state="exception").count(),
            "unresolved_payment_exceptions": device_scope(
                PaymentException.objects.filter(resolved_at__isnull=True),
                actor,
                values,
                "payment__device__branch_id",
                "payment__device_id",
            ).count(),
        },
        "usage": measured_volume(devices, values),
        "incidents": {
            "active": incidents.filter(status__in=ACTIVE).count(),
            "awaiting_verification": incidents.filter(status="completed").count(),
        },
    }


def measured_volume(devices, values):
    previous = {}
    total = 0
    # First/last counter deltas inside the window only; never interpolate absent boundaries.
    fields = ["device_id", "boot_counter", "seq", "total_ml"]
    from apps.telemetry.models import AccountingObservation, Telemetry

    criteria = {
        "device_id__in": devices.values("pk"),
        "recorded_at__gte": values["created_from"],
        "recorded_at__lt": values["created_to"],
    }
    rows = (
        Telemetry.objects.filter(**criteria)
        .values_list(*fields)
        .union(AccountingObservation.objects.filter(**criteria).values_list(*fields))
        .order_by("device_id", "boot_counter", "seq")
    )
    for meter, _boot, _seq, volume in rows.iterator(chunk_size=2000):
        if meter in previous:
            total += max(0, volume - previous[meter])
        previous[meter] = volume
    return {"observed_volume_ml": total, "boundary_policy": "in_window_counter_deltas"}
