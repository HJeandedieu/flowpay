import uuid
from decimal import Decimal

from django.db import models
from django.utils import timezone

MAX_COUNTER = 9_007_199_254_740_991


class ReadingFields(models.Model):
    class Fault(models.TextChoices):
        NO_FLOW = "no_flow", "No flow"
        UNEXPECTED_FLOW = "unexpected_flow", "Unexpected flow"
        INVALID_READING = "invalid_reading", "Invalid reading"
        CORRUPT_STATE = "corrupt_state", "Corrupt state"
        WATCHDOG_RESET = "watchdog_reset", "Watchdog reset"
        OTHER = "other", "Other"

    boot_id = models.UUIDField()
    boot_counter = models.BigIntegerField()
    seq = models.BigIntegerField()
    recorded_at = models.DateTimeField(null=True)
    total_pulses = models.BigIntegerField()
    total_ml = models.BigIntegerField()
    residual_ml = models.BigIntegerField(default=0)
    credit_ml = models.BigIntegerField()
    last_applied_grant_seq = models.BigIntegerField()
    flow_lpm = models.DecimalField(max_digits=12, decimal_places=3)
    pump_commanded = models.BooleanField()
    pump_observed = models.BooleanField(null=True)
    safety_locked = models.BooleanField()
    fault = models.CharField(max_length=64, choices=Fault.choices, null=True)
    firmware_version = models.CharField(max_length=64)
    received_at = models.DateTimeField(default=timezone.now)
    installation = models.ForeignKey(
        "devices.Installation", null=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        abstract = True
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    boot_counter__gte=1,
                    boot_counter__lte=MAX_COUNTER,
                    seq__gte=1,
                    seq__lte=MAX_COUNTER,
                    total_pulses__gte=0,
                    total_pulses__lte=MAX_COUNTER,
                    total_ml__gte=0,
                    total_ml__lte=MAX_COUNTER,
                    residual_ml__gte=0,
                    residual_ml__lte=models.F("total_ml"),
                    credit_ml__gte=0,
                    credit_ml__lte=MAX_COUNTER,
                    last_applied_grant_seq__gte=0,
                    last_applied_grant_seq__lte=MAX_COUNTER,
                    flow_lpm__gte=0,
                    flow_lpm__lte=Decimal("999999999.999"),
                ),
                name="%(class)s_valid_counters",
            ),
            models.CheckConstraint(
                condition=models.Q(fault__isnull=True)
                | models.Q(
                    fault__in=[
                        "no_flow",
                        "unexpected_flow",
                        "invalid_reading",
                        "corrupt_state",
                        "watchdog_reset",
                        "other",
                    ]
                ),
                name="%(class)s_valid_fault",
            ),
        ]


class Telemetry(ReadingFields):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device = models.ForeignKey("devices.Device", on_delete=models.PROTECT, related_name="readings")
    payload_hash = models.CharField(max_length=64)

    class Meta(ReadingFields.Meta):
        abstract = False
        constraints = ReadingFields.Meta.constraints + [
            models.UniqueConstraint(
                fields=["device", "boot_id", "seq"], name="telemetry_unique_event"
            ),
        ]
        indexes = [models.Index(fields=["device", "boot_counter", "seq"])]
        indexes += [models.Index(fields=["installation", "recorded_at"])]
        indexes += [models.Index(fields=["received_at"])]


class TelemetrySnapshot(ReadingFields):
    device = models.OneToOneField(
        "devices.Device",
        primary_key=True,
        on_delete=models.PROTECT,
        related_name="telemetry_snapshot",
    )
    event_id = models.UUIDField()


class AccountingObservation(models.Model):
    """Compact retained usage/ordering receipt, without raw flow/relay/fault payloads."""

    id = models.UUIDField(primary_key=True, editable=False)
    device = models.ForeignKey("devices.Device", on_delete=models.PROTECT)
    installation = models.ForeignKey("devices.Installation", null=True, on_delete=models.PROTECT)
    boot_id = models.UUIDField()
    boot_counter = models.BigIntegerField()
    seq = models.BigIntegerField()
    payload_hash = models.CharField(max_length=64)
    recorded_at = models.DateTimeField(null=True)
    received_at = models.DateTimeField()
    total_pulses = models.BigIntegerField()
    total_ml = models.BigIntegerField()
    residual_ml = models.BigIntegerField()
    credit_ml = models.BigIntegerField()
    last_applied_grant_seq = models.BigIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["device", "boot_id", "seq"], name="accounting_observation_unique_event"
            )
        ]
        indexes = [
            models.Index(fields=["device", "boot_counter", "seq"]),
            models.Index(fields=["installation", "recorded_at"]),
        ]


class DeviceBoot(models.Model):
    device = models.ForeignKey("devices.Device", on_delete=models.PROTECT)
    boot_id = models.UUIDField()
    boot_counter = models.BigIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["device", "boot_id"], name="boot_unique_uuid"),
            models.UniqueConstraint(fields=["device", "boot_counter"], name="boot_unique_counter"),
            models.CheckConstraint(
                condition=models.Q(boot_counter__gte=1, boot_counter__lte=MAX_COUNTER),
                name="boot_counter_bounds",
            ),
        ]


class ReconciliationIssue(models.Model):
    device = models.ForeignKey("devices.Device", on_delete=models.PROTECT)
    boot_id = models.UUIDField()
    seq = models.BigIntegerField()
    code = models.CharField(max_length=64)
    evidence = models.JSONField()
    first_seen_at = models.DateTimeField(default=timezone.now)
    last_seen_at = models.DateTimeField(default=timezone.now)
    occurrences = models.PositiveIntegerField(default=1)
    resolved_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["device", "boot_id", "seq", "code"], name="telemetry_issue_deduplicated"
            )
        ]


class ConnectionEvent(models.Model):
    device = models.ForeignKey("devices.Device", on_delete=models.PROTECT)
    kind = models.CharField(
        max_length=10, choices=[("offline", "Offline"), ("recovered", "Recovered")]
    )
    outage_started_at = models.DateTimeField()
    observed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["device", "kind", "outage_started_at"], name="connection_unique_transition"
            )
        ]
