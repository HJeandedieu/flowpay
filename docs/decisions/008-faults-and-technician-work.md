# ADR 008: Persisted fault evidence and scoped incident work

Status: accepted for the local prototype, 13 December 2026.

Use a dedicated incidents module, keeping supply control and credit accounting separate.
Persist versioned prototype/calibration policy, per-installation detector windows and fault
episode state. Multiple recent samples and elapsed time establish backend flow suspicions;
device-local safety reports remain immediate. Invalid readings and offline heartbeat are
distinct categories. Every detector result retains source and rule evidence. No detection
or incident action automatically changes physical supply, accounting or utility holds.

Serialize source and workflow changes on the device row. A partial unique constraint permits
one active incident per installation/fault identity. Deduplicated observations extend the
evidence. Terminal dispositions suppress continuously repeated conditions until recurrence;
an unresolved incident is reused across recurring episodes. Notification/audit changes share
the source transaction and stable IDs.

Separate accepted technician work, evidence and completion from operator verification,
resolution and closure. Assignment generations and incident cycles prevent old proof from
satisfying new work. Customers request reopening; utility staff decide the outcome. All
privileged writes recheck actor eligibility and current scope under locks. Technicians lose
access after reassignment, verification/closure or installation retirement. Open work and
reopening requests block meter handover; historical customer records stay with their owner.

Snapshot approved location and minimal contact. Store only validated, sanitized, size-limited
JPEG/PNG bytes in PostgreSQL for the prototype, with authorized download endpoints and no
public media directory. Transaction rollback leaves no orphan upload. Keep immutable source,
policy and audit records, with mutable incident state controlled by explicit transitions.

Default thresholds are documented prototype values. Pulse conversion validation requires an
administrator-recorded calibrated policy. Hardware validation, branch scoping, broader fleet
reporting and retention controls remain later integration stages.
