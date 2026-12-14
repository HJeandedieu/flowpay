from datetime import datetime, time, timedelta

from common.periods import zone
from django.conf import settings
from django.utils import timezone

from apps.telemetry.history import usage_rows


def usage(installation, bounds, now=None):
    """Observed interval totals, without inventing distribution across missing boundaries."""
    now = now or timezone.now()
    start, end = bounds["start"], bounds["end"]
    tz = zone(bounds["timezone"])
    buckets = {}
    day = start.astimezone(tz).date()
    final_day = end.astimezone(tz).date()
    while day < final_day:
        buckets[day.isoformat()] = {
            "date": day.isoformat(),
            "observed_volume_ml": 0,
            "chargeable_volume_ml": 0,
            "residual_volume_ml": 0,
            "reading_count": 0,
            "incomplete": True,
            "reasons": set(),
            "first_at": None,
            "last_at": None,
        }
        day += timedelta(days=1)
    rows = usage_rows(
        installation=installation, recorded_at__gte=start, recorded_at__lte=min(end, now)
    )
    reasons = set()
    if end > now:
        reasons.add("period_in_progress")
    if installation.valid_from > start or (installation.valid_to and installation.valid_to < end):
        reasons.add("installation_partial_period")
    if usage_rows(
        installation=installation,
        recorded_at__isnull=True,
        received_at__gte=start,
        received_at__lt=end,
    ).exists():
        reasons.add("unsynchronized_clock")
    total = chargeable = residual = count = 0
    previous = first = last = None
    for row in rows.iterator(chunk_size=2000):
        if row.recorded_at > row.received_at + timedelta(seconds=5):
            reasons.add("invalid_device_clock")
            previous = None
            continue
        count += 1
        first = row.recorded_at if first is None else min(first, row.recorded_at)
        last = row.recorded_at if last is None else max(last, row.recorded_at)
        key = row.recorded_at.astimezone(tz).date().isoformat()
        bucket = buckets.get(key)
        if bucket:
            bucket["reading_count"] += 1
            bucket["first_at"] = min(bucket["first_at"] or row.recorded_at, row.recorded_at)
            bucket["last_at"] = max(bucket["last_at"] or row.recorded_at, row.recorded_at)
        if previous:
            elapsed = (row.recorded_at - previous.recorded_at).total_seconds()
            volume = row.total_ml - previous.total_ml
            coast = row.residual_ml - previous.residual_ml
            if elapsed <= 0 or volume < 0 or coast < 0 or coast > volume:
                reasons.add("inconsistent_observation_time")
            else:
                total += volume
                chargeable += volume - coast
                residual += coast
                if elapsed > settings.DEVICE_OFFLINE_AFTER_SECONDS:
                    reasons.add("telemetry_gap")
                    if bucket:
                        bucket["reasons"].add("telemetry_gap")
                # Include the exact closing midnight in the preceding day's interval.
                assigned = previous.recorded_at.astimezone(tz).date().isoformat()
                day_bucket = buckets.get(assigned)
                boundary = datetime.combine(
                    previous.recorded_at.astimezone(tz).date() + timedelta(days=1), time.min, tz
                )
                if day_bucket and row.recorded_at <= boundary:
                    if row.recorded_at == boundary:
                        day_bucket["last_at"] = boundary
                    day_bucket["observed_volume_ml"] += volume
                    day_bucket["chargeable_volume_ml"] += volume - coast
                    day_bucket["residual_volume_ml"] += coast
                elif volume:
                    reasons.add("unallocated_day_boundary_interval")
        previous = row
    if first != start or last != end:
        reasons.add("missing_boundary_readings")
    if not count:
        reasons.add("no_measurements")
    stale = last is None or (
        end > now and (now - last).total_seconds() >= settings.DEVICE_OFFLINE_AFTER_SECONDS
    )
    if end > now and stale:
        reasons.add("last_measurement_stale")
    for key, bucket in buckets.items():
        date = datetime.fromisoformat(key).date()
        local_start = datetime.combine(date, time.min, tz)
        local_end = datetime.combine(date + timedelta(days=1), time.min, tz)
        if bucket["first_at"] != local_start or bucket["last_at"] != local_end:
            bucket["reasons"].add("missing_boundary_readings")
        if local_end > now:
            bucket["reasons"].add("period_in_progress")
        bucket["incomplete"] = bool(bucket["reasons"])
        bucket["reasons"] = sorted(bucket["reasons"])
        bucket.pop("first_at")
        bucket.pop("last_at")
    return {
        "window": bounds,
        "data_stale": stale,
        "observed_volume_ml": total,
        "chargeable_volume_ml": chargeable,
        "residual_volume_ml": residual,
        "reading_count": count,
        "first_observation_at": first,
        "last_observation_at": last,
        "incomplete": bool(reasons),
        "reasons": sorted(reasons),
        "unallocated_daily_volume_ml": total
        - sum(b["observed_volume_ml"] for b in buckets.values()),
        "days": list(buckets.values()),
    }
