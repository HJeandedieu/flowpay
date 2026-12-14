# ADR 004: Ordered telemetry, contact and measurement freshness

Status: implemented in Stage 4.

Authenticate devices separately from user sessions using the provisioned locator/secret. Recheck the credential hash and retirement under the same device row lock used for writes. Device activation does not establish connectivity or supply authorization. Device payloads are size-bounded and strictly typed.

Use durable boot-counter/UUID mappings and `(device, boot UUID, sequence)` event identity. Hash normalized content to distinguish a duplicate from a conflicting replay. Retain append-only accepted history and an independent latest snapshot; order by boot counter/sequence. Compare cumulative values against neighboring history and the retained snapshot. Snapshot copies survive future raw-history retention, but Stage 10 must preserve appropriate deduplication evidence before adding a purge process.

Persist semantic conflicts as deduplicated reconciliation issues, then return 409 after committing that evidence. Invalid schemas are rejected before ingestion. Never correct device credit from an old server balance or authorize supply from an unverified device credit claim. Grant/payment reconciliation remains Stage 6 work.

Separate last authenticated contact from last accepted measurement. Polls, identical retries and valid-shaped conflicting reports can show a device alive while its last usable measurement remains stale. Device timestamps only qualify freshness; receipt time governs connectivity and persistent counters govern ordering. Uncertain measurement age remains unknown. Physical supply display requires fresh non-null reported feedback.

Calculate offline state on reads and persist outage/recovery transitions through a repeatable command or contact recovery. This avoids dependence on a scheduler for truthful status. Customer notifications and incident triage remain separate later modules.

Tag readings/snapshots with installation scope. Hide pre-installation history from customers. As intended in ADR 003, installing telemetry disables provisional manual handover until authoritative counter/grant reconciliation is implemented. Legacy Stage 3 handover tests explicitly isolate the earlier app context; Stage 4 tests verify the actual installed configuration refuses that path.

Use a standalone standard-library simulator with checksummed atomic local state, an OS lock, persisted immutable outbound messages and bounded buffering. A new process represents a reboot without resetting cumulative totals or locally seeded diagnostic credit. Diagnostic credit is never issued by the backend ledger. HTTPS is the default; the local HTTP exception is explicit and loopback-only.
