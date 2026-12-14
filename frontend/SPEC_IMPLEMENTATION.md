# Functional specification implementation

Reference: `FlowPay_Frontend_Functional_Spec (1).md`, supplied 14 December 2026. FlowPay branding and the approved blue design are retained. Normal operation now uses the actual Django API; browser-local fixture mode requires an explicit server opt-in and selection. Backend test payments and OTP remain simulated capabilities.

## Implemented

- Public showcase: value proposition, onboarding journey, product previews, FAQs and registration/sign-in links.
- Authentication: phone/password registration and login, OTP verification/resend, password recovery, session expiry and role navigation.
- Customer: meter selection, balance/telemetry overview, unknown and stale states, installation claims with location consent, tariff preview, purchase confirmation, payment status/receipt/history, usage, notifications, account and photo reports.
- Utility: overview, registry/filtering, meter details, installation coordinates, claim review, incidents, payment reconciliation and CSV export. Administrator screens add provisioning, versioned configuration, staff updates and audit history.
- Technician: assigned jobs, acceptance, work start, evidence and completion. Utility verification and resolution remain separate.
- Shared: responsive layouts, focus handling, loading/empty/error states, pagination, page-local sorting, polling paused while hidden or editing, offline notices, structured errors, token refresh and retained payment action keys.
- Printable provisioning QR includes claim information, never the device credential. Camera scanning has manual-entry fallback.

## Contract decisions

The existing Django API governs behavior where the specification assumes additional capabilities:

| Area | Current implementation |
| --- | --- |
| Staff | Update by known UUID through the API; real listing and creation use Django admin. Simulator listing is local sample data. |
| Notifications | Customer endpoints only. Staff use incident queues. Mark-all iterates authorized records. |
| Claim secret | Shown at provisioning, consumed at submission and never returned in later reads. |
| Reclassification | No backend action exists; no pretend save is offered. |
| Supply | Requested, acknowledged and observed states remain distinct. Unavailable readings are labelled. Purchases do not clear safety holds. |
| Credit | Backend previews define volume. Payment success creates pending credit; device acknowledgement establishes applied credit. Unknown is not zero. |
| Location | Installation coordinates are not represented as detected leak coordinates. Consent and pin confirmation are required. |

Backend CORS exposes `Retry-After` so cross-origin clients can honor throttling.

## Verification

Browser checks cover registration/OTP, duplicate normalized phones, claim and approval, unknown balances, duplicate purchase submission, payment persistence, pending/applied credit, safety restrictions, reporting, branch/role denial, technician evidence, mobile overflow and error/offline states.

An isolated PostgreSQL/Django browser check exercises real authentication, provisioning, claim/approval, telemetry, tariff preview and purchase. It verifies that pending payment survives reload and does not increase applied credit before device acknowledgement. These are not hardware or real payment-provider acceptance tests.

## Remaining integration

- The supplied bench firmware still needs Wi-Fi/API integration, persisted grant delivery and acknowledgements. Physical-device and mobile-client acceptance are outstanding.
- Production payment and OTP delivery providers remain to be connected.
- The map is a labelled coordinate overview, not a street basemap. A tile provider, attribution and privacy/network policy are still needed.
- English is implemented; Kinyarwanda is marked forthcoming and needs reviewed translations.
- Camera recognition, permissions and geolocation need target-phone tests over trusted HTTPS. Manual entry is available.
- Production deployment, authentication storage review, monitoring, accessibility audit and broader browser/device testing remain.

See [README.md](README.md) for connection settings and verification commands.

## Task 1 update

See [implementation summary](../implementation/summary.md). Default browser-local operational fixtures have been replaced by the actual API launch path. FlowPay is the visible name, role navigation is corrected, and the unimplemented language selector has been removed. Legacy wire identifiers remain unchanged. Historical audit findings are preserved in audit/; no backend or simulator correction was made.
