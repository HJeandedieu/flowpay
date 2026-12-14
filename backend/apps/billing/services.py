import hashlib
import json
from datetime import timedelta
from uuid import uuid4

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, NotFound, ValidationError

from apps.accounts.models import User
from apps.devices.models import Device, Installation
from apps.devices.services import authorized_actor, locked_device
from apps.portal.audit import audit_actor

from .models import (
    MAX_COUNTER,
    CallbackAnomaly,
    CreditGrant,
    LedgerEntry,
    MeterGrantSequence,
    Payment,
    PaymentException,
    ProviderEvent,
    Tariff,
    TariffSchedule,
)


class BillingConflict(APIException):
    status_code = 409
    default_code = "billing_conflict"
    default_detail = "Payment conflicts with current state."


class BillingUnavailable(APIException):
    status_code = 503
    default_code = "billing_unavailable"
    default_detail = "The mock provider or demo tariff is not configured."


def require_mock():
    if (
        not (settings.DEBUG or settings.LAN_HTTPS_MODE)
        or not settings.MOCK_PAYMENTS_ENABLED
        or len(settings.MOCK_PAYMENT_SECRET) < 32
    ):
        raise BillingUnavailable()


def current_tariff(now=None):
    tariff = (
        Tariff.objects.filter(effective_from__lte=now or timezone.now())
        .order_by("-effective_from", "-version")
        .first()
    )
    if tariff is None:
        raise BillingUnavailable("Create an effective demo tariff before purchasing water.")
    return tariff


@transaction.atomic
@audit_actor
def create_tariff(actor, price_rwf_per_liter, reason, effective_from=None):
    actor = authorized_actor(actor, [User.Role.ADMINISTRATOR])
    schedule, _ = TariffSchedule.objects.select_for_update().get_or_create(key="demo")
    now = timezone.now()
    if effective_from is not None and effective_from < now:
        raise ValidationError(
            {"effective_from": "Do not backdate tariffs; omit the field for immediate activation."}
        )
    effective_from = effective_from or now
    if Tariff.objects.filter(effective_from=effective_from).exists():
        raise BillingConflict("A tariff already starts at this time.")
    schedule.last_version += 1
    schedule.save(update_fields=["last_version"])
    return Tariff.objects.create(
        version=schedule.last_version,
        price_rwf_per_liter=price_rwf_per_liter,
        effective_from=effective_from,
        created_at=now,
        created_by=actor,
        reason=reason,
    )


def eligible_installation(actor, device):
    installation = Installation.objects.filter(
        device=device, customer=actor, valid_to__isnull=True
    ).first()
    if installation is None:
        raise NotFound()
    if device.activation != Device.Activation.ACTIVE:
        raise BillingConflict("Purchases require an approved active meter.")
    return installation


def quote(device, amount_rwf, tariff):
    volume = amount_rwf * 1000 // tariff.price_rwf_per_liter
    if volume < 1:
        raise ValidationError(
            {"amount_rwf": "This amount buys less than one milliliter at the selected tariff."}
        )
    return {
        "meter_id": device.pk,
        "amount_rwf": amount_rwf,
        "currency": "RWF",
        "tariff_version": tariff.pk,
        "tariff_rwf_per_liter": tariff.price_rwf_per_liter,
        "volume_ml": volume,
        "fees_rwf": 0,
        "total_rwf": amount_rwf,
    }


def preview(actor, meter_id, amount_rwf):
    require_mock()
    actor = authorized_actor(actor, [User.Role.CUSTOMER])
    device = Device.objects.filter(pk=meter_id).first()
    if device is None:
        raise NotFound()
    eligible_installation(actor, device)
    return quote(device, amount_rwf, current_tariff())


def request_digest(meter_id, amount_rwf, tariff_version):
    return hashlib.sha256(
        json.dumps(
            {"meter_id": meter_id, "amount_rwf": amount_rwf, "tariff_version": tariff_version},
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


@transaction.atomic
@audit_actor
def create_payment(actor, meter_id, amount_rwf, idempotency_key, tariff_version=None):
    require_mock()
    device = locked_device(meter_id)
    actor = User.objects.select_for_update().get(pk=actor.pk)
    authorized_actor(actor, [User.Role.CUSTOMER])
    digest = request_digest(meter_id, amount_rwf, tariff_version)
    existing = Payment.objects.filter(customer=actor, idempotency_key=idempotency_key).first()
    if existing:
        if existing.request_hash != digest:
            raise BillingConflict("Idempotency key was already used with different purchase data.")
        return existing, False
    installation = eligible_installation(actor, device)
    now = timezone.now()
    tariff = current_tariff(now)
    if tariff_version is not None and tariff_version != tariff.pk:
        raise BillingConflict("Tariff changed; request a new preview before confirming.")
    values = quote(device, amount_rwf, tariff)
    payment = Payment.objects.create(
        customer=actor,
        device=device,
        installation=installation,
        tariff=tariff,
        amount_rwf=amount_rwf,
        volume_ml=values["volume_ml"],
        provider_ref="mock-" + uuid4().hex,
        idempotency_key=idempotency_key,
        request_hash=digest,
        created_at=now,
        expires_at=now + timedelta(minutes=15),
    )
    return payment, True


def effective_status(payment, now=None):
    if payment.status == Payment.Status.PENDING and payment.expires_at <= (now or timezone.now()):
        return Payment.Status.EXPIRED
    return payment.status


def expire_payments():
    now = timezone.now()
    return Payment.objects.filter(status=Payment.Status.PENDING, expires_at__lte=now).update(
        status=Payment.Status.EXPIRED, fulfillment=Payment.Fulfillment.NONE, completed_at=now
    )


def anomaly(event, code, payload, digest, now):
    record, created = CallbackAnomaly.objects.get_or_create(
        event=event,
        code=code,
        payload_hash=digest,
        defaults={"evidence": payload, "first_seen_at": now, "last_seen_at": now},
    )
    if not created:
        now = max(timezone.now(), event.last_received_at)
        record.occurrences += 1
        record.last_seen_at = now
        record.save(update_fields=["occurrences", "last_seen_at"])


def received_entry(payment, grant=None):
    return LedgerEntry.objects.get_or_create(
        payment=payment,
        kind="payment_received",
        defaults={
            "grant": grant,
            "amount_rwf": payment.amount_rwf,
            "volume_ml": payment.volume_ml,
            "disposition": "credit_issued" if grant else "held",
        },
    )[0]


def held(payment, event, code):
    payment.fulfillment = Payment.Fulfillment.EXCEPTION
    received_entry(payment)
    PaymentException.objects.get_or_create(payment=payment, code=code, defaults={"event": event})


def fulfill(payment, event, device, customer):
    eligible = (
        device.activation == Device.Activation.ACTIVE
        and customer.is_active
        and customer.is_phone_verified
        and customer.role == User.Role.CUSTOMER
        and Installation.objects.filter(
            pk=payment.installation_id, device=device, customer=customer, valid_to__isnull=True
        ).exists()
    )
    if not eligible:
        held(payment, event, "binding_ineligible")
        return
    sequence, _ = MeterGrantSequence.objects.get_or_create(device=device)
    if sequence.last_sequence >= MAX_COUNTER:
        held(payment, event, "grant_sequence_exhausted")
        return
    sequence.last_sequence += 1
    sequence.save(update_fields=["last_sequence"])
    grant = CreditGrant.objects.create(
        payment=payment,
        device=device,
        installation=payment.installation,
        sequence=sequence.last_sequence,
        amount_ml=payment.volume_ml,
    )
    received_entry(payment, grant)
    payment.fulfillment = Payment.Fulfillment.ISSUED


@transaction.atomic
def process_callback(payload):
    """Called only after raw-body provider authentication and strict validation."""
    canonical = json.loads(json.dumps(payload, default=str, sort_keys=True))
    digest = hashlib.sha256(
        json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    now = timezone.now()
    event, created = ProviderEvent.objects.select_for_update().get_or_create(
        event_id=payload["event_id"],
        defaults={
            "provider_ref": payload["provider_ref"],
            "payload_hash": digest,
            "payload": canonical,
            "received_at": now,
            "last_received_at": now,
        },
    )
    if not created:
        event.deliveries += 1
        now = max(timezone.now(), event.last_received_at)
        event.last_received_at = now
        event.save(update_fields=["deliveries", "last_received_at"])
        if event.payload_hash != digest:
            anomaly(event, "event_payload_changed", canonical, digest, now)
            return {"status": 409, "code": "event_payload_changed", "duplicate": False}
        event.duplicate = True
        event.save(update_fields=["duplicate"])
        if event.http_status != 200:
            anomaly(event, event.error_code, canonical, digest, now)
        return {"status": event.http_status, "code": event.error_code, "duplicate": True}

    reference = (
        Payment.objects.filter(provider_ref=payload["provider_ref"])
        .values("pk", "device_id", "customer_id")
        .first()
    )
    error, status = "", 200
    if reference is None:
        error, status = "unknown_payment_reference", 404
    else:
        device = locked_device(reference["device_id"])
        customer = User.objects.select_for_update().get(pk=reference["customer_id"])
        payment = Payment.objects.select_for_update().get(pk=reference["pk"])
        event.payment = payment
        incoming = payload["status"]
        if payload["amount_rwf"] != payment.amount_rwf or payload["currency"] != payment.currency:
            error, status = "callback_quote_mismatch", 409
        else:
            if (
                effective_status(payment, now) == Payment.Status.EXPIRED
                and payment.status == Payment.Status.PENDING
            ):
                payment.status, payment.fulfillment, payment.completed_at = (
                    Payment.Status.EXPIRED,
                    Payment.Fulfillment.NONE,
                    now,
                )
            if (
                payment.status == Payment.Status.EXPIRED
                and incoming == Payment.Status.SUCCESSFUL
                and CreditGrant.objects.filter(payment=payment).exists()
            ):
                event.duplicate = True
            elif payment.status == Payment.Status.EXPIRED:
                error, status = "payment_expired", 409
                if incoming == Payment.Status.SUCCESSFUL:
                    error = "late_success_after_expiry"
                    held(payment, event, error)
            elif payment.status != Payment.Status.PENDING:
                if incoming == payment.status:
                    event.duplicate = True
                else:
                    error, status = "invalid_terminal_transition", 409
                    PaymentException.objects.get_or_create(
                        payment=payment, code=error, defaults={"event": event}
                    )
            elif incoming == Payment.Status.SUCCESSFUL:
                payment.status, payment.completed_at = Payment.Status.SUCCESSFUL, now
                fulfill(payment, event, device, customer)
            elif incoming == Payment.Status.FAILED:
                payment.status, payment.fulfillment, payment.completed_at = (
                    Payment.Status.FAILED,
                    Payment.Fulfillment.NONE,
                    now,
                )
            payment.save(update_fields=["status", "fulfillment", "completed_at"])
    event.http_status, event.error_code = status, error
    event.save(update_fields=["payment", "http_status", "error_code", "duplicate"])
    if error:
        anomaly(event, error, canonical, digest, now)
    return {"status": status, "code": error, "duplicate": event.duplicate}
