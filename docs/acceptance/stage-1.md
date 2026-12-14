# Stage 1 acceptance record

Date: 13 December 2026. Scope: backend foundation only.

## Checks

Stage 1 implementation gate: passed locally. Python 3.13.7, Django 5.2.20, DRF 3.16.1 and PostgreSQL 18.4. Exact direct/transitive dependency versions and hashes are recorded in `uv.lock`.

| Check | Result |
| --- | --- |
| Dependency resolution and clean installation | Passed; locked dependencies installed from clean downloads |
| PostgreSQL initialization and application database creation | Passed; isolated UTF-8, SCRAM-authenticated cluster on loopback port 55432 |
| Initial migrations | All accounts/auth/contenttypes/sessions/token blacklist migrations applied |
| Django system check | No issues |
| Migration drift and outstanding migrations | No changes detected; no outstanding migrations |
| Ruff lint and formatting | Passed |
| OpenAPI validation with warnings treated as failure | Passed |
| PostgreSQL-backed automated suite | 10 tests passed |
| Live HTTP with database available | Health 200; readiness 200 |
| Live HTTP after stopping project database | Health 200; readiness 503 with structured `database_unavailable` error and request ID, no connection details |
| Live HTTP after database restart | Readiness returned to 200 |

Automated coverage includes user password hashing, unique canonical phone and valid role database constraints, readiness exception handling, request-ID preservation/regeneration, production JSON 404, schema access protection, authenticated schema/docs rendering, safe logging and bounded pagination. The first full test run caught schema errors using the OpenAPI content type; the final passing run verifies JSON errors. Lint initially included the virtual environment; exclusions were corrected and dependencies reinstalled from clean downloads before the passing run.

The real HTTP checks used Django's development server at `127.0.0.1:8001`. The API and isolated database were stopped after verification. Start the project cluster and API using the README before development. This environment terminates background children after command sessions, so verification kept the database and checks in a single session; normal local terminal use is documented separately.

## Requirement coverage

| SRS requirement | Foundation contribution | Remaining verification |
| --- | --- | --- |
| NFR-09 | Modular project, lockfile, reproducible setup, migrations, schema, automated checks | Full workflow coverage in later stages |
| NFR-06 | Password hashing, scoped-auth defaults, safe logging, environment secrets, TLS deployment defaults | Public authentication and object authorization in Stage 2 onward; trusted LAN HTTPS later |
| FR-01–02 | Custom phone user and single-role database constraints | Registration, verification, sessions and permission workflows in Stage 2 |
| Section 10 | Versioned routing and exact device/payment handoff contract | Implement routes and verify firmware compatibility in Stages 4–6 |

## Handoff and limits

- Stage 2 account registration, phone normalization, OTP and token endpoints are not implemented. The custom user schema is established before the first migration.
- Device/payment routes in the handoff document are future implementation contracts, not available APIs.
- Firmware developer acknowledgement is pending; no hardware behavior is claimed.
- PostgreSQL connectivity/readiness is distinct from migration completeness.
- CI is configured but no hosted Actions run is claimed.
- Local cluster credentials/configuration are ignored; no existing system databases are modified.
- HTTPS LAN integration, production hardening, and physical acceptance measurements belong to later stages.
