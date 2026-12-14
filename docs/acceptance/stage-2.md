# Stage 2 acceptance record

Date: 13 December 2026. Scope: phone/password accounts, simulated OTP, recovery, sessions, profile and role boundaries.

## Verification

Stage 2 gate: **passed locally**.

| Check | Result |
| --- | --- |
| Full foundation/account suite | 40 tests passed in 14.428 seconds against PostgreSQL |
| Registration, OTP and refresh concurrency | One registration, one OTP consumption, and one refresh rotation succeed under competing requests |
| Phone/password validation | Equivalent phone uniqueness; malformed phones, weak passwords and passwords matching phone/display name rejected |
| OTP lifecycle | Expiry, five-attempt lock, resend invalidation, purpose binding, replay prevention and guarded local command passed |
| Sessions | Login, expiry, rotation, immediate logout, password recovery and administrative change revocation passed |
| Role boundaries | Complete four-role matrix; no superuser-role override; profile tampering blocked |
| Administration | Normalized phone sign-in, staff provisioning/change audit, disabled deletion, cookie revocation and non-superuser administrator access passed |
| Documentation | Authenticated schema/Swagger, admin-cookie documentation access and Bearer-only application endpoints passed |
| Migration/system checks | Migrations applied, no pending changes, no system-check issues |
| OpenAPI | Validation passed with warnings treated as failure |
| Dependencies | Locked offline synchronization passed; no new packages required |
| Ruff | Lint and formatting passed |

The final password validation explicitly checks the custom phone/display-name attributes rather than Django's default username/email attributes. The implementation and tests cover this custom-user distinction.

Real HTTP verification passed on `127.0.0.1:8002` with the normal configured password hasher and a separate temporary PostgreSQL database. It exercised registration, sign-in rejection before verification, guarded local OTP display, verification, sign-in, profile, authenticated schema, refresh rotation/replay rejection, password recovery, rejection of old access/refresh/password, new-password sign-in, logout and immediate access rejection. No passwords, OTPs or tokens were printed. The temporary smoke database was dropped and the API/database stopped afterwards; application records were untouched.

## Requirement coverage

| Requirement | Evidence |
| --- | --- |
| FR-01 | Registration, normalized unique phone, password hashing/validation, verification, login, expiry, refresh, logout and recovery tests |
| FR-02, Stage 2 scope | Single-role matrix, self-profile access, rejected privilege fields, administrator-only staff management; future meter/job object boundaries remain for their implementation stages |
| NFR-06, account scope | Transactional OTP counters and phone quotas, IP throttling, one-time OTP/refresh, immediate session revocation, password hash checks, secret-safe HTTP logs |
| NFR-09 | Migration, documented implemented API, ADR, PostgreSQL tests and existing CI checks |

## Explicit boundaries

- OTP is locally simulated and cannot prove real phone ownership. There is no paid SMS integration or production delivery provider.
- Staff/account changes use the guarded Django admin site and its audit log. The utility portal and meter/job data access belong to later stages.
- Role permissions supplement object ownership/assignment checks; they do not replace them on future endpoints.
- Refresh must be serialized on clients. A lost successful rotation response requires signing in again.
- IP cache throttling is a development aid; normalized-phone quotas and OTP/session concurrency safeguards are database-backed.
- API sessions use Bearer tokens. Only schema/docs additionally accept the administration cookie.
- No hosted CI run, real device integration or production deployment is claimed.
