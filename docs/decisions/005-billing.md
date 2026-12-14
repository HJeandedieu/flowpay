# ADR 005: Frozen purchases and exactly-once mock capture processing

Status: implemented in Stage 5.

Model immutable effective-dated tariffs, frozen purchases, unique provider event receipts, sequenced installation-bound grants and append-only received-payment ledger records. Store integer RWF/mL and calculate with integer floor division. No mutable aggregate server balance acts as physical credit authority.

Use customer-scoped UUID idempotency keys and normalized purchase fingerprints. Freeze the tariff/volume at creation, and offer a version assertion to detect preview changes. Use server receipt/expiry time; device/provider clocks never authorize credit. Expiration is enforced in reads/callbacks independently of cleanup.

Authenticate callbacks using a separate local DEBUG-only provider key and timestamped HMAC over raw bytes. Bound and validate payloads before business processing. User/device credentials cannot replace provider authentication. Factor generic bounded strict JSON handling into common code, preserving device endpoint behavior.

Create/lock a provider event receipt atomically, then lock device → customer → payment. Serialize concurrent same-event and different-event callbacks without a global provider lock. A successful eligible capture atomically advances device grant sequence and creates one grant/ledger receipt. Unique constraints back the service guarantees. Persist semantic errors and delivery flags before returning conflicts; database failures roll the entire processing attempt back.

Capture on an ineligible binding is successful but held, never credited to the wrong installation. Late capture after local expiration remains expired with a held ledger receipt and explicit exception. Contradictory provider terminal states are rejected and flagged. Duplicate callbacks never release held purchases or repair financial records automatically.

Use PostgreSQL triggers to prevent rewriting/deleting tariffs and ledger rows, changing frozen purchase fields, rolling back terminal statuses and mutating grant identity. This protects application write paths, not against a privileged DBA truncating/disabling guards. Future corrections require explicit append-only adjustment types and audited services.

Expose issued grants as pending application. Stage 5 does not put grants into device polling, trust reported credit, mutate observed balances or clear holds. Stage 6 must validate delivery/acknowledgement against installation, lifecycle and device safety state. Existing provisional handover remains disabled.

Implement the mock provider as a separate standard-library CLI with its own signing key, locked durable event file, fresh signatures on retry and no private credentials in output. The checkout route is an authenticated frozen-details API for the frontend, not a real provider UI.
