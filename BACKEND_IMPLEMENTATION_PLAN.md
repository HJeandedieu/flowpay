# CashWater backend implementation plan

## Goal and agreed decisions

Deliver the complete school prototype described in `CashWater_SRS_v1.0.pdf`, incrementally, with a working demonstration and verification evidence at each stage. All mandatory backend requirements must pass or have an explicit supervisor waiver; optional and future requirements remain separate.

- One Django REST Framework API and PostgreSQL database serve the customer app, utility portal, technician view, and ESP devices.
- Run on the developer's PC initially; use HTTPS for integrated device/client testing.
- Customers authenticate with normalized Rwandan phone numbers and passwords. Use simulated OTP for phone verification and password recovery. Staff accounts are administrator-managed.
- Each user has exactly one role: customer, administrator, operator, or technician. Administrators and operators can decide claims. Device credentials are separate from user credentials.
- Use REST polling and stored in-app notifications. A separate mock provider simulator produces authenticated payment callbacks. No real money, SMS provider, or utility integration.
- Credit is prepaid volume. The device owns applied credit and physical enforcement; the backend owns verified payments and issued grants. Show pending grants separately from last reported applied balance.
- Low-credit warning threshold is 10% of remaining credit immediately after the latest applied top-up. Warn once per downward crossing; re-arm after a top-up. For example, 1 L remaining plus 5 L applied creates a 6 L baseline and a 0.6 L warning threshold.
- Local cutoff continues offline. The backend can create consumption-based notifications only after receiving relevant device data. Remote holds remain pending until acknowledged.
- Purchase links navigate to the customer's selected meter in the app; they do not authorize credit. Agree the actual app link scheme with the frontend developer.
- Store timestamps in UTC and display Africa/Kigali time in clients. Store money in integer RWF and volume in integer mL.

## Working method and code structure

Use one modular Django project. Suggested layout:

```text
backend/
  config/                 # settings, URLs, ASGI/WSGI
  apps/
    accounts/             # users, sessions, simulated OTP, permissions
    devices/              # provisioning, claims, installations, lifecycle
    billing/              # tariffs, payments, ledger, credit grants
    telemetry/            # device ingestion, latest state, reconciliation
    operations/           # commands, holds, incidents, work orders
    notifications/        # stored notifications and read state
    audit/                # append-only business audit events
  common/                 # small shared primitives, errors, pagination
  simulators/             # ESP and mock payment provider clients
  tests/                  # cross-module integration and acceptance tests
docs/
  api/
  decisions/
  acceptance/
```

Keep HTTP parsing/validation in serializers and views, business transitions in explicit service functions, and integrity rules in database constraints wherever possible. Use transactions and row locks for competing writes. Keep cross-module dependencies explicit; avoid hiding payment or supply transitions in signals. Add abstractions when required by an actual workflow.

For every stage: implement schema and migrations, permissions, API contract, meaningful automated tests, and a reproducible demonstration. Run tests against PostgreSQL, including concurrency tests. Record requirement IDs and results in an acceptance matrix. Resolve failures before progressing to dependent stages.

## Stage 1 — Project foundation and contract baseline

**Build**

- Bootstrap Django/DRF, environment-based settings, PostgreSQL connection, dependency lock, and a documented local setup. Pin supported versions when installing.
- Define the custom user model before the first migration.
- Establish `/api/v1/`, structured errors, pagination, request IDs, UTC handling, health/readiness endpoints, structured logging, and secret redaction.
- Configure an OpenAPI schema and record important decisions in short architecture decision records.
- Add formatting/linting and CI checks for migrations, linting, and tests.
- Specify authentication: expiring access/refresh tokens, refresh rotation/revocation, and logout. Choose and document the implementation before exposing client endpoints.
- Turn the SRS route outline into an exact device/payment contract: payload types and limits, units, credential headers, event identity, sequence behavior across reboots, grant ordering, acknowledgement fields, command expiry, retry/backoff, signature format, and error responses.
- Include both device and server timestamps. Never depend on an untrusted device clock for payment verification or online status.

**Verify / gate**

Fresh setup can install dependencies, create the database, run migrations, start the API, and pass checks using the README alone. Health endpoints behave correctly when the database is unavailable. The device contract has example messages the firmware developer can implement against; discuss changes before changing published payloads.

## Stage 2 — Accounts, authentication, and authorization

**Build**

- Phone normalization, unique normalized phone, password validation/hashing, customer registration, verification, login, refresh, logout, and profile access.
- Simulated OTP with purpose binding, expiry, attempt limits, single use, and throttling. Make test codes available only through an explicitly enabled local development mechanism; never log passwords or tokens.
- Password reset and session revocation. Require verification before activating customer access.
- Administrator-managed staff accounts; prevent role escalation through public or profile endpoints.
- A reusable permission matrix for all four roles and account suspension. Use Django administration initially for staff setup rather than building a second management interface prematurely.

**Verify / gate**

Equivalent local/international phone formats cannot create duplicate users. Expired/reused OTPs fail; resets invalidate relevant sessions. Customers cannot create staff, change their role, or access staff routes. Anonymous and suspended accounts are rejected as specified.

**Traceability:** FR-01–02; NFR-06–07.

## Stage 3 — Device provisioning, claims, and installation approval

**Build**

- Device identity, unique serial, hashed per-device credentials, activation state, and installation/ownership history.
- Expiring single-use claim codes/QR payloads; store secrets safely and show provisioning credentials only through an authorized flow.
- Customer claim with address, district/sector/cell/village, coordinates, accuracy when available, and location consent. Support a manually confirmed installation pin when phone GPS is denied.
- Pending queue and administrator/operator approve/reject decisions with reason and audit trail. Reject simultaneous conflicting claims and enforce one active installation per device.
- Customer meter list and permission-scoped meter detail/map records. Keep activation, connectivity, and supply state separate.
- Suspension, reactivation, retirement, and reassignment with history. Do not silently transfer remaining credit: block reassignment while credit/grants remain unresolved and provide a documented supervised resolution path.

**Verify / gate**

Provision → claim → approve works. Invalid, expired, reused, and concurrent claims fail safely. Two customers cannot own the same active meter. Denied GPS still allows a confirmed pin. Unrelated users and unassigned technicians cannot read exact coordinates or meter data. Approved meters still have no supply authorization without credit.

**Traceability:** FR-03–09, FR-54; AT-01–02.

## Stage 4 — Device communication and telemetry

**Build**

- Per-device authentication and strict device-scoped endpoints.
- Telemetry ingestion with event identity based on device, boot/session, and sequence; validate nonnegative counters, bounded values, units, and state fields.
- Persist history and a latest accepted snapshot separately. Accept valid late readings without rolling back current state; deduplicate retries.
- Heartbeat/firmware tracking, server-receipt-based connectivity, stale timestamps, and initially unknown physical supply state. Commanded-on is not proof of physical operation.
- Device simulator supporting heartbeat, measured consumption, reboot, duplicate/late events, and offline queue replay.
- Configurable 5-second reporting and 20-second offline defaults. Use query-time staleness plus a repeatable scheduled management command for offline events; document how it runs locally.

**Verify / gate**

Wrong credentials/device IDs fail. Duplicates do not inflate consumption. Reboots and delayed packets do not roll back balances or totals. Offline state appears after the threshold and clears on a valid heartbeat. No physical feedback is displayed as confirmed state when absent.

**Traceability:** FR-07, FR-31–37 backend interfaces; NFR-01, NFR-05.

## Stage 5 — Mock payments, tariffs, and financial integrity

**Build**

- Versioned demo tariffs, purchase preview, positive integer RWF validation, and exact conversion: `floor(amount_rwf * 1000 / tariff_rwf_per_liter)`.
- Pending payment creation with customer-scoped idempotency keys and request-payload consistency checks. Permit purchases only for the customer's approved active meter.
- Separate mock provider simulator for pending/success/failure, authenticated callbacks, duplicates, and delayed delivery. The customer API cannot mark a payment successful.
- Validate callback signature, reference, currency, amount, and allowed state transition. Freeze the purchase tariff; never recalculate historical purchases using a new tariff.
- Atomically record successful payment, one unique credit grant, and append-only ledger entry. Enforce uniqueness at the database level.
- Receipts, payment history, pending credit, callback anomaly flags, and unresolved reconciliation records.

**Verify / gate**

500 RWF at the demo tariff of 100 RWF/L issues exactly 5,000 mL. Duplicate and simultaneous callbacks issue one grant. Failed/pending payments issue none. Wrong amounts/signatures and unknown references fail. Retried client requests return the original result; reused keys with different payloads conflict. Transaction failures leave no partial grant or ledger state.

**Traceability:** FR-12–14, FR-21–23; AT-03.

## Stage 6 — Grant delivery, commands, holds, and reconciliation

**Implemented:** see [the Stage 6 acceptance record](docs/acceptance/stage-6.md) and
[control API contract](docs/api/control-v1.md). Notifications remain Stage 7.

**Build**

- Durable per-device sequenced grants and command polling. Serve unacknowledged work repeatedly without creating new grant identities.
- Idempotent applied/rejected acknowledgements, applied balance reports, acknowledgement validation, delivery status, and exception handling.
- Preserve the device's local state as authoritative for applied grants and consumption; never overwrite it with an old backend balance. Flag unexplained differences for review.
- Supply eligibility from activation, applied credit, safety state, and acknowledged holds. Expose desired, commanded, and observed state independently.
- Authorized enable/disable and hold-release requests with actor, reason, ID, expiry, outcome, and audit trail. Payments cannot clear safety locks.
- Revalidate pending actions against current ownership and lifecycle state. Prevent old-owner grants or expired commands from affecting a reassigned meter.
- Extend the ESP simulator to persist grants/counters across restart and enforce cutoff locally. Document that real firmware must independently implement these guarantees.

**Verify / gate**

Repeated delivery/acknowledgement produces one application. Lost acknowledgements, reboot, offline consumption, reconnect, and out-of-order reports reconcile correctly. Zero credit prevents operation; payment cannot defeat a safety hold. Offline remote disable stays pending. Expired/replayed commands are rejected. A backend simulator test does not count as proof of physical cutoff.

**Traceability:** FR-24–29, FR-33–37; AT-04–05.

## Stage 7 — Customer summaries and notifications

**Implemented:** see [the Stage 7 acceptance record](docs/acceptance/stage-7.md) and
[customer API contract](docs/api/customer-v1.md). Incident workflow remains Stage 8.

**Build**

- Meter summary containing last reported applied balance, pending grants, daily volume, flow, update timestamp, activation/connectivity/supply state, and known disable reasons.
- Usage and payment history with day/week/month filters and timezone-aware boundaries; mark incomplete/stale periods explicitly.
- Persistent low/zero credit, top-up applied, offline, and incident notifications with read state and structured navigation targets.
- Track the acknowledged post-top-up baseline and warning state. Require grant acknowledgements to include enough state to establish the baseline even when telemetry delivery is delayed.
- Prevent duplicate notifications on repeated telemetry, job reruns, and retries. Define how a single reading crossing both thresholds creates low/zero events without repeated alerts.
- Profile/privacy endpoints and polling guidance for mobile and portal clients.

**Verify / gate**

5 L produces a warning at or below 0.5 L once, zero-credit event at exhaustion, and correct purchase navigation. A 5 L top-up with 1 L left resets the baseline to 6 L. Notification state survives retries/restarts. No notification implies a physically verified pump state without feedback. Customers see only their records.

**Traceability:** FR-11–18; AT-02, AT-04.

## Stage 8 — Fault detection, incidents, and technician workflow

**Implemented:** see [the Stage 8 acceptance record](docs/acceptance/stage-8.md) and
[incident API contract](docs/api/incidents-v1.md). Portal-wide reporting/configuration remains Stage 9.

**Build**

- Versioned calibrated rules for sustained abnormal flow, unexpected disabled flow after coast-down, no-flow protection reports, invalid readings, and offline heartbeat. Keep fault categories distinct.
- Receive device-local safety faults; backend detection complements local pump protection and cannot replace it.
- Deduplicate active incidents by meter/fault identity; update evidence and last observation rather than opening repeated tickets.
- Customer reports with category, description, optional validated photo, and installation location snapshot. Store uploads with authorization and size/type limits.
- Triage, assignment, technician acceptance/start/evidence/completion, operator verification/resolution/closure, dismissal and reopening with explicit permitted transitions and audit history.
- Technician access only to assigned jobs and necessary contact/location details. Link notification creation to committed incident changes.

**Verify / gate**

Repeated abnormal-flow events create one active incident. No-flow is distinct from a leak. A suspected leak alone does not disable supply. Invalid transitions fail. An unassigned technician cannot access the job or attachment. Customers can follow their report and request reopening; staff record the outcome.

**Traceability:** FR-16–17, FR-40–47, FR-55–56; AT-06–07.

## Stage 9 — Portal queries, configuration, reports, and audit

**Implemented.** See [portal API](docs/api/portal-v1.md), [ADR 009](docs/decisions/009-portal-scope-and-audit.md) and [verification record](docs/acceptance/stage-9.md).

**Build**

- Fleet metrics, searchable registry, map records, meter details, payment/grant exceptions, incident queues, and technician worklists.
- Permission-scoped CSV exports with safe spreadsheet cell handling and explicit filters.
- Versioned tariff/threshold/rule configuration with effective dates. Restrict configuration to administrators; distribute device-relevant changes with acknowledgement rather than assuming immediate adoption.
- Append-only business audit history across approvals, lifecycle changes, roles, payments, commands, configuration, and incidents. Exclude credentials and unnecessary personal data.
- Apply branch/assignment scope consistently where configured. Seed one prototype branch; operators work within that scope, administrators oversee it, technicians remain job-scoped.
- Add indexes based on actual query patterns; bound list sizes and date ranges.

**Verify / gate**

Fleet totals agree with underlying data. Filters, pagination, exports, and map access respect permissions. Historical payments retain original tariffs. Every privileged state change has actor, time, reason where required, and outcome. Repeated configuration changes cannot rewrite history.

**Traceability:** FR-50–59; AT-07, AT-09.

## Stage 10 — Hardware/client integration and release acceptance

**Backend preparation implemented; physical/client release gate pending.** See [acceptance status](docs/acceptance/stage-10.md) and [PC runbook](docs/operations/pc-deployment.md). ESP/mobile/portal unavailable; no waiver granted.

**Build / run**

- Connect actual ESP firmware, mobile app, and portal to the PC-hosted API. Configure LAN address, trusted HTTPS, allowed hosts, client origins, firewall access, and persistent database/media storage.
- Document startup for API, database, and scheduled maintenance process. Include backup/restore, safe shutdown, seed data, simulator commands, and demo reset procedures. Destructive reset tooling must explicitly target a demo database.
- Implement the proposed 30-day telemetry retention command; preserve payment/audit records for the school project. Verify deletion does not remove required summaries or reconciliation evidence.
- Run AT-01 through AT-09 with saved evidence. Link each mandatory requirement to automated coverage, manual evidence, or an explicit waiver.
- Measure telemetry display and applied-top-up update latency against the SRS targets: at least 95% of 20 stable-network trials within 10 seconds for each relevant target.
- With the hardware developer, verify three calibration pours of at least 0.5 L against the ±5% target, ten physical cutoff trials within 1 second of local detection, residual coast-down reporting, manual power-off, and reboot/offline recovery.
- Exercise spoofed devices, cross-account access, malformed readings, callback replay, concurrent credit processing, expired commands, and upload access controls.
- Rehearse: register → approve → map → zero-credit off → mock purchase → grant applied → consume → low warning → suspected leak → technician workflow → cutoff → top-up → offline/recovery.

**Release gate**

All mandatory requirements verified or explicitly waived with recorded limitations. No duplicate credit, cross-account data access, unexplained balance rollback, or unsafe payment-triggered restart remains unresolved. Physical results are recorded separately from simulator results. Optional load testing and production approval work are not prerequisites for the school prototype.

## Testing priorities

1. Database integrity and concurrency: ownership, payment uniqueness, grants, acknowledgements, and ledger transactions.
2. Authorization: every object and role boundary, including photos, exports, device routes, and exact coordinates.
3. State transitions: payment, activation, commands, incident workflow, warning reset, and stale/offline reporting.
4. Failure recovery: callback retries, lost acknowledgements, reboot, late telemetry, disconnect, and process restart.
5. Real integration: firmware/client compatibility and measured physical behavior.

Avoid tests that merely repeat serializer definitions. Prefer tests that would catch duplicate credit, unauthorized access, missing state, or a broken end-to-end workflow. Run the relevant stage suite on each change and the full critical-path suite before completing a stage.

## First implementation slice

Begin with Stages 1–2: a reproducible Django/PostgreSQL project and verified phone/password authentication with role boundaries. Then complete provision → claim → approve in Stage 3 before adding payments. This gives the frontend and firmware developers a usable identity foundation while protecting later financial and device operations.
