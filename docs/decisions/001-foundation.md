# ADR 001: Shared backend foundation

Status: accepted for implementation, Stage 1.

Stage 2 update: [ADR 002](002-authentication.md) supersedes the deferred authentication details below, including immediate session-based access revocation on logout.

Use Django 5.2 LTS, DRF, Python 3.13 and PostgreSQL. Resolve exact package versions in `uv.lock`; CI installs the lock without updating it. SQLite is not a supported substitute, because later ledger and ownership guarantees require PostgreSQL transactions and constraints.

Use a custom UUID user with canonical unique phone and one business role before the first migration. Stage 2 implements normalization, verification, and public authentication endpoints. Django groups/permissions are framework internals, not additional business roles; application authorization must use the single role and ownership scope.

Use SimpleJWT with 5-minute access tokens, 24-hour refresh tokens, refresh rotation and blacklist-after-rotation. Stage 2 implements login, refresh, logout, throttling and session revocation. Logout blacklists the refresh token; access can remain valid for at most five minutes. Password reset/suspension must additionally revoke applicable sessions and reject invalid user state. Token endpoints are deliberately absent in Stage 1. Review concurrent refresh behavior before Stage 2 release.

Default API access requires authentication. Health probes are public and never return secrets. Liveness is independent of PostgreSQL; readiness probes `SELECT 1` and returns 503 on connection failure. This checks connectivity, not migration completeness; migration verification is a startup/release step.

Use bounded page-number pagination (25 default, 100 maximum), JSON errors, UTC timestamps, and UUID request correlation. The logger emits only allowlisted metadata; it intentionally omits arbitrary messages, tracebacks, paths, query strings, headers and bodies. Add safe diagnostic event codes as workflows grow. It is not a replacement for the later business audit ledger.

Local HTTP is limited to development on loopback. Configure trusted HTTPS before LAN device/client integration. Production defaults redirect to HTTPS and require secure cookies and a strong secret. No proxy headers are trusted by default. DRF's local-memory throttling is a development convenience, not a multi-process abuse defense.

References checked during implementation: [Django compatibility](https://docs.djangoproject.com/en/5.2/releases/5.2/), [DRF compatibility](https://www.django-rest-framework.org/community/3.16-announcement/), [SimpleJWT rotation](https://django-rest-framework-simplejwt.readthedocs.io/en/stable/settings.html).
