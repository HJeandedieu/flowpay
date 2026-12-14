from common.periods import zone
from common.serializers import StrictSerializer
from rest_framework import serializers

from apps.accounts.serializers import UserSerializer
from apps.devices.serializers import MeterSerializer

from .models import Notification


class SummaryFilter(StrictSerializer):
    timezone = serializers.CharField(max_length=64, default="Africa/Kigali")

    def validate_timezone(self, value):
        zone(value)
        return value


class UsageFilter(SummaryFilter):
    installation_id = serializers.UUIDField(required=False)
    period = serializers.ChoiceField(choices=["day", "week", "month"], default="day")
    date = serializers.DateField(required=False)


class NotificationFilter(StrictSerializer):
    unread = serializers.BooleanField(required=False)
    kind = serializers.ChoiceField(choices=Notification.Kind.choices, required=False)


class NotificationSerializer(serializers.ModelSerializer):
    target = serializers.SerializerMethodField()

    def get_target(self, obj) -> dict:
        if obj.installation.valid_to is not None:
            return {
                "screen": "notification",
                "notification_id": str(obj.pk),
                "reason": "installation_ended",
            }
        return obj.target

    class Meta:
        model = Notification
        fields = [
            "id",
            "kind",
            "title",
            "message",
            "data",
            "target",
            "occurred_at",
            "created_at",
            "read_at",
        ]


class ReadInput(StrictSerializer):
    pass


class NotificationCount(serializers.Serializer):
    unread_count = serializers.IntegerField()
    poll_after_seconds = serializers.IntegerField()


class PeriodWindow(serializers.Serializer):
    period = serializers.ChoiceField(choices=["day", "week", "month"])
    timezone = serializers.CharField()
    date = serializers.DateField()
    start = serializers.DateTimeField()
    end = serializers.DateTimeField()


class UsageDay(serializers.Serializer):
    date = serializers.DateField()
    observed_volume_ml = serializers.IntegerField()
    chargeable_volume_ml = serializers.IntegerField()
    residual_volume_ml = serializers.IntegerField()
    reading_count = serializers.IntegerField()
    incomplete = serializers.BooleanField()
    reasons = serializers.ListField(child=serializers.CharField())


class UsageOutput(serializers.Serializer):
    window = PeriodWindow()
    data_stale = serializers.BooleanField()
    observed_volume_ml = serializers.IntegerField()
    chargeable_volume_ml = serializers.IntegerField()
    residual_volume_ml = serializers.IntegerField()
    reading_count = serializers.IntegerField()
    first_observation_at = serializers.DateTimeField(allow_null=True)
    last_observation_at = serializers.DateTimeField(allow_null=True)
    incomplete = serializers.BooleanField()
    reasons = serializers.ListField(child=serializers.CharField())
    unallocated_daily_volume_ml = serializers.IntegerField()
    days = UsageDay(many=True)


class UsageHistoryOutput(UsageOutput):
    meter_id = serializers.CharField()
    installation_id = serializers.UUIDField()
    installation_ended = serializers.BooleanField()


class SummaryOutput(serializers.Serializer):
    meter = MeterSerializer()
    reported_credit_ml = serializers.IntegerField(allow_null=True)
    credit_verified = serializers.BooleanField()
    credit_source = serializers.ChoiceField(choices=["telemetry", "acknowledgement", "none"])
    credit_reported_at = serializers.DateTimeField(allow_null=True)
    pending_credit_ml = serializers.IntegerField()
    flow_lpm = serializers.DecimalField(max_digits=12, decimal_places=3, allow_null=True)
    measurement_at = serializers.DateTimeField(allow_null=True)
    received_at = serializers.DateTimeField(allow_null=True)
    supply_authorized = serializers.BooleanField()
    disable_reasons = serializers.ListField(child=serializers.CharField())
    warning_baseline_ml = serializers.IntegerField(allow_null=True)
    low_threshold_ml = serializers.IntegerField(allow_null=True)
    low_threshold_percent = serializers.IntegerField()
    low_threshold_policy_version = serializers.IntegerField(allow_null=True)
    today_usage = UsageOutput()
    poll_after_seconds = serializers.IntegerField()
    generated_at = serializers.DateTimeField()


class PrivacyOutput(serializers.Serializer):
    profile = UserSerializer()
    notification_channel = serializers.CharField()
    default_timezone = serializers.CharField()
    data_stored = serializers.ListField(child=serializers.CharField())
    access = serializers.CharField()
    routes = serializers.DictField(child=serializers.CharField())
