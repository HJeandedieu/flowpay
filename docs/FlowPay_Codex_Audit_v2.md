# FlowPay — evidence-first implementation and visual audit (read-only)

You are the Codex agent with access to the FlowPay repository. The school presentation is December 15, 2026. A separate reviewer will use your evidence to plan precise production-quality frontend changes. Do not implement fixes in this task. Your output must make the real UI and actual API behavior understandable without repository access.

## 0. Ground rules
- Locate the repository root, all applicable AGENTS.md files, and `docs/FlowPay_SRS_v1_0.docx` (or equivalent). Extract the SRS text with an available local reader; if unavailable, report that and continue against available evidence. SRS requirements are expected behavior; actual routes and contracts must come from code/schema/runtime.
- Do not change application source, dependencies/lockfiles, tracked configuration, migrations, firmware or existing user changes. Write reports/artifacts inside `audit/`; normal temporary build outputs are permitted if necessary and do not modify tracked source. Record git status before and after. Never reset or clean the repository.
- Only use an isolated local/test database, isolated services, test accounts and simulated devices. Verify the target environment before running migrations, tests or mutations. No real payment, physical pump/relay command, production service, shared database reset, or shutting down shared processes. If isolation cannot be established, mark runtime tests BLOCKED and continue static inspection. Use browser request interception or stop only your own isolated service for UI error tests, and label injected states.
- Redact secrets, tokens, cookies, credentials, claim codes, real names, contacts and exact real GPS locations. Use synthetic test locations. Do not export raw .env, database dumps, auth storage, full network traces or unreviewed logs. Sanitize copied source, metadata and screenshots before packaging.
- Distinguish VERIFIED (actually executed and observed, with evidence), CODE ONLY (static inspection), UNKNOWN (insufficient evidence). Additionally mark PASS / FAIL / BLOCKED for attempted tests, NOT APPLICABLE where justified. Explicitly distinguish real backend with required simulated payment from hardcoded UI fixtures; simulator tests are not physical hardware proof.
- Prioritize the critical presentation path first. Do not get stuck exhaustively reviewing endpoints or generating screenshots of obscure routes before producing useful findings. Write reports incrementally and keep partial evidence even when blocked. No invented screenshots, fake test results or invented API fields.

## 1. First pass — project map and baseline
Create `audit/01-overview.md` and start `audit/00-summary.md` immediately:
- Actual repo structure, backend/web/mobile/firmware directories, runtime and dependency versions, package manager, entry points, dev/build/test commands, environment variable names only, and service topology. Note whether current mobile implementation is native, web, Expo or another stack. Include branch, commit hash, sanitized recent commit summaries and changed-file names, without unrelated diffs.
- Report actual ability to start each app on isolated test services. Record exact sanitized commands, exit status and relevant errors. Discover existing test accounts/seed procedures without copying credentials into artifacts. Do not install unnecessary dependencies or change lockfiles.
- Inventory reachable routes/screens, role guards, navigation, API client and state management; identify frontend roots and relevant code paths. Identify existing design tokens, theme, fonts, icons, component libraries and assets.
- Run the available fast lint/typecheck/build commands as safe; report missing scripts or failures. Record baseline screenshots of the most important loaded screens before further tests.

## 2. Demo path FIRST — end-to-end evidence
Write `audit/04-demo.md` with one row per SRS §12.2 step:
`Step | role | route/screen | action | expected | observed | PASS/FAIL/BLOCKED | evidence ID/path | backend/simulator/hardcoded | blocker`

Attempt in order, using correct roles and an isolated simulator only:
1. Register/sign in and claim a provisioned meter, with consent and map pin.
2. Administrator/operator approval as actually authorized; customer sees correct activation; utility map opens correct installation.
3. Zero credit: supply authorization off; show whether actual physical state is unknown or simulator-reported.
4. Mock purchase: preview real tariff/amount; payment pending/success/failure and distinct grant pending/applied states; receipt with reference; duplicate request/callback must not create duplicate credit (existing safe test path only).
5. Simulated measured consumption: compare actual API values and displayed remaining L, flow and history; distinguish stale data.
6. Suspected leak/other incident: evidence, status, installation location and notifications. No fabricated confirmed leak.
7. Technician workflow: assign, accept/start, add evidence, resolve, customer tracks status; confirm restricted access with test users.
8. Simulated credit cutoff: distinguish requested/acknowledged/observed state.
9. Top-up restores authorization only if other conditions permit; hold must not be overridden.
10. Offline/recovery: freshness, reconnect and reconciliation; no unverified physical claims.

Use existing supported test hooks/fixtures only. If a prerequisite fails, record it, then use a safe existing fixture to test later steps independently if possible. Do not modify source or pretend the full chain passed. Reference AT-01–AT-09 and SRS acceptance targets; do not claim hardware tolerances, latency targets or 20-trial passes without actual measurements.

## 3. Visual evidence — running applications
Create `audit/screenshots/` and `audit/05-screens.md`. Capture priority screenshots during step 2 rather than waiting until all static analysis is done.
- Web at 1366×768: login, fleet dashboard, registry/details, map, approvals, incident detail/assignment, technician worklist/detail, transactions/grants and other actual routes.
- Mobile: login/register/claim/approval, Overview, Usage, Buy Water/confirmation/receipt, Reports/detail, Account and notifications. Prefer an available native emulator; label device/OS and dimensions. Expo web or a browser viewport is explicitly web-only evidence. Capture native blockers and manual capture instructions if needed.
- Priority mobile/responsive views at approximately 390×844; check 1366×768 web views for clipping. Include menus, validation errors and important modals.
- Capture loaded/empty/loading/error/stale/offline states where safely reproducible; use isolated fixtures or browser network interception and disclose the method. Never label an injected fault as an observed hardware failure.
- After demo-path screenshots, expand to all other reachable routes/roles/states as feasible. Index every omitted route/state and reason instead of treating omissions as passes.
- Name screenshots consistently, e.g. `web-operator-fleet-1366x768-loaded.png`. Save PNGs of the running UI, not generated mockups. Do not alter layout to improve evidence. Redact only confidential information, or recapture with safe test data.
- Each index row: screenshot ID | path | route | role | viewport/device | data/state source | visible problems | related source files. Check typography, hierarchy, spacing, density, overflow, navigation, contrast, alignment, repeated generic components, status semantics and actions. Note whether screenshot actually supports each finding.

## 4. API truth and integration audit
Write `audit/02-api.md`:
- Inventory actual backend endpoints with method/path, authorization and roles, request/response field examples sanitized, pagination, error contracts, idempotency behavior and consumer (web/mobile/neither). Capture existing OpenAPI schema as `audit/openapi.json` only if safe and available without source changes.
- Map actual models and enums for roles, activation/connectivity/supply, payments/grants, commands, incidents, notifications. Identify mismatches between SRS, frontend types and actual backend. Include exact source file and line/symbol.
- Trace the demo-path network requests with sanitized status codes, timing and representative response shapes; do not export tokens or raw HAR files. Identify hardcoded data, ignored API fields, wrong routes, unit conversions and unsafe optimistic states.
- Run relevant existing backend tests only in a verified isolated environment; report test counts, failures, commands and boundaries. Verify authorization negative cases when safe. Never infer that a route existing means it works.

## 5. Requirements matrix and quality review
Write `audit/03-requirements.md`: one row for every FR-01–FR-61 and NFR-01–NFR-12 (73 rows).
`ID | M/S/F | requirement summary | backend | web | mobile | firmware (if applicable) | overall status | verification level | evidence/file:line | demo impact`
Use statuses working / partial / required simulation / hardcoded mock / missing / unknown / not applicable, distinguishing required simulated integration from unsupported functionality. Record waivers only if actually documented. Prioritize M; S/F are not blockers merely because absent.

Write `audit/06-quality.md` with concrete code and screenshot references:
- UI design system inventory: actual colors, typography, spacing, icon libraries, component variants, page patterns, responsiveness and a concise assessment of the current visual identity.
- Dead controls, placeholders, fake metrics, missing states, inconsistent status language, forms, duplicate submits and accessibility. List each issue with user impact, route, file and line/symbol.
- API/state correctness: auth/session expiry, role guards vs backend enforcement, polling/cache invalidation, stale/offline handling, race conditions and unsafe optimistic behavior. Review credentials/location handling without revealing secrets.
- Build, lint, typecheck, existing tests and runtime warnings/errors; baseline vs unknown. Stage risks: network-dependent map/fonts/assets, wrong localhost URLs for native mobile, CORS, token expiry and unreliable launch/reset steps. Test map and assets under safe degraded network conditions if possible.

## 6. Prioritized fixes — recommendations only
Write `audit/07-plan.md`:
- P0: broken critical demo path, materially misleading states, authorization/safety issues, startup/build blockers.
- P1: unfinished mandatory workflows, poor visual hierarchy, inconsistent navigation/components, missing meaningful feedback.
- P2: polish not needed for a reliable demo. Do not propose adding S/F features as urgent fixes.
- Each issue: ID | priority | impacted role/route | evidence | root cause (or hypothesis) | exact files/symbols | smallest reasonable fix | dependencies | acceptance check | rough effort/risk. Separate verified bugs from suspected problems. Include a screen-by-screen ordering and shared-component work only where justified. No implementation.

## 7. Package handoff
Finish `audit/00-summary.md`: current stack, demo readiness based on actual evidence, top 10 risks, critical blockers, working flows, visual assessment, screenshot index links, unverified areas and highest-priority next task. Include how to reproduce the tested flow safely and known limitations.

Create `flowpay-audit.zip` containing audit reports and screenshots. Keep this first handoff lean; optionally create a separate `audit-source.zip` of relevant sanitized frontend source, manifests/lockfiles and configuration templates if needed for exact fixes. No .git, dependencies, build outputs, caches, database dumps, private keys, credentials, device IDs tied to real installations, personal data or raw session/network data. Inspect archive contents for secrets and sensitive information before reporting it safe to share. If the archive exceeds 25 MB, split docs/screens/source into separate archives. Use the audit output folder for temporary packaging if needed and report final paths and sizes. Preserve partial outputs if blocked.

Final agent response: report the main summary path, archive path(s), pass/fail/blocked counts for demo steps, key P0 findings, screenshot coverage (including native vs web) and whether any tracked files changed. Do not claim readiness or make up results. Stop after the audit; wait for the reviewer to issue focused implementation tasks.
