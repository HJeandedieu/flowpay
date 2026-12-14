# Stage 8 acceptance: faults, incidents and technician workflow

Implemented 13 December 2026. See [the incident API contract](../api/incidents-v1.md) and
[ADR 008](../decisions/008-faults-and-technician-work.md).

The final combined PostgreSQL suite passed **247 tests in 148.638 seconds**: 42 Stage 8
tests and all 205 earlier tests. Migrations/no drift, Django system checks, warning-free
OpenAPI validation, locked offline dependency sync and repository-wide Ruff checks passed.
Pillow 13.0.0 was added for actual image decoding/verification and sanitized re-encoding.

## Implemented behavior

- Persisted, versioned detection policies distinguish sustained abnormal flow, flow while
  commanded off after coast-down, no-flow, invalid readings, offline communication and
  device-local safety faults. Prototype defaults explicitly do not claim field calibration;
  pulse-consistency checks require a policy marked calibrated with recorded notes.
- Window state survives backend restart. Sample minimums, timing/gap checks, boot/policy
  resets, source identity and deduplicated evidence prevent transient/replayed readings
  from producing repeated tickets. Rule, observation and incident-location history stay immutable.
- One active incident exists per installation/fault identity. Repeated observations and
  follow-up customer reports update evidence/count/latest observation. Unchanged terminal
  conditions stay suppressed until clear/recur; still-active tickets absorb recurrence.
- Owned-installation reports preserve category, description, approved location and optional
  decoded/sanitized photo. Images are private, size/dimension/frame limited, metadata stripped,
  orientation normalized and transparency preserved. PostgreSQL storage rolls back with the
  report/evidence transaction, leaving no orphan upload.
- Role/state-controlled triage, assignment, acceptance, start, evidence, completion,
  verification, resolution, closure, dismissal, rework and reopening have stable request
  keys and immutable audit events. Completion needs current-assignment/cycle technician proof.
- Customers follow their own report history and request reopening; utility staff record
  approval/rejection. Technician access is limited to assigned current work with minimal
  contact/location, revoked by reassignment, verification/closure or installation retirement.
- Active incidents and pending reopening requests block handover. Historical customer records
  stay with their owner. Ended installations cannot receive new technician assignments.
- Customer notifications commit with incident/source transitions. Offline faults reuse the
  existing outage notice; work-evidence additions avoid redundant status notifications.

## Verification coverage

Stage 8 tests exercise:

- Sustained high flow, transient spikes, excessive sample gaps, coast-down timing, minimum
  samples, independent no-flow feedback and immediate device-local no-flow reports.
- Calibrated pulse mismatch versus consistent/uncalibrated readings, semantic counter
  conflicts, immutable policy versions and policy-window resets.
- Persistent fault suppression/recurrence, separate offline episodes, scan/replay deduplication
  and source evidence counts.
- The full technician/operator workflow, invalid transitions, mandatory current work proof,
  reassignment/rework, idempotent actions, eligibility/session revocation and customer reopening.
- Customer/technician/photo isolation, immutable location/audit, ownership handover and retirement.
- JPEG/PNG decoding, metadata removal, orientation, palette transparency, MIME mismatch,
  malformed/animated images, dimensions/body/byte limits, photo replay/conflict and rollback.
- Competing PostgreSQL report and assignment retries creating one source/action each.
- Valid accounted credit remaining supply-eligible under suspected high flow; incident closure
  preserving both reported local safety locks and active utility holds.

## Real HTTP verification

An isolated temporary PostgreSQL database and local Django server used normal configured
password hashing, signed provider callbacks and the persistent device simulator. A paid
20-L balance generated sustained 30-L/min observations and one abnormal-flow incident;
eligible supply remained authorized with no utility hold or command created. Replay did
not duplicate the ticket.

The flow then submitted a photo report and exact retry, downloaded its sanitized image
through authorization, rejected unrelated/unassigned access, and exercised triage, assignment,
accept/start, evidence-required completion, operator verification/resolution/closure and
customer reopening. Assignment to another technician revoked the old technician and required
fresh work proof. The second cycle closed correctly and stayed visible to the customer.

Semantic invalid readings, immediate local no-flow, offline detection/replay, scoped histories,
audit notifications and authenticated schema reads also passed. Temporary database/state
were removed and local PostgreSQL stopped afterward. No credentials/secrets were emitted.

## Local operation and practical limits

Run `uv sync --locked`, migrate, then run `detect_faults --watch --interval 5` alongside
the API. One fault worker includes offline maintenance. One-shot `detect_faults` replays
current durable sources; existing notification/offline commands remain compatible.

Detection creates reviewable suspicions. It does not issue supply commands or certify a
physical leak, cutoff, repair or calibration. Local device protection and separate utility
hold authorization remain independent. Hardware calibration, no-flow protection, coast-down
and physical feedback require field acceptance. Fleet/branch reporting and broader configuration
remain Stage 9; production retention/scaling controls remain later work.

Traceability: FR-16–17, FR-40–47, FR-55–56; AT-06–07.
