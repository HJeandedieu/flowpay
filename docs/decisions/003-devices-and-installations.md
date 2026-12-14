# ADR 003: Meter identity and historical installations

Status: implemented in Stage 3.

Stage 4 update: [ADR 004](004-telemetry.md) adds live telemetry/status. The provisional manual handover path below is now blocked, as designed, until authoritative reconciliation is integrated.

Keep stable device identity separate from customer claim and installation snapshots. Consume an expiring code when a claim is submitted. Approval creates an installation; rejection never revives a used code. Use PostgreSQL partial unique constraints for one available code, one pending claim and one current installation per device. Geographic/source/consent and decision/history completeness constraints supplement request validation.

Serialize device mutations by locking the device first, then the claim where needed. Approval also locks the customer while checking eligibility. Audit writes and state changes share the same transaction; audit failure rolls back the operation. API audit records are append-only through the supported services; they are not a tamper-proof database ledger.

Staff can review the whole single-utility prototype. Customer selectors constrain reads to current ownership or their own historical snapshots before object lookup. Technician location access is deferred to assigned work orders. Reassignment cannot grant the previous customer access to a new owner's current metadata.

Device credentials use a public `CW-…` locator and 256 random secret bits. Hash the full credential; return it only through administrator provisioning/rotation/handover. This makes Stage 4 authentication an indexed meter lookup followed by secret verification. Customer claim codes are independent 192-bit secrets and never contain the device credential. QR rendering is a client responsibility using the returned JSON payload.

Activation, connectivity, supply authorization and observed physical supply are independent. Until telemetry exists, connectivity and physical supply stay unknown. Activation cannot authorize water without the later credit/safety machinery. Suspension and retirement here are backend lifecycle changes, not proof of hardware execution.

Reassignment requires a suspended installation and an administrator's supervised reset/zero-credit/zero-grant attestation recorded with evidence. This local prototype mechanism is disabled outside DEBUG and automatically refuses when telemetry or billing is installed until their authoritative reconciliation is integrated. End the old installation; retain history, rotate secrets and require a new customer claim/approval. Never overwrite ownership, relocate an approved pin in place, or silently erase/transfer credit. Retirement remains terminal.
