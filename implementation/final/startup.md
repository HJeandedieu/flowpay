# Windows startup

Project: `C:\Users\HP\Documents\FlowPay`. The existing private `.env`, database and secrets are retained. No GitHub, deployment or build step is required. At handoff the ordinary frontend is on **2826**, Django on **8000**, and `/api/v1/health/` returns HTTP 200 through the frontend.

Do not duplicate an already running service. In PowerShell from the project root:

```powershell
$env:DJANGO_DEBUG = 'True'
$env:LAN_HTTPS_MODE = 'False'
$env:SIMULATED_OTP_ENABLED = 'True'
$env:MOCK_PAYMENTS_ENABLED = 'True'
.\.venv\Scripts\python.exe scripts/local_database.py start
.\.venv\Scripts\python.exe backend/manage.py check
.\.venv\Scripts\python.exe backend/manage.py migrate --check
.\.venv\Scripts\python.exe backend/manage.py runserver 127.0.0.1:8000 --noreload
```

Migration verification does not apply changes. Stop and review any pending migration rather than resetting existing data. Keep the existing mock-provider secret private.

Frontend, second terminal:

```powershell
$env:PORT = '2826'
$env:FLOWPAY_API_URL = 'http://127.0.0.1:8000/api/v1/'
Remove-Item Env:\FLOWPAY_ENABLE_FIXTURES -ErrorAction SilentlyContinue
node frontend/server.mjs
```

Landing: http://127.0.0.1:2826/ . Application: http://127.0.0.1:2826/app.html#/signin . Hard-refresh after an update. Use existing local accounts, not ephemeral acceptance credentials. If a port is occupied by an unrelated process, choose a free port and set the API target accordingly.

For persisted offline/fault notifications, run one maintenance worker in another terminal with the same Django environment:

```powershell
.\.venv\Scripts\python.exe backend/manage.py maintain_backend --watch --interval 5
```

The sprint did not start a new ordinary-data maintenance worker or reset the main database. Read-time freshness works without it; persisted notifications need maintenance. Stop only your terminal processes with Ctrl+C. Isolated acceptance services stop themselves.

## Verification commands

```powershell
$env:FLOWPAY_TEST_OUTPUT = "$PWD/implementation/final/task1-repeat"
Remove-Item Env:\FLOWPAY_BROWSER_TEST -ErrorAction SilentlyContinue
.\.venv\Scripts\python.exe scripts/verify_frontend_task1.py
$env:FLOWPAY_TASK2_OUTPUT = "$PWD/implementation/final/task2-repeat"
.\.venv\Scripts\python.exe scripts/verify_frontend_task2.py
$env:FLOWPAY_TASK3_OUTPUT = "$PWD/implementation/final/task3-repeat"
.\.venv\Scripts\python.exe scripts/verify_frontend_task3.py
node frontend/tests/purchase-storage.cjs
node frontend/tests/verify.cjs
.\.venv\Scripts\python.exe scripts/verify_frontend_final.py
```

The two supplemental checks use `FLOWPAY_BROWSER_TEST='frontend/tests/task3-supplement.cjs'` with `scripts/verify_frontend_task1.py` and a fresh output directory; remove the override afterwards. All API acceptance scripts use fresh isolated PostgreSQL clusters. The final script also runs the existing targeted simulator regression in that isolated cluster. Storage checks use synthetic browser identities and send zero payment requests.
