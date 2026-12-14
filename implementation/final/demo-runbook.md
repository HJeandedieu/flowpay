# Presentation sequence and recovery

Start with [startup.md](startup.md). Use an approved **software-only** meter and separate administrator/operator/customer/technician accounts. Never aim the demonstration simulator at the real hardware meter's credential. A normal API launch never falls back to browser fixtures.

## Reproducible isolated rehearsal

```powershell
.\.venv\Scripts\python.exe scripts/verify_frontend_final.py
```

This creates fresh private PostgreSQL/API/frontend services, uses synthetic accounts/locations and existing software simulators, performs the sequence below, writes evidence to `implementation/final/targeted/` and stops only its own services. It does not energize hardware or modify ordinary data. It also investigates the simulator and runs the original targeted regression; it is not a full audit. Do not share its private runtime folder/credentials. The ordinary application stays separate on port 2826.

## Live narration / role transitions

| Order | Role | Action and truth to show |
|---|---|---|
| 1 | Customer | Register, verify simulated OTP, claim meter and consent to installation pin. No active tabs before approval. |
| 2 | Operator | Review the submitted installation and approve it. Open its pin in the explicitly labelled coordinate view. |
| 3 | Software device / customer | Send fresh zero-credit readings. Show zero credit, restricted authorization and software-reported off feedback; do not claim a physical pump test. |
| 4 | Customer | Buy water: 500 RWF at the rehearsal tariff quotes 5 L. Confirm creates a pending payment; it does not apply credit. |
| 5 | Test provider / software device | Use the authenticated existing provider simulator to settle. Show payment success/credit pending, then device ACK and applied credit. |
| 6 | Software device / customer | Consume 1 L and show the actual 4 L remaining, flow and measured usage. |
| 7 | Administrator / software device | In the isolated rehearsal only, publish the clearly noted sensitive software detection threshold and send qualifying measured samples. Show the backend's suspected abnormal-flow incident, not a verified leak location. |
| 8 | Operator / technician | Triage/assign; technician accepts, starts, adds inspection evidence and completes. Operator verifies and resolves; customer sees progress. Repair complete and final resolution remain distinct. |
| 9 | Software device | Exhaust credit, send fresh stopped-state evidence, and show cutoff. |
| 10 | Customer / test provider / software device | Top up again, settle through the provider, deliver/ACK grant and show restored software authorization. A purchase never clears a safety/utility hold. |
| 11 | Software device / customer | Queue 0.5 L offline, pause network contact beyond 20 s, show unknown/stale state, restart the simulator from its saved state and reconnect. Rehearsal ends at 4.5 L with exactly two grants. |

The automated run VERIFIED this order. Its controlled fault threshold is test data, not a recommendation for live sensor calibration. Actual hardware measurements remain untested.

## Manual software simulator commands

Provision a dedicated software device in the ordinary portal only if you choose to create new demo data. Store its private credential in `CASHWATER_DEVICE_CREDENTIAL` using a secure prompt; never copy a physical meter credential. Enter the selected software meter ID at the prompt below. Use one state file/writer per device.

```powershell
$env:PYTHONPATH = "$PWD/backend"
$demoMeterId = Read-Host 'Provisioned software meter ID'
$demoCredential = Read-Host 'Software device credential' -AsSecureString
$env:CASHWATER_DEVICE_CREDENTIAL = [Net.NetworkCredential]::new('', $demoCredential).Password
.\.venv\Scripts\python.exe -m simulators.device --meter-id $demoMeterId --state .local/manual-demo/meter.json --base-url http://127.0.0.1:8000/api/v1/ --allow-http-loopback --steps 1 --consume-ml 0
```

Repeat with `--consume-ml 1000` for a software reading, or `--offline --consume-ml 500` to persist queued offline consumption. Restart with the **same state file** to replay it. CLI feedback may remain null; never replace unknown feedback with commanded state for appearance. Remove the device environment variable when finished.

Interactive browser checkout is unavailable. For manual provider settlement, use `backend/simulators/payments.py` with the backend's existing private MOCK_PAYMENT_SECRET loaded locally (never in frontend configuration), the receipt's provider reference, actual quoted amount, `--status successful`, a new private `--event-file`, matching API base and `--allow-http-loopback` only for loopback. Reuse the same event file to retry. The isolated rehearsal already performs this correctly and is the recommended reproducible demonstration path.

For that dedicated software demonstration only, this exact command loads the private provider secret locally without printing it:

```powershell
$env:FLOWPAY_DEMO_REF = Read-Host 'Provider reference from the pending receipt'
$env:FLOWPAY_DEMO_AMOUNT = Read-Host 'Exact quoted amount in whole RWF'
.\.venv\Scripts\python.exe -c 'import os,sys,runpy,environ; environ.Env.read_env(".env"); sys.path.insert(0,"backend"); sys.argv=["simulators.payments","--provider-ref",os.environ["FLOWPAY_DEMO_REF"],"--amount-rwf",os.environ["FLOWPAY_DEMO_AMOUNT"],"--status","successful","--event-file",".local/manual-demo/"+os.environ["FLOWPAY_DEMO_REF"]+".json","--base-url","http://127.0.0.1:8000/api/v1/","--allow-http-loopback"]; runpy.run_module("simulators.payments",run_name="__main__")'
```

Keep that event file for retries; use a different provider reference/event file for a genuinely new purchase. No real funds are involved. Continue the software device CLI with its original saved state to apply/ACK credit.


## Recovery

- API unavailable: verify ordinary database/API, health endpoint and frontend API target. Use Retry; do not switch to fixtures. Respect bounded refresh retries.
- Purchase response lost: use **Recover original purchase** with its saved key/payload. Do not start another purchase or clear storage. Expired/legacy recovery requires utility/history review.
- Payment successful but credit pending: resume the software device using its original state/credential and wait for ACK. Do not buy again to retry delivery.
- Simulator file error: stop the demonstration, retain state/temporary file and logs, close only known readers/writers and investigate the handle. Do not reset credit, fabricate ACK or silently continue as passed.
- Stale readings: reconnect and preserve queued identities/counters. Offline is not evidence that a physical pump is off.
- Role denial: sign in to the appropriate account; do not weaken permissions. A native client or physical hardware connection is not part of these browser proofs.
