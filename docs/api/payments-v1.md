# Mock payments and credit issuance API v1

Implemented in Stage 5. All amounts are **simulated**, in integer RWF; water volumes are integer mL. The demo tariff is artificial and is not a utility tariff. Payment verification issues credit grants; Stage 6 implements delivery, validated application and supply control; see [control-v1.md](control-v1.md).

Base path `/api/v1/`. User routes require an active verified user's Bearer token. The webhook uses a separate provider HMAC secret, never a customer JWT or device credential. No API accepts real Mobile Money credentials or PINs.

## Local setup

Fresh `scripts/local_database.py init` generates a separate random provider secret and enables mock payments in local DEBUG mode. For an existing installation:

```powershell
uv run python scripts/configure_mock_payments.py
uv run python backend/manage.py migrate
uv run python backend/manage.py createsuperuser --phone +250781234560
uv run python backend/manage.py create_demo_tariff --admin-phone +250781234560 --price 100
```

Skip administrator creation if that account already exists. The tariff command creates a new immutable version, rather than updating an existing rate. Setup preserves a valid existing signing secret and does not print it. Restart the API after configuration changes.

`MOCK_PAYMENTS_ENABLED=True` requires DEBUG and a separate random `MOCK_PAYMENT_SECRET` of at least 32 characters. It must not equal the Django secret. New purchases/previews and callbacks return 503 when the mock provider is disabled/unconfigured. Existing historical reads remain available. Startup rejects enabling this mock integration outside DEBUG.

## Versioned tariffs

- `GET tariffs/current/`: current effective rate.
- `GET tariffs/`: paginated versions, newest version first. Customers and utility staff can read rates; technicians cannot.
- `POST tariffs/`: administrator only, 201:

```json
{"price_rwf_per_liter":100,"reason":"Supervised small-tank demo tariff."}
```

Price is a JSON integer from 1 to 1,000,000 RWF/L. Optionally supply a future `effective_from` UTC datetime; omit it for immediate activation. Backdating and conflicting effective times are rejected. Current rate is the latest version whose effective time has arrived. Versions, prices, reasons and effective times cannot be updated/deleted through the API or ordinary SQL row mutations. A new rate never recalculates an existing payment's volume.

## Preview and purchase

The authenticated customer must own a current, approved **active** installation. Unrelated meters return 404; inactive bindings cannot start a purchase. Offline connectivity alone does not prevent a purchase, since credit can remain pending until reconnection.

`POST payments/preview/`:

```json
{"meter_id":"CW-0001","amount_rwf":500}
```

200:

```json
{
  "meter_id":"CW-0001","amount_rwf":500,"currency":"RWF",
  "tariff_version":1,"tariff_rwf_per_liter":100,"volume_ml":5000,
  "fees_rwf":0,"total_rwf":500
}
```

Formula: `floor(amount_rwf * 1000 / tariff_rwf_per_liter)`. No floats are used. Amount must be a JSON integer between 1 and 1,000,000; purchases yielding less than 1 mL are rejected. Fees are zero in the prototype.

`POST payments/mock/`, header `Idempotency-Key: <uuid>`:

```json
{"meter_id":"CW-0001","amount_rwf":500,"tariff_version":1}
```

The optional `tariff_version` asserts the preview's version. Send it after preview; if the rate has changed, 409 requires a new preview. If omitted, creation freezes the current rate and the client must show the returned frozen terms before checkout confirmation.

First creation returns 201. An exact retry with the same customer's UUID key returns the original resource with 200, even after tariff or activation changes. A valid changed purchase payload under that key returns 409. Keys are customer-scoped and retained for the project lifetime. Use a new key for a genuinely new purchase. Unknown/privileged fields such as `status`, `customer` or `volume_ml` are rejected.

Payment responses contain:

- `id`, unique `provider_ref`, original customer/installation/meter, amount/currency and frozen volume/tariff version/price.
- `status`: pending, successful, failed or expired. Pending purchases expire 15 minutes after creation, independently of any maintenance job.
- `fulfillment`: pending, issued, exception or none.
- `credit_status`: payment_pending, credit_pending, applied, exception or none. Grants remain credit_pending until a validated device acknowledgement marks application.
- `grant`: null, or its ID, persistent per-device sequence, amount, state and issue/application timestamps. One successful eligible payment produces exactly one grant.
- `pending_credit_ml`, `money_received`, `review_required`, `mock:true`, timestamps, and `checkout_url`.

The checkout URL is an **authenticated JSON backend route** returning frozen purchase details. It is not a hosted Mobile Money page and does not itself confirm payment. Frontends use these details for their payment screen; the separate provider simulator supplies the outcome.

## Provider callback verification

`POST payments/webhook/`, JSON body:

```json
{"event_id":"<uuid>","provider_ref":"mock-<reference>","status":"successful","amount_rwf":500,"currency":"RWF"}
```

Status is `pending`, `successful` or `failed`. Required headers:

- `X-Mock-Timestamp`: integer Unix seconds, within 300 seconds of server time.
- `X-Mock-Signature`: lowercase hexadecimal HMAC-SHA256 of `timestamp ASCII bytes + b'.' + exact raw UTF-8 body`, using the separate provider secret.

Verification uses constant-time comparison **before** JSON processing. Re-sign each retry with a current timestamp while preserving event ID/content. Changing whitespace after signing invalidates the signature. Headers/signatures/secrets never enter callback or ledger records. Bodies are limited to 16 KiB; duplicate JSON keys, non-finite values, unknown fields, malformed IDs/types and query selectors are rejected.

200: `{"received":true,"duplicate":false}`. Exact event retries return `duplicate:true`. A different valid success event for an already successful payment also acknowledges a duplicate without issuing another grant. A reused event UUID with different normalized content returns 409; fix the provider data using a **new** event ID rather than editing a saved event.

| Condition | Result |
| --- | --- |
| Missing/invalid signature or stale/future timestamp | 401, no business records or credit |
| Invalid payload | 400; oversized authenticated body 413 |
| Unknown authenticated reference | 404 plus anomaly evidence |
| Amount/currency mismatch | 409 plus anomaly; no payment/grant change |
| Pending callback | 200; no credit or receipt |
| Failed callback | 200; failed terminal state; no credit |
| Eligible success before expiry | 200; atomic successful payment, one grant, one received-payment ledger entry |
| Valid success after binding/account becomes ineligible | 200; successful capture held for review, no grant |
| Success after local expiry | 409; expired payment, held capture/receipt and review exception; no grant |
| Contradictory terminal status | 409 plus review evidence; no rollback/refund/reissue |

Held captures cannot be automatically released by replaying success after reactivation. Reconciliation/resolution remains later work. Wrong-amount/currency/unknown-reference callbacks do not book money. A late authenticated capture is recorded as held money without inventing usable water credit. Repeating an invalid authenticated event preserves its original error and deduplicates anomaly evidence.

The callback transaction serializes the event UUID, then locks device → customer → payment. It freezes the installation, allocates a unique increasing device grant sequence and records grant/ledger/payment together. A failure rolls back all processing, including the event receipt and sequence advancement, so a retry can safely try again. Database constraints independently enforce one grant per payment, one sequence per device and one initial ledger receipt per payment.

## Reads, receipts and financial audit

- `GET payments/`: customer's own history or all prototype records for utility staff. Optional filters: `meter_id`, `status`, `created_from`, `created_to`; datetime bounds are inclusive UTC instants. Standard bounded pagination applies.
- `GET payments/{payment_id}/` and `/checkout/`: same scoped payment details.
- `GET payments/{payment_id}/receipt/`: requires a verified mock capture ledger entry. Pending/failed purchases without a capture return 409. Held captures return a receipt clearly marked exception/review-required, without a grant.
- `GET meters/{meter_id}/credit/`: current installation's total **issued, unapplied** grants, separately from last device-reported credit/time. Reported credit remains unverified, and supply authorization remains false. This is not a server overwrite of the device balance.
- Staff-only `GET billing/ledger/`, `billing/callbacks/`, `billing/anomalies/`, `billing/exceptions/`: paginated immutable receipts, delivery/duplicate flags and review evidence. Customers and technicians cannot access these audit lists.

Historical payment ownership is fixed at purchase, so original customers retain their own receipts after meter retirement without gaining access to another customer's payments. There is no public payment-status PATCH, grant-creation or ledger-edit endpoint.

PostgreSQL triggers prevent tariff/ledger UPDATE/DELETE, frozen purchase quote changes, terminal payment rollback, and grant identity/amount/sequence rewrites. Ledger records distinguish credit_issued from held; neither means water was physically delivered. These row protections are not a claim of a tamper-proof DBA audit system. Corrections require future append-only adjustment workflows, never editing existing receipts.

Persist local expiration state periodically with `uv run python backend/manage.py expire_payments`. Reads and callbacks enforce the deadline even if that command has not run.

## Separate provider simulator

In a second terminal, enter the local provider secret from the ignored `.env` configuration:

```powershell
$env:MOCK_PAYMENT_SECRET = Read-Host 'Mock provider signing secret' -MaskInput
uv run python backend/simulators/payments.py --provider-ref <provider_ref> --amount-rwf 500 --status successful --event-file .local/payment-success-1.json --base-url http://127.0.0.1:8000/api/v1/ --allow-http-loopback --repeat 3
```

Use `provider_ref` and amount from the frozen purchase. The initial success plus two repeats must yield one grant/ledger entry. Running the same command again reuses the saved event identity. Use **different event files** for pending → successful, failed scenarios or corrected event content. `--delay 5` delays transmission; callbacks received after the 15-minute deadline follow the held-expiry policy.

The event file contains callback fields only, never the key/signature. It is atomically written and locked against concurrent writers. Corrupt/mismatching state is rejected rather than overwritten. Network/5xx/429 retries retain the same body/event and generate a current signature. Permanent rejections stop with the event file retained. HTTPS validates certificates; redirects are refused; plaintext HTTP requires explicit loopback opt-in. Only received/duplicate results are printed.

Real money, SMS, production utility tariffs and refunds/disputes remain outside the prototype. Grant delivery/acknowledgements and supply control are implemented in Stage 6. A successful callback never clears safety holds or enables the pump.

Stage 6 reconciliation may explicitly release a captured held payment to its original eligible installation, appending a zero-RWF `credit_released` entry while preserving the immutable `payment_received` receipt. An expired payment keeps its terminal status. Grant responses also expose `delivery_attempt` and `last_sent_at`; see the control contract for authorization and evidence requirements.

Stage 7 adds optional `period=day|week|month`, `date=YYYY-MM-DD`, and IANA `timezone` calendar filters on the existing scoped payment list. Calendar periods use half-open UTC boundaries derived from local midnight and include `window` metadata in the paginated response. These cannot be combined with explicit created-time bounds. See [customer-v1.md](customer-v1.md) for calendar, usage and notification semantics.
