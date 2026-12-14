from datetime import datetime, timedelta

from django.db import connection, transaction
from django.utils import timezone

from apps.devices.models import Installation
from apps.telemetry.models import TelemetrySnapshot

from .models import DetectionRule, DetectorState, FaultTracker
from .services import clear_condition, record_fault


@transaction.atomic
def current_rule():
    result = (
        DetectionRule.objects.filter(effective_from__lte=timezone.now())
        .order_by("-effective_from", "-version")
        .first()
    )
    if result:
        return result
    # Also supports an empty local test database after transaction-test flushing.
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(872601)")
    result = (
        DetectionRule.objects.filter(effective_from__lte=timezone.now())
        .order_by("-effective_from", "-version")
        .first()
    )
    if result:
        return result
    result = DetectionRule.objects.create(
        reason="Initial prototype detection policy.",
        calibration_note=(
            "Prototype thresholds only; pulse consistency is disabled "
            "until hardware calibration is recorded."
        ),
    )
    result.refresh_from_db()
    return result


def sustained(state, key, condition, at, duration, samples):
    if not condition or at is None:
        state.candidates.pop(key, None)
        return False
    candidate = state.candidates.setdefault(key, {"since": at.isoformat(), "samples": 0})
    candidate["samples"] += 1
    return (
        candidate["samples"] >= samples
        and (at - datetime.fromisoformat(candidate["since"])).total_seconds() >= duration
    )


def detect_snapshot(device, snapshot=None):
    snapshot = snapshot or TelemetrySnapshot.objects.filter(device=device).first()
    if snapshot is None or snapshot.installation_id is None:
        return
    installation = Installation.objects.filter(
        pk=snapshot.installation_id, valid_to__isnull=True
    ).first()
    if installation is None:
        return
    state, _ = DetectorState.objects.get_or_create(installation=installation)
    if state.last_event_id == snapshot.event_id:
        return
    rule = current_rule()
    at = snapshot.recorded_at
    clock_valid = at is not None and at <= snapshot.received_at + timedelta(seconds=5)
    elapsed = (
        (at - state.recorded_at).total_seconds() if clock_valid and state.recorded_at else None
    )
    reset = (
        state.rule_id != rule.pk
        or state.boot_counter != snapshot.boot_counter
        or elapsed is None
        or elapsed <= 0
        or elapsed > rule.max_gap_seconds
    )
    if reset:
        state.candidates, state.disabled_since = {}, None
    if elapsed is not None and elapsed <= 0:
        clock_valid = False
    if snapshot.pump_commanded or not clock_valid:
        state.disabled_since = None
    elif state.disabled_since is None:
        state.disabled_since = at
    coast_done = (
        clock_valid
        and state.disabled_since is not None
        and (at - state.disabled_since).total_seconds() >= rule.coast_down_seconds
    )
    raw = {
        "abnormal_flow": clock_valid and snapshot.flow_lpm > rule.high_flow_lpm,
        "unexpected_flow": clock_valid
        and not snapshot.pump_commanded
        and snapshot.flow_lpm > rule.disabled_flow_lpm,
        "no_flow": clock_valid
        and snapshot.pump_commanded
        and snapshot.pump_observed is True
        and snapshot.credit_ml > 0
        and snapshot.flow_lpm <= rule.no_flow_lpm,
    }
    qualified = {
        "abnormal_flow": sustained(
            state,
            "abnormal_flow",
            raw["abnormal_flow"],
            at,
            rule.high_flow_seconds,
            rule.min_samples,
        ),
        "unexpected_flow": sustained(
            state,
            "unexpected_flow",
            raw["unexpected_flow"] and coast_done,
            at,
            rule.disabled_flow_seconds,
            rule.min_samples,
        ),
        "no_flow": sustained(
            state, "no_flow", raw["no_flow"], at, rule.no_flow_seconds, rule.min_samples
        ),
    }
    local = {}
    if snapshot.fault:
        code = snapshot.fault
        key = (
            code if code in {"no_flow", "unexpected_flow", "invalid_reading"} else "device:" + code
        )
        local[key] = code if key == code else "device_fault"
    elif snapshot.safety_locked:
        local["device:safety_locked"] = "device_fault"
    device_keys = set(local)
    calibration_check = None
    if rule.calibrated and not reset:
        volume = snapshot.total_ml - state.total_ml
        pulses = snapshot.total_pulses - state.total_pulses
        expected = volume * rule.pulses_per_liter
        if (
            volume >= 100
            and abs(pulses * 1000 - expected) * 100 > expected * rule.tolerance_percent
        ):
            local["invalid_reading"] = "invalid_reading"
            calibration_check = {
                "delta_ml": volume,
                "delta_pulses": pulses,
                "pulses_per_liter": rule.pulses_per_liter,
                "tolerance_percent": rule.tolerance_percent,
            }
    evidence = {
        "event_id": str(snapshot.event_id),
        "boot_counter": snapshot.boot_counter,
        "seq": snapshot.seq,
        "flow_lpm": str(snapshot.flow_lpm),
        "pump_commanded": snapshot.pump_commanded,
        "pump_observed": snapshot.pump_observed,
        "safety_locked": snapshot.safety_locked,
        "fault": snapshot.fault,
        "recorded_at": at.isoformat() if at else None,
        "rule_version": rule.pk,
        "calibrated": rule.calibrated,
    }
    present = {key for key, condition in raw.items() if condition} | set(local)
    for key in (
        FaultTracker.objects.filter(installation=installation, active=True)
        .exclude(fault_key="offline")
        .values_list("fault_key", flat=True)
    ):
        if key not in present:
            clear_condition(installation, key)
    for key in set(local) | {key for key, condition in qualified.items() if condition}:
        record_fault(
            device,
            installation,
            key,
            local.get(key, key),
            "device" if key in device_keys else "backend",
            f"telemetry:{snapshot.event_id}:{key}",
            {
                **evidence,
                "window": state.candidates.get(key),
                "disabled_since": state.disabled_since.isoformat()
                if state.disabled_since
                else None,
                "calibration_check": calibration_check if key == "invalid_reading" else None,
            },
            at or snapshot.received_at,
            rule,
        )
    state.rule, state.last_event_id, state.boot_counter = (
        rule,
        snapshot.event_id,
        snapshot.boot_counter,
    )
    state.recorded_at = at if clock_valid else None
    state.total_ml, state.total_pulses = snapshot.total_ml, snapshot.total_pulses
    state.save()


def invalid_reading(device, issue):
    installation = Installation.objects.filter(device=device, valid_to__isnull=True).first()
    if installation:
        packet = issue.evidence
        if (packet.get("boot_counter", 0), packet.get("seq", 0)) <= (
            installation.start_boot_counter,
            installation.start_seq,
        ):
            return
        record_fault(
            device,
            installation,
            "invalid_reading",
            "invalid_reading",
            "validation",
            f"validation:{issue.pk}",
            {"issue_id": issue.pk, "reason": issue.code},
            issue.last_seen_at,
        )


def offline(device, outage):
    if device.offline_since != outage.outage_started_at:
        return
    installation = Installation.objects.filter(
        device=device, valid_to__isnull=True, valid_from__lte=outage.outage_started_at
    ).first()
    if installation:
        record_fault(
            device,
            installation,
            "offline",
            "offline",
            "offline",
            f"outage:{outage.pk}",
            {"outage_started_at": outage.outage_started_at.isoformat()},
            outage.outage_started_at,
            notify=False,
        )


def recovered(device):
    FaultTracker.objects.filter(
        installation__device=device,
        installation__valid_to__isnull=True,
        fault_key="offline",
        active=True,
    ).update(active=False)
