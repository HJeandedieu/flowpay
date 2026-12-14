# ADR 002: Phone authentication, OTP simulation and revocable sessions

Status: implemented in Stage 2. Supersedes ADR 001's deferred authentication details and its five-minute post-logout access allowance.

Use canonical Rwanda mobile numbers as unique account identifiers. Registration always creates a customer. Staff are provisioned through an administrator-only Django administration site; framework superuser/group privileges are not additional business roles. API access requires verification.

Use purpose-bound five-minute, five-attempt challenges with hashed codes and one-time consumption. Delivery is explicitly simulated: a local opt-in DEBUG-only command derives codes with a secret-keyed HMAC. No HTTP code delivery or secret logging. Unknown/ineligible requests return non-deliverable challenges of the same response shape. Real phone ownership and SMS delivery remain outside the prototype mechanism.

Retain SimpleJWT signing, expiry, password-change checks and blacklisting. Add database session IDs, account versions and current refresh JTIs. Lock user then session for refresh/logout, preventing concurrent refresh reuse from minting multiple successors. Logout immediately revokes its session's access. Recovery changes the password and revokes all sessions in one transaction. Administrator role/status/verification changes invalidate API and Django cookie sessions. Password hash checks also reject tokens after Django-admin password changes.

Refresh rotates without extending the configured session lifetime (24 hours by default). Lost successful refresh responses require sign-in. This deliberately favors one-time refresh processing over retry convenience. Cleanup runs as management commands, not in normal requests.

OTP guesses and per-phone login/issuance windows are PostgreSQL-backed; transaction boundaries preserve failures and row locks protect concurrency. IP cache throttling is an additional local convenience. No business transitions are hidden in signals.

Reference behavior checked against [SimpleJWT settings](https://django-rest-framework-simplejwt.readthedocs.io/en/stable/settings.html), [DRF permissions](https://www.django-rest-framework.org/api-guide/permissions/), and [DRF throttle limitations](https://www.django-rest-framework.org/api-guide/throttling/). Custom services add guarantees beyond the default refresh serializer.
