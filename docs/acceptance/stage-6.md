# Stage 6 acceptance: delivery, control and offline recovery

Implemented 13 December 2026. See [the control contract](../api/control-v1.md) and
[ADR 006](../decisions/006-delivery-and-control.md).

## Implemented behavior

- Stable sequenced grants repeat until a validated applied/rejected acknowledgement.
  Applied volume is backed by captured payment and the original frozen grant identity.
- Immutable acknowledgement receipts, attempt-aware retries, device identity checks,
  ordered application and durable conflict evidence prevent duplicate credit.
- Desired supply, device-reported relay command and observed feedback stay distinct.
  Utility holds, sequenced expiring commands, scoped hold release and local safety checks
  prevent payment from bypassing restrictions. Offline disable remains unconfirmed.
- Reconciliation compares cumulative chargeable consumption with acknowledged grants.
  Older reports cannot overwrite newer acknowledgement state. Administrator review,
  grant retry and captured-payment release require verified stopped-device evidence,
  reason, inspection evidence, idempotency and an immutable audit action.
- Held-payment release appends zero-RWF ledger evidence without changing the original
  receipt or counting capture twice. Late captures retain expired payment status.
- Reassignment requires settled credit/financial/control state and fresh verified zero
  balance, rotates credentials and preserves lifetime counters and grant sequences.
  Installation cutovers keep delayed old readings out of the new owner's history.
- Simulator grant receipts, balances, counters, queued telemetry and pending ACKs survive
  process restart. Local exhaustion stops simulated supply without backend contact.
  Trusted poll time plus conservative round-trip/elapsed time guards command expiry.

## Verification

The final combined suite passed **174 tests in 158.627 seconds** against PostgreSQL,
including 29 Stage 6 tests and all 145 earlier tests. Migrations applied successfully;
there was no migration drift. Django system checks, OpenAPI validation with warnings
treated as failures, and repository-wide Ruff lint/format checks passed. No dependency
was added.

Stage 6 tests cover stable redelivery; exact and conflicting ACK replay; missing delivery
proof; wrong balance and out-of-order ACKs; known/unknown reported sequences; pending,
applied and expired disable; scoped hold release; role/device isolation; explicit rejected
grant retry; immutable database receipts; held and late-expired payment release; current
evidence requirements; delayed telemetry; verified zero handover; installation history
isolation; simulator expiry, reboot, lost ACK, offline exhaustion and top-up recovery.
PostgreSQL concurrency tests verify one acknowledgement/application and one hold/command
for competing identical requests.

The real HTTP smoke flow used an isolated temporary PostgreSQL database, normal configured
password hashing, a local Django server and signed mock-provider CLI callbacks. It exercised
5-L purchase/delivery, a deliberately lost successful ACK response, reboot and exact retry,
2-L offline use, reboot with 3 L retained, local exhaustion, reconnect and another top-up.
It also verified pending remote disable, acknowledged hold, explicit release, persistent
local safety, rejected unsafe enable, receipts and customer/operator permissions. Temporary
database/state were removed and local PostgreSQL was stopped afterward; no secrets emitted.

The acceptance gate also requires the complete regression suite, migrations/no drift,
Django system checks, warning-free OpenAPI validation, and repository-wide Ruff checks.

## Practical limits

The simulator proves protocol/accounting behavior, not physical valve closure or relay
feedback. Real firmware must implement independent durable storage and local safety/cutoff.
Offline devices use their last received policy; remote changes require communication.
Conflicting receipts, expired execution ambiguity and corrupt state require inspection;
the simulator retains evidence and stops instead of silently discarding it. Refunds,
real payment-provider integration, notifications and fault incidents remain later work.
