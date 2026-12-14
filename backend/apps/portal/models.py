import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class Branch(models.Model):
    code = models.CharField(primary_key=True, max_length=32)
    name = models.CharField(max_length=100)
    created_at = models.DateTimeField(default=timezone.now)


def default_branch():
    return "prototype"


class AuditEntry(models.Model):
    id = models.BigAutoField(primary_key=True)
    branch = models.ForeignKey(Branch, null=True, on_delete=models.PROTECT)
    actor_id = models.UUIDField(null=True)
    actor_role = models.CharField(max_length=16, blank=True)
    action = models.CharField(max_length=100)
    resource_type = models.CharField(max_length=64)
    resource_id = models.CharField(max_length=100)
    reason = models.CharField(max_length=2000, blank=True)
    outcome = models.CharField(max_length=24, default="committed")
    data = models.JSONField(default=dict)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        indexes = [
            models.Index(fields=["branch", "-created_at"]),
            models.Index(fields=["resource_type", "resource_id"]),
        ]


class PolicySequence(models.Model):
    device = models.OneToOneField("devices.Device", primary_key=True, on_delete=models.PROTECT)
    last_sequence = models.PositiveBigIntegerField(default=0)


class AlertPolicy(models.Model):
    version = models.BigAutoField(primary_key=True)
    low_credit_percent = models.PositiveSmallIntegerField(default=10)
    effective_from = models.DateTimeField(default=timezone.now)
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT)
    reason = models.CharField(max_length=1000)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(low_credit_percent__gte=1, low_credit_percent__lte=99),
                name="alert_policy_percent_bounds",
            )
        ]


class DevicePolicy(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device = models.ForeignKey("devices.Device", on_delete=models.PROTECT)
    installation = models.ForeignKey("devices.Installation", on_delete=models.PROTECT)
    sequence = models.PositiveBigIntegerField()
    payload = models.JSONField()
    payload_hash = models.CharField(max_length=64)
    reason = models.CharField(max_length=1000)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(default=timezone.now)
    effective_from = models.DateTimeField(default=timezone.now)
    state = models.CharField(
        max_length=12,
        default="pending",
        choices=[(s, s) for s in ["pending", "applied", "rejected", "superseded"]],
    )
    last_sent_at = models.DateTimeField(null=True)
    acknowledged_at = models.DateTimeField(null=True)
    rejection_reason = models.CharField(max_length=500, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["device", "sequence"], name="device_policy_unique_version"
            ),
            models.UniqueConstraint(
                fields=["device"],
                condition=models.Q(state="pending"),
                name="device_one_pending_policy",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    sequence__gte=1, state__in=["pending", "applied", "rejected", "superseded"]
                ),
                name="device_policy_valid_state",
            ),
        ]
