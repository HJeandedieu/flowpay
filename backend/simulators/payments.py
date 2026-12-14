"""Separate mock payment provider: sign raw callbacks; never accept customer JWTs."""

import argparse
import hashlib
import hmac
import json
import math
import os
import random
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID, uuid4

if __package__:
    from .device import NoRedirect, SimulatorError, encoded, state_lock
else:
    from device import NoRedirect, SimulatorError, encoded, state_lock


class ProviderError(Exception):
    pass


def load_event(path, provider_ref, status, amount_rwf, currency="RWF"):
    path = Path(path)
    expected = {
        "provider_ref": provider_ref,
        "status": status,
        "amount_rwf": amount_rwf,
        "currency": currency,
    }
    if (
        status not in {"pending", "successful", "failed"}
        or type(amount_rwf) is not int
        or not 1 <= amount_rwf <= 1_000_000
        or not 1 <= len(provider_ref) <= 128
        or len(currency) != 3
        or not currency.isascii()
        or not currency.isupper()
        or not currency.isalpha()
    ):
        raise ProviderError("Invalid mock callback fields.")
    if path.exists():
        try:
            if path.stat().st_size > 16_384:
                raise ValueError()
            event = json.loads(path.read_text(encoding="utf-8"))
            UUID(event["event_id"])
            if set(event) != set(expected) | {"event_id"} or any(
                event[key] != value for key, value in expected.items()
            ):
                raise ValueError()
            return event
        except (ValueError, KeyError, TypeError, OSError) as exc:
            raise ProviderError(
                "Existing event is corrupt or has different fields; "
                "use a new event file for a new event."
            ) from exc
    event = {"event_id": str(uuid4()), **expected}
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("wb") as stream:
        stream.write(encoded(event))
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)
    return event


class MockProviderClient:
    def __init__(self, base_url, secret, allow_http_loopback=False):
        url = urlsplit(base_url)
        if (
            url.username
            or url.password
            or url.query
            or url.fragment
            or not url.hostname
            or (
                url.scheme != "https"
                and not (
                    allow_http_loopback
                    and url.scheme == "http"
                    and url.hostname in {"127.0.0.1", "localhost", "::1"}
                )
            )
        ):
            raise ProviderError("Use HTTPS or explicitly allow HTTP on loopback only.")
        if len(secret) < 32:
            raise ProviderError("Set the separate MOCK_PAYMENT_SECRET environment variable.")
        self.url, self.secret = base_url.rstrip("/") + "/payments/webhook/", secret.encode()
        self.opener = urllib.request.build_opener(NoRedirect())

    def send(self, event, retries=3, sleep=time.sleep):
        raw = encoded(event)
        for attempt in range(retries + 1):
            timestamp = str(int(time.time()))
            signature = hmac.new(
                self.secret, timestamp.encode() + b"." + raw, hashlib.sha256
            ).hexdigest()
            request = urllib.request.Request(
                self.url,
                data=raw,
                headers={
                    "Content-Type": "application/json",
                    "X-Mock-Timestamp": timestamp,
                    "X-Mock-Signature": signature,
                },
            )
            wait = 0
            try:
                with self.opener.open(request, timeout=5) as response:
                    body = response.read(16_385)
                    if len(body) > 16_384:
                        raise ProviderError("Oversized callback acknowledgement.")
                    result = json.loads(body)
                    if not isinstance(result, dict) or result.get("received") is not True:
                        raise ProviderError("Invalid callback acknowledgement.")
                    return result
            except urllib.error.HTTPError as exc:
                code = exc.code
                retry_after = exc.headers.get("Retry-After", "0")
                exc.close()
                if code != 429 and not 500 <= code < 600:
                    raise ProviderError(
                        f"Callback rejected (HTTP {code}); event file retained."
                    ) from None
                try:
                    wait = float(retry_after)
                    if not math.isfinite(wait):
                        wait = 0
                except ValueError:
                    wait = 0
            except (urllib.error.URLError, OSError, TimeoutError):
                pass
            except (ValueError, UnicodeError):
                raise ProviderError("Invalid callback acknowledgement.") from None
            if attempt == retries:
                raise ProviderError("Callback retries exhausted; retry the same saved event later.")
            sleep(max(wait, min(30, 2**attempt + random.random())))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider-ref", required=True)
    parser.add_argument("--amount-rwf", type=int, required=True)
    parser.add_argument("--status", choices=["pending", "successful", "failed"], required=True)
    parser.add_argument("--currency", default="RWF")
    parser.add_argument("--event-file", required=True)
    parser.add_argument("--base-url", default="https://localhost:8000/api/v1/")
    parser.add_argument("--allow-http-loopback", action="store_true")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--delay", type=float, default=0)
    args = parser.parse_args()
    if args.repeat < 1 or not math.isfinite(args.delay) or args.delay < 0:
        parser.error("Repeat must be positive and delay finite/nonnegative.")
    try:
        client = MockProviderClient(
            args.base_url, os.environ.get("MOCK_PAYMENT_SECRET", ""), args.allow_http_loopback
        )
        with state_lock(args.event_file):
            event = load_event(
                args.event_file, args.provider_ref, args.status, args.amount_rwf, args.currency
            )
            if args.delay:
                time.sleep(args.delay)
            for _ in range(args.repeat):
                result = client.send(event)
                print(
                    json.dumps(
                        {
                            "received": result["received"],
                            "duplicate": result.get("duplicate", False),
                        }
                    )
                )
    except (ProviderError, SimulatorError, OSError) as exc:
        print(
            str(exc)
            if isinstance(exc, (ProviderError, SimulatorError))
            else "Provider state I/O failed.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
