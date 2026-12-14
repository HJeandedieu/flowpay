import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class Notification(models.Model):
    class Kind(models.TextChoices):
        LOW = "low_credit", "Low credit"
        ZERO = "zero_credit", "Zero credit"
        TOPUP = "topup_applied", "Top-up applied"
        OFFLINE = "offline", "Offline"
        INCIDENT = "incident", "Incident update"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    installation = models.ForeignKey("devices.Installation", on_delete=models.PROTECT)
    kind = models.CharField(max_length=16, choices=Kind.choices)
    event_key = models.CharField(max_length=200, unique=True)
    title = models.CharField(max_length=100)
    message = models.CharField(max_length=500)
    data = models.JSONField(default=dict)
    target = models.JSONField(default=dict)
    occurred_at = models.DateTimeField()
    created_at = models.DateTimeField(default=timezone.now)
    read_at = models.DateTimeField(null=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["recipient", "-created_at"])]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    kind__in=["low_credit", "zero_credit", "topup_applied", "offline", "incident"]
                ),
                name="notification_valid_kind",
            )
        ]


class WarningState(models.Model):
    installation = models.OneToOneField(
        "devices.Installation", primary_key=True, on_delete=models.PROTECT
    )
    grant_sequence = models.BigIntegerField(default=0)
    baseline_ml = models.BigIntegerField(default=0)
    low_sent = models.BooleanField(default=False)
    zero_sent = models.BooleanField(default=False)
    last_total_ml = models.BigIntegerField(default=0)
    last_fault = models.CharField(max_length=64, blank=True)
    fault_episode = models.PositiveIntegerField(default=0)
    last_event_id = models.UUIDField(null=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(grant_sequence__gte=0, baseline_ml__gte=0, last_total_ml__gte=0),
                name="warning_valid_counters",
            )
        ]
