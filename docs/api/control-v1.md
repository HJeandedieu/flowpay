# Device credit and supply control — Stage 6

All routes use `/api/v1/`. Device routes require `Authorization: Device <credential>`;
utility routes require a verified user session. Amounts and counters are integer millilitres.

## Delivery and acknowledgement

`GET device/commands/` returns server time, reporting intervals, `grants`, `commands`,
`policy`, and `supply_authorized`. Grants are delivered in per-meter sequence order
with stable `grant_id`, `sequence`, `amount_ml`, `attempt` and `issued_at`. They repeat
until an applied/rejected acknowledgement is accepted. A fresh zero-credit baseline
is required before first delivery. Known issued sequences reported ahead of an ACK
remain pending; telemetry alone never marks a grant applied.

`POST device/ack/` accepts:

```json
{
  "device_id": "CW-0001", "ack_id": "<UUID>", "kind": "grant",
  "target_id": "<grant UUID>", "attempt": 1, "result": "applied",
  "grant_sequence": 1, "last_applied_grant_seq": 1,
  "total_ml": 0, "residual_ml": 0, "credit_ml": 5000,
  "credit_after_apply_ml": 5000, "total_ml_at_apply": 0,
  "residual_ml_at_apply": 0, "pump_commanded": true,
  "safety_locked": false
}
```

Command acknowledgements use `kind: command`, `command_sequence`, and omit grant-specific
application fields. Rejections use `result: rejected` and a nonempty `reason`. Retry the
exact saved acknowledgement after a network failure. Exact duplicates return 200 with
`duplicate: true`; conflicting identities, sequences or balances return 409 and preserve
review evidence. Acknowledgements for work never delivered are rejected. Rejected grants
require an explicit administrator retry with a new attempt number, preserving grant identity.

## Supply commands and holds

`GET/POST meters/<meter_id>/control/` is for administrators/operators. POST body:
`action` (`enable`, `disable`, `clear_hold`), `reason`, UUID `idempotency_key`, optional
`hold_id`, and `expires_in` (5–3600 seconds, default 60). GET returns the latest 100
commands and holds. Commands have immutable identities, increasing sequences, deadlines,
and pending/applied/rejected/expired/superseded outcomes.

A disable creates an active utility hold immediately. Until acknowledgement,
`confirmed_at` is null: an offline meter has not been physically disabled. Expiry leaves
the hold active. `clear_hold` targets one hold and clears the server hold only on ACK.
It cannot clear device safety. New disables supersede outstanding enable/clear work.
Old or expired command execution is refused. Enable requires active installation,
positive credit, no hold/reconciliation lock and no local safety lock.

The poll policy supplies `activation_active`, `desired_enabled`, `hold_ids`, and
`reconciliation_locked`. Firmware combines these with its own durable credit and safety
state. It must never copy a backend balance over local credit. `supply_authorized` is
the backend's eligibility assessment from fresh, verified telemetry. `pump_commanded`
is device-reported intent; `pump_observed` is independent feedback and may be null.
Authorization or an ACK does not prove physical flow stopped.

## Reconciliation

`GET meters/<meter_id>/reconciliation/` lists the latest 100 cases for utility staff.
Administrator-only POST takes `action` (`review_case`, `review_telemetry_issue`, `retry_grant`, `release_payment`),
`target_id`, `reason`, inspection `evidence`, and UUID `idempotency_key`.
Resolution requires a fresh mathematically verified, stopped-device snapshot.
Review never edits credit, counters or immutable billing entries. Retry preserves grant
ID/sequence/volume. A captured held payment may be released only to its original eligible
installation with no existing grant; a zero-RWF `credit_released` ledger entry records
release without counting payment twice. Late expired captures retain their expired status.
Old-owner held funds require separate resolution; they cannot follow a reassigned device.

Accounting compares acknowledged grant volume against cumulative chargeable consumption:
`total_ml - residual_ml`, relative to the verified zero baseline. Residual volume must be
monotonic and cannot exceed total volume. Conflicts block further credit delivery and
supply authorization. Older queued reports cannot undo newer acknowledgements.

Handover requires suspended activation, fresh verified zero credit, settled payments/grants,
no unresolved cases, pending commands, active holds or safety faults. Lifetime counters
and grant sequences survive; credentials rotate. Installation cutovers use boot/reading
order so delayed old readings do not enter the new customer's history.

## Simulator recovery

Use `backend/simulators/device.py` as before, without diagnostic seeded credit for the
payment workflow. It records a zero heartbeat, polls, persists grant/ACK receipts atomically,
then sends ACKs and telemetry. Duplicate grants do not add credit. Pending ACKs and queued
telemetry survive reboot; reconnect sends saved ACKs before queued telemetry and polls
again. Offline consumption uses durable credit and last received policy, stopping at zero.
Remote lifecycle/control changes take effect only when communication resumes.

`--initial-credit-ml` remains a diagnostic-only mode and never establishes verified paid
credit. Simulator results are protocol evidence; real firmware must independently validate
durable storage, relay behavior, coast-down, watchdog recovery and local cutoff.

Command acknowledgements received after their expiry remain review cases if execution cannot be established safely. The simulator retains conflicting receipts and stops for inspection; it never drops them or clears safety state automatically. Poll responses are bounded to 100 work items of each kind, with at most 100 active utility holds.

Stage 8 extends the handover gate to require all active incidents and pending reopening requests to be settled. Incident actions do not issue supply commands or clear local safety/utility holds. See [incidents-v1.md](incidents-v1.md).

## Stage 9 configuration delivery extension

Polling also returns `configurations`: due installation-bound policy IDs, increasing
sequences, immutable payloads and SHA-256 hashes. `POST /api/v1/device/ack/` accepts
`kind=config` with `config_sequence` and `config_hash` plus the common ACK fields.
Exact retries deduplicate; configuration does not clear safety locks or utility holds.
Dispatched unacknowledged settings block replacement and meter handover. Simulator 0.3.0
persists settings/receipts and retries after reboot or a lost response. See the
[portal contract](portal-v1.md) for bounds, effective dates and full adoption semantics.
