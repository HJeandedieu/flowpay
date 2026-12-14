# FlowPay backend

Current team entry point: [Mobile integration handoff](docs/MOBILE_HANDOFF.md). Includes completed web work, API rules, local demo setup and known blockers.

Shared Django REST Framework/PostgreSQL backend for the FlowPay prototype. Stages 1–9 provide authentication, installations, telemetry/status, versioned demo tariffs, mock payments, immutable financial records, sequenced credit delivery, device acknowledgements, supply commands, utility holds, reconciliation, customer summaries, calendar history, persistent in-app notifications, fault detection and scoped incident/technician workflows. The persistent simulator exercises offline consumption and recovery. See [the implementation plan](BACKEND_IMPLEMENTATION_PLAN.md).

## Prerequisites

Python 3.13, [uv](https://docs.astral.sh/uv/), and PostgreSQL 18 command-line tools. All commands below run from this folder in PowerShell. On other platforms, pass the PostgreSQL bin directory to the local database helper or use an existing PostgreSQL server.

## Fresh setup

```powershell
uv sync --locked
uv run python scripts/local_database.py init
uv run python scripts/local_database.py start
uv run python scripts/create_database.py
uv run python backend/manage.py migrate
uv run python backend/manage.py check
uv run python backend/manage.py runserver 127.0.0.1:8000
```

`init` generates an ignored `.env` and isolated `.local/postgres` cluster with random credentials, SCRAM authentication and UTF-8. It refuses to replace existing configuration. Start/stop operate only on this project's cluster, port 55432, loopback. The prototype role owns the isolated development cluster and can create test databases; production must use a separate restricted application role. Do not commit `.env`, `.local`, database files or credentials.

The local helper explicitly enables simulated OTP with `SIMULATED_OTP_ENABLED=True`. If upgrading an existing `.env`, add that setting while keeping `DJANGO_DEBUG=True`, then run `migrate`. Without opt-in, OTP registration/verification/recovery returns 503. Outside local DEBUG, simulation requires the explicit LAN HTTPS prototype mode described below.

Fresh local setup also generates a separate mock payment signing secret. For an existing `.env`, run `uv run python scripts/configure_mock_payments.py`, migrate and restart the API. The command prints no secret. Create an effective demo tariff under an existing administrator before purchasing; instructions are below.

If PostgreSQL is elsewhere, append `--bin 'path/to/postgres/bin'` to the helper commands. If you already have a database, skip the local helper: copy `.env.example` to `.env`, set a random secret and the PostgreSQL connection URL, and create that database/role using your normal administration tool. The test role needs database creation permission. Environment variables override `.env`. Database SSL defaults to required; disable it only for local development. SQLite is rejected.

Later sessions:

```powershell
uv run python scripts/local_database.py start
uv run python backend/manage.py runserver 127.0.0.1:8000
# After stopping the API:
uv run python scripts/local_database.py stop
```

Do not start a second copy if the cluster is already running. HTTP/DEBUG is for local development. Trusted HTTPS, configured allowed hosts/origins and firewall access are needed before device/mobile LAN integration. No real payment credentials are required.

## Available endpoints

| Route | Behavior |
| --- | --- |
| `GET /api/v1/health/` | Public liveness, no database dependency |
| `GET /api/v1/ready/` | Public database connectivity check; 503 when unavailable |
| `GET /api/v1/schema/` | Authenticated OpenAPI schema |
| `GET /api/v1/docs/` | Authenticated Swagger UI |
| `POST /api/v1/auth/register/` | Customer registration, verification challenge |
| `POST /api/v1/auth/otp/request/` | Verification resend or password recovery challenge |
| `POST /api/v1/auth/otp/verify/` | Single-use phone verification |
| `POST /api/v1/auth/password/reset/` | Password recovery and all-session revocation |
| `POST /api/v1/auth/login/` | Phone/password sign-in |
| `POST /api/v1/auth/refresh/` | One-time refresh rotation |
| `POST /api/v1/auth/logout/` | Revoke the current session immediately |
| `GET, PATCH /api/v1/auth/me/` | Read own profile; update display name |
| `/admin/` | Administrator-only account/staff management |
| `POST /api/v1/devices/provision/` | Administrator provisioning; one-time device credential and claim code/QR payload |
| `POST /api/v1/devices/claim/` | Customer's pending installation claim |
| `GET /api/v1/claims/`, `GET /api/v1/claims/{id}/` | Scoped claims/history; filter pending queue by status |
| `POST /api/v1/claims/{id}/decision/` | Administrator/operator approval or rejection |
| `GET /api/v1/meters/`, `GET /api/v1/meters/{meter_id}/` | Registry for staff; current assigned meters for customers |
| `GET /api/v1/installations/`, `GET /api/v1/installations/{id}/` | Authorized current/historical installation snapshots |
| `GET /api/v1/fleet/map/` | Administrator/operator installation pins |
| `POST /api/v1/devices/{meter_id}/lifecycle/` | Suspend/reactivate; administrator retirement; reassignment pending reconciliation |
| `POST /api/v1/devices/{meter_id}/claim-code/` | Administrator replaces an available claim code |
| `POST /api/v1/devices/{meter_id}/credential/rotate/` | Administrator rotates the device secret |
| `GET /api/v1/meters/{meter_id}/events/` | Staff-only device audit history |
| `POST /api/v1/device/telemetry/` | Device-credential-only telemetry ingestion |
| `GET /api/v1/device/commands/` | Repeat unacknowledged grants/commands; supply and reporting policy |
| `GET /api/v1/meters/{meter_id}/telemetry/` | Authorized installation telemetry history |
| `GET /api/v1/meters/{meter_id}/telemetry-issues/` | Staff-only reconciliation evidence |
| `GET /api/v1/meters/{meter_id}/connection-events/` | Staff-only offline/recovered history |
| `GET, POST /api/v1/tariffs/` | Read versions; administrator creates an immutable rate |
| `GET /api/v1/tariffs/current/` | Current effective demo rate |
| `POST /api/v1/payments/preview/` | Owned active meter purchase preview |
| `POST /api/v1/payments/mock/` | Frozen purchase with customer-scoped UUID idempotency key |
| `POST /api/v1/payments/webhook/` | Separate provider HMAC authentication; atomic capture/grant processing |
| `GET /api/v1/payments/`, `GET /api/v1/payments/{id}/` | Scoped purchase history/details |
| `GET /api/v1/payments/{id}/checkout/`, `/receipt/` | Authenticated frozen details/capture receipt |
| `GET /api/v1/meters/{meter_id}/credit/` | Pending grants separate from unverified device-reported credit |
| `GET /api/v1/billing/ledger/`, `/callbacks/`, `/anomalies/`, `/exceptions/` | Staff-only financial audit/review lists |

See the [authentication contract](docs/api/authentication-v1.md) for payloads and example flows. A customer must verify before signing in. Tokens are sent as `Authorization: Bearer <access>`. Refresh rotates without extending the 24-hour session; logout and password recovery revoke access immediately. The readiness endpoint checks connectivity, not migration completeness. Every response has an `X-Request-ID`; errors have `error.code`, `error.message`, `error.details`, and `request_id`. Pagination defaults to 25, capped at 100. Timestamps are UTC.

Display a local simulated code and bootstrap an administrator:

```powershell
uv run python backend/manage.py show_otp <challenge_id>
uv run python backend/manage.py createsuperuser --phone +250781234560
```

The first command deliberately displays a test code to the local operator; no API exposes codes. The second prompts for a password. Sign into `/admin/` to create staff and manage account access. Signed-in administrators can then browse `/api/v1/docs/`; documentation also accepts Bearer authentication. Ordinary application endpoints do not accept the administration cookie.

For registration, follow [the devices/claims contract](docs/api/devices-v1.md): provision → customer submits code and consented pin → staff approves → customer sees the meter and staff sees its map pin. Then use the [telemetry and simulator guide](docs/api/telemetry-v1.md). Device credentials are separate from user JWTs. Contact determines online/offline status; measurement freshness is tracked independently. Approval and reported credit cannot authorize supply. As planned, installing telemetry has disabled provisional manual handover until authoritative reconciliation is implemented. Prior owners retain their own installation snapshots.

## Local device demonstration

Keep the API running, then start status maintenance in another terminal:

```powershell
uv run python backend/manage.py mark_offline_devices --watch --interval 5
```

For a provisioned meter and a new simulator state file:

```powershell
$env:CASHWATER_DEVICE_CREDENTIAL = Read-Host 'Device credential' -MaskInput
uv run python backend/simulators/device.py --meter-id CW-0001 --state .local/sim-CW-0001.json --base-url http://127.0.0.1:8000/api/v1/ --allow-http-loopback --steps 3 --interval 5
```

The default is zero-credit, zero-flow health reporting. Follow the telemetry guide for diagnostic seeded consumption, offline buffering, reboot/replay and out-of-order scenarios. Reuse the same state file; do not reset counters to fix errors. Status becomes offline after 20 seconds without contact by default. API reads compute status even without maintenance; the maintenance process persists transition events. Heartbeat/polling does not refresh old measurements. Real firmware and physical safety checks remain separate acceptance work.

## Local mock payment demonstration

After creating an administrator and approving a customer's meter:

```powershell
uv run python backend/manage.py create_demo_tariff --admin-phone +250781234560 --price 100
```

As the customer, request a preview and create a 500 RWF purchase with a UUID `Idempotency-Key` and the preview's tariff version. See the [implemented payment contract](docs/api/payments-v1.md) for exact bodies. In a separate terminal, use the returned provider reference:

```powershell
$env:MOCK_PAYMENT_SECRET = Read-Host 'Mock provider signing secret' -MaskInput
uv run python backend/simulators/payments.py --provider-ref <provider_ref> --amount-rwf 500 --status successful --event-file .local/payment-success-1.json --base-url http://127.0.0.1:8000/api/v1/ --allow-http-loopback --repeat 3
```

Use the separate secret stored in the ignored local `.env`, not a user/device credential. Repeats and process restarts with the same event file must create exactly one 5,000 mL grant and one ledger receipt. Different outcome events require different files. No real money/PIN is involved. Checkout is a protected JSON details route for the frontend; only signed provider callbacks confirm capture. Grants remain pending until validated device acknowledgement. Applied credit can restore eligible supply; payment cannot clear utility holds or local safety locks.

Run `uv run python backend/manage.py expire_payments` periodically to persist expired pending purchases. Reads and callbacks enforce the deadline independently. Ledger rows, tariff versions and purchase quotes are protected against ordinary SQL mutation. Success on an ineligible installation and late captures are held for review without granting the wrong meter.

## Verification

```powershell
uv run ruff check .
uv run ruff format --check .
uv run python backend/manage.py check
uv run python backend/manage.py makemigrations --check --dry-run
uv run python backend/manage.py migrate --check
uv run python backend/manage.py spectacular --validate --fail-on-warn --file schema.yaml
uv run python backend/manage.py test tests --noinput
```

Tests use a real PostgreSQL test database; they do not modify the application database. CI provisions PostgreSQL and runs these checks. No CI run is claimed until the repository is pushed and Actions runs.

Tests include PostgreSQL concurrency checks for registration, refresh, OTPs, claims, approval and telemetry. Simulator tests cover corrupt state, lost acknowledgements, local credit cutoff, bounded queues and reboot recovery. Test-only fast password hashing keeps the suite quick; live HTTP/CLI verification uses the normal configured hasher. Run `cleanup_auth` and `flushexpiredtokens` periodically for expired authentication metadata. Telemetry retention/purging is deferred to Stage 10.

For live probes while the API is running:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/v1/health/
Invoke-RestMethod http://127.0.0.1:8000/api/v1/ready/
```

For an outage check, stop only the project cluster: health must stay 200 and ready must return 503 without connection details. Restart the cluster afterwards.

## Contracts and decisions

- [Foundation and authentication decision](docs/decisions/001-foundation.md)
- [Authentication/session decision](docs/decisions/002-authentication.md)
- [Implemented authentication API](docs/api/authentication-v1.md)
- [Implemented devices/claims API](docs/api/devices-v1.md)
- [Implemented telemetry and simulator API](docs/api/telemetry-v1.md)
- [Telemetry ordering/freshness decision](docs/decisions/004-telemetry.md)
- [Implemented mock payments API and provider simulator](docs/api/payments-v1.md)
- [Frozen quotes and exactly-once issuance decision](docs/decisions/005-billing.md)
- [Device and installation decision](docs/decisions/003-devices-and-installations.md)
- [Device/payment contract for firmware handoff](docs/api/device-payment-contract-v1.md)
- [Stage 1 verification evidence](docs/acceptance/stage-1.md)
- [Stage 2 verification evidence](docs/acceptance/stage-2.md)
- [Stage 3 verification evidence](docs/acceptance/stage-3.md)
- [Stage 4 verification evidence](docs/acceptance/stage-4.md)
- [Stage 5 verification evidence](docs/acceptance/stage-5.md)

The implemented grant, command, hold and reconciliation protocol is documented in [control-v1.md](docs/api/control-v1.md). The generated OpenAPI schema reflects implemented endpoints. Share the device credential format and telemetry/grant contract with the firmware developer before physical integration.

## Stage 6 control and recovery

See [the control API](docs/api/control-v1.md) and [verification record](docs/acceptance/stage-6.md). New routes: device-only `POST /api/v1/device/ack/`, utility `GET/POST /api/v1/meters/{meter_id}/control/`, and utility read/administrator write `GET/POST /api/v1/meters/{meter_id}/reconciliation/`. Run migrations before restarting the API. The normal simulator now polls and applies paid grants; omit diagnostic `--initial-credit-ml` for that flow. Physical relay/cutoff validation remains a firmware/hardware acceptance step.

## Stage 7 customer summaries and notifications

See [the customer API contract](docs/api/customer-v1.md), [ADR 007](docs/decisions/007-customer-observations-and-alerts.md) and [verification record](docs/acceptance/stage-7.md).

- `GET /api/v1/meters/{meter_id}/summary/`: balances with source/timestamps, pending credit, measured daily use, flow, supply/freshness and restrictions.
- `GET /api/v1/meters/{meter_id}/usage/`: own current or historical installation usage; `period=day|week|month`, optional `date`, `timezone`, `installation_id`.
- `GET /api/v1/payments/`: optional calendar period/date/timezone filters alongside existing scoped history.
- `GET /api/v1/notifications/`, `GET /api/v1/notifications/unread-count/`, `POST /api/v1/notifications/{id}/read/`: owned persistent alerts and idempotent read receipts.
- `GET /api/v1/customer/privacy/`; existing `GET/PATCH /api/v1/auth/me/`: own profile/privacy information.

An acknowledged 5-L top-up warns once at 0.5 L and once at zero; adding 5 L with 1 L left resets the baseline to 6 L and the warning threshold to 0.6 L. Offline/safety notices do not imply physical pump feedback. History marks missing coverage instead of estimating it. Full incident operations remain Stage 8.

After migrations, normal ACK/telemetry processing creates alerts transactionally. Run the existing worker alongside the API for timely offline notices, and replay persisted sources once after an upgrade:

```powershell
uv run python backend/manage.py mark_offline_devices --watch --interval 5
# In another terminal, once after upgrade/startup:
uv run python backend/manage.py process_notifications
```

The Stage 7 verification passed 205 PostgreSQL tests (31 new), migrations/drift checks, warning-free schema generation, lint/format checks and the signed-provider/device-simulator HTTP flow. Summary polling guidance is 5 seconds; notification polling is 15 seconds while active, with normal backoff.

## Stage 8 faults and technician work

See [the incident API contract](docs/api/incidents-v1.md), [ADR 008](docs/decisions/008-faults-and-technician-work.md) and [verification record](docs/acceptance/stage-8.md).

- Scoped `GET /api/v1/incidents/` and incident detail/history support customers, utility staff and assigned technicians.
- `POST /api/v1/incidents/reports/` accepts an owned-installation report and optional private PNG/JPEG photo.
- `POST /api/v1/incidents/{id}/actions/` controls triage, assignment, acceptance/start/completion, verification, resolution/closure, dismissal and reopening decisions.
- Technician work evidence/photos use `POST /api/v1/incidents/{id}/evidence/add/`. Completion requires proof from the current assignment round.
- Immutable detection policy versions use utility read/administrator create `GET/POST /api/v1/incidents/rules/`.

After upgrading dependencies and the database, run the fault worker alongside the API:

```powershell
uv sync --locked
uv run python backend/manage.py migrate
uv run python backend/manage.py detect_faults --watch --interval 5
```

This worker includes offline maintenance; one fault worker is sufficient. Existing offline/notification replay commands remain compatible and deduplicate through the shared source hooks. Rules have documented prototype thresholds and require recorded calibration before pulse-consistency checks are enabled. Suspected leaks never issue automatic supply commands. Incident resolution cannot clear safety locks or utility holds.

Photos are decoded, verified and re-encoded with metadata removed, bounded to 2 MiB and 4096 pixels per side/12 million pixels, and served only through authorized private endpoints. Pillow is included in the locked dependencies. Active incidents and pending reopening requests must be settled before meter handover. Reassignment/retirement remove technician access; original customers retain their incident history.

## Stage 9 portal, configuration and audit

See [portal API](docs/api/portal-v1.md), [ADR 009](docs/decisions/009-portal-scope-and-audit.md)
and [verification record](docs/acceptance/stage-9.md). The shared backend now provides
branch-scoped fleet metrics, registry/map/detail queries, exception queues, assigned
worklists, safe bounded CSV reports and append-only business audit history.

Administrators manage branches/staff and publish acknowledged device setting versions.
Operators stay within their branch across existing and new APIs. The seeded branch is
`prototype`; meter branches are fixed at provisioning. Staff role/branch changes revoke
existing sessions. Historical tariffs remain frozen on each payment.

Run `uv sync --locked` and `uv run python backend/manage.py migrate` before restarting.
Use `/api/v1/portal/` routes with the existing JWT login. Simulator 0.3.0 applies and persists
configuration receipts alongside credit/command recovery. Keep the Stage 8 fault worker
running. Physical firmware/cutoff/coast-down acceptance remains Stage 10.

## Stage 10 backend integration preparation

See [deployment and recovery](docs/operations/pc-deployment.md),
[client handoff](docs/operations/client-handoff.md),
[acceptance status](docs/acceptance/stage-10.md) and
[mandatory requirement evidence](docs/acceptance/requirements-matrix.md).

Stage 10 adds Waitress/Caddy LAN HTTPS configuration with exact browser origins,
30-day raw telemetry retention preserving usage/accounting receipts, backup/restore,
explicit demo-only reset/seed tooling and a unified maintenance worker. It also closes
SRS gaps in low-credit policy versioning and fleet filters/totals.

```powershell
uv sync --locked
uv run python backend/manage.py migrate
uv run python backend/manage.py maintain_backend --watch --interval 5
# Isolated backend HTTP rehearsal (stop other jobs first):
uv run python scripts/verify_release.py
```

The ESP, mobile app and portal were unavailable, so actual client integration, trusted
LAN TLS and physical calibration/cutoff/power-off acceptance remain pending. Simulator
results do not close those release gates. The linked runbook provides the exact next steps.

## Public FlowPay showcase

The public landing page lives in [frontend](frontend/README.md). It runs independently
of the API/database and uses local image/font assets. From `frontend`, run `npm run dev`
and open the printed localhost URL. `npm test` checks desktop/mobile layouts and the
local-only product demo with installed Chrome. Authenticated dashboards remain separate.

## Local frontend

The vanilla FlowPay frontend now uses the real Django API by default. See [the Task 1 local runbook](implementation/demo-runbook.md) for Windows startup/check/stop commands, isolated acceptance checks and known simulator limitations. GitHub is an optional private source backup; no local command requires Git or GitHub.
