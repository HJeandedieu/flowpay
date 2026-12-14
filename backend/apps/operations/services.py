import hashlib
import json
from datetime import timedelta

from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from apps.billing.models import (
    CreditGrant,
    LedgerEntry,
    Payment,
    PaymentException,
)
from apps.billing.services import BillingConflict
from apps.devices.models import Installation
from apps.devices.services import authorized_actor, event, locked_device
from apps.portal.audit import audit_actor
from apps.telemetry.models import ReconciliationIssue
from apps.telemetry.services import contact, lock_device
from apps.telemetry.status import state_for

from .accounting import (
    applied_volume,
    blocked,
    expected_credit,
    open_case,
    policy_for,
    reconcile_snapshot,
    snapshot_verified,
)
from .models import (
    Acknowledgement,
    ControlState,
    CreditAccount,
    ReconciliationAction,
    ReconciliationCase,
    SupplyCommand,
    UtilityHold,
)


def normalized(data):
    return json.loads(json.dumps(data, cls=DjangoJSONEncoder, sort_keys=True))


def fingerprint(data):
    return hashlib.sha256(
        json.dumps(normalized(data), sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def expire_commands(device):
    SupplyCommand.objects.filter(
        device=device, state="pending", expires_at__lte=timezone.now()
    ).update(state="expired")


def binding_current(device, installation_id):
    return Installation.objects.filter(
        pk=installation_id, device=device, valid_to__isnull=True
    ).exists()


def flag_invalid_work(device):
    from apps.portal.services import invalidate_policies

    invalidate_policies(device)
    for grant in CreditGrant.objects.filter(device=device, state="issued"):
        if device.activation == "retired" or not binding_current(device, grant.installation_id):
            grant.state = "exception"
            grant.save(update_fields=["state"])
            Payment.objects.filter(pk=grant.payment_id).update(fulfillment="exception")
            open_case(device, "grant_binding_changed", grant.pk, {"grant_id": str(grant.pk)})
    for command in SupplyCommand.objects.filter(device=device, state="pending"):
        if device.activation == "retired" or not binding_current(device, command.installation_id):
            command.state = "superseded"
            command.save(update_fields=["state"])


@transaction.atomic
def poll_work(principal):
    device = lock_device(principal)
    now = timezone.now()
    contact(device, now)
    expire_commands(device)
    flag_invalid_work(device)
    account = reconcile_snapshot(device)
    policy = policy_for(device)
    grants = []
    if account.initialized and not blocked(device):
        next_sequence = account.applied_sequence + 1
        for grant in CreditGrant.objects.filter(device=device, state="issued").order_by("sequence")[
            :100
        ]:
            if grant.sequence != next_sequence:
                break
            if not binding_current(device, grant.installation_id):
                break
            grant.last_sent_at = now
            grant.save(update_fields=["last_sent_at"])
            grants.append(
                {
                    "grant_id": grant.pk,
                    "sequence": grant.sequence,
                    "amount_ml": grant.amount_ml,
                    "attempt": grant.delivery_attempt,
                    "issued_at": grant.issued_at,
                }
            )
            next_sequence += 1
    commands = []
    for command in SupplyCommand.objects.filter(
        device=device, state="pending", expires_at__gt=now
    ).order_by("sequence")[:100]:
        command.last_sent_at = now
        command.save(update_fields=["last_sent_at"])
        commands.append(
            {
                "command_id": command.pk,
                "sequence": command.sequence,
                "action": command.action,
                "hold_id": command.hold_id,
                "reason": command.reason,
                "issued_at": command.issued_at,
                "expires_at": command.expires_at,
            }
        )
    from apps.portal.services import policy_work

    return {
        "server_time": now,
        "grants": grants,
        "commands": commands,
        "policy": policy,
        "configurations": policy_work(device, now),
    }


@transaction.atomic
@audit_actor
def create_command(actor, meter_id, action, reason, idempotency_key, hold_id=None, expires_in=60):
    if (
        action not in {"enable", "disable", "clear_hold"}
        or not reason.strip()
        or not 5 <= expires_in <= 3600
    ):
        raise ValidationError("Invalid command or expiry.")
    actor = authorized_actor(actor, ["administrator", "operator"])
    device = locked_device(meter_id, actor)
    expire_commands(device)
    digest = fingerprint(
        {
            "actor": actor.pk,
            "action": action,
            "reason": reason,
            "hold_id": hold_id,
            "expires_in": expires_in,
        }
    )
    existing = SupplyCommand.objects.filter(device=device, idempotency_key=idempotency_key).first()
    if existing:
        if existing.request_hash != digest:
            raise BillingConflict("Command key was already used for different work.")
        return existing, False
    installation = Installation.objects.filter(device=device, valid_to__isnull=True).first()
    if installation is None or device.activation == "retired":
        raise BillingConflict("A current, non-retired installation is required.")
    hold = None
    if action == "enable":
        if (
            not policy_for(device)["activation_active"]
            or UtilityHold.objects.filter(device=device, active=True).exists()
            or blocked(device)
        ):
            raise BillingConflict(
                "Resolve activation, utility holds and reconciliation before requesting enable."
            )
    elif action == "disable":
        if UtilityHold.objects.filter(device=device, active=True).count() >= 100:
            raise BillingConflict("Review existing utility holds before adding another.")
        hold = UtilityHold.objects.create(
            device=device, installation=installation, reason=reason, created_by=actor
        )
        SupplyCommand.objects.filter(
            device=device, state="pending", action__in=["enable", "clear_hold"]
        ).update(state="superseded")
    elif action == "clear_hold":
        hold = UtilityHold.objects.filter(pk=hold_id, device=device, active=True).first()
        if hold is None:
            raise NotFound()
    control, _ = ControlState.objects.get_or_create(device=device)
    if control.last_command_sequence >= 9007199254740991:
        raise BillingConflict("Command sequence exhausted; service required.")
    control.last_command_sequence += 1
    if action == "enable":
        control.desired_enabled = True
    elif action == "disable":
        control.desired_enabled = False
    control.save()
    now = timezone.now()
    command = SupplyCommand.objects.create(
        device=device,
        installation=installation,
        sequence=control.last_command_sequence,
        action=action,
        hold=hold,
        issuer=actor,
        reason=reason,
        idempotency_key=idempotency_key,
        request_hash=digest,
        issued_at=now,
        expires_at=now + timedelta(seconds=expires_in),
    )
    event(
        device,
        actor,
        "supply_" + action,
        reason,
        command_id=str(command.pk),
        hold_id=str(hold.pk) if hold else None,
    )
    return command, True


def grant_ack(device, data):
    grant = CreditGrant.objects.filter(pk=data["target_id"], device=device).first()
    if grant is None:
        raise NotFound()
    account, _ = CreditAccount.objects.get_or_create(device=device)
    if (
        not binding_current(device, grant.installation_id)
        or grant.state != "issued"
        or grant.delivery_attempt != data["attempt"]
        or grant.last_sent_at is None
        or data["grant_sequence"] != grant.sequence
    ):
        return "invalid_grant_target"
    if data["result"] == "rejected":
        grant.state = "exception"
        grant.save(update_fields=["state"])
        Payment.objects.filter(pk=grant.payment_id).update(fulfillment="exception")
        open_case(device, "grant_rejected", grant.pk, {"reason": data["reason"]})
        return None
    if (
        not account.initialized
        or grant.sequence != account.applied_sequence + 1
        or data["last_applied_grant_seq"] != grant.sequence
    ):
        return "grant_ack_sequence"
    total_after = applied_volume(device) + grant.amount_ml
    application_total = data.get("total_ml_at_apply", data["total_ml"])
    application_residual = data.get("residual_ml_at_apply", data["residual_ml"])
    expected_after = expected_credit(account, application_total, application_residual, total_after)
    expected_now = expected_credit(account, data["total_ml"], data["residual_ml"], total_after)
    if (
        application_total > data["total_ml"]
        or application_residual > application_total
        or expected_after != data["credit_after_apply_ml"]
        or expected_now != data["credit_ml"]
        or expected_after is None
        or expected_after < grant.amount_ml
        or expected_now is None
        or expected_now < 0
    ):
        return "grant_ack_balance"
    grant.state, grant.applied_at = "applied", timezone.now()
    grant.save(update_fields=["state", "applied_at"])
    account.applied_sequence = grant.sequence
    if data["total_ml"] >= account.observed_total_ml:
        account.observed_total_ml, account.observed_credit_ml = data["total_ml"], data["credit_ml"]
    account.save()
    Payment.objects.filter(pk=grant.payment_id).update(fulfillment="issued")
    reconcile_snapshot(device)
    from apps.notifications.services import grant_applied

    grant_applied(device, grant, data)
    return None


def command_ack(device, data):
    command = SupplyCommand.objects.filter(pk=data["target_id"], device=device).first()
    if command is None:
        raise NotFound()
    expire_commands(device)
    command.refresh_from_db()
    control, _ = ControlState.objects.get_or_create(device=device)
    account = CreditAccount.objects.filter(device=device, initialized=True).first()
    if (
        data["attempt"] != 1
        or not binding_current(device, command.installation_id)
        or command.last_sent_at is None
        or data["command_sequence"] != command.sequence
    ):
        return "invalid_command_target"
    if data["result"] == "applied":
        if command.state != "pending" or command.sequence <= control.last_ack_command_sequence:
            return "stale_command_ack"
        if command.action == "disable":
            if data["pump_commanded"]:
                return "disable_not_enforced"
            command.hold.confirmed_at = timezone.now()
            command.hold.save(update_fields=["confirmed_at"])
        elif command.action == "clear_hold":
            command.hold.active, command.hold.cleared_at = False, timezone.now()
            command.hold.save(update_fields=["active", "cleared_at"])
            if not UtilityHold.objects.filter(device=device, active=True).exists():
                control.desired_enabled = True
        elif (
            not policy_for(device)["activation_active"]
            or data["safety_locked"]
            or not data["pump_commanded"]
            or data["credit_ml"] <= 0
            or account is None
            or data["last_applied_grant_seq"] != account.applied_sequence
            or expected_credit(account, data["total_ml"], data["residual_ml"]) != data["credit_ml"]
            or UtilityHold.objects.filter(device=device, active=True).exists()
            or blocked(device)
        ):
            return "enable_not_authorized"
        command.state = "applied"
    elif command.state == "pending":
        command.state = "rejected"
        command.rejection_reason = data["reason"]
    elif command.state not in {"expired", "superseded"}:
        return "command_terminal_conflict"
    command.acknowledged_at = timezone.now()
    command.save(update_fields=["state", "rejection_reason", "acknowledged_at"])
    control.last_ack_command_sequence = max(control.last_ack_command_sequence, command.sequence)
    control.save(update_fields=["last_ack_command_sequence", "desired_enabled"])
    return None


def acknowledge(principal, data):
    if data["device_id"] != principal.device_id:
        from rest_framework.exceptions import PermissionDenied

        raise PermissionDenied()
    digest = fingerprint(data)
    failure = None
    with transaction.atomic():
        device = lock_device(principal)
        contact(device, timezone.now())
        receipt = Acknowledgement.objects.filter(device=device, ack_id=data["ack_id"]).first()
        terminal = Acknowledgement.objects.filter(
            device=device, kind=data["kind"], target_id=data["target_id"], attempt=data["attempt"]
        ).first()
        if receipt or terminal:
            saved = receipt or terminal
            comparable = normalized(data)
            old = saved.payload.copy()
            if not receipt:
                comparable.pop("ack_id", None)
                old.pop("ack_id", None)
            if old != comparable:
                failure = "ack_conflict"
            else:
                return {"accepted": True, "duplicate": True, "server_time": timezone.now()}
        else:
            from apps.portal.services import acknowledge_policy

            failure = (
                grant_ack(device, data)
                if data["kind"] == "grant"
                else acknowledge_policy(device, data)
                if data["kind"] == "config"
                else command_ack(device, data)
            )
            if failure is None:
                Acknowledgement.objects.create(
                    device=device,
                    ack_id=data["ack_id"],
                    kind=data["kind"],
                    target_id=data["target_id"],
                    attempt=data["attempt"],
                    result=data["result"],
                    payload=normalized(data),
                    payload_hash=digest,
                )
        if failure:
            open_case(device, failure, data["target_id"], {"ack": normalized(data)})
    if failure:
        raise BillingConflict("Acknowledgement conflicts with issued work; review required.")
    return {"accepted": True, "duplicate": False, "server_time": timezone.now()}


@transaction.atomic
@audit_actor
def reconcile(actor, meter_id, action, target_id, reason, evidence, idempotency_key):
    actor = authorized_actor(actor, ["administrator"])
    device = locked_device(meter_id, actor)
    digest = fingerprint(
        {
            "actor": actor.pk,
            "action": action,
            "target": target_id,
            "reason": reason,
            "evidence": evidence,
        }
    )
    prior = ReconciliationAction.objects.filter(
        device=device, idempotency_key=idempotency_key
    ).first()
    if prior:
        if prior.request_hash != digest:
            raise BillingConflict("Reconciliation key conflict.")
        return prior.outcome
    account = reconcile_snapshot(device)
    state = state_for(device, None)
    snapshot = state["snapshot"]
    if (
        snapshot is None
        or state["freshness"] != "fresh"
        or not account.initialized
        or account.verified_event_id != snapshot.event_id
        or account.applied_sequence != snapshot.last_applied_grant_seq
        or expected_credit(account, snapshot.total_ml, snapshot.residual_ml) != snapshot.credit_ml
        or snapshot.pump_commanded
        or snapshot.pump_observed is True
    ):
        raise BillingConflict("Fresh, mathematically verified stopped-device evidence is required.")
    if action == "review_telemetry_issue":
        issue = ReconciliationIssue.objects.filter(
            pk=target_id, device=device, resolved_at__isnull=True
        ).first()
        if issue is None:
            raise NotFound()
        issue.resolved_at = timezone.now()
        issue.save(update_fields=["resolved_at"])
        outcome = {"telemetry_issue_id": issue.pk, "resolved": True}
    elif action == "review_case":
        case = ReconciliationCase.objects.filter(
            pk=target_id, device=device, resolved_at__isnull=True
        ).first()
        if case is None:
            raise NotFound()
        if (
            case.code in {"grant_rejected", "grant_binding_changed"}
            and CreditGrant.objects.filter(pk=case.reference_key, state="exception").exists()
        ):
            raise BillingConflict("Resolve the grant exception first.")
        case.resolved_at, case.resolved_by, case.resolution_reason = timezone.now(), actor, reason
        case.save()
        outcome = {"case_id": case.pk, "resolved": True}
    elif action == "retry_grant":
        grant = CreditGrant.objects.filter(pk=target_id, device=device, state="exception").first()
        if grant is None:
            raise NotFound()
        if (
            not binding_current(device, grant.installation_id)
            or grant.sequence != account.applied_sequence + 1
        ):
            raise BillingConflict(
                "Only the next grant for the current installation can be retried."
            )
        if (
            ReconciliationCase.objects.filter(device=device, resolved_at__isnull=True)
            .exclude(code="grant_rejected", reference_key=str(grant.pk))
            .exists()
        ):
            raise BillingConflict("Resolve other cases before retrying credit.")
        grant.state, grant.last_sent_at = "issued", None
        grant.delivery_attempt += 1
        grant.save(update_fields=["state", "delivery_attempt", "last_sent_at"])
        Payment.objects.filter(pk=grant.payment_id).update(fulfillment="issued")
        ReconciliationCase.objects.filter(
            device=device,
            code="grant_rejected",
            reference_key=str(grant.pk),
            resolved_at__isnull=True,
        ).update(resolved_at=timezone.now(), resolved_by=actor, resolution_reason=reason)
        outcome = {"grant_id": str(grant.pk), "attempt": grant.delivery_attempt}
    elif action == "release_payment":
        payment = Payment.objects.select_for_update().filter(pk=target_id, device=device).first()
        if payment is None:
            raise NotFound()
        if (
            blocked(device)
            or payment.status not in {"successful", "expired"}
            or not LedgerEntry.objects.filter(
                payment=payment, kind="payment_received", disposition="held"
            ).exists()
            or CreditGrant.objects.filter(payment=payment).exists()
        ):
            raise BillingConflict("A captured held payment without issued credit is required.")
        customer = payment.customer
        if (
            not binding_current(device, payment.installation_id)
            or device.activation != "active"
            or not customer.is_active
            or not customer.is_phone_verified
            or customer.role != "customer"
        ):
            raise BillingConflict("Original customer binding must be eligible.")
        from apps.billing.services import fulfill

        fulfill(payment, None, device, payment.customer)
        if payment.fulfillment != "issued":
            raise BillingConflict("Original customer binding must be eligible.")
        grant = CreditGrant.objects.get(payment=payment)
        LedgerEntry.objects.create(
            payment=payment,
            grant=grant,
            kind="credit_released",
            amount_rwf=0,
            volume_ml=grant.amount_ml,
            disposition="credit_issued",
        )
        payment.save(update_fields=["fulfillment"])
        PaymentException.objects.filter(payment=payment, resolved_at__isnull=True).update(
            resolved_at=timezone.now()
        )
        outcome = {"payment_id": str(payment.pk), "grant_id": str(grant.pk)}
    else:
        raise ValidationError("Unknown reconciliation action.")
    ReconciliationAction.objects.create(
        device=device,
        actor=actor,
        idempotency_key=idempotency_key,
        request_hash=digest,
        action=action,
        reason=reason,
        evidence=evidence,
        outcome=outcome,
    )
    event(device, actor, "reconciliation", reason, operation=action, evidence=evidence, **outcome)
    return outcome


def prepare_reassignment(device, proof):
    from apps.portal.models import DevicePolicy

    if DevicePolicy.objects.filter(
        device=device, state="pending", last_sent_at__isnull=False
    ).exists():
        raise BillingConflict("Await configuration acknowledgement before handover.")
    from apps.incidents.models import ACTIVE, Incident, ReopenRequest

    if (
        Incident.objects.filter(device=device, status__in=ACTIVE).exists()
        or ReopenRequest.objects.filter(incident__device=device, status="pending").exists()
    ):
        raise BillingConflict("Settle active incidents and reopening requests before handover.")
    state = state_for(device, None)
    snapshot = state["snapshot"]
    expire_commands(device)
    reconcile_snapshot(device)
    if (
        snapshot is None
        or state["freshness"] != "fresh"
        or not snapshot_verified(device, snapshot)
        or snapshot.credit_ml != 0
        or snapshot.safety_locked
        or snapshot.fault
        or snapshot.pump_commanded
        or snapshot.pump_observed is True
        or CreditGrant.objects.filter(device=device, state__in=["issued", "exception"]).exists()
        or Payment.objects.filter(device=device)
        .filter(Q(status="pending") | Q(fulfillment="exception"))
        .exists()
        or SupplyCommand.objects.filter(device=device, state="pending").exists()
        or UtilityHold.objects.filter(device=device, active=True).exists()
        or ReconciliationIssue.objects.filter(device=device, resolved_at__isnull=True).exists()
        or type(proof.get("verified_remaining_ml")) is not int
        or proof["verified_remaining_ml"] != 0
        or type(proof.get("verified_pending_grants")) is not int
        or proof["verified_pending_grants"] != 0
        or proof.get("supervised_reset_confirmed") is not True
        or not isinstance(proof.get("evidence"), str)
        or len(proof["evidence"].strip()) < 10
    ):
        raise BillingConflict(
            "Fresh verified zero credit and settled ledger/controls are required for handover."
        )
