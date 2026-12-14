# Stage 7 acceptance: customer summaries, history and notifications

Implemented 13 December 2026. See [the customer contract](../api/customer-v1.md) and
[ADR 007](../decisions/007-customer-observations-and-alerts.md).

The final PostgreSQL regression suite passed **205 tests in 91.731 seconds**: all 174
earlier tests and 31 Stage 7 tests. Migrations applied successfully with no drift;
Django system checks, warning-free OpenAPI validation and repository-wide Ruff checks passed.
No dependency was added.

## Implemented and verified

- Current-owner summaries distinguish issued/pending grants, last reported/ACK balance,
  credit source/time, flow, daily measured usage, activation/connectivity/freshness,
  desired/commanded/observed supply and known eligibility restrictions. Newer ACK credit
  does not imply newer flow or physical feedback. Reads serialize with meter changes.
- Day/week/month usage and payment filters use local calendar boundaries converted to UTC.
  Kigali midnight, Monday weeks, month ends and a 23-hour DST day were checked. Payment
  bounds are half-open and preserve customer scope and frozen payment details.
- Observed usage uses cumulative volume and residual differences. Missing boundary samples,
  gaps, unsynchronized/regressing timestamps, incomplete installations, empty periods and
  stale/current observations remain explicit. Cross-midnight volume without an exact
  allocation is measured at whole-period level and marked unallocated among days.
- Notification kinds are low credit, zero credit, top-up applied, offline and incident.
  Content and source identities are immutable, read receipts are idempotent and owned,
  and pagination/filter/unread-count endpoints preserve customer isolation.
- Acknowledged post-top-up credit is the warning baseline. 5 L warns at 500 mL once;
  5 L added to 1 L establishes 6 L and a 600-mL threshold. Top-ups re-arm the cycle.
  Jumping directly to zero creates one low and one zero event. Initial/unverified zero,
  rejected grants and issued-only credit do not create exhaustion/top-up alerts.
- Duplicate ACKs/telemetry, source replay, job reruns and restarts preserve notification
  identity and read state. Delayed telemetry cannot undo the latest top-up baseline.
  A simulated publication failure rolled back source acceptance and warning flags; retry
  completed once. Competing PostgreSQL telemetry submissions created one low/zero pair.
- Offline messages deduplicate per outage and do not claim physical cutoff. Repeated local
  fault reports deduplicate by episode. An event-ID-based integration supports future
  authorized incident transitions without implementing Stage 8 triage/work orders.
- Previous owners retain their own installation usage, payments and notification history.
  They cannot inspect the next installation/current summary; old purchase targets fall
  back to notification details. Privacy/profile responses expose only the authenticated
  customer's records and documented access categories.

## Real HTTP verification

An isolated temporary PostgreSQL database, local Django API, normal password hashing,
signed mock-provider CLI and persistent device simulator exercised three 5-L purchases.
The first generated one low alert at 0.5 L and one zero alert. A subsequent top-up with
1 L left established 6 L, warning at 0.6 L and exhausting after reboot. Reading replay,
provider retries and repeated notification jobs preserved counts and read receipts.

The flow also checked a device safety notice, deduplicated offline notice, stale summary,
all three history periods with 15 L measured use, own-profile privacy, customer isolation,
staff/anonymous rejection and authenticated schema access. Physical supply stayed
unknown without feedback. Temporary state/database were removed and local PostgreSQL
stopped afterward; no secrets were emitted.

## Local operation and limits

Telemetry and grant ACKs publish transactionally. Run `mark_offline_devices --watch --interval 5`
alongside the API for timely offline alerts. `process_notifications` idempotently recovers
durable sources after startup/upgrade. Clients poll summaries roughly every 5 seconds and
in-app notifications every 15 seconds with normal error backoff.

Usage is observed coverage, not estimated billing or a promise of complete retained history.
Notifications do not prove valve/relay state. SMS/push, incident triage/work orders,
technician actions, and retention rollups remain later work.

Traceability: FR-11–18; AT-02, AT-04.
