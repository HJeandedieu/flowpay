# Customer summaries, history and notifications — Stage 7

Base path: `/api/v1/`. Use a verified customer Bearer session. New customer-only routes
reject staff/device credentials; existing payment/profile routes retain their earlier
role permissions. Unrelated records return 404. Timestamps are UTC,
volume is integer mL, flow is decimal L/min, and money is integer RWF.

## Routes

| Method and route | Result |
| --- | --- |
| `GET meters/{meter_id}/summary/` | Current owner's meter, balances, daily usage and supply/status context |
| `GET meters/{meter_id}/usage/` | Own installation's observed usage with period/coverage metadata |
| `GET payments/` | Own payment history, including previous installations |
| `GET notifications/` | Own paginated notifications |
| `GET notifications/unread-count/` | Unread count and 15-second polling guidance |
| `POST notifications/{notification_id}/read/` | Empty JSON object; mark read idempotently |
| `GET customer/privacy/` | Own profile, stored-data categories, access explanation and navigation routes |
| `GET/PATCH auth/me/` | Existing profile read/display-name update |

Read state persists. Repeating a read request returns the original `read_at`; a different
customer cannot read or mark the notification. List filters are `unread=true|false`,
`kind=low_credit|zero_credit|topup_applied|offline|incident`, `page` and `page_size`.
Pagination defaults to 25 and caps at 100. Notification content/source/recipient are immutable;
only the first read receipt can be added.

## Summary

Optional `timezone` defaults to `Africa/Kigali`. The response includes:

- `meter`: the existing scoped meter representation, with activation, connectivity,
  desired supply, freshness, reported commanded/observed state and location/installation.
- `reported_credit_ml`, `credit_source`, `credit_reported_at`, `credit_verified`: the
  latest applicable telemetry or newer validated grant-ACK balance. `credit_source` is
  `telemetry`, `acknowledgement` or `none`. A newer ACK can update balance before telemetry
  arrives, without implying fresh flow measurements or physical supply confirmation.
- `pending_credit_ml`: issued, unapplied grants for the current installation. Pending
  payments and held/exception grants are not usable credit.
- `flow_lpm`, `measurement_at`, `received_at`: last eligible telemetry, distinct from ACK time.
- `supply_authorized`, `disable_reasons`, `warning_baseline_ml`, `low_threshold_ml`.
- `today_usage`: the usage structure below for the selected timezone's current calendar day.
- `generated_at`, `poll_after_seconds` (5).

Known disable reasons include inactive activation, missing/stale measurement, awaiting verified
telemetry, unverified credit, zero credit, local safety lock, device fault, utility hold,
reconciliation and supply not requested. Reasons explain backend eligibility. A fresh verified
balance or a notification never proves a physical pump state. `meter.supply_state` remains
unknown without fresh independent `pump_observed` feedback. Summary reads serialize on the
meter row so concurrent payment/ACK/lifecycle changes cannot double-count pending and applied credit.

## Calendar history

Usage accepts `period=day|week|month` (default day), optional `date=YYYY-MM-DD`, and
`timezone=<IANA name>` (default `Africa/Kigali`). Date defaults to today in that timezone.
Weeks start Monday; months are calendar months. Boundaries use local midnight converted
to UTC, including daylight-saving changes. Invalid zones/dates/unknown selectors return 400.

Usage defaults to the customer's most recent installation for that meter, including an
ended installation. Optional `installation_id=<UUID>` selects another owned installation.
Former owners retain their own usage; they cannot read the next owner's installation or
current summary. Responses include installation ID and `installation_ended`.

Payment history adds the same optional period/date/timezone filters to existing meter,
status and timestamp filters. If `period` is absent, the existing all-history behavior is
preserved. Date/timezone require a period; period filters cannot be combined with
`created_from`/`created_to`. Payment selection is half-open: `start <= created_at < end`.
The paginated response includes `window` when a period is selected. It still returns
frozen quotes, statuses, receipts and applied/pending credit as documented in [payments-v1.md](payments-v1.md).

Usage returns:

```json
{
  "window": {
    "period": "day", "timezone": "Africa/Kigali", "date": "2026-12-13",
    "start": "2026-12-12T22:00:00Z", "end": "2026-12-13T22:00:00Z"
  },
  "observed_volume_ml": 4500,
  "chargeable_volume_ml": 4500,
  "residual_volume_ml": 0,
  "reading_count": 12,
  "incomplete": true,
  "reasons": ["missing_boundary_readings", "period_in_progress"],
  "data_stale": false,
  "first_observation_at": "2026-12-13T10:00:00Z",
  "last_observation_at": "2026-12-13T10:01:00Z",
  "unallocated_daily_volume_ml": 0,
  "days": []
}
```

The example omits the actual daily bucket. Each day includes measured total/chargeable/residual
volume, usable reading count, incomplete flag and reasons. Values come from nonnegative
cumulative differences between ordered readings with usable timestamps inside the selected
window. The exact closing boundary reading may establish the final interval; it is not
counted as consumption in the next period. No estimated interpolation is used.

Missing boundary readings, no measurements, unsynchronized/invalid/regressing device clocks,
telemetry gaps, partial installation periods and periods still in progress are explicit.
An empty/incomplete period's numeric zero does not prove no consumption. Cumulative deltas
can establish volume across an offline gap, while timing coverage stays incomplete. When
an interval crosses midnight without a reading on the boundary, whole-window volume remains
measured but its day allocation is unknown: `unallocated_daily_volume_ml` reports that amount.
Current periods with old measurements are marked stale. Missing retained history is incomplete;
these APIs do not manufacture daily totals after raw telemetry has been pruned.

## Credit alerts and persistence

Only a validated applied grant starts/re-arms the warning cycle. The baseline is the ACK's
`credit_after_apply_ml`, including pre-existing credit. A 5-L top-up with 1 L remaining
therefore establishes 6 L and a 600-mL low threshold. Comparison uses integer arithmetic:
`remaining_ml * 10 <= baseline_ml`. Fractional-mL thresholds are rounded down for display.

Low credit and zero credit are distinct events, each sent once per acknowledged top-up cycle.
A single observation jumping directly to zero creates both alerts once. Initial zero before
any purchase and unverified/issued-only credit do not create exhaustion alerts. New top-ups
re-arm the cycle; duplicate ACKs, telemetry, replay jobs and restarts do not.
ACKs provide the baseline and current credit even if telemetry is delayed. Older queued
readings cannot trigger the new cycle's warning. Source changes and notifications commit
together: failures roll back flags and source acceptance so retries can complete safely.

Notifications carry UUID ID, kind, title/message, structured `data`, `target`, `occurred_at`,
`created_at` and nullable `read_at`. Credit alerts navigate using:

```json
{"screen":"purchase","meter_id":"CW-0001","installation_id":"<owned installation UUID>"}
```

Targets are navigation only; payment still requires normal authorization and signed capture.
After reassignment, old notifications remain visible to their recipient but their target
falls back to notification detail instead of the new owner's current meter/purchase flow.

Offline notices are deduplicated per outage. They describe communication interruption,
not physical cutoff. Device fault/safety reports create one incident-type notice per fault
episode. The internal `incident_update` integration accepts a stable committed event ID,
incident ID and transition for Stage 8; duplicate events deduplicate while later transitions
can notify again. Stage 8 now supplies actual incident records, triage, work evidence and technician workflows; see [incidents-v1.md](incidents-v1.md).

## Running locally

After migrating, normal telemetry and ACK processing publish notifications transactionally.
Run the existing offline worker alongside the API:

```powershell
uv run python backend/manage.py mark_offline_devices --watch --interval 5
```

Replay/recover durable sources after startup or an upgrade:

```powershell
uv run python backend/manage.py process_notifications
```

Replay is idempotent and preserves read receipts. These are stored in-app notifications;
mobile/portal clients poll summaries every 5 seconds and unread/list notifications roughly
every 15 seconds while active, with normal backoff on 429/network failure. There is no
SMS/push delivery or implied physical hardware guarantee.

Stage 8 routes device safety reports through real deduplicated incident records instead of a separate generic safety notice. Incident status/recurrence notifications use protected incident navigation. Offline incident creation reuses the existing outage notice.

## Stage 10 warning policy and retention

The default remains 10%, now set by an immutable effective administrator alert policy.
Summaries expose `low_threshold_percent` and `low_threshold_policy_version`; threshold mL
and notifications use the same current processing-time policy. Existing notices are not
reissued within the applied-credit cycle. Historical notification data keeps the percent
and version that produced it. This does not modify spendable balance or safety/cutoff.

Thirty-day raw telemetry retention archives compact immutable accounting observations.
Usage period/timezone results and incompleteness flags remain available after raw detail
expiry; snapshots, payments and reconciliation evidence are retained. See the
[operations runbook](../operations/pc-deployment.md).
