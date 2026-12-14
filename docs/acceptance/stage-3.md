# Stage 3 acceptance record

Date: 13 December 2026. Scope: provisioning, claims, installation approval/history, location access, lifecycle and audit.

Stage 3 gate: **passed locally**.

## Automated verification

The combined foundation/accounts/devices suite passed **71 tests** against PostgreSQL in **38.695 seconds**. This includes 31 device tests and all 40 prior-stage tests.

| Check | Result |
| --- | --- |
| Provisioning | Administrator-only; normalized unique serial/ID; hashed credentials and expiring codes; safe rotation/reissue |
| Claim lifecycle | Manual confirmed pin without GPS permission, GPS accuracy, consent/range validation, expired/invalid/replaced/reused code rejection |
| Approval | Administrator/operator scope, mandatory reasons, account eligibility, no repeated decisions or duplicate binding |
| Privacy | Unrelated customers get no meter/location/history access; technicians denied until assigned-work scope exists |
| History | Snapshot immutability; retirement/reassignment retain former owner's records without exposing successor location |
| Supply boundaries | Approval/reactivation leave supply unauthorized, connectivity/physical state unknown |
| Handover | Suspended-only; recorded zero-credit proof; nonzero/boolean counts rejected; production/unintegrated-ledger paths refused |
| Concurrency | Competing customers, competing approvals, approval/rejection, approval/retirement and competing handovers preserve invariants |
| Atomicity | Audit failure rolls back approval and provisioning |
| Database | Partial uniqueness, location bounds/consent/source, decision state and installation-interval constraints verified |
| Migrations | Applied; no pending migrations or model drift |
| Django/OpenAPI | System check passed; OpenAPI validated with warnings treated as failures |
| Ruff | Lint and formatting passed |

Schema generation initially identified mismatched labels on the same location-source choices. Sharing a single TextChoices definition resolved the warning; the final validation passed.

## Live HTTP verification

Passed on `127.0.0.1:8003`, using the normal configured password hasher, seeded verified role accounts and a separate temporary PostgreSQL database. The flow exercised administrator provisioning and operator denial; a consented manual pin; competing-user/reused-code rejection; customer approval denial; operator approval and repeat-decision conflict; registry/map scoping; unknown physical/connectivity state and unauthorized supply; suspension; refusal of nonzero handover credit; supervised zero-credit handover with rotated secrets; new-owner approval and historical isolation; retirement; secret-safe audit reads; and authenticated schema access.

No passwords, claim codes, device credentials or JWTs were emitted to the verification output. The temporary smoke database was dropped, and the API and isolated project database were stopped. Application records were untouched. Detailed reproducible API payloads are in `docs/api/devices-v1.md`; automated checks run using the README commands. Hosted CI has not been run.

## Traceability and limits

- FR-03–06, FR-08–09 and the claim queue portion of FR-54: verified through backend tests and API contract.
- FR-02 / NFR-06–07: role/object boundaries, secret handling and explicit installation consent covered within this stage.
- FR-07 heartbeat/authenticated device communication belongs to Stage 4. Stage 3 stores the credential but exposes no device telemetry/control endpoints and claims no hardware connectivity.
- Reassignment's zero state is a recorded supervised prototype attestation. Automated financial/device reconciliation must replace that path once telemetry/billing exists; the guard prevents silently continuing to use it.
- Physical pump cutoff, real firmware behavior, real payment/utility access and hosted CI execution are not claimed.
