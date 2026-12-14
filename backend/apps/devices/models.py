import uuid

from django.conf import settings
from django.db import models

from apps.portal.models import default_branch


class Device(models.Model):
    branch = models.ForeignKey("portal.Branch", default=default_branch, on_delete=models.PROTECT)

    class Activation(models.TextChoices):
        PROVISIONED = "provisioned", "Provisioned"
        PENDING = "pending", "Pending"
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"
        RETIRED = "retired", "Retired"

    meter_id = models.CharField(primary_key=True, max_length=15)
    serial_number = models.CharField(max_length=64, unique=True)
    hardware_model = models.CharField(max_length=100)
    credential_hash = models.CharField(max_length=128)
    activation = models.CharField(
        max_length=12, choices=Activation.choices, default=Activation.PROVISIONED
    )
    created_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(null=True)
    offline_since = models.DateTimeField(null=True)
    firmware_version = models.CharField(max_length=64, blank=True)
    provisioned_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)

    class Meta:
        indexes = [models.Index(fields=["branch", "last_seen_at"])]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(meter_id__regex=r"^CW-[0-9]{4,12}$"), name="device_valid_id"
            ),
            models.CheckConstraint(
                condition=models.Q(serial_number__regex=r"^[A-Z0-9][A-Z0-9._-]{0,63}$"),
                name="device_valid_serial",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    activation__in=["provisioned", "pending", "active", "suspended", "retired"]
                ),
                name="device_valid_activation",
            ),
        ]


class ClaimCode(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device = models.ForeignKey(Device, on_delete=models.PROTECT, related_name="claim_codes")
    code_hash = models.CharField(max_length=128)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True)
    revoked_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["device"],
                condition=models.Q(used_at__isnull=True, revoked_at__isnull=True),
                name="device_one_available_code",
            ),
        ]


class LocationFields(models.Model):
    class Source(models.TextChoices):
        GPS = "gps", "GPS"
        MANUAL = "manual", "Manual"

    address = models.CharField(max_length=255)
    district = models.CharField(max_length=100)
    sector = models.CharField(max_length=100)
    cell = models.CharField(max_length=100)
    village = models.CharField(max_length=100)
    latitude = models.DecimalField(max_digits=9, decimal_places=6)
    longitude = models.DecimalField(max_digits=9, decimal_places=6)
    accuracy_m = models.DecimalField(max_digits=9, decimal_places=2, null=True)
    location_source = models.CharField(max_length=6, choices=Source.choices)
    location_consent = models.BooleanField()
    pin_confirmed = models.BooleanField()

    class Meta:
        abstract = True
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    latitude__gte=-90, latitude__lte=90, longitude__gte=-180, longitude__lte=180
                ),
                name="%(class)s_coordinate_bounds",
            ),
            models.CheckConstraint(
                condition=models.Q(accuracy_m__isnull=True) | models.Q(accuracy_m__gte=0),
                name="%(class)s_accuracy_nonnegative",
            ),
            models.CheckConstraint(
                condition=models.Q(location_consent=True, pin_confirmed=True),
                name="%(class)s_location_confirmed",
            ),
            models.CheckConstraint(
                condition=models.Q(location_source="gps")
                | models.Q(location_source="manual", accuracy_m__isnull=True),
                name="%(class)s_valid_source",
            ),
        ]


class MeterClaim(LocationFields):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        CANCELLED = "cancelled", "Cancelled"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device = models.ForeignKey(Device, on_delete=models.PROTECT, related_name="claims")
    customer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="meter_claims"
    )
    claim_code = models.OneToOneField(ClaimCode, on_delete=models.PROTECT)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    submitted_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        related_name="claim_decisions",
    )
    decision_reason = models.CharField(max_length=500, blank=True)

    class Meta(LocationFields.Meta):
        abstract = False
        constraints = LocationFields.Meta.constraints + [
            models.UniqueConstraint(
                fields=["device"],
                condition=models.Q(status="pending"),
                name="device_one_pending_claim",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=["pending", "approved", "rejected", "cancelled"]),
                name="claim_valid_status",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        status="pending",
                        decided_at__isnull=True,
                        decided_by__isnull=True,
                        decision_reason="",
                    )
                    | (
                        ~models.Q(status="pending")
                        & models.Q(decided_at__isnull=False, decided_by__isnull=False)
                        & ~models.Q(decision_reason="")
                    )
                ),
                name="claim_decision_complete",
            ),
        ]


class Installation(LocationFields):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device = models.ForeignKey(Device, on_delete=models.PROTECT, related_name="installations")
    customer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="installations"
    )
    claim = models.OneToOneField(MeterClaim, on_delete=models.PROTECT, related_name="installation")
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="approved_installations"
    )
    valid_from = models.DateTimeField()
    valid_to = models.DateTimeField(null=True)
    end_reason = models.CharField(max_length=500, blank=True)
    start_boot_counter = models.BigIntegerField(default=0)
    start_seq = models.BigIntegerField(default=0)
    end_boot_counter = models.BigIntegerField(null=True)
    end_seq = models.BigIntegerField(null=True)

    class Meta(LocationFields.Meta):
        abstract = False
        constraints = LocationFields.Meta.constraints + [
            models.UniqueConstraint(
                fields=["device"],
                condition=models.Q(valid_to__isnull=True),
                name="device_one_current_installation",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(valid_to__isnull=True, end_reason="")
                    | (
                        models.Q(valid_to__isnull=False, valid_to__gte=models.F("valid_from"))
                        & ~models.Q(end_reason="")
                    )
                ),
                name="installation_valid_interval",
            ),
        ]


class DeviceEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device = models.ForeignKey(Device, on_delete=models.PROTECT, related_name="events")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    action = models.CharField(max_length=32)
    reason = models.CharField(max_length=500)
    details = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
