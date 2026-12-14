from common.serializers import StrictIntegerField, StrictSerializer
from rest_framework import serializers

from .models import (
    MAX_COUNTER,
    ConnectionEvent,
    ReadingFields,
    ReconciliationIssue,
    Telemetry,
    TelemetrySnapshot,
)


class CounterField(StrictIntegerField):
    def __init__(self, minimum=0, **kwargs):
        super().__init__(min_value=minimum, max_value=MAX_COUNTER, **kwargs)

    def to_internal_value(self, data):
        if type(data) is not int:
            raise serializers.ValidationError("Expected a JSON integer.")
        return super().to_internal_value(data)


class DeviceBooleanField(serializers.BooleanField):
    def to_internal_value(self, data):
        if type(data) is not bool:
            raise serializers.ValidationError("Expected a JSON boolean.")
        return data


class UTCReadingTimeField(serializers.DateTimeField):
    def to_internal_value(self, data):
        if not isinstance(data, str) or not data.endswith("Z"):
            raise serializers.ValidationError("Use a UTC timestamp ending in Z, or null.")
        return super().to_internal_value(data)


class TelemetryInputSerializer(StrictSerializer):
    device_id = serializers.RegexField(r"^CW-[0-9]{4,12}$", max_length=15)
    boot_id = serializers.UUIDField()
    boot_counter = CounterField(minimum=1)
    seq = CounterField(minimum=1)
    recorded_at = UTCReadingTimeField(allow_null=True)
    total_pulses = CounterField()
    total_ml = CounterField()
    residual_ml = CounterField(required=False, default=0)
    credit_ml = CounterField()
    last_applied_grant_seq = CounterField()
    flow_lpm = serializers.DecimalField(max_digits=12, decimal_places=3, min_value=0)
    pump_commanded = DeviceBooleanField()
    pump_observed = DeviceBooleanField(allow_null=True)
    safety_locked = DeviceBooleanField()
    fault = serializers.ChoiceField(choices=ReadingFields.Fault.choices, allow_null=True)
    firmware_version = serializers.CharField(max_length=64)

    def validate(self, attrs):
        if attrs["residual_ml"] > attrs["total_ml"]:
            raise serializers.ValidationError(
                {"residual_ml": "Residual cannot exceed cumulative volume."}
            )
        return attrs


class AcceptedSerializer(serializers.Serializer):
    accepted = serializers.BooleanField()
    duplicate = serializers.BooleanField()
    latest = serializers.BooleanField()
    server_time = serializers.DateTimeField()


class PollSerializer(serializers.Serializer):
    configurations = serializers.ListField(child=serializers.JSONField(), default=[])
    policy = serializers.JSONField()
    server_time = serializers.DateTimeField()
    grants = serializers.ListField(child=serializers.JSONField())
    commands = serializers.ListField(child=serializers.JSONField())
    supply_authorized = serializers.BooleanField()
    telemetry_interval_seconds = serializers.IntegerField()
    offline_after_seconds = serializers.IntegerField()


READING_FIELDS = [
    "boot_id",
    "boot_counter",
    "seq",
    "recorded_at",
    "received_at",
    "total_pulses",
    "total_ml",
    "residual_ml",
    "credit_ml",
    "last_applied_grant_seq",
    "flow_lpm",
    "pump_commanded",
    "pump_observed",
    "safety_locked",
    "fault",
    "firmware_version",
]


class SnapshotSerializer(serializers.ModelSerializer):
    credit_verified = serializers.SerializerMethodField()

    def get_credit_verified(self, obj) -> bool:
        from apps.operations.accounting import snapshot_verified

        return snapshot_verified(obj.device, obj)

    class Meta:
        model = TelemetrySnapshot
        fields = ["event_id", *READING_FIELDS, "credit_verified"]


class TelemetrySerializer(serializers.ModelSerializer):
    class Meta:
        model = Telemetry
        fields = ["id", *READING_FIELDS]


class IssueSerializer(serializers.ModelSerializer):
    class Meta:
        model = ReconciliationIssue
        fields = [
            "id",
            "boot_id",
            "seq",
            "code",
            "evidence",
            "first_seen_at",
            "last_seen_at",
            "occurrences",
            "resolved_at",
        ]


class ConnectionEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = ConnectionEvent
        fields = ["id", "kind", "outage_started_at", "observed_at"]
