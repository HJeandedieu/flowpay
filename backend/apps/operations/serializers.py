from common.serializers import StrictSerializer
from rest_framework import serializers

from apps.telemetry.serializers import CounterField, DeviceBooleanField

from .models import ReconciliationCase, SupplyCommand, UtilityHold


class AckSerializer(StrictSerializer):
    device_id = serializers.RegexField(r"^CW-[0-9]{4,12}$")
    ack_id = serializers.UUIDField()
    kind = serializers.ChoiceField(choices=["grant", "command", "config"])
    config_sequence = CounterField(minimum=1, required=False)
    config_hash = serializers.RegexField(r"^[0-9a-f]{64}$", required=False)
    target_id = serializers.UUIDField()
    attempt = CounterField(minimum=1, default=1)
    result = serializers.ChoiceField(choices=["applied", "rejected"])
    reason = serializers.CharField(max_length=500, required=False, default="", allow_blank=True)
    grant_sequence = CounterField(minimum=1, required=False)
    command_sequence = CounterField(minimum=1, required=False)
    last_applied_grant_seq = CounterField()
    total_ml = CounterField()
    residual_ml = CounterField(default=0)
    credit_ml = CounterField()
    credit_after_apply_ml = CounterField(required=False)
    total_ml_at_apply = CounterField(required=False)
    residual_ml_at_apply = CounterField(required=False)
    pump_commanded = DeviceBooleanField()
    safety_locked = DeviceBooleanField()

    def validate(self, attrs):
        required = {
            "grant": ["grant_sequence"],
            "command": ["command_sequence"],
            "config": ["config_sequence", "config_hash"],
        }[attrs["kind"]]
        if attrs["kind"] == "grant" and attrs["result"] == "applied":
            required.append("credit_after_apply_ml")
        if any(field not in attrs for field in required):
            raise serializers.ValidationError("Missing acknowledgement counters.")
        if attrs["result"] == "rejected" and not attrs["reason"]:
            raise serializers.ValidationError("A rejection reason is required.")
        if attrs["residual_ml"] > attrs["total_ml"]:
            raise serializers.ValidationError("Invalid residual volume.")
        return attrs


class CommandInput(StrictSerializer):
    action = serializers.ChoiceField(choices=["enable", "disable", "clear_hold"])
    reason = serializers.CharField(max_length=500)
    idempotency_key = serializers.UUIDField()
    hold_id = serializers.UUIDField(required=False, allow_null=True)
    expires_in = serializers.IntegerField(min_value=5, max_value=3600, default=60)

    def validate(self, attrs):
        if attrs["action"] == "clear_hold" and not attrs.get("hold_id"):
            raise serializers.ValidationError("Select the utility hold to clear.")
        return attrs


class CommandSerializer(serializers.ModelSerializer):
    class Meta:
        model = SupplyCommand
        fields = [
            "id",
            "sequence",
            "action",
            "hold_id",
            "reason",
            "issued_at",
            "expires_at",
            "state",
            "acknowledged_at",
            "rejection_reason",
        ]


class HoldSerializer(serializers.ModelSerializer):
    class Meta:
        model = UtilityHold
        fields = ["id", "reason", "active", "created_at", "confirmed_at", "cleared_at"]


class CaseSerializer(serializers.ModelSerializer):
    class Meta:
        model = ReconciliationCase
        fields = [
            "id",
            "code",
            "reference_key",
            "evidence",
            "blocking",
            "created_at",
            "last_seen_at",
            "resolved_at",
            "resolution_reason",
        ]


class AckAccepted(serializers.Serializer):
    accepted = serializers.BooleanField()
    duplicate = serializers.BooleanField()
    server_time = serializers.DateTimeField()


class ControlOutput(serializers.Serializer):
    commands = CommandSerializer(many=True)
    holds = HoldSerializer(many=True)


class ReconcileInput(StrictSerializer):
    action = serializers.ChoiceField(
        choices=["review_case", "review_telemetry_issue", "retry_grant", "release_payment"]
    )
    target_id = serializers.CharField(max_length=128)
    reason = serializers.CharField(max_length=500)
    evidence = serializers.CharField(max_length=1000)
    idempotency_key = serializers.UUIDField()

    def validate(self, attrs):
        from uuid import UUID

        try:
            if attrs["action"] in {"review_case", "review_telemetry_issue"}:
                if int(attrs["target_id"]) < 1:
                    raise ValueError()
            else:
                UUID(attrs["target_id"])
        except ValueError:
            raise serializers.ValidationError("Invalid reconciliation target.") from None
        return attrs
