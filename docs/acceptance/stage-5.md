# Stage 5 acceptance record

Date: 13 December 2026. Scope: mock payments, effective-dated tariffs, immutable quotes/ledger, grants, callbacks and provider simulator.

## Automated verification

The final combined suite passed **145 tests in 110.706 seconds** against PostgreSQL: 32 billing tests, five provider simulator tests and all 108 earlier-stage tests. System checks, migration application/drift checks, schema validation with warnings treated as failure, and Ruff lint/formatting passed. No dependency was added.

The run covers explicit duplicate audit flags and consistent expired-payment display before the expiration maintenance job. Schema validation caught a provider/device audit serializer name collision during development; the provider serializer now has its own unambiguous component name.

## Live provider verification

Passed on loopback port 8005, using normal configured password hashing, a separate temporary PostgreSQL database and the actual standalone provider CLI. The flow verified:

- Administrator/operator/customer authorization, provisioning, claims and approval.
- A frozen 500 RWF purchase at 100 RWF/L; a subsequent 200 RWF/L version did not change its 5,000 mL entitlement.
- Customer retry returned the same payment; changed body/stale tariff assertion conflicted.
- Pending callbacks created no receipt/credit. Success repeated in-process and after CLI restart issued one sequence-1 grant and one ledger receipt; a distinct duplicate success event also added nothing.
- Wrong currency created review evidence; wrong signing secret and customer JWT could not confirm capture.
- Failed payment created no ledger receipt/grant. A valid capture after meter retirement created a held receipt/exception with no grant.
- Receipt/history and staff-only financial audit boundaries held. Device work queues remained empty and supply authorization false.

The final live ledger contained one credit-issued receipt and one held receipt, reflecting the two verified captures. No signing secret, password, device credential or JWT was printed. The smoke database/event files were removed; the API and isolated project database were stopped. Existing customer/installation/payment data were untouched.

Locked offline dependency synchronization passed. Hosted CI and actual device delivery were not run.

| Area | Coverage |
| --- | --- |
| Tariffs/quotes | Administrator-only versions, scheduling/backdating, frozen historic rate, integer floor conversion and zero-volume rejection |
| Purchase integrity | Customer-scoped UUID keys, retries/mismatched payload, active ownership, strict input and selected-rate change protection |
| Provider authentication | Raw-byte HMAC, timestamp window, missing/wrong keys, malformed/duplicate-key/non-finite/oversized bodies |
| Callback state | Pending/failure zero credit, amount/currency/reference anomalies, exact/new-event duplicate success and changed event identity |
| Money/credit | Exactly one 5,000 mL grant for 500 RWF at 100 RWF/L, one ledger receipt, persistent unique device sequences |
| Exceptions | Late capture, retired/suspended/ineligible bindings, held receipts and no automatic release on replay |
| Database | Immutable tariff/quote/grant/ledger mutation guards, terminal rollback prevention and atomic failure recovery |
| Privacy | Self receipts/history/checkout, scoped pending credit, staff-only ledger/provider evidence |
| Concurrency | Same customer key, same callback, distinct callbacks, competing success/failure and per-device sequence allocation |
| Provider CLI | Durable event IDs, corrupt/change refusal, raw signature freshness, lost-response retry, permanent rejection and TLS/loopback policy |

## Traceability and limits

- FR-12–14 / FR-21–23 and AT-03 backend scope: preview, frozen purchase, receipt/history, verified mock capture and exactly-once issuance.
- FR-24–25 delivery/reconciliation remains Stage 6. Grants remain issued/unapplied; device polling still returns empty work queues and reported device credit is never overwritten.
- Fulfillment holds preserve authenticated captures without granting the wrong installation. Exception resolution/refunds/adjustments are not implemented here.
- No real funds, actual payment provider, physical supply result, production tariff, production deployment or hosted CI run is claimed.
