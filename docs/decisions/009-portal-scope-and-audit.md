# ADR 009 — Branch scope, business audit and acknowledged settings

Accepted: 14 December 2026.

One backend serves portal and mobile clients. Seed a prototype branch, bind each meter
immutably at provisioning, and restrict operators across both new and existing APIs.
Administrators remain global. Customers follow installation ownership; technicians follow
current assignments. Role/branch changes revoke sessions so old tokens cannot retain scope.

Use indexed, bounded relational queries and a repeatable-read transaction for aggregate
metrics. Financial reports count captured ledger receipts and retain original tariff
quotes. CSV exports use explicit filters, row caps, spreadsheet escaping and private caches.

Use transactional PostgreSQL triggers for a whitelist-based append-only business audit.
Actor/reason context is transaction-local and restored across nested services; failures
roll back the event. Avoid copying secrets or unnecessary customer fields. Existing
immutable source history remains authoritative before this migration.

Keep backend tariff/detection versions separate from hardware settings. Device policies
are installation-bound, immutable and monotonically sequenced; delivery repeats until an
idempotent hash-checked ACK arrives. Never replace dispatched uncertain settings or hand
over that installation before acknowledgement. An ACK does not override safety/holds.
The simulator persists receipts/settings for reboot recovery; physical acceptance remains
Stage 10. Branch migration of an existing meter and audit retention are intentionally
separate future operations requiring explicit history-preserving design.
