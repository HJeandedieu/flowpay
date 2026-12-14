# FlowPay mobile team handoff

The current repository is the authoritative progress through Tasks 1–5. The backend is Django REST Framework/PostgreSQL; the completed reference frontend is vanilla HTML/CSS/JavaScript. The React Native application belongs to the mobile team. Preserve the backend contract; use the web customer implementation as a behavioral/design reference, not as a requirement to migrate frameworks.

## What is ready

- Phone/password authentication, simulated OTP/recovery, role/object permissions and customer meter claims/approval.
- Device provisioning/authentication, telemetry/freshness, durable software device simulator, grant delivery/ACKs, supply commands/holds and reconciliation.
- Versioned tariffs, backend-supported test payments, signed mock-provider callbacks and deduplication; payment status and device-applied credit are distinct.
- Customer summary/usage/history/notifications/reports, technician evidence/verification workflow and utility/admin APIs.
- Finished public landing and web customer/utility/technician views, shared self-hosted Inter/tokens/components and safe refresh/payment recovery.

Final sprint evidence: **39/39 existing acceptance checks**, **8/8 presentation/operational checks**, **7/7 landing checks**, and the original targeted simulator regression passed. Selected actual screenshots and concise reports are in `implementation/final/`. These are software/browser proofs, not native or hardware certification. The demo setup added afterwards has an additional successful seven-step API/software rehearsal in a separate named database; final browser review of that new demo was interrupted by this handoff request.

## Start here

1. Read `FlowPay_SRS_v1_0.docx` (mandatory requirements and section 12.2), `api/authentication-v1.md`, `customer-v1.md`, `payments-v1.md`, `incidents-v1.md`, and `operations/client-handoff.md`.
2. Start the existing local environment using the root README and `implementation/final/startup.md`. On a new Windows checkout install the locked Python/Node dependencies and PostgreSQL tools first; `.env`, database files and credentials are intentionally not in Git. Never run initialization/reset over an existing database.
3. Normal API: `http://127.0.0.1:8000/api/v1/`. The web server proxies it; web preview defaults to 5173 or your chosen PORT. Native clients use the configured API directly. Device/phone localhost is not the PC; configure the trusted HTTPS LAN setup in `operations/pc-deployment.md` before external client integration. No TLS bypass or wildcard CORS.
4. Export the live authenticated schema at `/api/v1/schema/` and compare responses with the contract files. No invented endpoints or browser-fixture fallback.

## Separate populated local demo

From the project root after starting the existing local PostgreSQL cluster:

```powershell
.\.venv\Scripts\python.exe scripts/local_database.py start
.\.venv\Scripts\python.exe scripts/local_demo.py setup
.\.venv\Scripts\python.exe scripts/local_demo.py credentials
```

This creates **cashwater_demo_presentation**, a separate restricted database login, fresh keys and simulated accounts. It does not reset the ordinary database. Demo web: **http://127.0.0.1:2830/**; demo API: **http://127.0.0.1:8010/api/v1/**. A visible banner identifies simulated data served by the real API; fixture mode stays disabled. These are loopback PC services, not an already-configured phone/LAN host.

Demo bootstrap phones are `+250781234560` administrator, `+250781234561` operator, `+250781234562` customer and `+250781234563` technician. Passwords are freshly generated per checkout and shown only by `credentials`; do not commit or share the private JSON. Data includes funded/zero/offline meters, pending approval/credit, test-payment histories and assigned work. Account/site names explicitly say SIMULATED.

```powershell
.\.venv\Scripts\python.exe scripts/local_demo.py status
.\.venv\Scripts\python.exe scripts/local_demo.py rehearse
.\.venv\Scripts\python.exe scripts/local_demo.py prepare
.\.venv\Scripts\python.exe scripts/local_demo.py otp --challenge CHALLENGE_UUID
.\.venv\Scripts\python.exe scripts/local_demo.py settle --payment PAYMENT_UUID_OR_REFERENCE
.\.venv\Scripts\python.exe scripts/local_demo.py consume --meter CW-8001 --ml 500
.\.venv\Scripts\python.exe scripts/local_demo.py offline --meter CW-8001 --ml 500
.\.venv\Scripts\python.exe scripts/local_demo.py reboot --meter CW-8001
.\.venv\Scripts\python.exe scripts/local_demo.py start
.\.venv\Scripts\python.exe scripts/local_demo.py stop
```

`rehearse` creates a new simulated account/meter and executes register/verify/claim, approval/pin/zero, quote/payment/provider settlement/grant ACK, consumption/anomaly, technician evidence and utility resolution, cutoff/top-up, offline queue/reboot/recovery. `prepare` provisions a fresh claim for manual UI rehearsal. Existing demo data is retained, not silently reset. The runner uses the unchanged backend simulators and owns one writer per state file; state I/O failures stop it rather than acknowledging memory-only credit. Restart preserves its saved state. Do not point these tools at physical devices or clear saved state to repair a failed purchase/ACK.

Private setup, secrets, process IDs, device state and results are in ignored `.local/presentation-demo/`. If setup was interrupted, inspect its state rather than dropping/recreating any database. The new helper has passed Ruff and its full seven-step real-API rehearsal; the latest fail-closed restart path still needs a dedicated shutdown/restart check.

## Mobile behavior that must match

- Customer login: phone + password; customer self-registration cannot assign a staff role. Roles do not overlap. Preserve server-side authorization; frontend navigation is not security.
- Keep access/refresh credentials in secure native storage; refresh rotates. Clear session/meter state when switching API environments. No credentials in URLs, logs or source.
- Volumes are integer **mL** on the wire, displayed in **L**; amounts are whole **RWF**. Rates are **L/min**. Show times in **Africa/Kigali**, and unknown/missing values distinctly from zero.
- Summary and operational refresh normally use five-second REST polling, unread notifications about fifteen seconds. Use response/configured intervals, pause appropriately, bound retries and avoid overlap/stale overwrites. No WebSocket endpoint is assumed.
- Track payment pending/successful/failed/expired independently from grant issued/pending/applied/exception. Never show paid money as device-applied credit. Never ask for a real Mobile Money PIN.
- For purchase creation persist the original customer/API/meter-scoped UUID Idempotency-Key with the exact meter/amount/tariff payload before sending. Lost/invalid responses and reload must recover that same request; a changed payload cannot reuse the key. Do not silently create a second purchase. Reference: `frontend/workspace/purchases.js` and `tests/task3.cjs`.
- Supply requested, backend-authorized, device-acknowledged and independently observed are different facts. Offline/stale telemetry must not be presented as current flow, and offline does not prove a pump stopped. A top-up cannot clear a safety/utility hold.
- Customer navigation: Overview, Usage, Buy water, Reports, Account; notifications/payment history/claim/details remain secondary. Hide active-meter tabs during onboarding/pending approval where no active meter exists.
- Every data view needs loading, empty, error/retry, success and appropriate freshness/offline states. Preserve dirty inputs and selections through refresh.
- Reuse values in `frontend/tokens.css`, self-hosted Inter, tabular numbers, sentence case, SVG-style icons and accessible 44px controls. Shared design tokens are references, not a new native dependency.

## Known boundaries

- Interactive browser checkout is unavailable: the returned checkout URL is an authenticated JSON detail route. Only the existing signed mock provider settles payments. No signing secret belongs in the mobile app; no fabricated client callbacks.
- A Windows file-sharing lock can cause simulator atomic replacement WinError 5. The controlled failure mechanism was reproduced, but the historical lock owner is UNKNOWN. No simulator persistence correction was made.
- Supplied bench firmware lacks network/TLS, durable credit/counters and grant/command ACK/recovery. Physical calibration, relay behavior, cutoff and safety remain untested. Native integration is also unverified.
- Installation map is honestly labelled a coordinate view without a basemap. Staff creation/listing remains in protected Django administration.

Backend source/contracts are unchanged by the UI/demo work. Discuss any missing contract with the backend owner instead of implementing a client approximation.
