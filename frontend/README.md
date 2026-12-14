# FlowPay frontend

Public showcase and a separate vanilla HTML/CSS/JavaScript operational workspace. Existing libraries and self-hosted Inter are retained.

## Run locally

From the repository root, start the existing Django API on loopback port 8000 as described in [the Windows runbook](../implementation/demo-runbook.md). In another PowerShell terminal:

```powershell
cd frontend
npm run dev
```

Open the printed URL (default `http://127.0.0.1:5173/`). `/` is the public page; `/app.html#/signin` opens the application. The Node server forwards `/api/v1/` to Django, avoiding browser CORS changes for the normal local setup. Override the upstream with `$env:FLOWPAY_API_URL = 'http://127.0.0.1:8000/api/v1/'` before starting Node if needed. Use `$env:PORT = '0'` for an available frontend port. No credentials belong in public configuration.

The server binds only to loopback, restricts static files and validates its configured API target. The optional Python static server is for the public showcase only; it does not provide the operational API proxy. Phone/LAN access requires the existing trusted HTTPS deployment; phone localhost is not this PC.

## Real API and fixture boundaries

Normal operation uses Django. Backend-supported mock payments and simulated OTP remain clearly labelled test capabilities; no real Mobile Money PIN is requested. A failed API request shows a retry/configuration error and never substitutes local fixture balances.

Legacy `CASHWATER_CONFIG`, `cw-*` browser keys, CW device IDs and API routes remain compatible. Existing valid live API preferences are retained; old unscoped or fixture sessions require a fresh sign-in. Sessions are bound to the configured API URL or isolated fixture environment.

Browser fixtures are test-only and require both an explicit server flag and explicit selection:

```powershell
$env:FLOWPAY_ENABLE_FIXTURES = '1'
npm run dev
```

Then use Connection settings to choose **Isolated local fixtures**. The default remains API mode. Fixture sign-in shortcuts are absent from normal operation, and fixture sessions cannot authenticate to Django. Remove the flag before normal use.

## Verify

```powershell
npm test
npm run test:task1
```

`npm test` checks the public landing and explicitly isolated browser fixtures. `test:task1` launches a fresh separate PostgreSQL cluster and actual API, then runs Chrome acceptance checks against default API mode. It stops only its own services and leaves the normal database untouched. Existing PostgreSQL tools and project Python environment are required; set `FLOWPAY_POSTGRES_BIN` if the tools are elsewhere. No Git/GitHub or dependency installation is required once the existing environment is installed.

Task 1 results and real screenshots are in `implementation/`. Temporary services/secrets are under ignored `.local/task1-runtime-*` and must never be shared. Backend simulator Windows persistence remains a separate unresolved issue; this task does not modify it.

Image/font provenance: [assets/README.md](assets/README.md). Vendored qrcode-generator retains its MIT license. See [Task 1 summary](../implementation/summary.md) for exact scope and remaining blockers.
