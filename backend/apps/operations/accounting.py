from django.db.models import Sum
from django.utils import timezone

from apps.billing.models import CreditGrant, MeterGrantSequence
from apps.devices.models import Device, Installation
from apps.telemetry.models import TelemetrySnapshot

from .models import ControlState, CreditAccount, ReconciliationCase, UtilityHold


def open_case(device, code, reference="account", evidence=None):
    case, created = ReconciliationCase.objects.get_or_create(
        device=device,
        code=code,
        reference_key=str(reference),
        resolved_at__isnull=True,
        defaults={"evidence": evidence or {}},
    )
    if not created:
        case.last_seen_at = timezone.now()
        case.occurrences += 1
        case.save(update_fields=["last_seen_at", "occurrences"])
    return case


def blocked(device):
    from apps.telemetry.models import ReconciliationIssue

    if ReconciliationIssue.objects.filter(device=device, resolved_at__isnull=True).exists():
        return True
    return ReconciliationCase.objects.filter(
        device=device, blocking=True, resolved_at__isnull=True
    ).exists()


def applied_volume(device, sequence=None):
    query = CreditGrant.objects.filter(device=device, state="applied")
    if sequence is not None:
        query = query.filter(sequence__lte=sequence)
    return query.aggregate(total=Sum("amount_ml"))["total"] or 0


def expected_credit(account, total_ml, residual_ml, issued_volume=None):
    used = (total_ml - residual_ml) - (account.baseline_total_ml - account.baseline_residual_ml)
    if used < 0:
        return None
    return (applied_volume(account.device) if issued_volume is None else issued_volume) - used


def reconcile_snapshot(device, snapshot=None):
    """Caller holds the device lock. Never writes a balance back to the device/snapshot."""
    snapshot = snapshot or TelemetrySnapshot.objects.filter(device=device).first()
    account, _ = CreditAccount.objects.get_or_create(device=device)
    if snapshot is None:
        return account
    if not account.initialized:
        if (
            snapshot.credit_ml == 0
            and snapshot.last_applied_grant_seq == 0
            and not CreditGrant.objects.filter(device=device, state="applied").exists()
        ):
            account.initialized = True
            account.baseline_total_ml = snapshot.total_ml
            account.baseline_residual_ml = snapshot.residual_ml
        else:
            open_case(
                device,
                "baseline_unverified",
                evidence={
                    "event_id": str(snapshot.event_id),
                    "credit_ml": snapshot.credit_ml,
                    "grant_sequence": snapshot.last_applied_grant_seq,
                },
            )
            return account
    if snapshot.last_applied_grant_seq > account.applied_sequence:
        maximum = (
            MeterGrantSequence.objects.filter(device=device)
            .values_list("last_sequence", flat=True)
            .first()
            or 0
        )
        if snapshot.last_applied_grant_seq > maximum:
            open_case(
                device,
                "unknown_grant_sequence",
                evidence={"reported": snapshot.last_applied_grant_seq, "issued": maximum},
            )
        account.save()
        return account  # Known issued work may simply have an acknowledgement in flight.
    if (
        snapshot.last_applied_grant_seq < account.applied_sequence
        or snapshot.total_ml < account.observed_total_ml
    ):
        account.save()
        return account  # An older queued observation cannot undo a newer acknowledgement.
    expected = expected_credit(account, snapshot.total_ml, snapshot.residual_ml)
    if expected is None or expected != snapshot.credit_ml:
        open_case(
            device,
            "balance_mismatch",
            evidence={
                "event_id": str(snapshot.event_id),
                "expected_ml": expected,
                "reported_ml": snapshot.credit_ml,
            },
        )
    else:
        account.observed_total_ml, account.observed_credit_ml = (
            snapshot.total_ml,
            snapshot.credit_ml,
        )
        account.verified_event_id, account.verified_at = snapshot.event_id, timezone.now()
    account.save()
    return account


def snapshot_verified(device, snapshot):
    if snapshot is None or blocked(device):
        return False
    return CreditAccount.objects.filter(
        device=device,
        initialized=True,
        verified_event_id=snapshot.event_id,
        applied_sequence=snapshot.last_applied_grant_seq,
    ).exists()


def policy_for(device):
    control, _ = ControlState.objects.get_or_create(device=device)
    account = CreditAccount.objects.filter(device=device).first()
    installation = Installation.objects.filter(device=device, valid_to__isnull=True).first()
    customer_eligible = bool(
        installation
        and installation.customer.is_active
        and installation.customer.is_phone_verified
        and installation.customer.role == "customer"
    )
    return {
        "activation_active": device.activation == Device.Activation.ACTIVE and customer_eligible,
        "desired_enabled": control.desired_enabled,
        "hold_ids": list(
            UtilityHold.objects.filter(device=device, active=True)
            .order_by("created_at")
            .values_list("id", flat=True)
        ),
        "reconciliation_locked": account is None or not account.initialized or blocked(device),
    }


def authorized_supply(device, snapshot, fresh):
    if (
        not fresh
        or snapshot is None
        or snapshot.credit_ml <= 0
        or snapshot.safety_locked
        or snapshot.fault
    ):
        return False
    # Read-only: querying a meter must not create control state.
    control = ControlState.objects.filter(device=device).first()
    installation = Installation.objects.filter(device=device, valid_to__isnull=True).first()
    return bool(
        device.activation == "active"
        and installation
        and installation.customer.is_active
        and installation.customer.is_phone_verified
        and installation.customer.role == "customer"
        and (control is None or control.desired_enabled)
        and snapshot_verified(device, snapshot)
        and not UtilityHold.objects.filter(device=device, active=True).exists()
    )
