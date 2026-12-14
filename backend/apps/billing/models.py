import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone

MAX_COUNTER = 9_007_199_254_740_991


class TariffSchedule(models.Model):
    key = models.CharField(primary_key=True, max_length=16, default="demo")
    last_version = models.PositiveIntegerField(default=0)


class Tariff(models.Model):
    version = models.PositiveIntegerField(primary_key=True)
    price_rwf_per_liter = models.PositiveIntegerField()
    effective_from = models.DateTimeField(unique=True)
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    reason = models.CharField(max_length=500)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    version__gte=1, price_rwf_per_liter__gte=1, price_rwf_per_liter__lte=1_000_000
                ),
                name="tariff_positive_price",
            )
        ]


class Payment(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        SUCCESSFUL = "successful", "Successful"
        FAILED = "failed", "Failed"
        EXPIRED = "expired", "Expired"

    class Fulfillment(models.TextChoices):
        PENDING = "pending", "Payment pending"
        ISSUED = "issued", "Grant issued"
        EXCEPTION = "exception", "Review required"
        NONE = "none", "No credit"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    provider_ref = models.CharField(max_length=128, unique=True)
    customer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    device = models.ForeignKey("devices.Device", on_delete=models.PROTECT)
    installation = models.ForeignKey("devices.Installation", on_delete=models.PROTECT)
    tariff = models.ForeignKey(Tariff, on_delete=models.PROTECT)
    amount_rwf = models.PositiveIntegerField()
    currency = models.CharField(max_length=3, default="RWF")
    volume_ml = models.BigIntegerField()
    idempotency_key = models.UUIDField()
    request_hash = models.CharField(max_length=64)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    fulfillment = models.CharField(
        max_length=10, choices=Fulfillment.choices, default=Fulfillment.PENDING
    )
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    completed_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["customer", "idempotency_key"], name="payment_customer_idempotency"
            ),
            models.CheckConstraint(
                condition=models.Q(
                    amount_rwf__gte=1,
                    amount_rwf__lte=1_000_000,
                    volume_ml__gte=1,
                    volume_ml__lte=MAX_COUNTER,
                    currency="RWF",
                ),
                name="payment_valid_quote",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=["pending", "successful", "failed", "expired"]),
                name="payment_valid_status",
            ),
            models.CheckConstraint(
                condition=models.Q(fulfillment__in=["pending", "issued", "exception", "none"]),
                name="payment_valid_fulfillment",
            ),
            models.CheckConstraint(
                condition=models.Q(expires_at__gt=models.F("created_at")),
                name="payment_expiry_after_creation",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(status="pending", fulfillment="pending", completed_at__isnull=True)
                    | models.Q(
                        status="successful",
                        fulfillment__in=["issued", "exception"],
                        completed_at__isnull=False,
                    )
                    | models.Q(status="failed", fulfillment="none", completed_at__isnull=False)
                    | models.Q(
                        status="expired",
                        fulfillment__in=["none", "exception", "issued"],
                        completed_at__isnull=False,
                    )
                ),
                name="payment_consistent_completion",
            ),
        ]
        indexes = [
            models.Index(fields=["customer", "-created_at"]),
            models.Index(fields=["device", "-created_at"]),
        ]


class MeterGrantSequence(models.Model):
    device = models.OneToOneField("devices.Device", primary_key=True, on_delete=models.PROTECT)
    last_sequence = models.BigIntegerField(default=0)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(last_sequence__gte=0, last_sequence__lte=MAX_COUNTER),
                name="grant_sequence_bounds",
            )
        ]


class CreditGrant(models.Model):
    class State(models.TextChoices):
        ISSUED = "issued", "Issued"
        APPLIED = "applied", "Applied"
        EXCEPTION = "exception", "Exception"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    payment = models.OneToOneField(Payment, on_delete=models.PROTECT, related_name="grant")
    device = models.ForeignKey("devices.Device", on_delete=models.PROTECT)
    installation = models.ForeignKey("devices.Installation", on_delete=models.PROTECT)
    sequence = models.BigIntegerField()
    amount_ml = models.BigIntegerField()
    state = models.CharField(max_length=10, choices=State.choices, default=State.ISSUED)
    issued_at = models.DateTimeField(default=timezone.now)
    applied_at = models.DateTimeField(null=True)
    delivery_attempt = models.PositiveIntegerField(default=1)
    last_sent_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(delivery_attempt__gte=1), name="grant_attempt_positive"
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(state="applied", applied_at__isnull=False)
                    | models.Q(state__in=["issued", "exception"], applied_at__isnull=True)
                ),
                name="grant_application_timestamp",
            ),
            models.UniqueConstraint(
                fields=["device", "sequence"], name="grant_device_sequence_unique"
            ),
            models.CheckConstraint(
                condition=models.Q(
                    sequence__gte=1,
                    sequence__lte=MAX_COUNTER,
                    amount_ml__gte=1,
                    amount_ml__lte=MAX_COUNTER,
                ),
                name="grant_positive_volume",
            ),
            models.CheckConstraint(
                condition=models.Q(state__in=["issued", "applied", "exception"]),
                name="grant_valid_state",
            ),
        ]


class LedgerEntry(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="ledger_entries")
    grant = models.OneToOneField(CreditGrant, null=True, on_delete=models.PROTECT)
    kind = models.CharField(max_length=24, default="payment_received")
    amount_rwf = models.PositiveIntegerField()
    volume_ml = models.BigIntegerField()
    disposition = models.CharField(
        max_length=16, choices=[("credit_issued", "Credit issued"), ("held", "Held")]
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["payment", "kind"], name="ledger_payment_entry_unique"),
            models.CheckConstraint(
                condition=models.Q(
                    amount_rwf__gte=1,
                    amount_rwf__lte=1_000_000,
                    volume_ml__gte=1,
                    volume_ml__lte=MAX_COUNTER,
                    kind="payment_received",
                    disposition__in=["credit_issued", "held"],
                )
                | models.Q(
                    kind="credit_released",
                    amount_rwf=0,
                    volume_ml__gte=1,
                    volume_ml__lte=MAX_COUNTER,
                    disposition="credit_issued",
                    grant__isnull=False,
                ),
                name="ledger_valid_entry",
            ),
        ]


class ProviderEvent(models.Model):
    event_id = models.UUIDField(primary_key=True)
    payment = models.ForeignKey(Payment, null=True, on_delete=models.PROTECT)
    provider_ref = models.CharField(max_length=128)
    payload_hash = models.CharField(max_length=64)
    payload = models.JSONField()
    http_status = models.PositiveSmallIntegerField(default=200)
    error_code = models.CharField(max_length=64, blank=True)
    duplicate = models.BooleanField(default=False)
    deliveries = models.PositiveIntegerField(default=1)
    received_at = models.DateTimeField(default=timezone.now)
    last_received_at = models.DateTimeField(default=timezone.now)


class CallbackAnomaly(models.Model):
    event = models.ForeignKey(ProviderEvent, on_delete=models.PROTECT)
    code = models.CharField(max_length=64)
    payload_hash = models.CharField(max_length=64)
    evidence = models.JSONField()
    first_seen_at = models.DateTimeField(default=timezone.now)
    last_seen_at = models.DateTimeField(default=timezone.now)
    occurrences = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["event", "code", "payload_hash"], name="callback_anomaly_unique"
            )
        ]


class PaymentException(models.Model):
    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="exceptions")
    code = models.CharField(max_length=64)
    event = models.ForeignKey(ProviderEvent, on_delete=models.PROTECT)
    created_at = models.DateTimeField(default=timezone.now)
    resolved_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["payment", "code"], name="payment_exception_unique")
        ]
