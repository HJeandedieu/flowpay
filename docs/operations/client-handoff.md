# Firmware, mobile and portal integration handoff

Status: Django backend and vanilla web portal/customer reference are implemented locally. React Native is owned by a separate developer; integrated ESP firmware/physical acceptance remain pending. See ../MOBILE_HANDOFF.md for the current team starting point.

Use the PC HTTPS base URL described in [deployment](pc-deployment.md). Export the live
authenticated `/api/v1/schema/`; the schema and [API contracts](../api/portal-v1.md) define
request/response shape. Display liters from integer mL and RWF from integer amounts.
Treat missing measurements and stale timestamps explicitly. Do not infer physical pump
state from a requested command or a paid receipt.

| Client | Required integration |
| --- | --- |
| Mobile | Phone/password and local OTP verification; refresh rotation; claim/manual consented pin; pending approval; summary every 5 seconds; usage/payments; unread notices every 15 seconds; payment/receipt tracking (interactive checkout unavailable); private incident upload/history/reopening |
| Portal | Branch-scoped metrics/registry/map; claim decisions; incident/technician workflow; commands/holds; grants/exceptions; reports/audit; administrator tariff/rule/alert-policy and device configuration controls |
| ESP | Separate credential; stable boot/sequence identity; cumulative integer counters and residual volume; 5-second telemetry; durable bounded queue; sequenced grant/command/config receipts persisted before ACK; local cutoff/safety independent of Wi-Fi |

Device financial rules are in [payment/device contract](../api/device-payment-contract-v1.md),
delivery in [control](../api/control-v1.md), and wire readings in [telemetry](../api/telemetry-v1.md).
An approved claim alone never enables supply. A paid callback creates pending credit;
only a device ACK marks it applied, and fresh reconciled telemetry confirms supply state.
Payment/configuration must never clear safety or utility holds. Restore persisted state
before relay activation; corrupt state and missing integrity checks must fail closed.

Alert policies at `GET/POST portal/alert-policies/` are backend warning configuration:
1–99 percent, default 10, immutable administrator versions, optional effective date now
through 30 days. Alerts and summaries use the effective processing-time policy. Existing
low/zero notices never repeat within one applied-credit cycle when policy changes.
Summary fields include `low_threshold_ml`, `low_threshold_percent` and policy version.
These warnings do not alter spendable credit or physical cutoff. Device hardware settings
are a separate acknowledged policy, not automatic adoption of backend detection rules.

Registry/map additionally accept exact case-insensitive `district`, `supply=enabled|disabled|unknown`
and fault codes (`none` or the telemetry fault enum). Supply filters require fresh observed
feedback; unknown includes missing/stale feedback. Fault filters reflect the latest reported
fault and should be displayed with freshness. Incident portal `severity` maps to the current
priority values `low|normal|high|critical`. Fleet metrics include pending meters and measured
in-window counter deltas. They do not extrapolate missing boundaries or unmeasured flow.

For a full rehearsal, follow AT-01–09 in the [acceptance checklist](../acceptance/stage-10.md):
register → claim → approve → map → zero-credit off → mock purchase/ACK → consume → low
warning → suspected leak → technician repair/verification → cutoff → top-up → offline,
reboot and reconnect. Record client versions, firmware calibration, network and actual
evidence. Complete the measurement template only from supervised observations.
