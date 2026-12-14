from decimal import Decimal

from common.serializers import StrictIntegerField, StrictSerializer
from django.urls import reverse
from rest_framework import serializers

from apps.accounts.models import User

from .models import (
    ACTIVE,
    CATEGORIES,
    TERMINAL,
    Attachment,
    DetectionRule,
    Evidence,
    Incident,
    IncidentEvent,
    Observation,
    ReopenRequest,
    Report,
)


class ReportInput(StrictSerializer):
    meter_id = serializers.RegexField(r"^CW-[0-9]{4,12}$")
    category = serializers.ChoiceField(
        choices=["leak", "no_water", "meter", "installation", "other"]
    )
    description = serializers.CharField(min_length=10, max_length=2000)
    idempotency_key = serializers.UUIDField()
    photo = serializers.FileField(required=False)


class EvidenceInput(StrictSerializer):
    notes = serializers.CharField(min_length=10, max_length=2000)
    idempotency_key = serializers.UUIDField()
    photo = serializers.FileField(required=False)


class ActionInput(StrictSerializer):
    action = serializers.ChoiceField(
        choices=[
            "triage",
            "assign",
            "accept",
            "start",
            "complete",
            "verify",
            "resolve",
            "close",
            "dismiss",
            "return_for_rework",
            "reopen",
            "request_reopen",
            "approve_reopen",
            "reject_reopen",
        ]
    )
    reason = serializers.CharField(min_length=10, max_length=2000)
    idempotency_key = serializers.UUIDField()
    technician_id = serializers.UUIDField(required=False)
    priority = serializers.ChoiceField(
        choices=["low", "normal", "high", "critical"], required=False
    )
    verification_notes = serializers.CharField(min_length=10, max_length=2000, required=False)
    reopen_request_id = serializers.UUIDField(required=False)

    def validate(self, attrs):
        allowed = {
            "technician_id": {"assign"},
            "priority": {"triage"},
            "verification_notes": {"verify"},
            "reopen_request_id": {"approve_reopen", "reject_reopen"},
        }
        for field, actions in allowed.items():
            if field in attrs and attrs["action"] not in actions:
                raise serializers.ValidationError({field: "Field does not apply to this action."})
        required = {
            "assign": "technician_id",
            "verify": "verification_notes",
            "approve_reopen": "reopen_request_id",
            "reject_reopen": "reopen_request_id",
        }
        if attrs["action"] in required and required[attrs["action"]] not in attrs:
            raise serializers.ValidationError(
                {required[attrs["action"]]: "Required for this action."}
            )
        return attrs


class IncidentFilter(StrictSerializer):
    meter_id = serializers.CharField(max_length=15, required=False)
    status = serializers.ChoiceField(choices=ACTIVE + TERMINAL, required=False)
    category = serializers.ChoiceField(choices=CATEGORIES, required=False)


class AttachmentSerializer(serializers.ModelSerializer):
    content_url = serializers.SerializerMethodField()

    def get_content_url(self, obj) -> str:
        return reverse(
            "incident-attachment", kwargs={"incident_id": obj.incident_id, "attachment_id": obj.pk}
        )

    class Meta:
        model = Attachment
        fields = [
            "id",
            "content_type",
            "size",
            "width",
            "height",
            "sha256",
            "created_at",
            "content_url",
        ]


class IncidentSerializer(serializers.ModelSerializer):
    meter_id = serializers.CharField(source="device_id")
    assigned_technician = serializers.SerializerMethodField()
    contact = serializers.SerializerMethodField()

    def get_assigned_technician(self, obj) -> dict | None:
        return (
            {"id": str(obj.assigned_to_id), "display_name": obj.assigned_to.display_name}
            if obj.assigned_to_id
            else None
        )

    def get_contact(self, obj) -> dict:
        user = self.context["request"].user
        return obj.contact if user.role in {"administrator", "operator", "technician"} else {}

    class Meta:
        model = Incident
        fields = [
            "id",
            "meter_id",
            "installation",
            "category",
            "source",
            "status",
            "priority",
            "description",
            "location",
            "contact",
            "rule",
            "first_seen_at",
            "last_seen_at",
            "observation_count",
            "assigned_technician",
            "assignment_generation",
            "cycle",
            "created_at",
            "updated_at",
        ]


class IncidentEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = IncidentEvent
        fields = [
            "id",
            "actor",
            "action",
            "reason",
            "from_status",
            "to_status",
            "payload",
            "created_at",
        ]


class ObservationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Observation
        fields = ["id", "source_key", "evidence", "observed_at", "received_at"]


class ReportSerializer(serializers.ModelSerializer):
    attachments = AttachmentSerializer(many=True)

    class Meta:
        model = Report
        fields = [
            "id",
            "incident",
            "category",
            "description",
            "location",
            "created_at",
            "attachments",
        ]


class EvidenceSerializer(serializers.ModelSerializer):
    attachments = AttachmentSerializer(many=True)

    class Meta:
        model = Evidence
        fields = [
            "id",
            "author",
            "notes",
            "assignment_generation",
            "cycle",
            "created_at",
            "attachments",
        ]


class ReopenSerializer(serializers.ModelSerializer):
    class Meta:
        model = ReopenRequest
        fields = [
            "id",
            "reason",
            "status",
            "created_at",
            "decided_at",
            "decided_by",
            "decision_reason",
        ]


class ActionOutput(serializers.Serializer):
    incident = IncidentSerializer()
    event = IncidentEventSerializer()
    duplicate = serializers.BooleanField()


class TechnicianSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "display_name"]


class RuleInput(StrictSerializer):
    reason = serializers.CharField(min_length=10, max_length=1000)
    calibration_note = serializers.CharField(min_length=10, max_length=1000)
    calibrated = serializers.BooleanField(default=False)
    effective_from = serializers.DateTimeField(required=False)
    pulses_per_liter = StrictIntegerField(min_value=1, max_value=100000, default=450)
    tolerance_percent = StrictIntegerField(min_value=1, max_value=100, default=20)
    high_flow_lpm = serializers.DecimalField(
        max_digits=9, decimal_places=3, min_value=Decimal("0.001"), default="20.000"
    )
    high_flow_seconds = StrictIntegerField(min_value=1, max_value=3600, default=60)
    disabled_flow_lpm = serializers.DecimalField(
        max_digits=9, decimal_places=3, min_value=0, default="0.100"
    )
    coast_down_seconds = StrictIntegerField(min_value=0, max_value=300, default=10)
    disabled_flow_seconds = StrictIntegerField(min_value=1, max_value=3600, default=15)
    no_flow_lpm = serializers.DecimalField(
        max_digits=9, decimal_places=3, min_value=0, default="0.010"
    )
    no_flow_seconds = StrictIntegerField(min_value=1, max_value=3600, default=30)
    min_samples = StrictIntegerField(min_value=2, max_value=100, default=3)
    max_gap_seconds = StrictIntegerField(min_value=1, max_value=300, default=20)


class RuleSerializer(serializers.ModelSerializer):
    class Meta:
        model = DetectionRule
        fields = [
            "version",
            "effective_from",
            "created_at",
            "created_by",
            "reason",
            "calibration_note",
            "calibrated",
            "pulses_per_liter",
            "tolerance_percent",
            "high_flow_lpm",
            "high_flow_seconds",
            "disabled_flow_lpm",
            "coast_down_seconds",
            "disabled_flow_seconds",
            "no_flow_lpm",
            "no_flow_seconds",
            "min_samples",
            "max_gap_seconds",
        ]
