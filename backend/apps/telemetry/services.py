import hashlib
import json
from datetime import timedelta

from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import APIException, AuthenticationFailed, PermissionDenied

from apps.devices.models import Device, Installation

from .models import (
    AccountingObservation,
    ConnectionEvent,
    DeviceBoot,
    ReadingFields,
    ReconciliationIssue,
    Telemetry,
    TelemetrySnapshot,
)

COUNTERS = ("total_pulses", "total_ml", "residual_ml", "last_applied_grant_seq")
FIELDS = [
    field.name
    for field in ReadingFields._meta.fields
    if field.name not in {"received_at", "installation"}
]


class TelemetryConflict(APIException):
    status_code = 409
    default_code = "telemetry_conflict"
    default_detail = "Reading conflicts with stored device state; reconciliation is required."


def lock_device(principal):
    device = Device.objects.select_for_update().filter(pk=principal.device_id).first()
    if (
        device is None
        or device.credential_hash != principal.credential_stamp
        or device.activation == Device.Activation.RETIRED
    ):
        raise AuthenticationFailed("Device credential is no longer valid.")
    return device


def offline_transition(device, now):
    threshold = timedelta(seconds=settings.DEVICE_OFFLINE_AFTER_SECONDS)
    if (
        device.last_seen_at
        and now - device.last_seen_at >= threshold
        and device.offline_since is None
    ):
        device.offline_since = device.last_seen_at + threshold
        outage, _ = ConnectionEvent.objects.get_or_create(
            device=device,
            kind="offline",
            outage_started_at=device.offline_since,
            defaults={"observed_at": now},
        )
        device.save(update_fields=["offline_since"])
        from apps.notifications.services import offline

        offline(device, outage)
        return True
    return False


def contact(device, now):
    offline_transition(device, now)
    if device.offline_since:
        ConnectionEvent.objects.get_or_create(
            device=device,
            kind="recovered",
            outage_started_at=device.offline_since,
            defaults={"observed_at": now},
        )
        device.offline_since = None
    device.last_seen_at = now
    device.save(update_fields=["last_seen_at", "offline_since"])
    from apps.incidents.detection import recovered

    recovered(device)


def mark_offline_devices():
    now = timezone.now()
    cutoff = now - timedelta(seconds=settings.DEVICE_OFFLINE_AFTER_SECONDS)
    candidates = (
        Device.objects.filter(last_seen_at__lte=cutoff, offline_since__isnull=True)
        .exclude(activation=Device.Activation.RETIRED)
        .values_list("pk", flat=True)
    )
    changed = 0
    for device_id in candidates.iterator():
        with transaction.atomic():
            device = Device.objects.select_for_update().get(pk=device_id)
            if device.activation != Device.Activation.RETIRED:
                changed += offline_transition(device, now)
    return changed


def issue(device, data, code, now):
    evidence = json.loads(json.dumps(data, cls=DjangoJSONEncoder))
    record, created = ReconciliationIssue.objects.get_or_create(
        device=device,
        boot_id=data["boot_id"],
        seq=data["seq"],
        code=code,
        defaults={"evidence": evidence, "first_seen_at": now, "last_seen_at": now},
    )
    if not created:
        record.occurrences += 1
        record.last_seen_at = now
        record.save(update_fields=["occurrences", "last_seen_at"])
    from apps.incidents.detection import invalid_reading

    invalid_reading(device, record)


def order(record):
    return record.boot_counter, record.seq


def ordered_before(data):
    return Q(boot_counter__lt=data["boot_counter"]) | Q(
        boot_counter=data["boot_counter"], seq__lt=data["seq"]
    )


def ordered_after(data):
    return Q(boot_counter__gt=data["boot_counter"]) | Q(
        boot_counter=data["boot_counter"], seq__gt=data["seq"]
    )


def inconsistent(data, prior, following):
    chargeable = data["total_ml"] - data["residual_ml"]
    if prior and chargeable < prior.total_ml - prior.residual_ml:
        return "chargeable_counter_regression"
    if following and chargeable > following.total_ml - following.residual_ml:
        return "late_chargeable_inconsistent"
    if prior:
        if any(data[field] < getattr(prior, field) for field in COUNTERS):
            return "counter_regression"
        if (
            data["credit_ml"] > prior.credit_ml
            and data["last_applied_grant_seq"] == prior.last_applied_grant_seq
        ):
            return "unexplained_credit_increase"
    if following and any(data[field] > getattr(following, field) for field in COUNTERS):
        return "late_counter_inconsistent"
    if (
        following
        and following.credit_ml > data["credit_ml"]
        and following.last_applied_grant_seq == data["last_applied_grant_seq"]
    ):
        return "late_credit_inconsistent"
    return None


def ingest(principal, data):
    if data["device_id"] != principal.device_id:
        raise PermissionDenied("Credential cannot submit readings for another device.")
    canonical = json.dumps(data, cls=DjangoJSONEncoder, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(canonical.encode()).hexdigest()
    conflict = None
    result = None
    with transaction.atomic():
        device = lock_device(principal)
        now = timezone.now()
        contact(device, now)
        snapshot = TelemetrySnapshot.objects.filter(device=device).first()
        existing = Telemetry.objects.filter(
            device=device, boot_id=data["boot_id"], seq=data["seq"]
        ).first()
        if existing is None:
            existing = AccountingObservation.objects.filter(
                device=device, boot_id=data["boot_id"], seq=data["seq"]
            ).first()
        if existing:
            if existing.payload_hash != digest:
                conflict = "event_conflict"
            else:
                result = {
                    "accepted": True,
                    "duplicate": True,
                    "latest": snapshot is not None and snapshot.event_id == existing.pk,
                    "server_time": now,
                }
        else:
            boot = DeviceBoot.objects.filter(device=device).filter(
                Q(boot_id=data["boot_id"]) | Q(boot_counter=data["boot_counter"])
            )
            if any(
                row.boot_id != data["boot_id"] or row.boot_counter != data["boot_counter"]
                for row in boot
            ):
                conflict = "boot_identity_conflict"
            else:
                from .history import nearest

                prior = nearest(device, ordered_before(data), reverse=True)
                following = nearest(device, ordered_after(data))
                incoming_order = data["boot_counter"], data["seq"]
                if (
                    snapshot
                    and order(snapshot) < incoming_order
                    and (prior is None or order(snapshot) > order(prior))
                ):
                    prior = snapshot
                if (
                    snapshot
                    and order(snapshot) > incoming_order
                    and (following is None or order(snapshot) < order(following))
                ):
                    following = snapshot
                # A retained snapshot also guards ordering after raw history retention.
                if snapshot and order(snapshot) == incoming_order:
                    conflict = "event_outside_retention"
                else:
                    conflict = inconsistent(data, prior, following)
                if conflict is None:
                    DeviceBoot.objects.get_or_create(
                        device=device,
                        boot_id=data["boot_id"],
                        defaults={"boot_counter": data["boot_counter"]},
                    )
                    installation = None
                    for candidate in Installation.objects.filter(device=device).order_by(
                        "-valid_from"
                    ):
                        start = candidate.start_boot_counter, candidate.start_seq
                        end = (
                            (candidate.end_boot_counter, candidate.end_seq)
                            if candidate.end_boot_counter is not None
                            else None
                        )
                        if start < incoming_order and (end is None or incoming_order <= end):
                            installation = candidate
                            break
                    values = {field: data[field] for field in FIELDS}
                    values.update(received_at=now, installation=installation)
                    reading = Telemetry.objects.create(device=device, payload_hash=digest, **values)
                    newest = snapshot is None or incoming_order > order(snapshot)
                    if newest:
                        TelemetrySnapshot.objects.update_or_create(
                            device=device, defaults={**values, "event_id": reading.pk}
                        )
                        device.firmware_version = data["firmware_version"]
                        device.save(update_fields=["firmware_version"])
                        from apps.operations.accounting import reconcile_snapshot

                        reconcile_snapshot(device)
                        from apps.notifications.services import observe_snapshot

                        observe_snapshot(device)
                    result = {
                        "accepted": True,
                        "duplicate": False,
                        "latest": newest,
                        "server_time": now,
                    }
        if conflict:
            issue(device, data, conflict, now)
    # Preserve contact and reconciliation evidence even though the HTTP response is 409.
    if conflict:
        raise TelemetryConflict()
    return result


@transaction.atomic
def poll(principal):
    from apps.operations.accounting import authorized_supply
    from apps.operations.services import poll_work

    from .status import state_for

    result = poll_work(principal)
    device = lock_device(principal)
    state = state_for(device, None)
    return {
        **result,
        "supply_authorized": authorized_supply(
            device, state["snapshot"], state["freshness"] == "fresh"
        ),
        "telemetry_interval_seconds": settings.DEVICE_TELEMETRY_INTERVAL_SECONDS,
        "offline_after_seconds": settings.DEVICE_OFFLINE_AFTER_SECONDS,
    }
