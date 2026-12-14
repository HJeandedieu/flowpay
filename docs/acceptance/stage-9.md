# Stage 9 verification — Portal, configuration, reports and audit

Verified locally on 14 December 2026 using Python 3.13, Django 5.2, DRF and PostgreSQL 18.

## Delivered

- Fleet metrics, searchable registry, map/current installations, details, payment/grant
  exceptions, incident queues and assigned technician worklists.
- Seeded prototype branch; administrator/global, operator/branch, customer/ownership and
  technician/assignment scope across both portal and existing APIs.
- Private CSV downloads with explicit filters, date/row limits and formula escaping.
- Immutable device policy versions, effective dates, sequenced delivery, hash-checked ACKs,
  supersession rules and persistent simulator recovery.
- Transactional, append-only PostgreSQL business audit with whitelisted metadata; indexed
  scope/date queries and coherent repeatable-read financial/fleet snapshots.
- Administrator branch/staff management with session revocation on access changes.

## Automated checks

The complete PostgreSQL suite passed **271 tests in 266.052 seconds** (247 prior-stage tests
and 24 Stage 9 tests). Coverage includes branch totals, captured ledger receipts, pending credit, scoped
search/map/detail and legacy routes, technician assignments, formula-safe CSV, export caps,
date boundaries, frozen tariffs, session invalidation, transactional audit rollback,
database immutability, configuration concurrency and effective-date delivery. Lost ACKs,
reboot/retry, rejection/hash conflicts, retirement, dispatched-policy handover protection,
configured pulse calibration and local no-flow protection are covered.

Locked offline dependency sync, Ruff lint/format, migrations, migration drift, Django
system checks and OpenAPI validation with `--fail-on-warn` passed. No dependency additions
were required. A pre-existing notification calendar test now derives its reference date
from tomorrow rather than relying on the implementation day's date; its half-open period
assertions remain intact.

## Real HTTP integration

An isolated temporary PostgreSQL database and Django HTTP server used normal password
hashing, signed mock-provider callbacks and the persistent simulator. Two branches and
their operators/customers verified portal and legacy scope, 500-RWF branch receipts versus
1,000-RWF global receipts, applied versus pending credit, map/registry searches and frozen
quotes after a tariff change.

The administrator published 500-pulses/L settings with a two-second no-flow timeout.
An intentionally lost successful ACK response left a durable local retry. Simulator reboot
and duplicate receipt delivery completed without applying settings twice. Calibrated pulse
counts and local no-flow safety behavior matched expectations. Technician assignment,
formula-safe incident CSV, private download headers, secret-free audit projections and
operator branch changes/session revocation passed. Authenticated schema retrieval passed.
Temporary database/state were removed and PostgreSQL stopped afterward.

## Operation and limits

Run `uv sync --locked` and `uv run python backend/manage.py migrate` before restarting the
API/simulator. Continue running the Stage 8 fault worker. See the
[portal contract](../api/portal-v1.md) and [ADR 009](../decisions/009-portal-scope-and-audit.md).

Unified audit capture starts with this migration; earlier immutable source histories are
retained rather than reconstructed. A database owner can bypass triggers; production
database roles and retention/archiving need release configuration. Existing meter branch
transfer is deliberately unavailable. Coast-down is stored for firmware integration;
physical relay feedback, calibrated hardware and cutoff behavior still require Stage 10
acceptance. Prototype APIs use bounded synchronous CSV exports, not background report jobs.

Traceability: FR-50–59; AT-07, AT-09.
