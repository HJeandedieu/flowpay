# Portal API v1 — Stage 9

All paths below start with `/api/v1/`. Use verified phone/password JWT authentication.
Administrators see all branches; operators see only their current branch. Foreign branch
objects return 404, including existing provisioning, billing, control and incident routes.
Customers retain ownership-based access through the customer API. Technicians see current
assigned work, including an administrator's cross-branch assignment; a home branch alone
never grants access. The default seeded branch is `prototype`.

| Route | Behavior |
| --- | --- |
| `GET portal/metrics/` | Consistent fleet, finance and incident snapshot |
| `GET portal/meters/` | Paginated searchable registry |
| `GET portal/meters/{meter_id}/` | Scoped meter details |
| `GET portal/map/` | Paginated current installation coordinates/details |
| `GET portal/incidents/` | Active incident queue; assigned technician worklist |
| `GET portal/payment-exceptions/` | Unresolved exceptions in the requested window |
| `GET portal/grants/` | Credit delivery queue, default `status=exception` |
| `GET portal/audit/` | Append-only business history |
| `GET/POST portal/branches/` | Scoped branch list; administrator creates with code, name, reason |
| `PATCH portal/staff/{user_id}/` | Administrator changes role, branch_id, is_active or is_phone_verified with reason |
| `GET/POST portal/meters/{meter_id}/configuration/` | Latest 100 policy versions; administrator publishes |
| `GET portal/exports/{resource}/` | Download registry, payments, incidents or audit CSV |

Branch codes and meter branch ownership are immutable. Administrator-only provisioning
optionally accepts `branch_id`; it defaults to the administrator's branch. Operators
manage approved utility actions within their branch. Staff access changes revoke existing sessions. `/auth/me/` exposes
read-only `branch_id`. These branches scope utility operations, not customer ownership.

## Filters and totals

Lists use the existing bounded pagination. Registry/map support `branch_id`, `meter_id`,
`search`, `activation` and `connectivity=online|offline|unknown`. Search matches meter ID,
serial and current customer's name/phone/address. No customer search data is written into
the business audit. Unknown query keys are rejected.

Metrics accept `branch_id`, `meter_id`, `created_from`, `created_to`. Financial windows are
half-open `[from,to)`, default to the last seven days, and cannot exceed 31 days. Supply
timezone-aware timestamps to make boundaries explicit. Fleet and unresolved incident/exception totals reflect current
state; payment counts use creation time, grants use issue time, and money received uses
actual `payment_received` ledger entries in the window. Credit release entries cannot
double-count receipts. Historical payment tariff quotes remain frozen. Metrics run under
one PostgreSQL repeatable-read snapshot.

Grant status is `issued|applied|exception`. Grant/exception/audit lists use the bounded
date window. Audit supports branch, meter and action `search`. Incident queues support
branch, meter and exact status. Active incidents are included regardless of age unless
explicit dates are supplied; terminal statuses use the bounded date window. Technician
worklists always intersect current assignment permissions.

CSV filters are explicit per resource: registry uses registry filters; payments and
incidents use branch, meter, status and dates; audit uses branch, meter, action search and
dates. Exports reject more than 5,000 rows and require narrower filters. Spreadsheet
formula prefixes/control characters in strings are escaped; CSV quoting is standard.
Downloads carry `Cache-Control: private, no-store` and `X-Export-Row-Count`. Technicians
may export only assigned incidents. Payment CSVs report effective expiration. Every
successful export records actor, time, resource, count and a filter hash without storing
raw search text.

## Versioned configuration

Tariffs remain in the payment API; backend detection rules remain in the incident API.
Both are immutable administrator-managed versions with effective dates. Device settings
have a separate installation-bound acknowledged delivery protocol:

```json
{
  "reason": "Apply the bench-tested pulse calibration.",
  "pulses_per_liter": 500,
  "no_flow_timeout_seconds": 30,
  "coast_down_seconds": 10
}
```

`effective_from` is optional (now), and may be scheduled within 30 days. Integer bounds
are 1–100000 pulses/L, 1–300 seconds for no-flow, and 0–60 seconds for coast-down. Reasons
are 10–1000 characters. Publication returns immutable sequence, payload hash, identity,
author, reason and effective time plus delivery state. Only a current non-retired
installation qualifies. Unsent pending settings can be superseded; dispatched settings
must be acknowledged before replacement or handover. Retirement invalidates pending work.

Device polling adds `configurations`, each with `config_id`, `sequence`, `payload`,
`payload_hash`, `effective_from`. Only due work is sent. Retries preserve identity and hash.
The SHA-256 digest covers UTF-8 JSON of the payload with sorted keys and compact separators.
ACK at `POST device/ack/` uses `kind=config`, `target_id=config_id`, `attempt=1`,
`config_sequence`, `config_hash`, `result=applied|rejected`, plus the common counter/
safety/relay fields required by the control API. A rejection includes its reason.
Mismatched binding, hash, sequence or unsent work cannot mark settings applied. Exact ACK
retries deduplicate; conflicting receipts enter reconciliation. Terminal receipts and
policy identity cannot be rewritten.

Simulator 0.3.0 persists settings, sequence, receipts and pending ACKs before transmission,
so reboot and a lost HTTP response do not apply settings twice. It uses configured pulse
calibration and local no-flow timeout. Coast-down is retained for firmware integration.
Configuration never clears a safety lock or utility hold. Simulated acknowledgement does
not establish physical relay behavior; real firmware must implement and validate it.

## Audit guarantees

PostgreSQL triggers capture committed approvals, lifecycle events, access changes,
tariffs/rules, payments/provider processing, grants, commands/reconciliation, incidents,
branches and device policy changes. Whitelisted fields include actor ID/role, time,
resource, branch, reason where required, outcome and relevant business status. System,
provider and device events have appropriate source identities. Heartbeat churn is excluded.
Passwords, credential hashes, OTPs, raw callback bodies and customer phones are excluded.
Reasons are operator-authored text and should contain business justification only.

Audit inserts participate in the business transaction; rollback leaves no phantom event.
Database guards reject audit updates/deletes and immutable configuration edits. Operators
cannot see other branch events or global unmatched-provider events. Unified history starts
with Stage 9 installation; earlier immutable per-resource histories remain available.
This is application/database-role protection, not protection against a database owner
deliberately disabling triggers. Retention/archiving remains release work.

## Stage 10 acceptance additions

`GET/POST portal/alert-policies/` lists immutable low-credit policies (utility read,
administrator create). Input is `low_credit_percent` (integer 1–99), `reason` (10–1000
characters) and optional `effective_from` (now through 30 days). The seeded threshold is
10%. Processing uses the latest effective policy; changing policy never repeats a notice
already sent in the current applied-credit cycle. Publication is audited and versions
cannot be updated/deleted. This warning policy never changes credit/cutoff authorization.

Registry/map/registry CSV also accept `district` (exact case-insensitive match),
`supply=enabled|disabled|unknown`, and `fault=none|<telemetry fault code>`. Supply means
fresh observed feedback; missing/stale feedback is unknown. Incident queue `severity`
filters the current priority (`low|normal|high|critical`). Metrics add `fleet.pending`
and `usage.observed_volume_ml`, summed from in-window cumulative observation deltas,
without interpolating absent boundary observations. Raw retention preserves these counters.
