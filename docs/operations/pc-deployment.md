# PC startup, LAN integration and recovery

This is a supervised school prototype with mock payments and locally simulated OTPs.
The backend is prepared for LAN integration. Actual ESP/mobile/portal clients and a
trusted certificate are still required for end-to-end acceptance.

## Local development

From the repository root in PowerShell:

```powershell
uv sync --locked
uv run python scripts/local_database.py start
uv run python backend/manage.py migrate
uv run python backend/manage.py check
uv run python backend/manage.py runserver 127.0.0.1:8000
# Second terminal, instead of the earlier separate fault/offline workers:
uv run python backend/manage.py maintain_backend --watch --interval 5
```

Maintenance scans faults/offline state every five seconds and replays notifications plus
30-day retention at startup and every 24 hours. It retries temporary database failures.
Run one maintenance process. Leave this terminal running; starting it once without
`--watch` performs one maintenance cycle. No operating-system scheduled task is installed.

## Trusted HTTPS on a private LAN

Reserve the PC's LAN address in the router and choose a stable hostname/IP reachable from
all three clients. `localhost` on a phone or ESP points to that device, not this PC.
Only PostgreSQL and Waitress stay on loopback. Configure `.env` with explicit values:

```dotenv
DJANGO_DEBUG=False
LAN_HTTPS_MODE=True
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1,192.168.1.50
CLIENT_ORIGINS=https://192.168.1.51:3000
SIMULATED_OTP_ENABLED=True
MOCK_PAYMENTS_ENABLED=True
```

The addresses above are examples; use the actual PC/portal addresses. Preserve the random
Django/provider secrets and DATABASE_URL from local setup. LAN mode requires a strong
Django secret, explicit hosts and HTTPS browser origins; it rejects DEBUG=True. Mock OTP
and payments remain prototype-only features, not an SMS or real payment adapter.

Install Caddy from its official distribution, then use two terminals:

```powershell
uv run python backend/manage.py collectstatic --noinput
uv run python scripts/serve_api.py
# Proxy terminal:
$env:CASHWATER_LAN_HOST = '192.168.1.50'
$env:CASHWATER_STATIC_ROOT = (Join-Path (Get-Location) 'staticfiles').Replace('\', '/')
caddy validate --config deploy/Caddyfile --adapter caddyfile
caddy run --config deploy/Caddyfile --adapter caddyfile
```

The API listener defaults to `127.0.0.1:8000`; Caddy serves HTTPS at port 8443 and overwrites
`X-Forwarded-Proto`. Never expose the WSGI listener directly. Django trusts that header
only in this explicit deployment mode; this requires the loopback proxy boundary.
See [Django's proxy setting](https://docs.djangoproject.com/en/5.2/ref/settings/#secure-proxy-ssl-header).

If Windows reserves port 8000, choose another free loopback port with `serve_api.py --port
<port>` and set `$env:CASHWATER_API_PORT` to the same value in Caddy's terminal. Keep the
listener on loopback. The Caddy config disables automatic port-80 redirects, leaving only
the explicit HTTPS listener; see [Caddy's options](https://caddyserver.com/docs/caddyfile/options#auto-https).

Caddy uses its internal CA and does not automatically install trust. Locate its root
certificate using Caddy's data directory and install the public root on each browser,
mobile application trust configuration and ESP trust store. Never copy the CA private
key to clients. Validate certificate name, expiry and device clock; do not disable
certificate verification. Caddy documents [local certificate trust](https://caddyserver.com/docs/automatic-https#local-https).
Some mobile frameworks require a development network-security configuration for local
CAs; that change belongs in the client repository and must be tested there.

On Windows, inspect existing firewall rules first. If needed, an administrator can add a
private-network-only rule for this prototype listener:

```powershell
New-NetFirewallRule -DisplayName 'CashWater demo HTTPS' -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8443 -Profile Private -RemoteAddress LocalSubnet
```

No firewall or certificate trust settings have been changed automatically. Do not open
55432 or 8000 to the LAN. Keep the PC awake during supervised trials.

Clients use `https://<PC-host>:8443/api/v1/`. Browser origins are exact allowlisted origins,
without path/trailing slash; wildcard CORS and credential cookies are disabled. Native
mobile/ESP clients do not need CORS. Application requests use Bearer JWTs, ESP requests
use Device credentials, and provider callbacks use their separate HMAC signature. The
proxy serves only collected static assets; private incident photos stay authorized API
responses, never a public media directory. Photo bytes are stored in PostgreSQL.

## Backups and restore rehearsal

Back up while PostgreSQL is running; pg_dump provides a consistent database snapshot.
The dump contains customers, audit, payments and private photo bytes, so protect its
directory and keep a second protected copy. Store `.env` and Caddy CA keys separately in
protected storage; they are deliberately excluded from database dumps.

```powershell
uv run python scripts/database_backup.py backup
# Choose an unused target; never restore over the working database:
uv run python scripts/database_backup.py restore-demo --file .local/backups/<backup>.dump --database cashwater_demo_restore --confirm cashwater_demo_restore
```

The script writes a SHA-256 manifest and verifies it before creating a restore target.
It refuses existing restore targets, current DATABASE_URL targets and names outside
`cashwater_demo_<name>`. It never terminates connections. Set DATABASE_URL for a restored
database in a separate shell, run `manage.py check`, inspect counts/photos and exercise
authentication before deciding to use it. Do not change the working `.env` during rehearsal.
Use `--bin` if PostgreSQL utilities are outside their default Windows installation path.

## Isolated seed/reset

Never reset `cashwater` or a real data database. With DATABASE_URL still pointing to the
normal database, explicitly create/reset only an unused demo target:

```powershell
uv run python scripts/database_backup.py reset-demo --database cashwater_demo_school --confirm cashwater_demo_school
```

This operation deletes only that named demo database if it exists, refuses any connected
target and creates an empty replacement. It requires the exact repeated name. Back up
needed demo evidence first. Set a separate shell's DATABASE_URL to this database using
the same host/role/password, keep DEBUG=True and LAN_HTTPS_MODE=False during seeding:

```powershell
uv run python backend/manage.py migrate
$env:DEMO_PASSWORD = '<strong local demo password>'
uv run python backend/manage.py seed_demo
Remove-Item Env:DEMO_PASSWORD
```

Seeding refuses non-demo databases or existing accounts/tariffs. It creates verified
administrator/operator/customer/technician roles at +250781234560 through +250781234563
and a 100 RWF/L tariff. Passwords are never printed. Provision/claim/approve a meter
through the API; save the one-time credential only in ignored local simulator state.
Switch the shell to the documented LAN configuration when ready for clients.

## Retention and shutdown

```powershell
uv run python backend/manage.py retain_telemetry          # dry run
uv run python backend/manage.py retain_telemetry --apply  # raw rows received over 30 days ago
```

Each batch archives immutable compact accounting observations before deleting raw rows in
one device-locked transaction. Usage in any supported timezone remains exact, including
original incompleteness flags. Historical event hashes and cumulative counters continue
to reject conflicting replays and late rollback. Snapshots, boot identities, incidents,
photos, notifications, reconciliation evidence, grants, payment/ledger and audit remain.
Compact accounting history is retained for the school project; this is raw payload
retention, not deletion of all historical accounting data. Repeated runs are idempotent.

For shutdown: stop physical pumping safely, stop Caddy/API and maintenance with Ctrl+C,
save/stop the simulator, take a backup if needed, then run
`uv run python scripts/local_database.py stop`. Use the helper's fast PostgreSQL shutdown;
do not delete cluster files. On restart, apply migrations before API/maintenance. Readiness
checks connectivity; the Waitress startup also refuses unapplied migrations.

## Repeatable backend rehearsal

```powershell
uv run python scripts/verify_release.py
uv run python backend/manage.py test tests
```

The release script starts the project cluster, creates a uniquely named temporary
database, runs Waitress on loopback, uses signed callbacks and the persistent simulator,
records 20 telemetry/API and 20 top-up/API trials, rehearses backup/restore and removes
only its temporary resources. Stop other local API/maintenance jobs first; the script
stops the project cluster afterward. It uses HTTP solely for isolated loopback testing.
Results go to `docs/acceptance/evidence/stage10-simulator.json`; server diagnostics stay
under `.local/`. These are API observations, not rendered client or physical measurements.
Simulator/provider CLI details remain in the telemetry and payment API contracts.
