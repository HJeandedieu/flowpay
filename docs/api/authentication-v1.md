# Authentication API v1

Implemented in Stage 2. Local base URL: `http://127.0.0.1:8000/api/v1/`. Use HTTPS for LAN integration. All paths have trailing slashes. Send JSON with `Content-Type: application/json`; responses include `X-Request-ID`. Errors follow the foundation's `error`/`request_id` envelope.

## Account and phone rules

- Public registration creates an active but unverified **customer**. Staff roles and verification flags are rejected.
- Rwanda mobile formats `0781234567`, `250781234567`, `00250781234567`, and `+250781234567` normalize to `+250781234567`. Spaces, parentheses and hyphens are permitted. Phone values must be strings. This validates structure, not carrier allocation or ownership.
- Passwords preserve case and whitespace, have a 128-character maximum, and must pass Django password validators, including similarity checks against phone/display name. Passwords and OTPs are hashed in storage.
- Sign-in and private API access require an active verified account. Each user has exactly one business role.
- Profile edits change only `display_name`. Unexpected fields are rejected rather than silently ignored.

## Registration and verification

`POST auth/register/`:

```json
{"phone":"0781234567","password":"<your-strong-password>","display_name":"Aline"}
```

201 response:

```json
{"challenge_id":"<uuid>","expires_in":300,"detail":"If the account is eligible, a verification code is available."}
```

An existing normalized phone returns 409 without changing the account/password. Invalid inputs and weak passwords return 400. The UUID is a challenge reference, not a token; neither registration nor verification issues access tokens.

Display the simulated code in the local terminal:

```powershell
uv run python backend/manage.py show_otp <challenge_id>
```

This command requires both `DJANGO_DEBUG=True` and `SIMULATED_OTP_ENABLED=True`. It deliberately displays the code to the local operator. It is not an HTTP endpoint and writes no outbox file or application log. Only live, eligible, unconsumed challenges are deliverable. A secret-keyed HMAC of the random challenge UUID derives the simulated code; the challenge stores only a password hash. This simulation does not prove real phone ownership and must be replaced by actual delivery for deployment.

`POST auth/otp/verify/`:

```json
{"challenge_id":"<uuid>","code":"123456"}
```

200: `{"detail":"Phone verified. You can now sign in."}`. Invalid, expired, exhausted, replaced, wrong-purpose and reused challenges return a generic 400.

Resend: `POST auth/otp/request/` with `{"phone":"0781234567","purpose":"verify_phone"}` → 202 with the challenge response shape. Unknown, inactive and ineligible accounts receive the same response shape but non-deliverable challenges. Registration's duplicate response remains intentionally explicit.

## Sign in, refresh and sign out

`POST auth/login/` with `{"phone":"0781234567","password":"<your-password>"}` → 200:

```json
{
  "access":"<jwt>","refresh":"<jwt>","token_type":"Bearer","access_expires_in":300,
  "session_expires_at":"2026-12-14T12:00:00Z",
  "user":{
    "id":"<uuid>","phone":"+250781234567","display_name":"Aline",
    "role":"customer","is_phone_verified":true,"date_joined":"2026-12-13T12:00:00Z"
  }
}
```

Wrong credentials, unverified, suspended and absent accounts return the same generic 401. Public auth endpoints ignore stale Bearer headers so clients can recover/sign in again.

Private requests use `Authorization: Bearer <access>`. Access expires after at most five minutes. Sessions expire absolutely 24 hours after login by default. Refreshes do not extend that boundary; access expires sooner near the session boundary.

- `POST auth/refresh/` with `{"refresh":"<latest-refresh>"}` returns the same token/user shape and rotates refresh. Replace the stored pair atomically. Serialize refresh requests: concurrent reuse permits one success. Old refreshes return 401. Lost rotation responses require signing in again; refresh is not idempotent.
- `POST auth/logout/` with the latest refresh returns 204 and immediately revokes that session's access and refresh. Independent sessions remain valid. Reused/expired/revoked refreshes return 401. Clear local tokens on logout or refresh rejection. Clearing local storage during a network outage does not itself revoke the server session.
- Validation checks current activity, verification, password hash, account version, session revocation and expiry. Administrator role/status changes revoke prior sessions. Password hash changes independently invalidate old tokens.

## Password recovery

1. `POST auth/otp/request/` with `{"phone":"0781234567","purpose":"password_reset"}` → 202 generic challenge.
2. Display the code using the guarded local command.
3. `POST auth/password/reset/`:

```json
{"challenge_id":"<uuid>","code":"123456","new_password":"<new-strong-password>"}
```

200: `{"detail":"Password reset. Sign in with your new password."}`. Password change and revocation of **all** API sessions occur atomically. The challenge succeeds once. Verification codes cannot reset passwords. Weak new passwords return 400 without consuming a valid code. Recovery cannot activate/verify an unverified or suspended account.

## Profile

- `GET auth/me/` returns the authenticated user's object shown above.
- `PATCH auth/me/` with `{"display_name":"Aline"}` returns the updated object. Attempts to change phone, role, password, activity, staff/superuser flags or verification return 400. Caller-supplied IDs never select another account.

## Limits and simulator configuration

- Six-digit OTPs last five minutes, permit five validly formatted guesses, and succeed once. A new challenge replaces the previous challenge for the same phone/purpose.
- Persistent normalized-phone windows permit five OTP issuance requests (registration/resend/recovery combined) and ten login attempts per 15 minutes, counting successes too. Restarting the API does not reset them.
- All public auth routes additionally share a development cache limit of 30 requests/minute/IP. 429 includes `Retry-After`. Forwarded IP headers are not trusted. This cache limit is process-local and is not a production multi-worker abuse defense.
- Simulated issuance/confirmation return 503 if simulation is disabled. Startup rejects enabling it outside DEBUG mode. The fresh local initialization helper enables it explicitly; deployments default to disabled.

## Roles and staff administration

| Role | Scope |
| --- | --- |
| Customer | Own profile, assigned meters, claims/installations, mock purchases and receipts; reports later |
| Administrator | Account/staff/device administration, claims, registry/map, versioned tariffs and financial audit |
| Operator | Claim approval, registry/map and suspension/reactivation; incidents later; no account administration |
| Technician | Assigned jobs later; no account administration |

Reusable permissions: `IsCustomer`, `IsAdministrator`, `IsUtilityStaff` (administrator/operator), and `IsTechnician`. All require an active verified account. Framework superuser status never overrides business-role checks. Future meter/job routes must also filter by ownership/assignment; role checks alone do not authorize objects.

Bootstrap an administrator (password is prompted):

```powershell
uv run python backend/manage.py createsuperuser --phone +250781234560
```

Sign in at `/admin/` with phone/password. Only active verified administrators with the framework staff flag can enter. Create staff there; operators/technicians receive no administration access. New staff must verify through OTP, or an administrator can mark them verified following an explicit supervised prototype identity check. Creation/change actions have Django administration audit entries. Deletion is disabled; suspend accounts to retain history. Phone is read-only after creation.

Administrators can browse `/api/v1/docs/` and `/api/v1/schema/` after signing into `/admin/`, or use Bearer authentication. Only documentation routes additionally accept the admin session cookie. Application APIs require Bearer authentication. Swagger static assets require internet access.

Periodically run `cleanup_auth` and `flushexpiredtokens` to remove expired auth metadata and JWT tracking entries. The former retains at least a day of expired metadata; neither deletes users or active sessions.
