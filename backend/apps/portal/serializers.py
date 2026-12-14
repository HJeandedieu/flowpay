from datetime import timedelta

from common.serializers import StrictIntegerField, StrictSerializer
from django.utils import timezone
from rest_framework import serializers

from apps.billing.serializers import ExceptionSerializer, GrantSerializer
from apps.devices.serializers import MeterSerializer

from .models import AlertPolicy, AuditEntry, Branch, DevicePolicy


class PortalFilter(StrictSerializer):
    branch_id = serializers.SlugField(max_length=32, required=False)
    meter_id = serializers.RegexField(r"^CW-[0-9]{4,12}$", required=False)
    search = serializers.CharField(max_length=100, required=False)
    activation = serializers.ChoiceField(
        choices=["provisioned", "pending", "active", "suspended", "retired"], required=False
    )
    connectivity = serializers.ChoiceField(choices=["online", "offline", "unknown"], required=False)
    status = serializers.CharField(max_length=16, required=False)
    district = serializers.CharField(max_length=100, required=False)
    supply = serializers.ChoiceField(choices=["enabled", "disabled", "unknown"], required=False)
    fault = serializers.ChoiceField(
        choices=[
            "none",
            "no_flow",
            "unexpected_flow",
            "invalid_reading",
            "corrupt_state",
            "watchdog_reset",
            "other",
        ],
        required=False,
    )
    severity = serializers.ChoiceField(
        choices=["low", "normal", "high", "critical"], required=False
    )
    created_from = serializers.DateTimeField(required=False)
    created_to = serializers.DateTimeField(required=False)

    def validate(self, attrs):
        now = timezone.now()
        attrs.setdefault("created_to", now)
        if "created_from" not in attrs:
            try:
                attrs["created_from"] = attrs["created_to"] - timedelta(days=7)
            except OverflowError:
                raise serializers.ValidationError(
                    "Date range is outside supported bounds."
                ) from None
        if attrs["created_to"] < attrs["created_from"] or attrs["created_to"] - attrs[
            "created_from"
        ] > timedelta(days=31):
            raise serializers.ValidationError("Use an ordered date range of at most 31 days.")
        return attrs


class RegistrySerializer(MeterSerializer):
    branch_id = serializers.CharField(read_only=True)

    class Meta(MeterSerializer.Meta):
        fields = [*MeterSerializer.Meta.fields, "branch_id"]


class BranchInput(StrictSerializer):
    code = serializers.RegexField(r"^[a-z][a-z0-9_-]{0,31}$")
    name = serializers.CharField(max_length=100)
    reason = serializers.CharField(min_length=10, max_length=1000)


class BranchSerializer(serializers.ModelSerializer):
    class Meta:
        model = Branch
        fields = ["code", "name", "created_at"]


class AuditSerializer(serializers.ModelSerializer):
    class Meta:
        model = AuditEntry
        fields = [
            "id",
            "branch",
            "actor_id",
            "actor_role",
            "action",
            "resource_type",
            "resource_id",
            "reason",
            "outcome",
            "data",
            "created_at",
        ]


class PolicyInput(StrictSerializer):
    reason = serializers.CharField(min_length=10, max_length=1000)
    effective_from = serializers.DateTimeField(required=False)
    pulses_per_liter = StrictIntegerField(min_value=1, max_value=100000, default=450)
    no_flow_timeout_seconds = StrictIntegerField(min_value=1, max_value=300, default=30)
    coast_down_seconds = StrictIntegerField(min_value=0, max_value=60, default=10)


class PolicySerializer(serializers.ModelSerializer):
    class Meta:
        model = DevicePolicy
        fields = [
            "id",
            "sequence",
            "payload",
            "payload_hash",
            "reason",
            "created_by",
            "created_at",
            "effective_from",
            "state",
            "last_sent_at",
            "acknowledged_at",
            "rejection_reason",
        ]


class StaffInput(StrictSerializer):
    role = serializers.ChoiceField(
        choices=["customer", "administrator", "operator", "technician"], required=False
    )
    branch_id = serializers.SlugField(max_length=32, required=False)
    is_active = serializers.BooleanField(required=False)
    is_phone_verified = serializers.BooleanField(required=False)
    reason = serializers.CharField(min_length=10, max_length=1000)


class PortalGrantSerializer(GrantSerializer):
    meter_id = serializers.CharField(source="device_id")

    class Meta(GrantSerializer.Meta):
        fields = [*GrantSerializer.Meta.fields, "meter_id", "payment", "installation"]


class PortalExceptionSerializer(ExceptionSerializer):
    meter_id = serializers.CharField(source="payment.device_id")
    amount_rwf = serializers.IntegerField(source="payment.amount_rwf")

    class Meta(ExceptionSerializer.Meta):
        fields = [*ExceptionSerializer.Meta.fields, "meter_id", "amount_rwf"]


class AlertPolicyInput(StrictSerializer):
    low_credit_percent = StrictIntegerField(min_value=1, max_value=99)
    effective_from = serializers.DateTimeField(required=False)
    reason = serializers.CharField(min_length=10, max_length=1000)


class AlertPolicySerializer(serializers.ModelSerializer):
    class Meta:
        model = AlertPolicy
        fields = [
            "version",
            "low_credit_percent",
            "effective_from",
            "created_at",
            "created_by",
            "reason",
        ]
