# Faults, incidents and technician work — Stage 8

All paths are under `/api/v1/` and use verified user Bearer sessions. Device faults arrive
through the existing device-authenticated telemetry API. UUIDs identify incidents, reports,
evidence, attachments and reopening requests. Requests use JSON; report/evidence photos use
multipart form data. Every user write requires a UUID `idempotency_key` in its body.

## Access and routes

| Route | Access and behavior |
| --- | --- |
| `GET incidents/` | Scoped paginated list; `meter_id`, `category`, `status`, `page`, `page_size` |
| `GET incidents/{id}/` | Scoped incident, immutable installation snapshot, assignment and status |
| `POST incidents/reports/` | Customer report for a currently owned approved installation |
| `POST incidents/{id}/actions/` | Explicit role/state-controlled workflow action |
| `GET incidents/{id}/events/` | Paginated immutable audit transitions and shared reasons |
| `GET incidents/{id}/observations/` | Paginated deduplicated source evidence |
| `GET incidents/{id}/reports/` | Customer reports linked to the incident |
| `GET incidents/{id}/evidence/` | Technician work evidence and photo metadata |
| `POST incidents/{id}/evidence/add/` | Assigned technician, after accepting the job |
| `GET incidents/{id}/reopen-requests/` | Customer requests and recorded utility decisions |
| `GET incidents/{id}/attachments/` | Photo metadata and protected content links |
| `GET incidents/{id}/attachments/{attachment_id}/content/` | Authorized private image response |
| `GET incidents/technicians/` | Utility staff: active verified technician IDs/display names |
| `GET/POST incidents/rules/` | Utility read; administrator-only new immutable policy versions |

Administrators/operators see the utility incident queue. Customers see only incidents tied
to their own installations, including historical ones. Technicians see only currently
assigned jobs in `assigned`, `accepted`, `in_progress` or `completed` state on non-retired,
current installations. Reassignment, verification/closure, retirement and ended bindings
remove that technician's job and attachment access. Unrelated/unassigned objects return 404.

Contact is limited to the incident customer's phone/display name for utility staff and the
assigned technician; customer representations leave `contact` empty. Location/contact are
captured from the approved installation when the incident is created. They do not follow
a subsequent owner or changed installation location. No financial history/balance is added
to technician incident evidence.

## Customer reports and photos

```json
{
  "meter_id": "CW-0001",
  "category": "leak",
  "description": "Water is leaking around the approved meter connection.",
  "idempotency_key": "<UUID>"
}
```

Customer categories: `leak`, `no_water`, `meter`, `installation`, `other`. Descriptions and
work evidence notes require 10–2,000 characters. An optional multipart `photo` is accepted.
Same customer/key/content returns the original report with 200; initial creation is 201;
changed content under that key returns 409. Separate reports in an already active category
for that installation remain separate immutable reports linked to one active incident.

Image limits: one JPEG/PNG per request, 2 MiB per input and sanitized output, 4,096 pixels
per side, at most 12 million pixels, single frame, matching declared MIME type. Requests
are bounded to 3 MiB and incidents to 20 attachments. Invalid/truncated images, SVG/GIF,
animated PNG, mismatched types and excessive dimensions are rejected. Content is decoded,
verified and re-encoded into a clean image, stripping EXIF/comments/other metadata. Pillow
is pinned in the dependency lockfile. Body overflow is 413; invalid photo input is 400.

Sanitization applies camera orientation before removing EXIF and preserves PNG transparency;
returned dimensions describe the sanitized output.

Private bounded binary data is stored transactionally in PostgreSQL, avoiding public media
paths and orphan files on rollback. Metadata returns ID, MIME, size, dimensions, digest and
`content_url`. Content downloads recheck incident scope, use generated filenames and return
`Cache-Control: private, no-store` and `X-Content-Type-Options: nosniff`.

## Workflow

All actions require `action`, a 10–2,000 character `reason`, and `idempotency_key`. Extra
fields apply only to the action listed below. Unknown fields or missing required details
return 400; invalid state changes return 409; forbidden roles return 403.

| Action | Actor | From → to | Requirements |
| --- | --- | --- | --- |
| `triage` | Utility | new → triaged | Optional priority: low/normal/high/critical |
| `assign` | Utility | triaged/assigned/accepted/in_progress/completed → assigned | Active verified `technician_id`; new assignment generation |
| `accept` | Assigned technician | assigned → accepted | Current assignment |
| `start` | Assigned technician | accepted → in_progress | Accepted job |
| `complete` | Assigned technician | in_progress → completed | Evidence by this technician in this assignment generation/cycle |
| `return_for_rework` | Utility | completed → assigned | Eligible existing technician; increments generation, requiring fresh evidence |
| `verify` | Utility | completed/triaged → verified | `verification_notes`, at least 10 characters |
| `resolve` | Utility | verified → resolved | Verification recorded |
| `close` | Utility | resolved → closed | Explicit outcome/reason |
| `dismiss` | Utility | any active state → dismissed | Explicit reason retained |
| `reopen` | Utility | resolved/closed/dismissed → triaged | No other active incident for the same fault; increment cycle, clear assignment |
| `request_reopen` | Owner | terminal → same state | One pending customer request; does not reopen automatically |
| `approve_reopen` | Utility | terminal → triaged | Pending `reopen_request_id`; recorded decision, new cycle |
| `reject_reopen` | Utility | terminal → same state | Pending `reopen_request_id`; recorded rejection reason |

Triaged issues that require no site visit may proceed through explicit operator verification,
resolution and closure. Verification records an authorized human assessment; it does not
certify hardware remotely. Old evidence stays readable for the authorized incident scope
but cannot satisfy a reassigned/reworked technician's completion requirement.

Example assignment:

```json
{
  "action": "assign", "technician_id": "<UUID>",
  "reason": "Assign a verified technician following utility triage.",
  "idempotency_key": "<UUID>"
}
```

Action responses contain `incident`, immutable `event` and `duplicate`. Exact retries return
the original audit event and current incident state without repeating notifications or
rewinding the workflow. Reusing the key for another action/payload/actor is 409. Evidence
creation similarly accepts `notes`, key and optional photo, returning 201/200.

Active incidents or pending reopening requests block meter handover. A retired/ended
installation cannot receive new technician assignments. Utility staff may still review and
close historical records; the original customer keeps their own history.

## Detection policy and evidence

Policies are immutable, versioned and effective-dated. New versions require administrator
reason and calibration notes; they cannot be backdated. Defaults are prototype values:

| Rule field | Default |
| --- | --- |
| `high_flow_lpm`, `high_flow_seconds` | above 20 L/min for 60 seconds |
| `disabled_flow_lpm` | above 0.100 L/min while commanded off |
| `coast_down_seconds`, `disabled_flow_seconds` | 10-second grace, then 15 seconds sustained |
| `no_flow_lpm`, `no_flow_seconds` | at/below 0.010 L/min for 30 seconds |
| `min_samples`, `max_gap_seconds` | 3 samples, maximum 20-second gap |
| `pulses_per_liter`, `tolerance_percent` | 450 pulses/L, 20% tolerance |
| `calibrated` | false until calibration is explicitly recorded |

Backend no-flow inference additionally requires commanded on, independent observed-on feedback
and positive reported credit. Missing feedback alone is not a no-flow proof. Device-local
`no_flow`, `unexpected_flow`, invalid-reading and safety reports are handled immediately,
independently of backend sustained timers. Backend checks complement local protection;
they cannot replace device-local cutoff or watchdog safety.

Categories remain distinct: `abnormal_flow` (suspected high-use/leak), `unexpected_flow`
(flow while disabled after grace), `no_flow`, `invalid_reading`, `offline`, `device_fault`,
and the customer categories. Uncalibrated defaults are explicitly prototype thresholds,
not a claim of field calibration. Pulse/volume consistency checks run only under a policy
marked calibrated and compare deltas of at least 100 mL against the recorded tolerance.

Accepted latest observations advance persisted candidate windows. Boot changes, policy
changes, missing/invalid clocks and excessive sample gaps reset sustained windows. Older
queued history cannot advance the current detector. Evidence retains rule version, event
identity, timing window/sample count, grace timing and relevant calibration comparison.
Semantic telemetry counter/identity conflicts create invalid-reading incidents; malformed
400 input is rejected without inventing a sensor incident. Offline faults use the existing
heartbeat threshold and outage identity, separate from flow faults.

One active incident exists per installation/fault identity. Repeated source events append
deduplicated observations and update last observation/count. A terminal ticket suppresses
unchanged persistent conditions until a clear/recur episode; an active ticket is reused
when a condition recurs, with an audited recurrence notification. Recovery does not silently
resolve the utility's ticket.

Detection and incident resolution never issue supply commands, clear safety locks or remove
utility holds. A suspected leak alone preserves supply eligibility when accounting and other
conditions remain valid. Operators use the separate [control API](control-v1.md) for authorized
holds. Customer notifications are committed with source/transition records and navigate to
the incident; evidence-only additions do not send redundant status notifications. Offline
creation reuses the existing outage notice rather than sending a second identical alert.

## Local worker and integration

Normal telemetry, semantic-conflict and offline transitions invoke detection transactionally.
To replay current evidence and maintain offline incidents alongside the API:

```powershell
uv run python backend/manage.py detect_faults --watch --interval 5
# Or one idempotent recovery scan:
uv run python backend/manage.py detect_faults
```

The existing offline worker also creates outage incidents through the shared hook; running
both workers does not duplicate incidents. Current-source replay does not reconstruct
unobserved history or reinterpret old samples with a new calibration. Rule/event/report/
work/photo evidence and incident identity/location snapshots have database immutability guards.

Physical calibration, flow sensor behavior, coast-down duration, valve feedback, no-flow
protection and repair effectiveness require independent hardware/field acceptance.
