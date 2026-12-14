from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.utils import timezone
from rest_framework import serializers


def zone(name):
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise serializers.ValidationError({"timezone": "Use an IANA timezone name."}) from None


def _window(period="day", date=None, timezone_name="Africa/Kigali", now=None):
    tz = zone(timezone_name)
    selected = date or (now or timezone.now()).astimezone(tz).date()
    if period == "week":
        start = selected - timedelta(days=selected.weekday())
        end = start + timedelta(days=7)
    elif period == "month":
        start = selected.replace(day=1)
        end = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    else:
        start, end = selected, selected + timedelta(days=1)
    return {
        "period": period,
        "timezone": timezone_name,
        "date": selected.isoformat(),
        "start": datetime.combine(start, time.min, tz).astimezone(UTC),
        "end": datetime.combine(end, time.min, tz).astimezone(UTC),
    }


def window(period="day", date=None, timezone_name="Africa/Kigali", now=None):
    try:
        return _window(period, date, timezone_name, now)
    except (OverflowError, ValueError):
        raise serializers.ValidationError(
            {"date": "Selected period is outside the supported date range."}
        ) from None
