# ADR 010 — PC integration, retained accounting and honest acceptance

Accepted: 14 December 2026.

Use Waitress on loopback for the Windows PC and a trusted HTTPS reverse proxy for LAN
clients. Keep exact host/origin allowlists, explicit proxy trust and no credentialed CORS.
An opt-in LAN prototype mode permits simulated OTP/mock payments with DEBUG=False;
ordinary non-debug deployments still reject simulation unless that mode is selected.
Do not expose PostgreSQL or the WSGI listener to the LAN. Certificate trust and firewall
configuration require the actual network/clients and are documented rather than guessed.

Retain raw telemetry for 30 days from server receipt time. Before deletion, transactionally
copy compact immutable accounting receipts containing identity/hash, ordering, cumulative
counters, installation and times. Retain these for school-project usage history and replay
validation. This avoids fabricating daily distributions when arbitrary timezones are
requested. It is intentionally not deletion of all historical accounting data. Keep latest
snapshots, boot identities, financial/audit records and reconciliation evidence separately.

Run fault/offline maintenance every five seconds and notification replay/retention daily
in one foreground worker. Keep database backups in PostgreSQL custom format with checksums;
private photo bytes are in that database. Restrict restore/reset to explicit distinct demo
names, refuse connected reset targets, and never silently overwrite seed accounts.

Successful high-entropy device credential verification is cached for 60 seconds using a
server-keyed HMAC. Every request rereads current credential hash and retirement state;
rotation changes the cache key immediately, and business services recheck the stamp under
the device lock. Failed credentials are not cached. This reduces repeated password-KDF
cost without extending revocation latency.

Close SRS review gaps with versioned low-credit policies, matching summary thresholds,
scoped district/supply/fault filters, priority filtering and measured/pending fleet totals.
Threshold changes affect warning generation at processing time and cannot duplicate an
already-sent notice within one credit cycle. They never change credit or clear safety.

Save backend/simulator tests and API timing independently from real hardware/client
results. The ESP, mobile app and portal are unavailable. Their mandatory requirements
remain pending; no automated simulator pass substitutes for physical cutoff, calibration,
client rendering, network TLS or a supervisor waiver.
