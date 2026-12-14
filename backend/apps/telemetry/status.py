from datetime import timedelta

from django.conf import settings
from django.utils import timezone


def state_for(device, user, now=None):
    now = now or timezone.now()
    window = timedelta(seconds=settings.DEVICE_OFFLINE_AFTER_SECONDS)
    connectivity = (
        "unknown"
        if device.last_seen_at is None
        else ("offline" if now - device.last_seen_at >= window else "online")
    )
    snapshot = getattr(device, "telemetry_snapshot", None)
    if getattr(user, "role", None) == "customer":
        current = device.current_installations
        if not current or snapshot is None or snapshot.installation_id != current[0].pk:
            snapshot = None
    freshness, reason = "unknown", "no_reading"
    if snapshot:
        if now - snapshot.received_at >= window or connectivity != "online":
            freshness, reason = "stale", "last_reading_old"
        elif snapshot.recorded_at is None:
            freshness, reason = "unknown", "device_clock_unsynchronized"
        elif snapshot.recorded_at > now + timedelta(seconds=5):
            freshness, reason = "unknown", "device_clock_ahead"
        elif now - snapshot.recorded_at >= window:
            freshness, reason = "stale", "queued_reading_old"
        else:
            freshness, reason = "fresh", "recent_reading"
    supply = "unknown"
    if snapshot and freshness == "fresh" and snapshot.pump_observed is not None:
        supply = "enabled" if snapshot.pump_observed else "disabled"
    return {
        "connectivity": connectivity,
        "freshness": freshness,
        "freshness_reason": reason,
        "data_stale": freshness != "fresh",
        "supply_state": supply,
        "snapshot": snapshot,
    }
