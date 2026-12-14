import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class CreditAccount(models.Model):
    device = models.OneToOneField("devices.Device", primary_key=True, on_delete=models.PROTECT)
    initialized = models.BooleanField(default=False)
    baseline_total_ml = models.BigIntegerField(default=0)
    baseline_residual_ml = models.BigIntegerField(default=0)
    applied_sequence = models.BigIntegerField(default=0)
    observed_total_ml = models.BigIntegerField(default=0)
    observed_credit_ml = models.BigIntegerField(default=0)
    verified_event_id = models.UUIDField(null=True)
    verified_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    baseline_total_ml__gte=0,
                    baseline_residual_ml__gte=0,
                    baseline_residual_ml__lte=models.F("baseline_total_ml"),
                    applied_sequence__gte=0,
                    observed_total_ml__gte=0,
                    observed_credit_ml__gte=0,
                ),
                name="credit_account_valid_counters",
            )
        ]


class ControlState(models.Model):
    device = models.OneToOneField("devices.Device", primary_key=True, on_delete=models.PROTECT)
    desired_enabled = models.BooleanField(default=True)
    last_command_sequence = models.BigIntegerField(default=0)
    last_ack_command_sequence = models.BigIntegerField(default=0)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    last_command_sequence__gte=0,
                    last_command_sequence__lte=9007199254740991,
                    last_ack_command_sequence__gte=0,
                    last_ack_command_sequence__lte=models.F("last_command_sequence"),
                ),
                name="control_valid_sequences",
            )
        ]


class UtilityHold(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device = models.ForeignKey("devices.Device", on_delete=models.PROTECT)
    installation = models.ForeignKey("devices.Installation", on_delete=models.PROTECT)
    reason = models.CharField(max_length=500)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(default=timezone.now)
    active = models.BooleanField(default=True)
    confirmed_at = models.DateTimeField(null=True)
    cleared_at = models.DateTimeField(null=True)


class SupplyCommand(models.Model):
    class State(models.TextChoices):
        PENDING = "pending", "Pending"
        APPLIED = "applied", "Applied"
        REJECTED = "rejected", "Rejected"
        EXPIRED = "expired", "Expired"
        SUPERSEDED = "superseded", "Superseded"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device = models.ForeignKey("devices.Device", on_delete=models.PROTECT)
    installation = models.ForeignKey("devices.Installation", on_delete=models.PROTECT)
    sequence = models.BigIntegerField()
    action = models.CharField(
        max_length=10,
        choices=[("enable", "Enable"), ("disable", "Disable"), ("clear_hold", "Clear hold")],
    )
    hold = models.ForeignKey(UtilityHold, null=True, on_delete=models.PROTECT)
    issuer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    reason = models.CharField(max_length=500)
    idempotency_key = models.UUIDField()
    request_hash = models.CharField(max_length=64)
    issued_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    state = models.CharField(max_length=12, choices=State.choices, default=State.PENDING)
    last_sent_at = models.DateTimeField(null=True)
    acknowledged_at = models.DateTimeField(null=True)
    rejection_reason = models.CharField(max_length=500, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(action="enable", hold__isnull=True)
                    | models.Q(action__in=["disable", "clear_hold"], hold__isnull=False)
                ),
                name="command_action_hold",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    state__in=["pending", "applied", "rejected", "expired", "superseded"]
                ),
                name="command_valid_state",
            ),
            models.UniqueConstraint(fields=["device", "sequence"], name="command_unique_sequence"),
            models.UniqueConstraint(
                fields=["device", "idempotency_key"], name="command_unique_request"
            ),
            models.CheckConstraint(
                condition=models.Q(sequence__gte=1, expires_at__gt=models.F("issued_at")),
                name="command_valid_order_expiry",
            ),
        ]


class Acknowledgement(models.Model):
    device = models.ForeignKey("devices.Device", on_delete=models.PROTECT)
    ack_id = models.UUIDField()
    kind = models.CharField(
        max_length=7,
        choices=[("grant", "Grant"), ("command", "Command"), ("config", "Configuration")],
    )
    target_id = models.UUIDField()
    attempt = models.PositiveIntegerField(default=1)
    result = models.CharField(
        max_length=8, choices=[("applied", "Applied"), ("rejected", "Rejected")]
    )
    payload = models.JSONField()
    payload_hash = models.CharField(max_length=64)
    received_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    attempt__gte=1,
                    kind__in=["grant", "command", "config"],
                    result__in=["applied", "rejected"],
                ),
                name="ack_valid_result",
            ),
            models.UniqueConstraint(fields=["device", "ack_id"], name="ack_unique_id"),
            models.UniqueConstraint(
                fields=["device", "kind", "target_id", "attempt"], name="ack_unique_target_attempt"
            ),
        ]


class ReconciliationCase(models.Model):
    device = models.ForeignKey("devices.Device", on_delete=models.PROTECT)
    code = models.CharField(max_length=64)
    reference_key = models.CharField(max_length=128)
    evidence = models.JSONField(default=dict)
    blocking = models.BooleanField(default=True)
    created_at = models.DateTimeField(default=timezone.now)
    last_seen_at = models.DateTimeField(default=timezone.now)
    occurrences = models.PositiveIntegerField(default=1)
    resolved_at = models.DateTimeField(null=True)
    resolved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT)
    resolution_reason = models.CharField(max_length=500, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["device", "code", "reference_key"],
                condition=models.Q(resolved_at__isnull=True),
                name="one_open_reconciliation_case",
            )
        ]


class ReconciliationAction(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device = models.ForeignKey("devices.Device", on_delete=models.PROTECT)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    idempotency_key = models.UUIDField()
    request_hash = models.CharField(max_length=64)
    action = models.CharField(max_length=24)
    reason = models.CharField(max_length=500)
    evidence = models.CharField(max_length=1000)
    outcome = models.JSONField()
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["device", "idempotency_key"], name="reconciliation_unique_action"
            )
        ]
