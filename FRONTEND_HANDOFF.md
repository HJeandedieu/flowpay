# CashWater frontend handoff

Read this alongside the SRS. The backend serves both mobile and portal through
`/api/v1/`. Use the API contracts for exact payloads and implemented behavior.

## Decisions to build around

- **Login:** Rwandan phone number + password; simulated OTP verification/recovery.
  Handle access-token expiry, refresh-token rotation and revoked sessions centrally.
- **Roles:** customer, administrator, operator or technician; one role per account.
  Operators are branch-scoped; technicians see assigned work; administrators are global.
  Backend authorization remains authoritative even when buttons are hidden.
- **Onboarding:** register → verify phone → claim meter → confirm installation details
  and consented GPS/manual pin → await utility approval. Registration alone does not activate a meter.
- **Units:** integer RWF and integer millilitres; convert mL to litres for display.
  Use backend tariff previews/receipts instead of calculating authoritative credit locally.
- **Payments:** payment success and device-applied credit are separate states.
  Show pending payment, failure, successful payment and credit-pending states clearly.
  Never mark credit applied from checkout success alone.
- **Supply:** requested, acknowledged and physically observed pump states differ.
  Show timestamps, stale/unknown states and restriction reasons. Missing data is not zero.
  A top-up cannot clear a safety lock or utility hold.
- **Retries:** preserve the same idempotency key when retrying the same purchase/action;
  generate a new key for a new action. Prevent accidental double submissions.
- **Notifications:** support unread/read state and use returned navigation targets.
  Low-credit warnings default to 10%, but display the backend's configured threshold.
- **Incidents:** support reports/photos, timelines and reopening. Technician completion,
  utility verification and final resolution are separate steps.
- **API handling:** use trailing slashes, Bearer authentication, pagination and structured
  errors. Fetch private photos through authenticated endpoints. Handle 401/403/404/409/429
  and network failures without treating them as successful actions.
- **Polling:** customer summary every 5 seconds; notifications every 15 seconds while
  active. Back off on failures and respect rate limits.

## Before connecting

Get the actual API base URL, demo accounts and authenticated OpenAPI schema from the
backend developer. The backend runs on their PC: `localhost` on your computer/phone
does not reach it. Browser origins must be allowlisted; LAN integration needs trusted HTTPS.
Keep the base URL configurable and never commit passwords, tokens or device credentials.

The supplied firmware is currently a standalone bench sketch, not an integrated device.
Use the backend simulator for development and label simulated data clearly. Real device,
client display and physical cutoff acceptance remain pending.

## Documents to request with this file

These relative links work in the project checkout; if sharing this file alone, also send
the referenced contracts or the exported schema.

- [Authentication](docs/api/authentication-v1.md)
- [Meter claims and installations](docs/api/devices-v1.md)
- [Customer summaries, history and notifications](docs/api/customer-v1.md)
- [Payments and receipts](docs/api/payments-v1.md)
- [Incidents and technician workflow](docs/api/incidents-v1.md)
- [Portal queries, configuration and reports](docs/api/portal-v1.md)
- [PC connection and HTTPS setup](docs/operations/pc-deployment.md)

Live schema: `GET /api/v1/schema/`; interactive documentation: `/api/v1/docs/`
(authentication required).
