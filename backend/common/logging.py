import json
import logging
from datetime import UTC, datetime


class SafeJSONFormatter(logging.Formatter):
    """Allowlist fields; never emit arbitrary messages, exceptions, URLs or payloads."""

    def format(self, record):
        data = {
            "time": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "event": "http_request" if record.name == "cashwater.http" else "application_log",
        }
        for key in ("request_id", "method", "status", "duration_ms"):
            if record.name == "cashwater.http" and hasattr(record, key):
                data[key] = getattr(record, key)
        return json.dumps(data)
