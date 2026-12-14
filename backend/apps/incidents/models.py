import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone

ACTIVE = ["new", "triaged", "assigned", "accepted", "in_progress", "completed", "verified"]
TERMINAL = ["resolved", "closed", "dismissed"]
WORK = ["assigned", "accepted", "in_progress", "completed"]
CATEGORIES = [
    "abnormal_flow",
    "unexpected_flow",
    "no_flow",
    "invalid_reading",
    "offline",
    "device_fault",
    "leak",
    "no_water",
    "meter",
    "installation",
    "other",
]


class DetectionRule(models.Model):
    version = models.BigAutoField(primary_key=True)
    effective_from = models.DateTimeField(default=timezone.now)
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT)
    reason = models.CharField(max_length=1000)
    calibration_note = models.CharField(max_length=1000)
    calibrated = models.BooleanField(default=False)
    pulses_per_liter = models.PositiveIntegerField(default=450)
    tolerance_percent = models.PositiveIntegerField(default=20)
    high_flow_lpm = models.DecimalField(max_digits=9, decimal_places=3, default="20.000")
    high_flow_seconds = models.PositiveIntegerField(default=60)
    disabled_flow_lpm = models.DecimalField(max_digits=9, decimal_places=3, default="0.100")
    coast_down_seconds = models.PositiveIntegerField(default=10)
    disabled_flow_seconds = models.PositiveIntegerField(default=15)
    no_flow_lpm = models.DecimalField(max_digits=9, decimal_places=3, default="0.010")
    no_flow_seconds = models.PositiveIntegerField(default=30)
    min_samples = models.PositiveIntegerField(default=3)
    max_gap_seconds = models.PositiveIntegerField(default=20)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    pulses_per_liter__gte=1,
                    tolerance_percent__gte=1,
                    tolerance_percent__lte=100,
                    high_flow_lpm__gt=0,
                    high_flow_seconds__gte=1,
                    disabled_flow_lpm__gte=0,
                    coast_down_seconds__gte=0,
                    disabled_flow_seconds__gte=1,
                    no_flow_lpm__gte=0,
                    no_flow_seconds__gte=1,
                    min_samples__gte=2,
                    max_gap_seconds__gte=1,
                ),
                name="detection_rule_valid",
            )
        ]


class Incident(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device = models.ForeignKey("devices.Device", on_delete=models.PROTECT)
    installation = models.ForeignKey("devices.Installation", on_delete=models.PROTECT)
    fault_key = models.CharField(max_length=100)
    category = models.CharField(max_length=32, choices=[(v, v) for v in CATEGORIES])
    source = models.CharField(
        max_length=16,
        choices=[(v, v) for v in ["device", "backend", "offline", "validation", "customer"]],
    )
    status = models.CharField(
        max_length=16, default="new", choices=[(v, v) for v in ACTIVE + TERMINAL]
    )
    priority = models.CharField(
        max_length=10,
        default="normal",
        choices=[(v, v) for v in ["low", "normal", "high", "critical"]],
    )
    description = models.CharField(max_length=2000)
    location = models.JSONField()
    contact = models.JSONField()
    rule = models.ForeignKey(DetectionRule, null=True, on_delete=models.PROTECT)
    first_seen_at = models.DateTimeField(default=timezone.now)
    last_seen_at = models.DateTimeField(default=timezone.now)
    observation_count = models.PositiveIntegerField(default=0)
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.PROTECT,
        related_name="incident_assignments",
    )
    assignment_generation = models.PositiveIntegerField(default=0)
    cycle = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(~models.Q(status__in=WORK) | models.Q(assigned_to__isnull=False)),
                name="incident_work_has_assignee",
            ),
            models.UniqueConstraint(
                fields=["installation", "fault_key"],
                condition=models.Q(status__in=ACTIVE),
                name="one_active_incident_per_fault",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=ACTIVE + TERMINAL, cycle__gte=1),
                name="incident_valid_state",
            ),
        ]
        indexes = [
            models.Index(fields=["assigned_to", "status"]),
            models.Index(fields=["device", "-last_seen_at"]),
        ]


class IncidentEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    incident = models.ForeignKey(Incident, on_delete=models.PROTECT, related_name="events")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT)
    action = models.CharField(max_length=32)
    reason = models.CharField(max_length=2000)
    from_status = models.CharField(max_length=16)
    to_status = models.CharField(max_length=16)
    payload = models.JSONField(default=dict)
    idempotency_key = models.UUIDField(null=True)
    request_hash = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["incident", "idempotency_key"],
                condition=models.Q(idempotency_key__isnull=False),
                name="incident_event_unique_request",
            )
        ]


class Observation(models.Model):
    incident = models.ForeignKey(Incident, on_delete=models.PROTECT, related_name="observations")
    source_key = models.CharField(max_length=200)
    evidence = models.JSONField()
    observed_at = models.DateTimeField()
    received_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["incident", "source_key"], name="incident_unique_observation"
            )
        ]


class FaultTracker(models.Model):
    installation = models.ForeignKey("devices.Installation", on_delete=models.PROTECT)
    fault_key = models.CharField(max_length=100)
    active = models.BooleanField(default=False)
    incident = models.ForeignKey(Incident, null=True, on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["installation", "fault_key"], name="fault_tracker_unique"
            )
        ]


class DetectorState(models.Model):
    installation = models.OneToOneField(
        "devices.Installation", primary_key=True, on_delete=models.PROTECT
    )
    rule = models.ForeignKey(DetectionRule, null=True, on_delete=models.PROTECT)
    last_event_id = models.UUIDField(null=True)
    boot_counter = models.BigIntegerField(default=0)
    recorded_at = models.DateTimeField(null=True)
    total_ml = models.BigIntegerField(default=0)
    total_pulses = models.BigIntegerField(default=0)
    disabled_since = models.DateTimeField(null=True)
    candidates = models.JSONField(default=dict)


class Report(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    incident = models.ForeignKey(Incident, on_delete=models.PROTECT, related_name="reports")
    reporter = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    category = models.CharField(max_length=32)
    description = models.CharField(max_length=2000)
    location = models.JSONField()
    idempotency_key = models.UUIDField()
    request_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["reporter", "idempotency_key"], name="customer_report_unique_request"
            )
        ]


class Evidence(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    incident = models.ForeignKey(Incident, on_delete=models.PROTECT, related_name="work_evidence")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    notes = models.CharField(max_length=2000)
    assignment_generation = models.PositiveIntegerField()
    cycle = models.PositiveIntegerField()
    idempotency_key = models.UUIDField()
    request_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["incident", "idempotency_key"], name="work_evidence_unique_request"
            )
        ]


class Attachment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    incident = models.ForeignKey(Incident, on_delete=models.PROTECT, related_name="attachments")
    report = models.ForeignKey(
        Report, null=True, on_delete=models.PROTECT, related_name="attachments"
    )
    evidence = models.ForeignKey(
        Evidence, null=True, on_delete=models.PROTECT, related_name="attachments"
    )
    uploader = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    content = models.BinaryField()
    content_type = models.CharField(max_length=16)
    size = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)
    width = models.PositiveIntegerField()
    height = models.PositiveIntegerField()
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(report__isnull=False, evidence__isnull=True)
                    | models.Q(report__isnull=True, evidence__isnull=False)
                ),
                name="attachment_has_one_source",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    size__gte=1,
                    size__lte=2097152,
                    width__gte=1,
                    height__gte=1,
                    width__lte=4096,
                    height__lte=4096,
                    content_type__in=["image/jpeg", "image/png"],
                ),
                name="incident_attachment_bounds",
            ),
        ]


class ReopenRequest(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    incident = models.ForeignKey(Incident, on_delete=models.PROTECT, related_name="reopen_requests")
    requester = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    reason = models.CharField(max_length=2000)
    status = models.CharField(
        max_length=8,
        default="pending",
        choices=[(v, v) for v in ["pending", "approved", "rejected"]],
    )
    idempotency_key = models.UUIDField()
    request_hash = models.CharField(max_length=64)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.PROTECT,
        related_name="reopening_decisions",
    )
    decided_at = models.DateTimeField(null=True)
    decision_reason = models.CharField(max_length=2000, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["incident"],
                condition=models.Q(status="pending"),
                name="incident_one_pending_reopen",
            )
        ]
