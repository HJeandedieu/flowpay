from common.periods import window
from django.db.models import Sum
from django.utils import timezone

from apps.billing.models import CreditGrant
from apps.devices.serializers import MeterSerializer
from apps.operations.accounting import authorized_supply, blocked, snapshot_verified
from apps.operations.models import Acknowledgement, UtilityHold
from apps.telemetry.status import state_for

from .models import WarningState
from .usage import usage


def summary(device, user, timezone_name="Africa/Kigali", request=None):
    state = state_for(device, user)
    snapshot = state["snapshot"]
    installation = device.current_installations[0]
    pending = (
        CreditGrant.objects.filter(installation=installation, state="issued").aggregate(
            total=Sum("amount_ml")
        )["total"]
        or 0
    )
    warning = WarningState.objects.filter(installation=installation).first()
    ack = (
        Acknowledgement.objects.filter(
            device=device,
            kind="grant",
            result="applied",
            target_id__in=CreditGrant.objects.filter(
                installation=installation, state="applied"
            ).values("pk"),
        )
        .order_by("-received_at", "-pk")
        .first()
    )
    credit = snapshot.credit_ml if snapshot else None
    credit_source = "telemetry" if snapshot else "none"
    credit_at = snapshot.received_at if snapshot else None
    credit_verified = snapshot_verified(device, snapshot)
    if ack and (
        snapshot is None
        or ack.payload["last_applied_grant_seq"] > snapshot.last_applied_grant_seq
        or ack.payload["total_ml"] > snapshot.total_ml
    ):
        credit, credit_at, credit_source = (
            ack.payload["credit_ml"],
            ack.received_at,
            "acknowledgement",
        )
        credit_verified = not blocked(device)
    reasons = []
    if device.activation != "active":
        reasons.append("activation_" + device.activation)
    if not installation.customer.is_active or not installation.customer.is_phone_verified:
        reasons.append("customer_ineligible")
    if snapshot is None:
        reasons.append("no_measurement")
    else:
        if state["freshness"] != "fresh":
            reasons.append("measurement_not_fresh")
        if not snapshot_verified(device, snapshot):
            reasons.append("awaiting_verified_telemetry")
        if snapshot.safety_locked:
            reasons.append("local_safety_lock")
        if snapshot.fault:
            reasons.append("device_fault")
    if UtilityHold.objects.filter(installation=installation, active=True).exists():
        reasons.append("utility_hold")
    if blocked(device):
        reasons.append("reconciliation_required")
    if credit == 0:
        reasons.append("zero_credit")
    if credit is not None and not credit_verified:
        reasons.append("credit_unverified")
    meter = MeterSerializer(device, context={"request": request}).data
    if not meter["desired_enabled"]:
        reasons.append("supply_not_requested")
    from apps.portal.models import AlertPolicy

    policy = (
        AlertPolicy.objects.filter(effective_from__lte=timezone.now())
        .order_by("-effective_from", "-version")
        .first()
    )
    percent = policy.low_credit_percent if policy else 10
    return {
        "meter": device,
        "reported_credit_ml": credit,
        "credit_verified": credit_verified,
        "credit_source": credit_source,
        "credit_reported_at": credit_at,
        "pending_credit_ml": pending,
        "flow_lpm": str(snapshot.flow_lpm) if snapshot else None,
        "measurement_at": snapshot.recorded_at if snapshot else None,
        "received_at": snapshot.received_at if snapshot else None,
        "supply_authorized": authorized_supply(device, snapshot, state["freshness"] == "fresh"),
        "disable_reasons": reasons,
        "warning_baseline_ml": warning.baseline_ml if warning else None,
        "low_threshold_ml": warning.baseline_ml * percent // 100
        if warning and warning.baseline_ml
        else None,
        "low_threshold_percent": percent,
        "low_threshold_policy_version": policy.pk if policy else None,
        "today_usage": usage(installation, window(timezone_name=timezone_name)),
        "poll_after_seconds": 5,
        "generated_at": timezone.now(),
    }
