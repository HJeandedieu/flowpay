# ADR 007: Observed customer history and transactional alerts

Status: accepted for the local prototype, 13 December 2026.

Persist notifications and one warning state per installation. Credit cycles are keyed to
acknowledged grant sequences, using the exact post-application ACK balance as baseline.
Low and zero crossings each emit once per cycle; crossing both in one report creates both
distinct facts. ACK and telemetry source updates, warning flags and notifications share
the device-row transaction. Unique source keys and immutable notification content/read
receipts protect retry/replay behavior. A replay command recovers existing durable sources.

Customer summaries expose credit-source/timestamp explicitly, choosing a newer validated ACK
when telemetry is behind. Flow/observed physical state still require current telemetry.
Keep pending grants separate and serialize summary reads with meter changes to avoid showing
the same credit as both pending and applied.

Calendar history uses explicit IANA timezones and UTC boundaries derived from local calendar
days, Monday-based weeks and months. Payment windows are half-open. Usage sums cumulative
measurement differences without estimating missing boundaries or allocating cross-midnight
volume arbitrarily. Mark incomplete, missing and stale observations rather than inventing
precision. Installation-scoped history remains accessible to its original customer; current
summary/location and payment navigation follow current ownership.

Offline notices follow deduplicated communication events. Safety reports create customer
incident-type notices without inventing a completed utility incident workflow. A separate
event-ID-based internal integration supports Stage 8 transitions. All notification text
describes reported/acknowledged facts and avoids claiming physical valve state.

Use in-app polling and the existing local offline worker. External SMS/push and retention
rollups are separate future work. Profile/privacy reuse authenticated own-record boundaries.
