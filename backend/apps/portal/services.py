from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.billing.services import BillingConflict
from apps.devices.models import Installation
from apps.devices.services import authorized_actor, locked_device
from apps.operations.services import fingerprint

from .audit import audit_actor
from .models import AlertPolicy, AuditEntry, DevicePolicy, PolicySequence


@transaction.atomic
@audit_actor
def create_alert_policy(actor, low_credit_percent, reason, effective_from=None):
    actor = authorized_actor(actor, ["administrator"])
    now = timezone.now()
    effective_from = effective_from or now
    if (
        type(low_credit_percent) is not int
        or not 1 <= low_credit_percent <= 99
        or not 10 <= len(reason.strip()) <= 1000
        or effective_from < now - timedelta(seconds=5)
        or effective_from > now + timedelta(days=30)
    ):
        raise ValidationError("Invalid threshold, reason or effective date.")
    policy = AlertPolicy.objects.create(
        created_by=actor,
        low_credit_percent=low_credit_percent,
        effective_from=effective_from,
        reason=reason,
    )
    AuditEntry.objects.create(
        actor_id=actor.pk,
        actor_role=actor.role,
        action="config.alert_policy_created",
        resource_type="portal_alertpolicy",
        resource_id=str(policy.pk),
        reason=reason,
        data={
            "low_credit_percent": low_credit_percent,
            "effective_from": effective_from.isoformat(),
        },
    )
    return policy


@transaction.atomic
@audit_actor
def create_policy(
    actor,
    meter_id,
    reason,
    pulses_per_liter=450,
    no_flow_timeout_seconds=30,
    coast_down_seconds=10,
    effective_from=None,
):
    if not 10 <= len(reason.strip()) <= 1000:
        raise ValidationError("A 10–1000 character reason is required.")
    for value, low, high in [
        (pulses_per_liter, 1, 100000),
        (no_flow_timeout_seconds, 1, 300),
        (coast_down_seconds, 0, 60),
    ]:
        if type(value) is not int or not low <= value <= high:
            raise ValidationError("Device setting is outside its supported range.")
    actor = authorized_actor(actor, ["administrator"])
    device = locked_device(meter_id, actor)
    installation = Installation.objects.filter(device=device, valid_to__isnull=True).first()
    if installation is None or device.activation == "retired":
        raise BillingConflict("A current non-retired installation is required.")
    now = timezone.now()
    effective_from = effective_from or now
    if effective_from < now - timedelta(seconds=5) or effective_from > now + timedelta(days=30):
        raise ValidationError("Configuration must become effective now or within 30 days.")
    pending = DevicePolicy.objects.filter(device=device, state="pending").first()
    if pending and pending.last_sent_at is not None:
        raise BillingConflict(
            "Await acknowledgement of dispatched configuration before replacing it."
        )
    if pending:
        pending.state = "superseded"
        pending.save(update_fields=["state"])
    counter, _ = PolicySequence.objects.get_or_create(device=device)
    counter.last_sequence += 1
    counter.save()
    payload = {
        "pulses_per_liter": pulses_per_liter,
        "no_flow_timeout_seconds": no_flow_timeout_seconds,
        "coast_down_seconds": coast_down_seconds,
    }
    return DevicePolicy.objects.create(
        device=device,
        installation=installation,
        sequence=counter.last_sequence,
        payload=payload,
        payload_hash=fingerprint(payload),
        created_by=actor,
        reason=reason,
        effective_from=effective_from,
    )


def invalidate_policies(device):
    for policy in DevicePolicy.objects.filter(device=device, state="pending"):
        if (
            device.activation == "retired"
            or not Installation.objects.filter(
                pk=policy.installation_id, valid_to__isnull=True
            ).exists()
        ):
            policy.state = "superseded"
            policy.save(update_fields=["state"])


def policy_work(device, now):
    invalidate_policies(device)
    work = []
    for policy in DevicePolicy.objects.filter(
        device=device, state="pending", effective_from__lte=now
    ):
        policy.last_sent_at = now
        policy.save(update_fields=["last_sent_at"])
        work.append(
            {
                "config_id": policy.pk,
                "sequence": policy.sequence,
                "payload": policy.payload,
                "payload_hash": policy.payload_hash,
                "effective_from": policy.effective_from,
            }
        )
    return work


def acknowledge_policy(device, data):
    policy = DevicePolicy.objects.filter(pk=data["target_id"], device=device).first()
    if (
        policy is None
        or policy.state != "pending"
        or policy.last_sent_at is None
        or data["attempt"] != 1
    ):
        return "invalid_config_target"
    if (
        policy.sequence != data["config_sequence"]
        or policy.payload_hash != data["config_hash"]
        or policy.effective_from > timezone.now()
    ):
        return "config_ack_mismatch"
    if not Installation.objects.filter(pk=policy.installation_id, valid_to__isnull=True).exists():
        return "config_binding_changed"
    policy.state = "applied" if data["result"] == "applied" else "rejected"
    policy.acknowledged_at = timezone.now()
    policy.rejection_reason = data["reason"] if data["result"] == "rejected" else ""
    policy.save(update_fields=["state", "acknowledged_at", "rejection_reason"])
    return None
