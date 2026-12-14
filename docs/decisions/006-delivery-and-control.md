# ADR 006: Durable device delivery and conservative control

Status: accepted for the local prototype, 13 December 2026.

Payment capture, grant issuance and device application are distinct states. The backend
repeats stable sequenced grants and records immutable applied/rejected receipts. Only a
validated acknowledgement advances the applied sequence. The device persists credit,
grant identity and the retry receipt in one atomic update. Neither telemetry nor backend
polling replaces the device's local balance. Consumption is reconciled against acknowledged
credit using cumulative integer volume, with separately counted residual coast-down volume.

Serialize billing, telemetry, control and acknowledgement changes on the device row.
Database uniqueness protects event/attempt/request identities; immutable receipt/action
triggers preserve the audit trail. A verified zero baseline is required before delivery.
Conflicts create blocking review evidence; known issued sequences ahead of an ACK allow
redelivery so a lost response does not strand legitimate credit.

Utility holds are durable server policy and become effective locally on communication.
Disable is pending physical confirmation until acknowledged; expiry never silently removes
a hold. Hold release is explicit, scoped and acknowledged. Local safety is independent:
credit or hold release cannot clear it. Desired supply, reported relay command and observed
feedback remain separate. Commands have sequence/expiry checks and never bypass local
credit/safety. The simulator counts response round-trip time conservatively when evaluating
expiry. An ambiguous expired execution requires inspection rather than automatic enabling.

Administrators reconcile with reason, evidence and idempotency keys. They cannot rewrite
balances or money received. Releasing a verified held capture appends a zero-RWF credit
release entry under the original frozen quote/binding. Late expired payment status stays
expired. Reassignment requires fresh verified zero credit and settled financial/control
state, retains lifetime counters/sequences and rotates device credentials. Ordered installation
cutovers protect history from delayed readings.

The prototype uses request-driven reconciliation and command expiry, without a background
broker. At most 100 grants/commands are returned per poll; active holds are capped at 100.
Later real-provider, refund and hardware recovery workflows must preserve these guarantees.
Simulator correctness does not certify physical valves, relay feedback or real firmware.
