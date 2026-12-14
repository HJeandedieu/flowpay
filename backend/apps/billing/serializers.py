from common.serializers import StrictIntegerField, StrictSerializer
from django.urls import reverse
from rest_framework import serializers

from . import services
from .models import (
    CallbackAnomaly,
    CreditGrant,
    LedgerEntry,
    Payment,
    PaymentException,
    ProviderEvent,
    Tariff,
)


class JSONIntegerField(StrictIntegerField):
    def to_internal_value(self, data):
        if type(data) is not int:
            raise serializers.ValidationError("Expected a JSON integer.")
        return super().to_internal_value(data)


class TariffInputSerializer(StrictSerializer):
    price_rwf_per_liter = JSONIntegerField(min_value=1, max_value=1_000_000)
    effective_from = serializers.DateTimeField(required=False)
    reason = serializers.CharField(max_length=500)


class TariffSerializer(serializers.ModelSerializer):
    class Meta:
        model = Tariff
        fields = [
            "version",
            "price_rwf_per_liter",
            "effective_from",
            "created_at",
            "created_by",
            "reason",
        ]


class PreviewInputSerializer(StrictSerializer):
    meter_id = serializers.RegexField(r"^CW-[0-9]{4,12}$", max_length=15)
    amount_rwf = JSONIntegerField(min_value=1, max_value=1_000_000)


class PurchaseSerializer(PreviewInputSerializer):
    tariff_version = JSONIntegerField(min_value=1, required=False, allow_null=True, default=None)


class PreviewSerializer(serializers.Serializer):
    meter_id = serializers.CharField()
    amount_rwf = serializers.IntegerField()
    currency = serializers.CharField()
    tariff_version = serializers.IntegerField()
    tariff_rwf_per_liter = serializers.IntegerField()
    volume_ml = serializers.IntegerField()
    fees_rwf = serializers.IntegerField()
    total_rwf = serializers.IntegerField()


class CallbackSerializer(StrictSerializer):
    event_id = serializers.UUIDField()
    provider_ref = serializers.CharField(max_length=128, trim_whitespace=False)
    status = serializers.ChoiceField(choices=["pending", "successful", "failed"])
    amount_rwf = JSONIntegerField(min_value=1, max_value=1_000_000)
    currency = serializers.RegexField(r"^[A-Z]{3}$", max_length=3, trim_whitespace=False)


class CallbackAcceptedSerializer(serializers.Serializer):
    received = serializers.BooleanField()
    duplicate = serializers.BooleanField()


class GrantSerializer(serializers.ModelSerializer):
    class Meta:
        model = CreditGrant
        fields = [
            "id",
            "sequence",
            "amount_ml",
            "state",
            "issued_at",
            "applied_at",
            "delivery_attempt",
            "last_sent_at",
        ]


class PaymentSerializer(serializers.ModelSerializer):
    meter_id = serializers.CharField(source="device_id")
    tariff_version = serializers.IntegerField(source="tariff_id")
    tariff_rwf_per_liter = serializers.IntegerField(source="tariff.price_rwf_per_liter")
    status = serializers.SerializerMethodField()
    fulfillment = serializers.SerializerMethodField()
    grant = GrantSerializer(read_only=True, allow_null=True)
    credit_status = serializers.SerializerMethodField()
    pending_credit_ml = serializers.SerializerMethodField()
    checkout_url = serializers.SerializerMethodField()
    money_received = serializers.BooleanField(read_only=True)
    review_required = serializers.BooleanField(read_only=True)
    mock = serializers.BooleanField(default=True, read_only=True)

    def get_status(self, obj) -> str:
        return services.effective_status(obj)

    def get_fulfillment(self, obj) -> str:
        if services.effective_status(obj) == "expired" and obj.fulfillment == "pending":
            return "none"
        return obj.fulfillment

    def get_credit_status(self, obj) -> str:
        if obj.fulfillment == Payment.Fulfillment.EXCEPTION:
            return "exception"
        grant = getattr(obj, "grant", None)
        if grant:
            return "credit_pending" if grant.state == "issued" else grant.state
        return "payment_pending" if services.effective_status(obj) == "pending" else "none"

    def get_pending_credit_ml(self, obj) -> int:
        grant = getattr(obj, "grant", None)
        return grant.amount_ml if grant and grant.state == "issued" else 0

    def get_checkout_url(self, obj) -> str:
        path = reverse("payment-checkout", kwargs={"payment_id": obj.pk})
        return self.context["request"].build_absolute_uri(path)

    class Meta:
        model = Payment
        fields = [
            "id",
            "provider_ref",
            "customer",
            "meter_id",
            "installation",
            "amount_rwf",
            "currency",
            "volume_ml",
            "tariff_version",
            "tariff_rwf_per_liter",
            "status",
            "fulfillment",
            "created_at",
            "expires_at",
            "completed_at",
            "grant",
            "credit_status",
            "pending_credit_ml",
            "checkout_url",
            "money_received",
            "review_required",
            "mock",
        ]


class PaymentFilterSerializer(StrictSerializer):
    period = serializers.ChoiceField(choices=["day", "week", "month"], required=False)
    date = serializers.DateField(required=False)
    timezone = serializers.CharField(max_length=64, required=False)
    meter_id = serializers.CharField(max_length=15, required=False)
    status = serializers.ChoiceField(choices=Payment.Status.choices, required=False)
    created_from = serializers.DateTimeField(required=False)
    created_to = serializers.DateTimeField(required=False)

    def validate(self, attrs):
        from common.periods import zone

        if "period" not in attrs and ("date" in attrs or "timezone" in attrs):
            raise serializers.ValidationError("date/timezone require period.")
        if "period" in attrs and ("created_from" in attrs or "created_to" in attrs):
            raise serializers.ValidationError("Choose period or explicit timestamp bounds.")
        if "timezone" in attrs:
            zone(attrs["timezone"])
        if (
            "created_from" in attrs
            and "created_to" in attrs
            and attrs["created_from"] > attrs["created_to"]
        ):
            raise serializers.ValidationError("created_from must not exceed created_to.")
        return attrs


class PendingCreditSerializer(serializers.Serializer):
    meter_id = serializers.CharField()
    pending_credit_ml = serializers.IntegerField()
    reported_credit_ml = serializers.IntegerField(allow_null=True)
    reported_credit_verified = serializers.BooleanField()
    last_reported_at = serializers.DateTimeField(allow_null=True)
    supply_authorized = serializers.BooleanField()


class LedgerSerializer(serializers.ModelSerializer):
    class Meta:
        model = LedgerEntry
        fields = [
            "id",
            "payment",
            "grant",
            "kind",
            "amount_rwf",
            "volume_ml",
            "disposition",
            "created_at",
        ]


class ProviderEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProviderEvent
        fields = [
            "event_id",
            "payment",
            "provider_ref",
            "payload",
            "http_status",
            "error_code",
            "duplicate",
            "deliveries",
            "received_at",
            "last_received_at",
        ]


class AnomalySerializer(serializers.ModelSerializer):
    class Meta:
        model = CallbackAnomaly
        fields = ["id", "event", "code", "evidence", "occurrences", "first_seen_at", "last_seen_at"]


class ExceptionSerializer(serializers.ModelSerializer):
    class Meta:
        model = PaymentException
        fields = ["id", "payment", "event", "code", "created_at", "resolved_at"]
