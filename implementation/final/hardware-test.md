# Supervised hardware integration

**Status: ready for unpowered preparation and firmware/API integration; not yet ready for energized prepaid-water acceptance.** No ESP, relay, pump, sensor or real payment was operated by this sprint. The separate React Native developer must use the same API contracts and design tokens; responsive browser screenshots are not native proof.

## Known firmware boundary

The supplied bench sketch controls a relay from Serial, counts pulses, displays OLED readings and attempts local no-flow protection. It does **not** implement Wi-Fi/TLS, device credentials, backend telemetry/polling, durable credit/counters, grant deduplication/ACKs, offline replay or published configuration. No integrated firmware source was found in this checkout. Its `r` command resets counters, which is incompatible with production protocol ordering/accounting. Do not connect that resettable counter as authoritative backend accounting.

The supplied values (450 pulses/L, 8-second dry timeout, 5-second start grace and `RELAY_ACTIVE_LOW=false`) are bench assumptions. The relay comment and configured polarity differ; the supervisor must verify the actual module without energizing the pump. No independent relay/pump feedback exists in that sketch: send `pump_observed:null`, not a copy of the command. Smart quotes in the pasted sketch also need normalizing in the firmware owner's actual source before compilation. This sprint did not edit firmware.

## Server and network preparation

Use [startup.md](startup.md) for PC-only software review. An ESP's localhost is the ESP, not this PC. Non-loopback device integration requires trusted HTTPS, a reachable PC LAN address, a correct device clock and explicit certificate trust. Do not disable certificate verification or expose PostgreSQL/the loopback WSGI listener.

Existing LAN implementation: `docs/operations/pc-deployment.md`, `deploy/Caddyfile`, `scripts/serve_api.py`. Caddy installation/certificate trust and the real ESP network are **not verified**. The following is a manual setup procedure, not a claim it has run:

```powershell
$env:CASHWATER_LAN_HOST = Read-Host 'Actual PC LAN hostname/IP'
$env:DJANGO_DEBUG = 'False'
$env:LAN_HTTPS_MODE = 'True'
$env:DJANGO_ALLOWED_HOSTS = "localhost,127.0.0.1,$env:CASHWATER_LAN_HOST"
# Set CLIENT_ORIGINS to the exact HTTPS browser-client origin(s), if needed.
$env:CASHWATER_API_PORT = '8001'
.\.venv\Scripts\python.exe backend/manage.py collectstatic --noinput
.\.venv\Scripts\python.exe scripts/serve_api.py --port 8001
```

In a separate terminal with the same LAN host/port variables:

```powershell
$env:CASHWATER_STATIC_ROOT = (Join-Path $PWD 'staticfiles').Replace('\','/')
caddy validate --config deploy/Caddyfile --adapter caddyfile
caddy run --config deploy/Caddyfile --adapter caddyfile
```

The device base URL is `https://<actual-PC-host>:8443/api/v1/`. Install only the public local-CA certificate in the ESP/client trust store, validate hostname/expiry, and keep the CA private key on the PC. Node proxying to this HTTPS API needs the same CA trust (for example NODE_EXTRA_CA_CERTS), not disabled TLS. The current HTTP loopback preview remains a PC development setup, not phone/LAN hosting. No firewall or system trust changes were made by this sprint.

## Provision and authenticate

1. Administrator opens Provision device and enters a new unique meter ID/serial, hardware model and reason. This uses `POST /api/v1/devices/provision/`.
2. Keep the returned `device_credential` private on the device. Give the customer only the one-use claim code/QR; it excludes the device credential. Lost credentials require explicit rotation, not reposting provisioning.
3. Customer registers/verifies their phone, claims the meter and consents to its fixed installation pin; operator approves it. Provisioning/claim alone does not activate supply.
4. Firmware sends `Authorization: Device <full returned credential>` on device routes. User JWTs belong only to user/staff routes. Do not put either secret in a URL, screenshot or repository.

## Firmware protocol checklist

Authoritative current files: `docs/api/telemetry-v1.md`, `control-v1.md`, `device-payment-contract-v1.md`, `devices-v1.md` and `portal-v1.md`. Read current schemas rather than older example omissions. Routes have trailing slashes.

- Every healthy interval (normally 5 s), POST `device/telemetry/` and GET `device/commands/`. Poll/contact is the heartbeat; do not invent another endpoint. Verify server acceptance and the portal last-contact/freshness. Offline defaults to more than 20 s without authenticated contact; never-seen remains unknown.
- Telemetry includes device ID, fresh boot UUID, durable increasing boot counter, per-boot sequence, UTC recorded time (or null), cumulative pulses/volume, remaining credit, last applied grant sequence, flow L/min, commanded state, independent observed feedback or null, safety/fault and firmware version. Volumes/counters use integer mL; rates use at most three decimals. Honor strict field/type/body limits.
- Persist cumulative accounting, grant sequence and queued identities before sending. Retry the exact event/ACK after a dropped response; never reset counters on reboot or accept backend balance as a replacement for local accounting.
- A fresh verified zero baseline is needed for first delivery. Apply grants contiguously once, durably store sequence and new balance, then POST `device/ack/` with the exact target, attempt, applied sequence and accounting snapshot from the contract. A repeated grant must not add credit again.
- Apply only current unexpired supply commands; persist identity/sequence and ACK. A successful HTTP response or payment does not prove physical execution. Published device configuration also requires its supported device acknowledgement.
- Respect 429 Retry-After; use bounded backoff/jitter for temporary failures. Treat conflicting replay/accounting as a review condition, not permission to reset.

## Manual supervised trials, in order

Keep independent physical power-off available. The qualified supervisor owns electrical ratings, isolation, water containment, relay polarity and sensor calibration. Begin with power removed; do not use a remote command as the isolation method.

| Trial | Required observation / evidence |
|---|---|
| Zero-credit boot | Pump remains safely off; fresh zero credit and real independent feedback, or explicitly unknown feedback, agree with observation. |
| Positive credit | Test-provider payment becomes successful; grant stays pending until durable device ACK. Supply is eligible only with active installation and no safety/utility/reconciliation hold. Observe actual hardware separately. |
| Measured delivery | Calibrated physical pours match recorded pulse/volume differences. Credit decreases once; record local flow and server receipt times. |
| Credit exhaustion | Device stops locally at zero, including without network. Measure physical stop/coast-down; a UI label is not evidence. |
| Safety/utility hold | Local no-flow/safety protection works; a top-up cannot clear it. A remote disable is not marked executed until device ACK and actual observation. |
| Disconnect/reboot | Supervised network loss shows stale/unknown remotely, while local prepaid/safety rules continue. Queued readings and grant deduplication survive reboot. Reconnect preserves totals and never duplicates credit. |

Record actual results in a copy of `docs/acceptance/hardware-results.template.json`, then run `scripts/assess_hardware.py <input> --output <new-output>`. Leave unmeasured fields pending; do not prefill passes. Stop and inspect on unexpected relay state, counter rollback, duplicate credit, failed durable save, dry running or unsafe wiring.

## Windows simulator finding

See `simulator-investigation.json`: 250 ordinary saves passed; the original lost-ACK/reboot/offline regression passed. Holding the destination file open without FILE_SHARE_DELETE reproduced **WinError 5** at the unmodified atomic replace; closing that handle allowed save/checksum reload. This proves a Windows file-sharing failure mechanism. The original historical locker and whether it was a reader, another writer or external software remain **UNKNOWN**; no antivirus attribution is justified.

Recommended minimal separately reviewed correction: first identify the locking process with a file-handle trace and close/adjust that reader; maintain the existing single-writer lock. If a transient external lock is confirmed, consider a short bounded retry specifically for Windows replacement-sharing failures, retaining fsync/checksum/atomic replacement and keeping ACK pending until a durable save succeeds. Do not swallow errors, delete valid state or weaken grant deduplication. No simulator implementation was changed tonight.
