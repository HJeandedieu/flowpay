# FlowPay — Task 1 Windows local runbook

This uses the existing vanilla frontend, Django API and PostgreSQL. Git/GitHub and remote deployment are not required. The optional private source backup is separate from runtime. Never use real payment funds, a real Mobile Money PIN or physical pump commands for these software checks.

## Existing local installation

Open PowerShell in `C:\Users\HP\Documents\FlowPay`. The project's `.venv`, frontend `node_modules`, local PostgreSQL cluster and private `.env` already exist. Do not run initialization/reset helpers over them. Keep the existing database and secret values. The commands below deliberately use local executables rather than requiring uv or Git.

If an executable is missing on a new PC, use the existing locked setup documentation to install Python 3.13, Node/npm, PostgreSQL tools, then `uv sync --locked` and `npm --prefix frontend ci`. Do not commit `.env`, passwords, database files or private runtime folders.

## 1. API terminal

```powershell
Set-Location 'C:\Users\HP\Documents\FlowPay'
$env:DJANGO_DEBUG = 'True'
$env:LAN_HTTPS_MODE = 'False'
$env:SIMULATED_OTP_ENABLED = 'True'
$env:MOCK_PAYMENTS_ENABLED = 'True'
.\.venv\Scripts\python.exe scripts/local_database.py start
.\.venv\Scripts\python.exe backend/manage.py check
.\.venv\Scripts\python.exe backend/manage.py migrate --check
.\.venv\Scripts\python.exe backend/manage.py runserver 127.0.0.1:8000 --noreload
```

`migrate --check` only verifies whether migrations are pending. It does not migrate/reset the existing database. If it reports pending migrations, stop and review them separately; Task 1 did not change migrations. Mock payment mode requires the existing separate sufficiently strong `MOCK_PAYMENT_SECRET`; keep it private and do not replace it with an example. Existing `.env` supplies the database/Django secrets.

Check health in another terminal:

```powershell
(Invoke-WebRequest 'http://127.0.0.1:8000/api/v1/health/' -UseBasicParsing).StatusCode
```

Expected HTTP 200. Do not start a second API process if port 8000 is already in use. Identify the existing service or choose an unused loopback port and set the frontend target accordingly.

## 2. Maintenance terminal

For offline notifications/fault maintenance, start one existing worker:

```powershell
Set-Location 'C:\Users\HP\Documents\FlowPay'
$env:DJANGO_DEBUG = 'True'
$env:LAN_HTTPS_MODE = 'False'
$env:SIMULATED_OTP_ENABLED = 'True'
$env:MOCK_PAYMENTS_ENABLED = 'True'
.\.venv\Scripts\python.exe backend/manage.py maintain_backend --watch --interval 5
```

Do not start duplicates. Some read-time freshness fields work without this worker, but persisted notifications/maintenance need it. No scheduled task or OS service is installed by Task 1.

## 3. Frontend terminal

```powershell
Set-Location 'C:\Users\HP\Documents\FlowPay'
$env:PORT = '5173'
$env:FLOWPAY_API_URL = 'http://127.0.0.1:8000/api/v1/'
Remove-Item Env:\FLOWPAY_ENABLE_FIXTURES -ErrorAction SilentlyContinue
node frontend/server.mjs
```

Open `http://127.0.0.1:5173/` for the public landing page or `http://127.0.0.1:5173/app.html#/signin` for the operational application. The frontend's `/api/v1/` proxy forwards to the configured API; no backend CORS edit is needed for this normal same-origin local launch. Backend absolute pagination and private attachment links are mapped back through that proxy. Backend administration links open the actual API host's `/admin/`.

Set `$env:PORT = '0'` if Windows reserves 5173; use the printed available URL. If the backend is on another existing port, set FLOWPAY_API_URL before starting Node. The target must end in `/api/v1/`, contain no URL credentials and use loopback HTTP or trusted HTTPS. Server configuration is public; never put tokens/secrets in it.

Old unscoped/fixture sessions are intentionally signed out. A valid saved live API preference is preserved. To return from an old direct API override to the local proxy, open Connection settings and set the API URL to the current frontend origin followed by `/api/v1/`, then sign in again. API changes clear sessions and selected-meter state. There is no fallback to browser fixtures.

If the API is down, the page reports that the local API is unavailable. Start/check Django or the upstream setting and use Retry. It does not manufacture operational balances, accounts or payment success.

## 4. Roles and backend test payment

Use local verified test accounts only. Registration obtains a backend simulated challenge; no SMS is sent. Obtain an eligible code locally with the existing command (never publish its output):

```powershell
.\.venv\Scripts\python.exe backend/manage.py show_otp '<challenge UUID shown on the verification screen>'
```

Administrator provisioning and approval bind the installation; customers retain claim, purchase and history access. Operators see their permitted fleet/incidents. Technicians' header and navigation lead to assigned jobs. Staff Account has no customer meter-claim link. Backend object authorization remains authoritative.

The customer purchase preview comes from the real tariff endpoint; confirmation creates a pending test payment. A separate existing mock-provider simulator must authenticate the callback. For a supervised isolated run, its existing CLI is:

```powershell
.\.venv\Scripts\python.exe backend/simulators/payments.py --help
.\.venv\Scripts\python.exe backend/simulators/device.py --help
```

Follow those actual CLI options and the existing [payment contract](../docs/api/payments-v1.md) / [control contract](../docs/api/control-v1.md). The provider reads the separate secret from the local process environment; never put it in a frontend form, URL, screenshot or command line. Do not invent a client-side callback button. Payment success and credit pending remain separate until a device acknowledgement; a purchase never overrides holds or safety locks.

The Windows simulator atomic state-file save error from the audit remains unresolved. Do not edit or bypass persistence, delete a valid state file, replay consumption, acknowledge non-durable state or disable security tools as a workaround. Task 1 tests recorded a successful isolated baseline; that does not clear the earlier intermittent failure.

## 5. Reproduce Task 1 acceptance without touching the ordinary database

```powershell
Set-Location 'C:\Users\HP\Documents\FlowPay'
.\.venv\Scripts\python.exe scripts/verify_frontend_task1.py
npm --prefix frontend test
```

The first command initializes a fresh separate loopback PostgreSQL cluster under ignored `.local/task1-runtime-*`, synthetic accounts and its own API/frontend. It tests normal defaults without an API override in the browser, registration/OTP/claim/approval, pending/success/failed test payments and duplicate protection, absolute pagination/private attachments, role links and API denials, real test-API stop/restart, live preferences/session separation, explicit isolated fixtures and FlowPay branding. It stops only its own services. It does not reset/migrate the main database or use Git. Results and 1366x768 / 390x844 screenshots are under implementation/. No native or physical hardware acceptance is implied.

The existing `npm test` checks landing behavior and explicitly enabled browser fixtures; it is additional coverage, not real-API proof. The Task 1 Python driver requires installed PostgreSQL executables at `C:/Program Files/PostgreSQL/18/bin`, or set FLOWPAY_POSTGRES_BIN to the actual bin directory. Installed Google Chrome is used by Playwright.

For an explicit fixture-only UI check, start a separate frontend with FLOWPAY_ENABLE_FIXTURES=1, then select Isolated local fixtures in Connection settings. API mode remains the default even on that server. Fixture shortcuts are hidden in normal mode, and fixture sessions cannot authenticate to Django.

## 6. Stop only services you started

Press Ctrl+C in your own frontend, worker and API terminals. Do not kill all Node/Python/PostgreSQL processes or stop shared services. Only if you started the project PostgreSQL helper and confirmed no other app uses that project cluster:

```powershell
.\.venv\Scripts\python.exe scripts/local_database.py stop
```

Do not delete the project database or simulator state. Audit/task test processes cleanly stop their own temporary services; runtime folders contain private state/logs and are not shareable evidence.

## Phone access and HTTPS

These defaults deliberately bind to loopback for this PC. A phone's localhost points to the phone, not the PC. Existing secure LAN deployment and trusted client certificates are documented in [PC deployment](../docs/operations/pc-deployment.md). Serving the frontend to a phone requires an approved trusted-HTTPS frontend origin as well; the current loopback preview is not that service. Never bind an unauthenticated dev proxy publicly or bypass a certificate warning. A Node HTTPS upstream using an internal CA also needs the legitimate CA trust chain (not disabled TLS verification). LAN/native/hardware behavior was not tested in Task 1.

## Restore source checkpoint

The private optional GitHub baseline is commit `53364ee5d9e7f71b7e51462df7c1cf814d423ca8`. Obtain a separate source copy of that commit if rollback is reviewed; do not reset or overwrite this workspace or its database blindly. Runtime operation and isolated acceptance do not depend on the repository or remote backup.
