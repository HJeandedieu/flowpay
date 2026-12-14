import secrets
from datetime import timedelta

from django.apps import apps
from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, NotFound, PermissionDenied, ValidationError

from apps.accounts.models import User
from apps.portal.audit import audit_actor

from .models import ClaimCode, Device, DeviceEvent, Installation, MeterClaim

LOCATION_FIELDS = (
    "address",
    "district",
    "sector",
    "cell",
    "village",
    "latitude",
    "longitude",
    "accuracy_m",
    "location_source",
    "location_consent",
    "pin_confirmed",
)


class Conflict(APIException):
    status_code = 409
    default_code = "conflict"
    default_detail = "The operation conflicts with current meter state."


def authorized_actor(actor, roles):
    actor = User.objects.get(pk=actor.pk)
    if not actor.is_active or not actor.is_phone_verified or actor.role not in roles:
        raise PermissionDenied()
    return actor


def locked_device(meter_id, actor=None):
    device = Device.objects.select_for_update().filter(pk=meter_id).first()
    if device is None:
        raise NotFound()
    if actor is not None:
        from apps.portal.scope import require_branch

        require_branch(actor, device)
    return device


def event(device, actor, action, reason, **details):
    DeviceEvent.objects.create(
        device=device, actor=actor, action=action, reason=reason, details=details
    )


def new_claim_code(device):
    now = timezone.now()
    ClaimCode.objects.filter(device=device, used_at__isnull=True, revoked_at__isnull=True).update(
        revoked_at=now
    )
    raw = secrets.token_urlsafe(24)
    code = ClaimCode.objects.create(
        device=device, code_hash=make_password(raw), expires_at=now + timedelta(hours=24)
    )
    return {
        "meter_id": device.pk,
        "claim_code": raw,
        "claim_code_expires_at": code.expires_at,
        "qr_payload": {
            "version": 1,
            "meter_id": device.pk,
            "claim_code": raw,
            "expires_at": code.expires_at,
        },
    }


def new_device_credential(meter_id):
    # The public locator permits indexed lookup before verifying the salted hash.
    return meter_id + "." + secrets.token_urlsafe(32)


@audit_actor
def provision(actor, meter_id, serial_number, hardware_model, reason, branch_id=None):
    actor = authorized_actor(actor, [User.Role.ADMINISTRATOR])
    credential = new_device_credential(meter_id)
    try:
        with transaction.atomic():
            device = Device.objects.create(
                branch_id=branch_id or actor.branch_id,
                meter_id=meter_id,
                serial_number=serial_number,
                hardware_model=hardware_model,
                credential_hash=make_password(credential),
                provisioned_by=actor,
            )
            result = new_claim_code(device)
            event(device, actor, "provisioned", reason)
            return {**result, "device_credential": credential}
    except IntegrityError as exc:
        if (
            Device.objects.filter(pk=meter_id).exists()
            or Device.objects.filter(serial_number=serial_number).exists()
        ):
            raise Conflict("Meter ID or serial number already exists.") from exc
        raise


@transaction.atomic
@audit_actor
def reissue_code(actor, meter_id, reason):
    actor = authorized_actor(actor, [User.Role.ADMINISTRATOR])
    device = locked_device(meter_id, actor)
    if device.activation != Device.Activation.PROVISIONED:
        raise Conflict("Only an unassigned provisioned meter can receive a claim code.")
    result = new_claim_code(device)
    event(device, actor, "claim_code_reissued", reason)
    return result


@transaction.atomic
@audit_actor
def rotate_credential(actor, meter_id, reason):
    actor = authorized_actor(actor, [User.Role.ADMINISTRATOR])
    device = locked_device(meter_id, actor)
    if device.activation == Device.Activation.RETIRED:
        raise Conflict("Retired devices cannot receive new credentials.")
    raw = new_device_credential(meter_id)
    device.credential_hash = make_password(raw)
    device.save(update_fields=["credential_hash"])
    event(device, actor, "credential_rotated", reason)
    return {"meter_id": device.pk, "device_credential": raw}


@transaction.atomic
@audit_actor
def submit_claim(actor, meter_id, claim_code, **location):
    actor = authorized_actor(actor, [User.Role.CUSTOMER])
    failure = ValidationError("Invalid or unavailable claim code.")
    device = Device.objects.select_for_update().filter(pk=meter_id).first()
    if device is None:
        make_password(claim_code)
        raise failure
    code = ClaimCode.objects.filter(
        device=device, used_at__isnull=True, revoked_at__isnull=True
    ).first()
    valid = check_password(claim_code, code.code_hash) if code else False
    if (
        not valid
        or code.expires_at <= timezone.now()
        or device.activation != Device.Activation.PROVISIONED
        or Installation.objects.filter(device=device, valid_to__isnull=True).exists()
    ):
        raise failure
    code.used_at = timezone.now()
    code.save(update_fields=["used_at"])
    claim = MeterClaim.objects.create(device=device, customer=actor, claim_code=code, **location)
    device.activation = Device.Activation.PENDING
    device.save(update_fields=["activation"])
    event(
        device,
        actor,
        "claim_submitted",
        "Customer confirmed installation and location consent.",
        claim_id=str(claim.pk),
    )
    return claim


@transaction.atomic
@audit_actor
def decide_claim(actor, claim_id, decision, reason):
    actor = authorized_actor(actor, [User.Role.ADMINISTRATOR, User.Role.OPERATOR])
    reference = MeterClaim.objects.filter(pk=claim_id).values("device_id").first()
    if reference is None:
        raise NotFound()
    device = locked_device(reference["device_id"], actor)
    claim = MeterClaim.objects.select_for_update().get(pk=claim_id)
    if claim.status != MeterClaim.Status.PENDING or device.activation != Device.Activation.PENDING:
        raise Conflict("The claim is no longer pending.")
    now = timezone.now()
    if decision == "approve":
        customer = User.objects.select_for_update().get(pk=claim.customer_id)
        if (
            not customer.is_active
            or not customer.is_phone_verified
            or customer.role != User.Role.CUSTOMER
        ):
            raise Conflict(
                "The customer is no longer eligible. Reject the claim or resolve the account first."
            )
        if Installation.objects.filter(device=device, valid_to__isnull=True).exists():
            raise Conflict("The device already has a current installation.")
        installation = Installation.objects.create(
            device=device,
            customer=customer,
            claim=claim,
            approved_by=actor,
            valid_from=now,
            **{field: getattr(claim, field) for field in LOCATION_FIELDS},
        )
        from apps.telemetry.models import TelemetrySnapshot

        cutover = TelemetrySnapshot.objects.filter(device=device).first()
        if cutover:
            installation.start_boot_counter, installation.start_seq = (
                cutover.boot_counter,
                cutover.seq,
            )
            installation.save(update_fields=["start_boot_counter", "start_seq"])
        claim.status = MeterClaim.Status.APPROVED
        device.activation = Device.Activation.ACTIVE
        details = {"installation_id": str(installation.pk)}
    elif decision == "reject":
        claim.status = MeterClaim.Status.REJECTED
        device.activation = Device.Activation.PROVISIONED
        details = {}
    else:
        raise ValidationError({"decision": "Expected approve or reject."})
    claim.decided_at, claim.decided_by, claim.decision_reason = now, actor, reason
    claim.save(update_fields=["status", "decided_at", "decided_by", "decision_reason"])
    device.save(update_fields=["activation"])
    event(device, actor, "claim_" + claim.status, reason, claim_id=str(claim.pk), **details)
    return claim


def require_handover_proof(proof):
    if not settings.DEBUG:
        raise Conflict("Supervised prototype handover is available only in local DEBUG mode.")
    if any(config.label in {"billing", "telemetry"} for config in apps.get_app_configs()):
        raise Conflict("Integrate ledger and device reconciliation before permitting handover.")
    if (
        type(proof.get("verified_remaining_ml")) is not int
        or type(proof.get("verified_pending_grants")) is not int
    ):
        raise Conflict("Verified credit and grant counts must be integers.")
    if (
        proof.get("verified_remaining_ml") != 0
        or proof.get("verified_pending_grants") != 0
        or proof.get("supervised_reset_confirmed") is not True
        or not proof.get("evidence")
    ):
        raise Conflict("A supervised zero-credit, zero-pending-grant handover is required.")


@transaction.atomic
@audit_actor
def lifecycle(actor, meter_id, action, reason, **proof):
    roles = (
        [User.Role.ADMINISTRATOR, User.Role.OPERATOR]
        if action in {"suspend", "reactivate"}
        else [User.Role.ADMINISTRATOR]
    )
    actor = authorized_actor(actor, roles)
    device = locked_device(meter_id, actor)
    previous = device.activation
    installation = Installation.objects.filter(device=device, valid_to__isnull=True).first()
    result = {"meter_id": device.pk}
    details = {"previous_activation": previous}
    if action == "suspend" and previous == Device.Activation.ACTIVE:
        device.activation = Device.Activation.SUSPENDED
    elif action == "reactivate" and previous == Device.Activation.SUSPENDED:
        if (
            installation is None
            or not User.objects.filter(
                pk=installation.customer_id,
                role=User.Role.CUSTOMER,
                is_active=True,
                is_phone_verified=True,
            ).exists()
        ):
            raise Conflict("Reactivation requires an eligible current customer installation.")
        device.activation = Device.Activation.ACTIVE
    elif action == "retire" and previous != Device.Activation.RETIRED:
        now = timezone.now()
        MeterClaim.objects.filter(device=device, status=MeterClaim.Status.PENDING).update(
            status=MeterClaim.Status.CANCELLED,
            decided_at=now,
            decided_by=actor,
            decision_reason=reason,
        )
        device.activation = Device.Activation.RETIRED
        device.credential_hash = make_password(None)
    elif (
        action == "reassign"
        and previous == Device.Activation.SUSPENDED
        and installation is not None
    ):
        if any(config.label == "operations" for config in apps.get_app_configs()):
            from apps.operations.services import prepare_reassignment

            prepare_reassignment(device, proof)
        else:
            require_handover_proof(proof)
        device.activation = Device.Activation.PROVISIONED
        credential = new_device_credential(meter_id)
        device.credential_hash = make_password(credential)
        result.update(new_claim_code(device))
        result["device_credential"] = credential
        details.update(proof)
    else:
        raise Conflict("Invalid lifecycle transition.")
    if action in {"retire", "reassign"}:
        now = timezone.now()
        if installation:
            installation.valid_to, installation.end_reason = now, reason
            from apps.telemetry.models import TelemetrySnapshot

            cutover = TelemetrySnapshot.objects.filter(device=device).first()
            if cutover:
                installation.end_boot_counter, installation.end_seq = (
                    cutover.boot_counter,
                    cutover.seq,
                )
            installation.save(
                update_fields=["valid_to", "end_reason", "end_boot_counter", "end_seq"]
            )
            details["ended_installation_id"] = str(installation.pk)
        if action == "retire":
            ClaimCode.objects.filter(
                device=device, used_at__isnull=True, revoked_at__isnull=True
            ).update(revoked_at=now)
    device.save(update_fields=["activation", "credential_hash"])
    if action in {"retire", "reassign"}:
        from apps.operations.services import flag_invalid_work

        flag_invalid_work(device)
    details["activation"] = device.activation
    event(device, actor, action, reason, **details)
    result["activation"] = device.activation
    return result
