# Stage 4 acceptance record

Date: 13 December 2026. Scope: device authentication, telemetry, communication polling, status maintenance and simulator.

## Verification

Stage 4 gate: **passed locally**. The final combined suite passed **108 tests in 44.113 seconds** against PostgreSQL, including 37 telemetry/simulator tests and all 71 prior-stage tests. Legacy Stage 3 manual-handover tests explicitly isolate their prior app context; an integration test confirms the installed telemetry app blocks the actual manual path.

System checks, migration application/drift checks, OpenAPI validation with warnings treated as failures, Ruff lint/formatting, and locked dependency synchronization passed. No additional package was required.

Live HTTP and CLI simulator verification passed on loopback port 8004, using normal password hashing and a separate temporary PostgreSQL database. It verified device provisioning/assignment, authenticated telemetry, fresh customer data, the actual 20-second offline threshold, stored offline event, offline queueing, reboot persistence, newest-first backlog delivery, replay deduplication, recovered state, installation access isolation, persistent conflict evidence and credential revocation. Four distinct readings represented 400 mL cumulative delivery and 600 mL remaining diagnostic credit after replay; no backend credit or supply authorization was issued.

The smoke database and simulator state were removed; the API and project database were stopped. Existing application records were untouched. No credentials, JWTs or OTPs were emitted to verification output.

## Coverage

| Area | Evidence |
| --- | --- |
| Device identity | Separate authentication scheme, missing/wrong/rotated/retired credentials, cross-device payload/query denial, stale in-flight credential checks |
| Ingestion | Strict types/limits, size cap, invalid JSON/non-finite/duplicate keys, firmware/heartbeat tracking, separate history/snapshot |
| Correctness | Exact retry, changed replay, boot identity conflicts, reset counters, late neighbors, unverified credit boundaries, transactional rollback |
| Status | Read-time offline, idempotent outage/recovery, stale receipt vs recent contact, missing/future/old device clock, independent pump feedback |
| Privacy | Customer installation scope, no pre-installation history leakage, unrelated-customer and technician denial, staff-only issue/event evidence |
| Simulator | Atomic durable state, checksum failure, single-process lock, bounded queue/cumulative totals, local cutoff, restart, lost acknowledgement and reversed backlog |
| Concurrency | Duplicate delivery, competing sequences and conflicting replay serialized correctly |

The combined run caught connection cleanup closing an enclosing transaction in the management command. The command now preserves caller-owned transactions while refreshing standalone worker connections; the passing full run covers the fix.

## Traceability and limits

- FR-07 and backend interfaces for FR-31–37: per-device identity, heartbeat/firmware and ingestion verified. Actual firmware implementation/safety is not certified by simulator results.
- NFR-01/NFR-05: freshness and persistence behavior tested; formal 20-trial latency acceptance and physical restart measurements remain Stage 10 work.
- NFR-06/NFR-09: scoped credentials, bounded inputs, throttling, migrations, contracts and automated checks covered within this stage.
- Polling queues are empty until grant/command delivery in Stage 6. `/device/ack/`, real payment credit, customer notifications and incident workflows are not implemented in this stage.
- Provisional Stage 3 manual handover is now blocked pending authoritative reconciliation.
- No telemetry purge, production fleet load result, real ESP trial, physical cutoff result or hosted CI run is claimed.
