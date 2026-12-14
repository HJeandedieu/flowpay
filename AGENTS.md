# FlowPay — repository engineering instructions

## Scope and authority
- Product name: FlowPay. Preserve existing device IDs, database identifiers and API contracts even if they contain legacy CashWater/CW names.
- Read `docs/FlowPay_SRS_v1_0.docx` (or the existing equivalent SRS) before work. FP-SRS-001 v1.0 defines mandatory (M), extension (S), and future (F) requirements. The implemented backend is authoritative for actual API contracts. Report discrepancies rather than inventing routes or changing requirements.
- The immediate goal is the December 15, 2026 school demonstration: a production-quality frontend for an explicitly simulated utility/payment environment, not a certified public-water deployment.
- Preserve the existing backend, firmware, database, authentication contracts, working frontend flows, framework and package manager. Do not modify backend or firmware without explicit approval. Do not overwrite existing user changes. Keep changes narrow and justified.
- Focus on M requirements and SRS §12.2. Do not add speculative features or unnecessary dependencies.
- During an audit-only task, do not implement any of the following design or code changes; report deviations instead.

## Truthful data and domain state
- All operational data comes from the existing backend; no hardcoded balances, charts, transactions, map pins, incidents, or invented telemetry in normal application views. Clearly separated test fixtures and simulators are permitted in isolated testing.
- Mock payments and the simulated utility portal are intentional SRS requirements. Use existing backend mock-payment flows and identify test payments and simulated utility context clearly. Never request real payment PINs or claim official WASAC integration. Do not fabricate a callback or credit grant in the client.
- Store and exchange amounts and volume according to the actual API contract; the SRS specifies integer RWF and mL. Format display as RWF, L, and L/min. Preserve precision, distinguish zero from unknown, and show local times in Africa/Kigali.
- Distinguish activation, connectivity, supply authorization, commanded state and confirmed physical state. Unknown or stale physical state must never be presented as verified flow. Do not infer a stopped pump merely from lost connectivity; the device may continue enforcing previously applied credit offline.
- Separate payment status (pending, successful, failed, expired when supported) from grant status (issued/pending, applied, exception). A payment success does not establish applied credit or restored supply. No optimistic updates for credit, pump commands, approvals or other safety-sensitive actions.
- Display suspected leaks as suspected; installation map pins are not exact leak locations. Preserve backend-supported incident transitions, evidence and roles.
- Display last successful update and freshness, reconnect or refresh using the existing protocol, with bounded retry/backoff. Never invent WebSocket support or a polling interval inconsistent with the actual backend. The SRS proposes five-second device updates and a 20-second offline threshold; prefer actual configured values and report gaps.

## Application structure and UX
- Customer app: sign in/register, claim and approval status, Overview, Usage, Buy Water, Reports, Account; secondary payment confirmation, receipt, notifications, incident details and help as supported.
- Utility portal: role-appropriate overview, meter registry/details, installation map, claims, incidents, technician assignments, payments/grants/reconciliation, policies and audit events. Technicians see only assigned work. Administrators configure policy, operators monitor and triage. Verify actual backend permissions rather than inventing access.
- Customer home prioritizes applied water credit, supply availability, pending credit and an actionable next step. Utility home prioritizes fleet health and exceptions; technician home prioritizes assigned work and next action.
- Every data view handles loading, empty, failure/retry, success, and stale/offline where applicable. Preserve useful last-known data with explicit freshness where appropriate. Distinguish access denied from missing or empty data.
- Every exposed button, link, menu, search, filter, form and export must work, or be honestly disabled with a reason. Do not hide mandatory missing functionality as a substitute for implementation; report blockers.
- Forms have visible labels, useful inline validation, pending state, duplicate-submit protection and accurate success/failure feedback. Reuse backend idempotency support for purchases; do not blindly retry unsafe mutations.
- Use a stable navigation shell, consistent page titles, accessible dialogs, actionable error messages and clear status labels. Keep state across relevant navigation where safe.

## Visual baseline (provisional; validate against actual screens before redesign)
- Retain Claude's proposed light utility aesthetic unless the reviewer approves a better fit with existing brand assets. Centralize tokens within each frontend using its existing styling system.
- Canvas #F3F6F8; surface #FFFFFF; primary text #10222E; brand #0B6E8A; success #1E7A4C; warning #B25E00; critical #B3261E. Derive neutral/muted/border/focus tokens with accessible contrast; never rely on color alone. Status colors communicate status, not decoration.
- IBM Plex Sans if already available or safely bundled; use a reliable local/system fallback. Tabular numerals for financial and metering values. No runtime font fetch dependency for the demo.
- Use a 4px spacing scale, restrained borders/shadows, clear hierarchy and consistent control sizes. Prefer compact operational tables and charts with units, readable axes and actual data. Mobile uses focused summaries and touch targets of roughly 44px or larger. Avoid decorative gradients, emoji icons, excessive rounding, repetitive card grids and generic marketing copy inside dashboards.
- Web: validate 1366×768 and 390×844; no horizontal page overflow. Tables may scroll within a bounded container or adapt to cards. Native mobile: test a representative phone, safe areas, keyboard avoidance and scrolling; Expo web is not native proof.
- Keyboard navigation, visible focus, semantic labels and accessible contrast. Respect reduced motion where applicable.

## Code quality and boundaries
- Follow actual repository conventions. Keep shared API client, authentication, error handling, typed contracts, formatters, status mappings and reusable UI components consistent rather than duplicating them.
- Do not silently catch errors, suppress type/lint failures, hardcode tokens or log sensitive data. Prevent unauthorized access server-side; frontend guards are UX only. Preserve secure session behavior and keep exact locations role-restricted.
- Avoid unbounded polling, duplicate requests, stale response overwrites and subscription leaks; clean up effects on navigation/unmount. Do not bypass TLS or authentication for convenience.
- No destructive database operations or real hardware commands during automated audits/tests. Use an isolated local database and explicitly identified simulator/test fixtures. Do not send real payments or expose credentials, personal information, or exact real GPS in logs/screenshots.

## Definition of done
- Compare each changed screen to relevant SRS IDs and actual API contracts. Run available lint, typecheck, tests and builds; distinguish newly introduced failures from baseline issues.
- Verify actual running screens with authorized test accounts, responsive layouts and meaningful data states. Capture before/after evidence and exact commands/results. Native and hardware claims need separate evidence.
- Verify the §12.2 demo path in order: register → approve → map pin → zero-credit pump off → mock purchase → measured flow and balance reduction → suspected leak → technician workflow → credit cutoff → top-up restores authorization → offline/recovery.
- No feature is complete merely because it renders or compiles. Explicitly list unverified checks, blockers, remaining M gaps and any supervisor-approved waivers. Never claim real production readiness from simulated evidence.


## Implementation workflow and current scope
- Canonical repository instructions are in this AGENTS.md. AGENT.md is preserved as the earlier instruction source.
- Read docs/FlowPay_Implementation_Playbook.md before implementation. Its final visual system replaces provisional visual guidance where they differ; retain the existing self-hosted Inter and vanilla frontend. Apply numbered tasks only when requested.
- Current authorized implementation: final sprint, Tasks 4 and 5 together. Tasks 1–3 local source are authoritative. No GitHub restore/push, backend/firmware/contracts rewrite or physical hardware actions. Investigate simulator persistence in isolation; document rather than broadly modify it.
- Preserve all backend, simulator, firmware, database and API contracts. Report the Windows simulator persistence issue separately; no simulator correction is authorized here.
- GitHub is an optional private source backup explicitly requested by the user; local startup, tests and operation must not require Git, GitHub or remote deployment. Never commit live credentials, database files, caches or private runtime state.
- Keep legacy CASHWATER_CONFIG, cw-* browser keys, database names, CW device IDs and wire/API identifiers for compatibility. Scope stored sessions to the configured API or explicitly enabled local fixture mode.

## Current team handoff
- The user authorized packaging and pushing the authoritative local progress to the existing repository for the React Native team. This overrides earlier task-specific no-push instructions for this handoff.
- Keep private local databases, passwords, tokens, device/provider secrets, simulator state and raw test traces out of Git and release archives. Do not restore the old remote baseline over local work.
- Read docs/MOBILE_HANDOFF.md for current integration status. The separate mobile developer owns the React Native app; backend API contracts remain unchanged.
