# Mandatory requirement evidence matrix

Source: [CashWater SRS v1.0](../../CashWater_SRS_v1.0.pdf). Reviewed 14 December 2026.

Automated evidence means backend or simulator coverage, never physical proof. Client
screens, real firmware, TLS trust and supervised measurements remain pending because the
ESP/mobile/portal implementations were unavailable. No supervisor waiver has been granted.

| Requirement | Automated evidence | Remaining acceptance |
| --- | --- | --- |
| FR-01 | [Authentication and object permissions](../../backend/tests/test_accounts.py) | Real-client rehearsal pending; backend automated |
| FR-02 | [Authentication and object permissions](../../backend/tests/test_accounts.py) | Real-client rehearsal pending; backend automated |
| FR-03 | [Provisioning, ownership and lifecycle](../../backend/tests/test_devices.py) | Real-client rehearsal pending; backend automated |
| FR-04 | [Provisioning, ownership and lifecycle](../../backend/tests/test_devices.py) | Real-client rehearsal pending; backend automated |
| FR-05 | [Provisioning, ownership and lifecycle](../../backend/tests/test_devices.py) | Real-client rehearsal pending; backend automated |
| FR-06 | [Provisioning, ownership and lifecycle](../../backend/tests/test_devices.py) | Real-client rehearsal pending; backend automated |
| FR-07 | [Provisioning, ownership and lifecycle](../../backend/tests/test_devices.py) | Real-client rehearsal pending; backend automated |
| FR-08 | [Provisioning, ownership and lifecycle](../../backend/tests/test_devices.py) | Actual mobile/portal integration and rendering pending |
| FR-09 | [Provisioning, ownership and lifecycle](../../backend/tests/test_devices.py) | Real-client rehearsal pending; backend automated |
| FR-11 | [Summaries, history and persisted alerts](../../backend/tests/test_notifications.py) | Actual mobile/portal integration and rendering pending |
| FR-12 | [Summaries, history and persisted alerts](../../backend/tests/test_notifications.py) | Actual mobile/portal integration and rendering pending |
| FR-13 | [Summaries, history and persisted alerts](../../backend/tests/test_notifications.py) | Actual mobile/portal integration and rendering pending |
| FR-14 | [Summaries, history and persisted alerts](../../backend/tests/test_notifications.py); [Stage 10](../../backend/tests/test_release.py) | Actual mobile/portal integration and rendering pending |
| FR-15 | [Summaries, history and persisted alerts](../../backend/tests/test_notifications.py) | Actual mobile/portal integration and rendering pending |
| FR-16 | [Customer incidents and reopening](../../backend/tests/test_incidents.py) | Actual mobile/portal integration and rendering pending |
| FR-17 | [Customer incidents and reopening](../../backend/tests/test_incidents.py) | Actual mobile/portal integration and rendering pending |
| FR-18 | [Profile and access](../../backend/tests/test_accounts.py) | Actual mobile/portal integration and rendering pending |
| FR-21 | [Payment/callback/ledger integrity](../../backend/tests/test_billing.py) | Real-client rehearsal pending; backend automated |
| FR-22 | [Payment/callback/ledger integrity](../../backend/tests/test_billing.py) | Real-client rehearsal pending; backend automated |
| FR-23 | [Payment/callback/ledger integrity](../../backend/tests/test_billing.py) | Real-client rehearsal pending; backend automated |
| FR-24 | [Grant delivery, control and reconciliation](../../backend/tests/test_operations.py) | Actual ESP execution pending |
| FR-25 | [Grant delivery, control and reconciliation](../../backend/tests/test_operations.py) | Real-client rehearsal pending; backend automated |
| FR-26 | [Grant delivery, control and reconciliation](../../backend/tests/test_operations.py) | Actual ESP execution pending |
| FR-27 | [Grant delivery, control and reconciliation](../../backend/tests/test_operations.py) | Real firmware/hardware pending |
| FR-28 | [Grant delivery, control and reconciliation](../../backend/tests/test_operations.py) | Actual ESP execution pending |
| FR-29 | [Grant delivery, control and reconciliation](../../backend/tests/test_operations.py) | Actual ESP execution pending |
| FR-31 | [Device contract and persistent simulator](../../backend/tests/test_simulator.py) | Real firmware/hardware pending |
| FR-32 | [Device contract and persistent simulator](../../backend/tests/test_simulator.py) | Real firmware/hardware pending |
| FR-33 | [Device contract and persistent simulator](../../backend/tests/test_simulator.py) | Real firmware/hardware pending |
| FR-34 | [Device contract and persistent simulator](../../backend/tests/test_simulator.py) | Real firmware/hardware pending |
| FR-35 | [Device contract and persistent simulator](../../backend/tests/test_simulator.py) | Real firmware/hardware pending |
| FR-36 | [Device contract and persistent simulator](../../backend/tests/test_simulator.py) | Real firmware/hardware pending |
| FR-37 | [Device contract and persistent simulator](../../backend/tests/test_simulator.py) | Real firmware/hardware pending |
| FR-38 | [Device contract and persistent simulator](../../backend/tests/test_simulator.py) | Real firmware/hardware pending |
| FR-40 | [Fault evidence and technician workflow](../../backend/tests/test_incidents.py) | Real-client rehearsal pending; backend automated |
| FR-41 | [Fault evidence and technician workflow](../../backend/tests/test_incidents.py) | Real-client rehearsal pending; backend automated |
| FR-42 | [Fault evidence and technician workflow](../../backend/tests/test_incidents.py) | Real-client rehearsal pending; backend automated |
| FR-43 | [Fault evidence and technician workflow](../../backend/tests/test_incidents.py) | Real-client rehearsal pending; backend automated |
| FR-44 | [Fault evidence and technician workflow](../../backend/tests/test_incidents.py) | Real-client rehearsal pending; backend automated |
| FR-45 | [Fault evidence and technician workflow](../../backend/tests/test_incidents.py) | Real-client rehearsal pending; backend automated |
| FR-46 | [Fault evidence and technician workflow](../../backend/tests/test_incidents.py) | Real-client rehearsal pending; backend automated |
| FR-47 | [Fault evidence and technician workflow](../../backend/tests/test_incidents.py) | Real-client rehearsal pending; backend automated |
| FR-50 | [Portal scope, reporting and configuration](../../backend/tests/test_portal.py); [Stage 10](../../backend/tests/test_release.py) | Actual mobile/portal integration and rendering pending |
| FR-51 | [Portal scope, reporting and configuration](../../backend/tests/test_portal.py); [Stage 10](../../backend/tests/test_release.py) | Actual mobile/portal integration and rendering pending |
| FR-52 | [Portal scope, reporting and configuration](../../backend/tests/test_portal.py) | Actual mobile/portal integration and rendering pending |
| FR-53 | [Portal scope, reporting and configuration](../../backend/tests/test_portal.py); [Stage 10](../../backend/tests/test_release.py) | Actual mobile/portal integration and rendering pending |
| FR-54 | [Portal scope, reporting and configuration](../../backend/tests/test_portal.py) | Actual mobile/portal integration and rendering pending |
| FR-55 | [Portal scope, reporting and configuration](../../backend/tests/test_portal.py); [Stage 10](../../backend/tests/test_release.py) | Actual mobile/portal integration and rendering pending |
| FR-56 | [Portal scope, reporting and configuration](../../backend/tests/test_portal.py) | Actual mobile/portal integration and rendering pending |
| FR-57 | [Portal scope, reporting and configuration](../../backend/tests/test_portal.py) | Actual mobile/portal integration and rendering pending |
| FR-58 | [Portal scope, reporting and configuration](../../backend/tests/test_portal.py); [Stage 10](../../backend/tests/test_release.py) | Actual mobile/portal integration and rendering pending |
| FR-59 | [Portal scope, reporting and configuration](../../backend/tests/test_portal.py); [Stage 10](../../backend/tests/test_release.py) | Actual mobile/portal integration and rendering pending |

| Mandatory NFR | Evidence / status |
| --- | --- |
| NFR-01–02 | 20+20 API observation trials in [simulator evidence](evidence/stage10-simulator.json); rendered client latency on the stable LAN remains pending. |
| NFR-03 | Three pours ≥500 mL and ±5% tolerance: pending real calibrated hardware. |
| NFR-04 | Ten physical cutoff trials ≤1 second with residual volume: pending. |
| NFR-05 | Persistent simulator recovery/duplicate-credit tests pass; physical offline/reboot pending. |
| NFR-06 | Authentication, scopes, malformed/replay tests and CORS/proxy tests; [deployment configuration](../operations/pc-deployment.md). Actual LAN TLS/CA trust remains pending. |
| NFR-07 | Claim consent/manual pin and scoped location/upload tests; device client permission screens pending. |
| NFR-08 | Structured API units/states/errors available; mobile/desktop accessibility and layout pending. |
| NFR-09 | Modular services, migrations, locked setup, API/runbook docs and regression suite. |
| NFR-10 | Low-voltage circuit, dry enclosure, supervised collection and physical emergency power-off pending. |

FR-10, FR-19, FR-39, FR-48, FR-60 and NFR-11 are Should requirements; FR-20, FR-30,
FR-49, FR-61 and NFR-12 are Future requirements. They are not marked mandatory acceptance
passes. Credential rotation/protected configuration have partial Should coverage; relocation,
replacement migration, localization, SMS/USSD, regulated billing, firmware updates, shared
outage inference, GIS and the optional load/production review remain outside this prototype gate.

Release requires each remaining mandatory item to be verified with saved evidence or
explicitly waived by the supervisor with name, date, requirement, rationale and limitation.
Unavailable equipment is a pending item, not an implicit waiver.
