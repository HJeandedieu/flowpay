from django.db import transaction
from django.utils import timezone

from apps.devices.models import Device, Installation
from apps.operations.accounting import reconcile_snapshot, snapshot_verified
from apps.operations.models import Acknowledgement, CreditAccount
from apps.telemetry.models import ConnectionEvent, TelemetrySnapshot

from .models import Notification, WarningState


def publish(
    installation,
    kind,
    key,
    title,
    message,
    occurred_at,
    data=None,
    screen="meter",
    target_data=None,
):
    """Business callers hold the device lock; notification and source commit together."""
    return Notification.objects.get_or_create(
        event_key=key,
        defaults={
            "recipient_id": installation.customer_id,
            "installation": installation,
            "kind": kind,
            "title": title,
            "message": message,
            "occurred_at": occurred_at,
            "data": data or {},
            "target": {
                "screen": screen,
                "meter_id": installation.device_id,
                "installation_id": str(installation.pk),
                **(target_data or {}),
            },
        },
    )[0]


def thresholds(state, credit_ml, total_ml, sequence, occurred_at):
    if not state.baseline_ml or sequence != state.grant_sequence or total_ml < state.last_total_ml:
        return
    state.last_total_ml = total_ml
    installation = state.installation
    from apps.portal.models import AlertPolicy

    policy = (
        AlertPolicy.objects.filter(effective_from__lte=timezone.now())
        .order_by("-effective_from", "-version")
        .first()
    )
    percent = policy.low_credit_percent if policy else 10
    data = {
        "credit_ml": credit_ml,
        "baseline_ml": state.baseline_ml,
        "threshold_ml": state.baseline_ml * percent // 100,
        "threshold_percent": percent,
        "threshold_policy_version": policy.pk if policy else None,
        "grant_sequence": sequence,
    }
    prefix = f"credit:{installation.pk}:{sequence}"
    # A jump across both thresholds emits both distinct facts once, including at zero.
    if credit_ml * 100 <= state.baseline_ml * percent and not state.low_sent:
        publish(
            installation,
            "low_credit",
            prefix + ":low",
            "Water credit is low",
            f"Reported paid water credit is at or below {percent}%. Purchase more credit.",
            occurred_at,
            data,
            "purchase",
        )
        state.low_sent = True
    if credit_ml == 0 and not state.zero_sent:
        publish(
            installation,
            "zero_credit",
            prefix + ":zero",
            "Water credit is exhausted",
            "Reported paid water credit is exhausted. Purchase more credit for this meter.",
            occurred_at,
            data,
            "purchase",
        )
        state.zero_sent = True
    state.save()


def grant_applied(device, grant, data):
    installation = grant.installation
    if installation.valid_to is not None:
        return
    state, _ = WarningState.objects.get_or_create(installation=installation)
    publish(
        installation,
        "topup_applied",
        f"grant:{grant.pk}:applied",
        "Water credit added",
        "The device acknowledged your water credit top-up.",
        grant.applied_at,
        {
            "grant_id": str(grant.pk),
            "amount_ml": grant.amount_ml,
            "credit_after_apply_ml": data["credit_after_apply_ml"],
            "grant_sequence": grant.sequence,
        },
    )
    if grant.sequence > state.grant_sequence:
        state.grant_sequence = grant.sequence
        state.baseline_ml = data["credit_after_apply_ml"]
        state.last_total_ml = data.get("total_ml_at_apply", data["total_ml"])
        state.low_sent = state.zero_sent = False
        state.save()
    account = CreditAccount.objects.get(device=device)
    if data["total_ml"] >= account.observed_total_ml:
        thresholds(state, data["credit_ml"], data["total_ml"], grant.sequence, grant.applied_at)
    observe_snapshot(device)


def observe_snapshot(device, snapshot=None):
    snapshot = snapshot or TelemetrySnapshot.objects.filter(device=device).first()
    if snapshot is None or snapshot.installation_id is None:
        return
    installation = Installation.objects.filter(
        pk=snapshot.installation_id, valid_to__isnull=True
    ).first()
    if installation is None:
        return
    state, _ = WarningState.objects.get_or_create(installation=installation)
    if state.last_event_id != snapshot.event_id:
        fault = snapshot.fault or ("safety_locked" if snapshot.safety_locked else "")
        if fault and fault != state.last_fault:
            state.fault_episode += 1
        state.last_fault, state.last_event_id = fault, snapshot.event_id
        state.save()
    if snapshot_verified(device, snapshot):
        thresholds(
            state,
            snapshot.credit_ml,
            snapshot.total_ml,
            snapshot.last_applied_grant_seq,
            snapshot.recorded_at or snapshot.received_at,
        )
    from apps.incidents.detection import detect_snapshot

    detect_snapshot(device, snapshot)


def offline(device, event):
    installation = Installation.objects.filter(
        device=device, valid_to__isnull=True, valid_from__lte=event.outage_started_at
    ).first()
    if installation:
        publish(
            installation,
            "offline",
            f"outage:{event.pk}",
            "Meter communication interrupted",
            "The meter stopped contacting the backend. Its physical supply state is unconfirmed.",
            event.outage_started_at,
            {"outage_started_at": event.outage_started_at.isoformat()},
        )
        from apps.incidents.detection import offline as record_offline

        record_offline(device, event)


def incident_update(installation, incident_id, transition, message, event_id, occurred_at=None):
    """Internal integration point for Stage 8's authorized, committed incident transitions."""
    return publish(
        installation,
        "incident",
        f"incident:{incident_id}:{event_id}",
        "Incident update",
        message,
        occurred_at or timezone.now(),
        {"incident_id": str(incident_id), "transition": transition},
        "incident",
        {"incident_id": str(incident_id)},
    )


def refresh_notifications():
    """Replay durable sources safely; never infer applied credit from unverified telemetry."""
    from apps.billing.models import CreditGrant
    from apps.telemetry.services import mark_offline_devices

    mark_offline_devices()
    for meter_id in (
        Device.objects.exclude(activation="retired").values_list("pk", flat=True).iterator()
    ):
        with transaction.atomic():
            device = Device.objects.select_for_update().get(pk=meter_id)
            reconcile_snapshot(device)
            grants = CreditGrant.objects.filter(
                device=device, state="applied", installation__valid_to__isnull=True
            ).order_by("sequence")
            for grant in grants:
                receipt = Acknowledgement.objects.filter(
                    device=device, kind="grant", target_id=grant.pk, result="applied"
                ).first()
                if receipt:
                    grant_applied(device, grant, receipt.payload)
            observe_snapshot(device)
            for event in ConnectionEvent.objects.filter(device=device, kind="offline"):
                offline(device, event)
