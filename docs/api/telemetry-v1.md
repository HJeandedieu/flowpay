# Device communication and telemetry API v1

Implemented in Stage 4. Base path `/api/v1/`. HTTPS is required for device integration; HTTP on loopback is the explicitly supported local development exception. [Provision a device](devices-v1.md) to obtain its credential before using these routes.

## Authentication and request contract

Send `Authorization: Device CW-0001.<provisioned-random-secret>`. The public ID selects the device; its full secret must match the stored hash. User JWTs cannot authenticate device routes, and device credentials cannot authenticate customer/staff routes. Provisioned, pending, active and suspended devices may report health independently of customer activation. Retired devices and revoked credentials return 401. Credential state is rechecked while holding the device row lock to handle concurrent rotation/retirement.

Device routes do not accept query selectors. A payload's `device_id` must match its credential, otherwise 403. Invalid JSON/fields return 400; unsupported media type 415; authenticated bodies over **16 KiB** return 413. Duplicate JSON keys and non-finite JSON constants are rejected. Send a JSON object with no unknown fields. Counters must be JSON integers, not strings, floats or booleans. Boolean fields require JSON booleans.

Public device authentication has a local IP throttle of 120 attempts/minute before password-hash verification; valid requests additionally have a 120 requests/minute/device throttle. 429 carries `Retry-After`. These cache throttles supplement durable event uniqueness and are prototype limits, not a production fleet sizing result.

## POST device/telemetry/

All fields in this example are required:

```json
{
  "device_id":"CW-0001",
  "boot_id":"b21f6bd3-b91c-458d-858e-78591d0704a0","boot_counter":1,"seq":1,
  "recorded_at":"2026-12-13T12:00:00Z",
  "total_pulses":225,"total_ml":500,"credit_ml":4500,"last_applied_grant_seq":1,
  "flow_lpm":"0.800","pump_commanded":true,"pump_observed":null,
  "safety_locked":false,"fault":null,"firmware_version":"0.1.0"
}
```

- `boot_id`: a new UUID per boot. `boot_counter`: persistently incremented at boot. `seq`: increases within a boot and may have gaps. Both counters start at 1.
- Cumulative pulses, volume, credit and applied-grant sequence must survive reboot. All integer counters are bounded by 9,007,199,254,740,991; quantities and grant sequence are nonnegative.
- `recorded_at`: UTC ISO-8601 ending in `Z`, or null if the clock is unsynchronized. It is evidence, not ordering or connectivity authority. The server records independent `received_at` timestamps.
- `flow_lpm`: nonnegative finite L/min, at most three decimal places and at most 999999999.999. Decimal strings are supported; outputs use decimal strings.
- `pump_commanded`: the device's reported command; `pump_observed`: independent reported feedback, null when unavailable. Never substitute the command for feedback.
- `fault`: null or `no_flow`, `unexpected_flow`, `invalid_reading`, `corrupt_state`, `watchdog_reset`, `other`. Firmware version is 1–64 characters. Fault reporting does not create Stage 8 incidents yet.

200 response:

```json
{"accepted":true,"duplicate":false,"latest":true,"server_time":"2026-12-13T12:00:01Z"}
```

The event identity is `(device_id, boot_id, seq)`. Repeating identical normalized content returns `duplicate: true` without creating another reading or refreshing its measurement timestamp. Reusing the key with different content returns 409. The same UUID cannot represent two boot counters, and one boot counter cannot represent two UUIDs.

Order measurements by `(boot_counter, seq)`, never arrival time or device clock. Valid delayed readings are stored with `latest: false`; they cannot overwrite the current snapshot or firmware version. Validate cumulative pulses/volume/grant sequence against adjacent known readings and the retained snapshot. Counter rollback, inconsistent late evidence and credit increases without applied-grant sequence advancement return 409 and create deduplicated reconciliation evidence. Device credit/grant reports remain **unverified** until the payment/grant stages reconcile them; no report authorizes supply or creates backend credit.

An accepted history row is tagged with the current installation at receipt. Customers can read only their current installation's readings; pre-installation readings are staff-only. Reassignment is blocked pending authoritative reconciliation, including correct ownership/counter handling.

## GET device/commands/

No body or query parameters. Returns server time and reporting policy:

```json
{
  "server_time":"2026-12-13T12:00:01Z",
  "grants":[],"commands":[],"supply_authorized":false,
  "telemetry_interval_seconds":5,"offline_after_seconds":20
}
```

This authenticated poll records contact. Stage 6 delivers grants/commands and accepts `/device/ack/`; see [control-v1.md](control-v1.md) for the added policy and acknowledgement fields. Polling must not be interpreted as authorizing water or as confirming a new measurement. A device can be online while its last measurement is stale.

## Customer/staff reads

`GET meters/{meter_id}/` adds:

- `last_seen_at`, `firmware_version`, and `connectivity`: unknown before any contact, online within the threshold, offline at/after it.
- `telemetry`: latest accepted snapshot with device/server timestamps, counters, reported state and `credit_verified` from reconciliation against acknowledged grants and cumulative chargeable consumption; null before an eligible reading exists.
- `freshness`, `freshness_reason`, `data_stale`: measurement quality independent of connectivity.
- `reconciliation_required`: whether unresolved telemetry integrity issues exist. Issue evidence itself is staff-only.
- `supply_state`: enabled/disabled only from recent non-null reported feedback; unknown when feedback is absent or measurement freshness is uncertain. `supply_authorized` requires fresh reconciled credit, active installation and cleared utility/local safety conditions; `desired_enabled` is reported separately.

Freshness rules use the configurable offline threshold (20 seconds by default):

| Condition | Freshness / reason |
| --- | --- |
| No eligible snapshot | unknown / `no_reading` |
| Receipt old or device offline | stale / `last_reading_old` |
| Device clock absent | unknown / `device_clock_unsynchronized` |
| Device clock over five seconds ahead | unknown / `device_clock_ahead` |
| Old queued measurement received recently | stale / `queued_reading_old` |
| Recent server receipt and device measurement | fresh / `recent_reading` |

`data_stale` is true for stale **or unknown** freshness. Duplicate/late deliveries can refresh authenticated contact but cannot make an old snapshot fresh. Store cumulative volumes as cumulative values; do not sum them to calculate usage. Later reporting derives consumption from appropriate differences.

- `GET meters/{meter_id}/telemetry/`: newest measurement order first, standard pagination. Current owner or authorized utility staff only. Unrelated customer gets 404; technician gets 403.
- `GET meters/{meter_id}/telemetry-issues/`: staff-only evidence, code, first/last observation, occurrence count and unresolved state. Repeating an exception updates one issue. Administrator resolution uses `review_telemetry_issue` in the reconciliation API with verified stopped-device evidence.
- `GET meters/{meter_id}/connection-events/`: staff-only deduplicated offline/recovered transitions.

## Offline event maintenance

Offline status is calculated at read time, so the UI remains accurate without a worker. Persist outage events with:

```powershell
uv run python backend/manage.py mark_offline_devices
# Keep one maintenance process running in another terminal:
uv run python backend/manage.py mark_offline_devices --watch --interval 5
```

Repeated scans create one offline event per outage. Recovery records a corresponding event and clears the marker; contact also detects outages missed between scans. Never-seen devices stay unknown; retired devices generate no new offline events. Watch mode retries database outages with safe messages and stops with Ctrl+C. These are stored connectivity events, not customer notifications or repair tickets; those arrive later.

Configure `DEVICE_TELEMETRY_INTERVAL_SECONDS=5` and `DEVICE_OFFLINE_AFTER_SECONDS=20`; the offline threshold must be at least the positive reporting interval.

## Persistent simulator

Run the API and status-maintenance process first. Use a freshly provisioned meter or the same persistent state file used previously. Do not mix an actual ESP and a simulator with separate counter stores under one device identity.

```powershell
$env:CASHWATER_DEVICE_CREDENTIAL = Read-Host 'Device credential' -MaskInput
uv run python backend/simulators/device.py --meter-id CW-0001 --state .local/sim-CW-0001.json --base-url http://127.0.0.1:8000/api/v1/ --allow-http-loopback --steps 3 --interval 5
```

No credential is accepted as a command-line argument or written into simulator state. The explicit HTTP exception is restricted to loopback; TLS certificate validation remains enabled for HTTPS. Redirects are refused to protect the credential.

The default simulator has zero credit and sends zero-flow health readings. On the **first invocation with a new state file**, optionally add `--initial-credit-ml 1000 --consume-ml 100` for diagnostic consumption. This is locally seeded simulation credit, not purchased/verified backend credit and cannot authorize actual water. Omit the initial-credit option on later invocations. The diagnostic pulse factor is 450 pulses/L; actual hardware requires independent calibration.

Exercise offline buffering and process restart with the same state path:

```powershell
uv run python backend/simulators/device.py --meter-id CW-0001 --state .local/sim-CW-0001.json --offline --steps 3 --interval 5 --consume-ml 100
uv run python backend/simulators/device.py --meter-id CW-0001 --state .local/sim-CW-0001.json --base-url http://127.0.0.1:8000/api/v1/ --allow-http-loopback --newest-first --replay-last --consume-ml 100
```

Each process startup increments its durable boot counter and creates a UUID. Counters, remaining diagnostic credit, fractional pulses, the bounded queue and last acknowledged payload survive restart. State is checksummed and atomically replaced after flushing to disk; corruption refuses startup rather than resetting balances. An OS file lock prevents two CLI processes sharing one state file.

Readings are persisted **before** transmission; retries preserve the same identity/content. Network/5xx/429 retries use bounded exponential backoff with jitter and honor `Retry-After`, including polling. Permanent rejections stop the simulator and retain queued evidence. Lost acknowledgements can be replayed without consuming again. The queue defaults to 120 records; overflow drops the oldest raw sample, records `dropped_readings`, and preserves cumulative counters/current credit. `--newest-first` deliberately tests delayed delivery. `--replay-last` tests deduplication.

Do not delete/recreate state to repair errors or add credit: reused boot counters and reset cumulative values will be rejected. Grant application and command execution use the Stage 6 persistent simulator and control protocol. The simulator exercises protocol/accounting behavior and does not certify firmware persistence or physical pump safety.

Stage 6 adds optional `residual_ml` (default 0), a monotonic cumulative non-chargeable coast-down volume bounded by `total_ml`. Chargeable cumulative consumption is `total_ml - residual_ml` and cannot decrease.

## Stage 9 configuration delivery extension

Polling also returns `configurations`: due installation-bound policy IDs, increasing
sequences, immutable payloads and SHA-256 hashes. `POST /api/v1/device/ack/` accepts
`kind=config` with `config_sequence` and `config_hash` plus the common ACK fields.
Exact retries deduplicate; configuration does not clear safety locks or utility holds.
Dispatched unacknowledged settings block replacement and meter handover. Simulator 0.3.0
persists settings/receipts and retries after reboot or a lost response. See the
[portal contract](portal-v1.md) for bounds, effective dates and full adoption semantics.

## Stage 10 raw retention and authentication performance

`retain_telemetry` defaults to dry-run; `--apply` atomically archives accounting receipts
and deletes raw readings received more than 30 days ago. Raw telemetry detail eventually
expires, while usage counters/times, event identity/hash, latest snapshots and
reconciliation evidence remain. Exact historical retransmissions still deduplicate and
conflicting replays/late counter rollback still fail after raw deletion.

Successful credential verification is cached in-process for 60 seconds using a
server-keyed HMAC of the secret and current credential hash; no plaintext secret is
cached. Every request still reads the current device row and retired status. Rotation
changes the stamp and immediately invalidates cached verification; the business lock
also verifies the stamp. Failed verifications are never cached.
