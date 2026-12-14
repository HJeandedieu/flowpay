# Device and mock payment contract v1 — implementation baseline

Stages 4–6 implement this protocol. Exact current field requirements are in [telemetry-v1.md](telemetry-v1.md), [payments-v1.md](payments-v1.md), [devices-v1.md](devices-v1.md), and [control-v1.md](control-v1.md). The control contract is authoritative for grant attempts, command sequences, policy, ACK snapshots and reconciliation. Share these with the firmware developer before integration. All paths have trailing slashes.

## Common rules

Base path `/api/v1/`. HTTPS JSON, UTF-8, UTC ISO-8601 timestamps ending in `Z`. Content-Type `application/json`. Integers cannot be booleans. Volumes are integer mL, money integer RWF; rates are nonnegative decimal L/min with up to three decimal places. Maximum device body 16 KiB. Reject unknown fields, negative counters, non-finite rates and invalid identifiers. Device integer counters range 0 through 9,007,199,254,740,991; sequences start at 1 and use the same upper bound. UUID fields use canonical UUID strings. Device IDs are provisioned uppercase `CW-` plus 4–12 digits. Limit fault codes/reasons to 64/500 characters.

User routes use `Authorization: Bearer <access-token>`. Device routes use `Authorization: Device <per-device-credential>`; provisioning returns that full credential as `CW-0001.<random-secret>`. The public meter-ID prefix supports indexed lookup; the full credential must pass its stored hash check and identifies exactly one device. Credentials are issued/rotated only through administrator flows. Do not put credentials in URLs. Optional `X-Request-ID` must be a UUID; otherwise the server generates one and returns it in the response header. Request IDs are correlation identifiers, not deduplication keys.

Error format: `{"error":{"code":"validation_error","message":"Request could not be completed.","details":{"field":["reason"]}},"request_id":"<uuid>"}`. Details can be null, a field object, or a list. Statuses: 400 invalid input, 401 bad/missing credential, 403 forbidden, 404 absent/inaccessible object, 409 conflicting replay/state, 413 body too large, 429 throttled, 503 retryable unavailable. Treat other 5xx responses as retryable; do not depend on upstream server error bodies being JSON.

Retry network failures/5xx with exponential backoff starting at 1 second, capped at 30 seconds, with jitter; honor `Retry-After` on 429. Preserve original IDs/payloads on retries. Do not retry permanent 4xx unchanged. Poll and report every 5 seconds when healthy; avoid concurrent polls. Return server time in device responses. Device timestamps are evidence only; connectivity uses receipt time.

## POST /device/telemetry/

Required fields: `device_id`, `boot_id` UUID freshly generated each boot, `seq` increasing within boot, `recorded_at` UTC timestamp or null if clock unsynchronized, `total_pulses`, `total_ml`, `credit_ml`, `last_applied_grant_seq`, `flow_lpm`, `pump_commanded` boolean, `pump_observed` boolean or null, `safety_locked` boolean, `fault` string enum or null, and `firmware_version` string of 1–64 characters.

Fault enum: `no_flow`, `unexpected_flow`, `invalid_reading`, `corrupt_state`, `watchdog_reset`, `other`. Telemetry event key is `(device_id, boot_id, seq)`. Exact retries return 200 without repeating deductions or notifications; different payload for the same key returns 409. Cumulative pulses/volume and grant sequence persist across boot and must not reset. Flag resets/corruption for reconciliation; never silently treat them as a new zero baseline. A valid late event may be retained, but cannot replace newer state. Include persisted cumulative delivered volume and applied grant sequence to reconcile across boots; boot UUID alone does not order boots.

Example:

```json
{"device_id":"CW-0001","boot_id":"b21f6bd3-b91c-458d-858e-78591d0704a0","seq":42,"recorded_at":"2026-12-13T10:00:00Z","total_pulses":900,"total_ml":2000,"credit_ml":3000,"last_applied_grant_seq":1,"flow_lpm":"0.800","pump_commanded":true,"pump_observed":null,"safety_locked":false,"fault":null,"firmware_version":"0.1.0"}
```

Additionally require `boot_counter`, a positive integer persisted and incremented on every boot. Order snapshots by `(boot_counter, seq)` and require one boot UUID per boot counter; reject reuse with a different UUID. Include `"boot_counter":1` in the example above. Invalid/corrupt boot-counter storage requires safe recovery rather than resetting ordering silently.

Response 200: `{"accepted":true,"duplicate":false,"latest":true,"server_time":"2026-12-13T10:00:01Z"}`. `latest` is false for valid older history. Semantic conflicts are retained as reconciliation issues before returning 409. Invalid local state must keep the physical pump off regardless of HTTP outcome.

## GET /device/commands/

Stage 6 implements delivery and acknowledgement. Polling updates contact, not measurement timestamps; the response includes supply policy and reporting intervals. See [control-v1.md](control-v1.md).

Return 200 with `server_time`, `grants` and `commands`; empty arrays mean no work. Device identity comes from the credential; no caller-selected device parameter. Return at most 100 of each per poll. Return grants in ascending sequence, including the earliest unacknowledged one; repeat until acknowledged.

Grant fields: `grant_id` UUID, `sequence` persistent monotonic per device, `amount_ml` positive integer, `attempt` positive integer, `issued_at`. Grants do not expire and are tied to the approved installation internally. Reassignment is blocked while credit or grants are unresolved. Device must apply grants in contiguous sequence only; on a gap, report an exception and fetch again. Persist the grant sequence and balance atomically before acknowledging; a repeated applied grant never adds volume again. Do not evict deduplication state on reboot.

Command fields: `command_id` UUID, `sequence` positive integer, `hold_id` UUID or null, `action` (`enable`, `disable`, `clear_hold`), `reason`, `issued_at`, `expires_at`. Validate expiry using trusted server time advanced by monotonic elapsed time. If trustworthy time is unavailable after restart, fetch server time before accepting expiring commands. Expiry prevents executing stale work; an executed hold persists until explicitly cleared. Commands cannot bypass credit, activation, or local safety. Clearing a utility hold never clears a local safety fault.

```json
{"server_time":"2026-12-13T10:00:01Z","grants":[{"grant_id":"17937f56-1709-47cd-aad2-ba2e5ac3a9de","sequence":1,"amount_ml":5000,"issued_at":"2026-12-13T09:59:59Z"}],"commands":[]}
```

## POST /device/ack/

Use the implemented [acknowledgement request and replay rules](control-v1.md#delivery-and-acknowledgement), including target sequence, delivery attempt, cumulative volume and post-application credit. Retry the exact durable receipt. Conflicting acknowledgements create review evidence and never overwrite device balances.

## POST /payments/mock/

Implemented in Stage 5. The resource identifier is `id` (UUID), used as the `payment_id` path parameter. Responses include frozen details, grant/credit status and an authenticated JSON checkout route; see the full payment contract. Clients should include the preview's optional `tariff_version` assertion to reject a changed rate. All funds are simulated.

Authenticated verified customer, approved active owned meter. Header `Idempotency-Key`: UUID. Request: `{"meter_id":"CW-0001","amount_rwf":500}`. Amount 1–1,000,000 RWF, zero-volume purchases rejected. Freeze the tariff and return 201 with `payment_id` UUID, `provider_ref` unique string, `status` (`pending`), `amount_rwf`, `currency` (`RWF`), `tariff_version`, `volume_ml`, `expires_at` (15 minutes after creation) and an authorized mock-provider checkout URL. Same customer/key/payload returns the original resource with 200; changed payload returns 409. Retain keys for the project lifetime.

Preview is a separate authenticated POST `/payments/preview/` with the same body and no side effects; return tariff, volume, fees (zero initially), and payable total. Final payment creation revalidates the tariff; clients show changes before checkout confirmation.

## POST /payments/webhook/

Implemented in Stage 5. Exact retries of rejected authenticated events preserve their original 404/409 outcome and deduplicate evidence; accepted events return 200 with a duplicate flag. Valid capture on an ineligible binding is held with a receipt and review exception, not granted. Late capture after expiration records held money and returns 409; it never authorizes credit automatically. These implemented exception policies qualify the general duplicate/success descriptions below.

Provider-only callback, not user JWT authentication. Header `X-Mock-Timestamp`: integer Unix seconds; `X-Mock-Signature`: lowercase hexadecimal HMAC-SHA256. Sign the exact ASCII timestamp, a period, and the raw UTF-8 body bytes: `HMAC(secret, timestamp + b'.' + raw_body)`. Compare in constant time, reject timestamps more than 300 seconds away from server time, enforce a 16 KiB body limit, and use a separate environment secret. Freshly sign each retry while preserving event/body identity.

Payload: `event_id` UUID, `provider_ref` string (1–128 characters), `status` (`pending`, `successful`, `failed`), `amount_rwf` integer, `currency` (`RWF`). Example:

```json
{"event_id":"45945c26-2bbe-4d3b-890b-b77f11ca9a92","provider_ref":"mock-0001","status":"successful","amount_rwf":500,"currency":"RWF"}
```

Match stored amount/currency/reference, deduplicate provider events, and protect unique payment-to-grant creation inside one database transaction. Exact duplicate returns 200 `{"received":true,"duplicate":true}`. A new valid callback returns 200 `{"received":true,"duplicate":false}`. Unknown reference returns 404; amount mismatch, changed event payload, or contradictory terminal state returns 409 and records an anomaly. Pending may move to success/failure/expired; terminal states do not roll back. Late success after expiry is flagged for review and grants nothing automatically. Successful callbacks for inactive/reassigned bindings create a reconciliation exception rather than a grant to the wrong installation. Do not use callbacks' timestamps as payment authority.

## Firmware handoff checklist

Confirm accepted credentials/header support, UUID generation, maximum body size, persistent counter/grant storage, sequential application, acknowledgement snapshots, clock handling, calibrated integer mL arithmetic, bounded offline queues, and physical safety checks. Backend and simulator tests cannot certify those firmware guarantees. Record firmware developer acknowledgement and any agreed amendments before physical integration.

## Stage 9 configuration delivery extension

Polling also returns `configurations`: due installation-bound policy IDs, increasing
sequences, immutable payloads and SHA-256 hashes. `POST /api/v1/device/ack/` accepts
`kind=config` with `config_sequence` and `config_hash` plus the common ACK fields.
Exact retries deduplicate; configuration does not clear safety locks or utility holds.
Dispatched unacknowledged settings block replacement and meter handover. Simulator 0.3.0
persists settings/receipts and retries after reboot or a lost response. See the
[portal contract](portal-v1.md) for bounds, effective dates and full adoption semantics.
