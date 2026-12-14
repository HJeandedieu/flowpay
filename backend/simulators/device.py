"""Persistent ESP protocol simulator; physical relay and cutoff require firmware validation."""

import argparse
import copy
import hashlib
import json
import math
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from datetime import UTC, datetime
from decimal import Decimal
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID, uuid4

MAX_COUNTER = 9_007_199_254_740_991


class SimulatorError(Exception):
    pass


class RetryableError(SimulatorError):
    def __init__(self, wait=0):
        super().__init__("Temporary communication failure; queued readings retained.")
        self.wait = wait


def encoded(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode()


def integer(value, minimum=0):
    if type(value) is not int or not minimum <= value <= MAX_COUNTER:
        raise SimulatorError("Invalid or exhausted simulator counter.")
    return value


class Simulator:
    def __init__(self, path, meter_id, initial_credit_ml=0, queue_limit=120):
        self.path = Path(path)
        if not re.fullmatch(r"CW-[0-9]{4,12}", meter_id):
            raise SimulatorError("Invalid meter ID.")
        if self.path.exists():
            if initial_credit_ml:
                raise SimulatorError(
                    "Initial diagnostic credit is allowed only for a new state file."
                )
            try:
                if self.path.stat().st_size > 10_000_000:
                    raise ValueError()
                envelope = json.loads(self.path.read_text(encoding="utf-8"))
                state = envelope["state"]
                if (
                    envelope["version"] != 1
                    or hashlib.sha256(encoded(state)).hexdigest() != envelope["sha256"]
                ):
                    raise ValueError()
                if state["meter_id"] != meter_id:
                    raise ValueError()
                for key in (
                    "boot_counter",
                    "seq",
                    "total_pulses",
                    "total_ml",
                    "credit_ml",
                    "last_applied_grant_seq",
                    "pulse_remainder",
                    "dropped_readings",
                ):
                    integer(state[key])
                UUID(state["boot_id"])
                if (
                    not 1 <= state["queue_limit"] <= 10_000
                    or len(state["queue"]) > state["queue_limit"]
                ):
                    raise ValueError()
                for payload in state["queue"]:
                    if payload["device_id"] != meter_id:
                        raise ValueError()
                    UUID(payload["boot_id"])
                    integer(payload["seq"], 1)
                    integer(payload["boot_counter"], 1)
                self.state = state
            except (ValueError, KeyError, TypeError, OSError) as exc:
                raise SimulatorError(
                    "Corrupt simulator state; refusing to reset counters or credit."
                ) from exc
        else:
            if not 1 <= queue_limit <= 10_000:
                raise SimulatorError("Queue limit must be between 1 and 10000.")
            self.state = {
                "meter_id": meter_id,
                "boot_counter": 0,
                "boot_id": str(uuid4()),
                "seq": 0,
                "total_pulses": 0,
                "total_ml": 0,
                "credit_ml": integer(initial_credit_ml),
                "last_applied_grant_seq": 0,
                "pulse_remainder": 0,
                "dropped_readings": 0,
                "queue_limit": queue_limit,
                "queue": [],
                "last_sent": None,
            }
        self.state["boot_counter"] = integer(self.state["boot_counter"] + 1, 1)
        self.state["boot_id"], self.state["seq"] = str(uuid4()), 0
        defaults = {
            "config_receipts": {},
            "last_config_sequence": 0,
            "device_settings": {
                "pulses_per_liter": 450,
                "no_flow_timeout_seconds": 30,
                "coast_down_seconds": 10,
            },
            "no_flow_elapsed": 0,
            "grant_receipts": {},
            "command_receipts": {},
            "pending_acks": [],
            "last_command_sequence": 0,
            "residual_ml": 0,
            "safety_locked": False,
            "fault": None,
            "diagnostic": bool(initial_credit_ml),
            "policy": {
                "activation_active": False,
                "desired_enabled": False,
                "hold_ids": [],
                "reconciliation_locked": True,
            },
        }
        for key, value in defaults.items():
            self.state.setdefault(key, value)
        self.save()

    def eligible(self):
        policy = self.state["policy"]
        return (
            not self.state["safety_locked"]
            and not self.state["fault"]
            and self.state["credit_ml"] > 0
            and (
                self.state["diagnostic"]
                or (
                    policy["activation_active"]
                    and policy["desired_enabled"]
                    and not policy["hold_ids"]
                    and not policy["reconciliation_locked"]
                )
            )
        )

    def ack(self, kind, target, sequence, result="applied", reason="", **extra):
        return {
            "device_id": self.state["meter_id"],
            "ack_id": str(uuid4()),
            "kind": kind,
            "target_id": target,
            "attempt": 1,
            "result": result,
            "reason": reason,
            kind + "_sequence": sequence,
            "total_ml": self.state["total_ml"],
            "residual_ml": self.state["residual_ml"],
            "credit_ml": self.state["credit_ml"],
            "last_applied_grant_seq": self.state["last_applied_grant_seq"],
            "pump_commanded": self.eligible(),
            "safety_locked": self.state["safety_locked"],
            **extra,
        }

    def process_work(self, work):
        """Only execute a fresh authenticated poll, never a cached command after reboot."""
        server_time = datetime.fromisoformat(work["server_time"].replace("Z", "+00:00"))
        started = time.monotonic()
        self.state["policy"] = copy.deepcopy(work["policy"])
        for grant in work["grants"]:
            target, sequence = str(grant["grant_id"]), integer(grant["sequence"], 1)
            receipt = self.state["grant_receipts"].get(target)
            if receipt:
                if (
                    receipt["grant_sequence"] != sequence
                    or receipt["amount_ml"] != grant["amount_ml"]
                ):
                    raise SimulatorError("Grant identity changed; stopped.")
                acknowledgement = copy.deepcopy(receipt["ack"])
                acknowledgement["attempt"] = grant.get("attempt", 1)
            else:
                if sequence != self.state["last_applied_grant_seq"] + 1:
                    raise SimulatorError("Non-contiguous grant sequence; stopped.")
                self.state["credit_ml"] = integer(
                    self.state["credit_ml"] + integer(grant["amount_ml"], 1)
                )
                self.state["last_applied_grant_seq"] = sequence
                acknowledgement = self.ack(
                    "grant",
                    target,
                    sequence,
                    attempt=grant.get("attempt", 1),
                    credit_after_apply_ml=self.state["credit_ml"],
                    total_ml_at_apply=self.state["total_ml"],
                    residual_ml_at_apply=self.state["residual_ml"],
                )
                self.state["grant_receipts"][target] = {
                    "grant_sequence": sequence,
                    "amount_ml": grant["amount_ml"],
                    "ack": acknowledgement,
                }
            if acknowledgement not in self.state["pending_acks"]:
                self.state["pending_acks"].append(acknowledgement)
            self.save()  # Grant, dedup identity and retry receipt are one durable update.
        for config in work.get("configurations", []):
            target = str(config["config_id"])
            payload = config["payload"]
            checksum = hashlib.sha256(encoded(payload)).hexdigest()
            if checksum != config["payload_hash"]:
                raise SimulatorError("Configuration hash mismatch; stopped.")
            saved = self.state["config_receipts"].get(target)
            if saved:
                if (
                    saved["config_hash"] != checksum
                    or saved["config_sequence"] != config["sequence"]
                ):
                    raise SimulatorError("Configuration identity changed; stopped.")
                acknowledgement = saved
            else:
                limits = {
                    "pulses_per_liter": (1, 100000),
                    "no_flow_timeout_seconds": (1, 300),
                    "coast_down_seconds": (0, 60),
                }
                valid = set(payload) == set(limits) and all(
                    type(payload[k]) is int and low <= payload[k] <= high
                    for k, (low, high) in limits.items()
                )
                if not valid or config["sequence"] <= self.state["last_config_sequence"]:
                    acknowledgement = self.ack(
                        "config",
                        target,
                        config["sequence"],
                        "rejected",
                        "Invalid or stale configuration",
                        config_hash=checksum,
                    )
                else:
                    self.state["device_settings"] = copy.deepcopy(payload)
                    self.state["last_config_sequence"] = config["sequence"]
                    acknowledgement = self.ack(
                        "config", target, config["sequence"], config_hash=checksum
                    )
                self.state["config_receipts"][target] = acknowledgement
            if acknowledgement not in self.state["pending_acks"]:
                self.state["pending_acks"].append(acknowledgement)
            self.save()
        for command in work["commands"]:
            target, sequence = str(command["command_id"]), integer(command["sequence"], 1)
            old = self.state["command_receipts"].get(target)
            if old:
                acknowledgement = old
            else:
                expiry = datetime.fromisoformat(
                    command["expires_at"].replace("Z", "+00:00")
                ).timestamp()
                expired = expiry <= (
                    server_time.timestamp()
                    + work.get("_round_trip_seconds", 0)
                    + (time.monotonic() - started)
                )
                reason = (
                    "expired_or_replayed"
                    if expired or sequence <= self.state["last_command_sequence"]
                    else ""
                )
                policy = self.state["policy"]
                hold = str(command["hold_id"]) if command["hold_id"] else None
                action = command["action"]
                if not reason:
                    if action == "disable":
                        if hold not in policy["hold_ids"]:
                            policy["hold_ids"].append(hold)
                    elif action == "clear_hold":
                        policy["hold_ids"] = [item for item in policy["hold_ids"] if item != hold]
                        if not policy["hold_ids"]:
                            policy["desired_enabled"] = True
                    elif action == "enable" and self.eligible():
                        policy["desired_enabled"] = True
                    else:
                        reason = "local_safety_or_supply_policy"
                    self.state["last_command_sequence"] = sequence
                acknowledgement = self.ack(
                    "command", target, sequence, "rejected" if reason else "applied", reason
                )
                self.state["command_receipts"][target] = acknowledgement
            if acknowledgement not in self.state["pending_acks"]:
                self.state["pending_acks"].append(acknowledgement)
            self.save()

    def flush_acks(self, transport):
        for payload in list(self.state["pending_acks"]):
            result = transport.ack(copy.deepcopy(payload))
            if result.get("accepted") is not True:
                raise SimulatorError("Acknowledgement was not accepted; retained for review.")
            self.state["pending_acks"].remove(payload)
            self.save()

    def sync(self, transport, newest_first=False):
        self.flush_acks(transport)
        self.flush(transport, newest_first)
        self.process_work(transport.poll())
        self.flush_acks(transport)

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        envelope = {
            "version": 1,
            "state": self.state,
            "sha256": hashlib.sha256(encoded(self.state)).hexdigest(),
        }
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        with temporary.open("wb") as stream:
            stream.write(encoded(envelope))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, self.path)

    def record(self, consume_ml=0, interval=5, now=None, observed=None):
        integer(consume_ml)
        if (
            not math.isfinite(interval)
            or interval <= 0
            or (observed is not None and type(observed) is not bool)
        ):
            raise SimulatorError("Invalid interval/feedback.")
        consumed = min(consume_ml, self.state["credit_ml"]) if self.eligible() else 0
        self.state["credit_ml"] -= consumed
        self.state["total_ml"] = integer(self.state["total_ml"] + consumed)
        pulses, remainder = divmod(
            self.state["pulse_remainder"]
            + consumed * self.state["device_settings"]["pulses_per_liter"],
            1000,
        )
        self.state["pulse_remainder"] = remainder
        self.state["total_pulses"] = integer(self.state["total_pulses"] + pulses)
        if self.eligible() and observed is True and consumed == 0:
            self.state["no_flow_elapsed"] += interval
            if (
                self.state["no_flow_elapsed"]
                >= self.state["device_settings"]["no_flow_timeout_seconds"]
            ):
                self.state["safety_locked"], self.state["fault"] = True, "no_flow"
        else:
            self.state["no_flow_elapsed"] = 0
        self.state["seq"] = integer(self.state["seq"] + 1, 1)
        now = now or datetime.now(UTC)
        flow = (Decimal(consumed) * 60 / (Decimal(str(interval)) * 1000)).quantize(Decimal("0.001"))
        payload = {
            "device_id": self.state["meter_id"],
            "boot_id": self.state["boot_id"],
            "boot_counter": self.state["boot_counter"],
            "seq": self.state["seq"],
            "recorded_at": now.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            "total_pulses": self.state["total_pulses"],
            "total_ml": self.state["total_ml"],
            "residual_ml": self.state["residual_ml"],
            "credit_ml": self.state["credit_ml"],
            "last_applied_grant_seq": self.state["last_applied_grant_seq"],
            "flow_lpm": str(flow),
            "pump_commanded": self.eligible(),
            "pump_observed": observed,
            "safety_locked": self.state["safety_locked"],
            "fault": self.state["fault"],
            "firmware_version": "simulator-0.3.0",
        }
        self.state["queue"].append(payload)
        if len(self.state["queue"]) > self.state["queue_limit"]:
            self.state["queue"].pop(0)
            self.state["dropped_readings"] += 1
        self.save()  # Persist consumption and event identity before attempting network I/O.
        return copy.deepcopy(payload)

    def flush(self, transport, newest_first=False, retries=3, sleep=time.sleep):
        for payload in (
            list(reversed(self.state["queue"])) if newest_first else list(self.state["queue"])
        ):
            for attempt in range(retries + 1):
                try:
                    result = transport.send(copy.deepcopy(payload))
                    if not isinstance(result, dict) or result.get("accepted") is not True:
                        raise SimulatorError("Invalid acknowledgement; queued data retained.")
                    break
                except RetryableError as exc:
                    if attempt == retries:
                        raise
                    sleep(max(exc.wait, min(30, 2**attempt + random.random())))
            self.state["last_sent"] = payload
            self.state["queue"].remove(payload)
            self.save()

    def replay(self, transport):
        payload = self.state["last_sent"]
        if payload is None:
            raise SimulatorError("There is no acknowledged reading to replay.")
        result = transport.send(copy.deepcopy(payload))
        if result.get("duplicate") is not True:
            raise SimulatorError("Expected a duplicate acknowledgement.")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class HTTPTransport:
    def __init__(self, base_url, credential, allow_http_loopback=False):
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
            raise SimulatorError("Use HTTPS, or explicitly permit HTTP on loopback only.")
        if not re.fullmatch(r"CW-[0-9]{4,12}\.[A-Za-z0-9_-]{43}", credential):
            raise SimulatorError("Invalid credential format.")
        self.base_url, self.credential = base_url.rstrip("/") + "/", credential
        self.opener = urllib.request.build_opener(NoRedirect())

    def request(self, route, payload=None):
        request = urllib.request.Request(
            self.base_url + route,
            data=encoded(payload) if payload is not None else None,
            headers={
                "Authorization": "Device " + self.credential,
                "Content-Type": "application/json",
            },
        )
        try:
            with self.opener.open(request, timeout=5) as response:
                raw = response.read(262_145)
                if len(raw) > 262_144:
                    raise SimulatorError("Invalid oversized device acknowledgement.")
                result = json.loads(raw)
                if not isinstance(result, dict):
                    raise SimulatorError("Invalid device acknowledgement; queued data retained.")
                return result
        except urllib.error.HTTPError as exc:
            if exc.code == 429 or 500 <= exc.code < 600:
                wait = 0
                retry_after = exc.headers.get("Retry-After", "0")
                try:
                    wait = max(0, float(retry_after))
                except ValueError:
                    try:
                        wait = max(0, parsedate_to_datetime(retry_after).timestamp() - time.time())
                    except (ValueError, TypeError, OverflowError):
                        pass
                raise RetryableError(wait) from None
            raise SimulatorError(
                f"Device request rejected (HTTP {exc.code}); queued data retained."
            ) from None
        except (urllib.error.URLError, TimeoutError, OSError):
            raise RetryableError() from None
        except (ValueError, UnicodeError):
            raise SimulatorError("Invalid device acknowledgement; queued data retained.") from None

    def send(self, payload):
        return self.request("device/telemetry/", payload)

    def ack(self, payload):
        return self.request("device/ack/", payload)

    def poll(self):
        for attempt in range(4):
            try:
                requested = time.monotonic()
                result = self.request("device/commands/")
                result["_round_trip_seconds"] = time.monotonic() - requested
                break
            except RetryableError as exc:
                if attempt == 3:
                    raise
                time.sleep(max(exc.wait, min(30, 2**attempt + random.random())))
        return result


@contextmanager
def state_lock(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(path.suffix + ".lock").open("a+b") as lock:
        lock.seek(0, os.SEEK_END)
        if lock.tell() == 0:
            lock.write(b"0")
            lock.flush()
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise SimulatorError("Another simulator owns this state file.") from exc
        try:
            yield
        finally:
            lock.seek(0)
            if os.name == "nt":
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock, fcntl.LOCK_UN)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--meter-id", required=True)
    parser.add_argument("--state", required=True)
    parser.add_argument("--base-url", default="https://localhost:8000/api/v1/")
    parser.add_argument("--allow-http-loopback", action="store_true")
    parser.add_argument("--steps", type=int, default=1)
    parser.add_argument("--interval", type=float, default=5)
    parser.add_argument("--consume-ml", type=int, default=0)
    parser.add_argument("--initial-credit-ml", type=int, default=0)
    parser.add_argument("--queue-limit", type=int, default=120)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--newest-first", action="store_true")
    parser.add_argument("--replay-last", action="store_true")
    args = parser.parse_args()
    if args.steps < 1 or not math.isfinite(args.interval) or args.interval <= 0:
        parser.error("Steps and interval must be positive.")
    try:
        with state_lock(args.state):
            simulator = Simulator(
                args.state, args.meter_id, args.initial_credit_ml, args.queue_limit
            )
            transport = None
            if not args.offline:
                credential = os.environ.get("CASHWATER_DEVICE_CREDENTIAL", "")
                if credential.split(".", 1)[0] != args.meter_id:
                    raise SimulatorError("The credential does not match this meter.")
                transport = HTTPTransport(args.base_url, credential, args.allow_http_loopback)
            for step in range(args.steps):
                if transport:
                    if not simulator.state["queue"]:
                        simulator.record(0, args.interval)
                    simulator.sync(transport, args.newest_first)
                simulator.record(args.consume_ml, args.interval)
                if transport:
                    simulator.sync(transport, args.newest_first)
                if step + 1 < args.steps:
                    time.sleep(args.interval)
            if args.replay_last and transport:
                simulator.replay(transport)
            print(
                json.dumps(
                    {
                        "queued": len(simulator.state["queue"]),
                        "dropped_readings": simulator.state["dropped_readings"],
                        "boot_counter": simulator.state["boot_counter"],
                        "total_ml": simulator.state["total_ml"],
                    }
                )
            )
    except (SimulatorError, OSError) as exc:
        print(
            str(exc) if isinstance(exc, SimulatorError) else "Simulator storage failure; stopped.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
