# Stage 10 — Backend integration preparation and release acceptance

Date: 14 December 2026. Scope: shared Django/PostgreSQL backend on this PC.

**Release gate remains open.** The user confirmed ESP firmware, mobile app and portal
were unavailable. Their integration, trusted LAN TLS, client display timing and physical
measurements have not been performed or waived. Backend/simulator evidence is separate.

## Delivered backend work

- Loopback Waitress server and Caddy HTTPS configuration, explicit hosts/origins, CORS,
  secure cookies/proxy settings and a LAN prototype mode with debug pages disabled.
- Unified maintenance worker, 30-day raw telemetry retention with immutable compact
  accounting receipts, preserved timezone usage and replay/counter validation.
- PostgreSQL backup/checksum/new-demo restore and explicit named-demo reset tooling;
  demo seed data that refuses existing accounts or non-demo databases.
- Versioned effective low-credit policy, consistent customer summary thresholds, district/
  observed-supply/fault filters, incident priority filter and pending/measured fleet totals.
- Repeatable real HTTP/backend rehearsal, saved API timing observations, requirement
  matrix, client handoff and an assessor for later manually recorded measurements.

## Acceptance scenarios

| Scenario | Saved automated evidence | Outstanding real acceptance |
| --- | --- | --- |
| AT-01 | [Provision/claim/manual pin/approval/lifecycle tests](../../backend/tests/test_devices.py), [telemetry status](../../backend/tests/test_telemetry.py), [portal scope](../../backend/tests/test_portal.py) | ESP and actual map/client confirmation |
| AT-02 | [Customer summaries/history/alerts](../../backend/tests/test_notifications.py), [private reports](../../backend/tests/test_incidents.py), cross-account denials | Mobile screens, sign-out and user flow |
| AT-03 | [Signed callbacks/concurrency/ledger](../../backend/tests/test_billing.py), [grant retry/reboot](../../backend/tests/test_operations.py), HTTP callback replay | Actual firmware apply/ACK |
| AT-04 | [Supply/holds/accounting](../../backend/tests/test_operations.py), [persistent simulator](../../backend/tests/test_payment_simulator.py) | Measure pours, cutoff and real safety-held top-up |
| AT-05 | [Offline/reboot/queue/replay simulator](../../backend/tests/test_simulator.py), [delivery recovery](../../backend/tests/test_operations.py) | Wi-Fi disconnect and power-cycle ESP |
| AT-06 | [Distinct faults/deduplication/calibrated evidence](../../backend/tests/test_incidents.py) | Controlled physical leak branch/no-flow rig |
| AT-07 | [Branch-scoped portal/CSV/audit](../../backend/tests/test_portal.py), [technician assignment/work proof](../../backend/tests/test_incidents.py) | Portal/mobile rendering and workflow rehearsal |
| AT-08 | [20+20 API observations](evidence/stage10-simulator.json), backend recovery tests | Client display trials, three calibration pours, ten physical cutoffs/residual observations |
| AT-09 | Existing auth/device/command/callback/photo abuse tests plus [release tests](../../backend/tests/test_release.py) | LAN TLS trust and physical emergency power-off |

All mandatory IDs are listed in the [requirement evidence matrix](requirements-matrix.md).
Optional AT-10 load/production reviews are not prerequisites for this school prototype.

## Reproduction and evidence

The complete PostgreSQL regression suite passed **287 tests in 227.796 seconds**, including
16 new Stage 10 tests. Locked offline dependency sync, migrations/drift, Django system
checks, warning-free OpenAPI validation and Ruff lint/format checks passed. New runtime
dependencies are django-cors-headers and Waitress; versions are pinned in `uv.lock`.
The blank hardware template correctly returned an unsuccessful assessment rather than
inventing results. See [saved backend check metadata](evidence/stage10-backend.json).

The final Waitress/HTTP rehearsal passed **20/20 telemetry** and **20/20 applied-top-up**
API observation trials within ten seconds (slowest approximately 2.665 and 5.146 seconds).
It also verified restored private photo bytes and financial/audit table counts, then
explicit demo reset, four-role seeding and refusal to overwrite existing seed data.
All temporary databases/state were removed. Static asset collection and a fresh
DEBUG=False LAN-mode system check passed. Caddy installation, certificate trust and actual
LAN/client validation remain pending; they were not represented by loopback HTTP tests.

Run `uv sync --locked`, start the local database, migrate, then run
`uv run python backend/manage.py test tests`. The release rehearsal command is
`uv run python scripts/verify_release.py`; it uses a new temporary database and loopback
Waitress server, normal configured password hashing, signed provider callbacks and the
persistent simulator. Credentials are never included in saved evidence.

The rehearsal checks scoped registry/map/control/payment access, frozen tariffs, grant
application, callback retries, configuration ACK loss/reboot recovery, local no-flow,
technician scope, safe reports, audit projections, session revocation and backup/restore.
Its two timing series contain 20 trials each, with a target of at least 19 within ten
seconds. Telemetry timing starts before simulator transmission and ends after customer
summary observation; top-up timing starts before signed callback processing and ends
after ACK, fresh post-ACK telemetry and summary supply confirmation. Immediate test
polling is used. This is conservative API-path timing, not a measurement of a rendered
client, scheduled five-second polling, Wi-Fi, TLS or a physical pump.

Raw telemetry retention is measured from server receipt time. Archive insertion and raw
deletion share a device lock/transaction. Tests compare complete usage responses before
and after retention and check exact/conflicting replay, late cumulative rollback,
idempotency, archive failure rollback and database immutability. Payments, audit,
reconciliation evidence, latest status and private photo bytes remain stored.

## Later hardware/client session

1. Follow [PC deployment](../operations/pc-deployment.md) and
   [client handoff](../operations/client-handoff.md). Confirm trusted TLS on all clients.
2. Save firmware/client versions, network details, operator, date and recording references.
3. Run AT-01–07 and AT-09 against the actual clients and supervised low-voltage apparatus.
4. Run 20 client telemetry-display and 20 applied-top-up/supply-update trials. Each series
   needs at least 19 observations within ten seconds. Record failures without dropping trials.
5. Measure three reference pours of at least 500 mL, record measured mL and calculate
   `100 * (measured-reference)/reference`; each absolute error must be ≤5%.
6. Record ten physical cutoff timings from local detection to pump off, each ≤1 second,
   and residual coast-down mL separately. Test supervised manual power-off, offline
   enforcement, controlled reboot and safety-held payment behavior.
7. Copy [the blank template](hardware-results.template.json), fill actual measurements,
   then run `uv run python scripts/assess_hardware.py <recorded.json> --output <new-assessment.json>`.
   Pours use `reference_ml`/`measured_ml`; cutoff rows use `seconds`/`residual_ml`.
   Missing observations, non-finite values or missing confirmations cannot pass.

A supervisor must explicitly record any waiver with affected requirement, name/date,
reason and limitation. Backend completion does not grant a waiver or certify hardware.
