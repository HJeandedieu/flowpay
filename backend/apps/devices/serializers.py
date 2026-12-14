from common.serializers import StrictIntegerField, StrictSerializer
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.telemetry.serializers import SnapshotSerializer
from apps.telemetry.status import state_for

from .models import Device, DeviceEvent, Installation, LocationFields, MeterClaim
from .services import LOCATION_FIELDS


class ProvisionSerializer(StrictSerializer):
    branch_id = serializers.SlugField(max_length=32, required=False)

    def validate_branch_id(self, value):
        from apps.portal.models import Branch

        if not Branch.objects.filter(pk=value).exists():
            raise serializers.ValidationError("Unknown branch.")
        return value

    meter_id = serializers.RegexField(r"^CW-[0-9]{4,12}$", max_length=15)
    serial_number = serializers.CharField(max_length=64)
    hardware_model = serializers.CharField(max_length=100)
    reason = serializers.CharField(max_length=500)

    def validate_serial_number(self, value):
        field = serializers.RegexField(r"^[A-Z0-9][A-Z0-9._-]{0,63}$")
        return field.run_validation(value.upper())


class ReasonSerializer(StrictSerializer):
    reason = serializers.CharField(max_length=500)


class ClaimInputSerializer(StrictSerializer):
    meter_id = serializers.RegexField(r"^CW-[0-9]{4,12}$", max_length=15)
    claim_code = serializers.CharField(max_length=128, trim_whitespace=False, write_only=True)
    address = serializers.CharField(max_length=255)
    district = serializers.CharField(max_length=100)
    sector = serializers.CharField(max_length=100)
    cell = serializers.CharField(max_length=100)
    village = serializers.CharField(max_length=100)
    latitude = serializers.DecimalField(max_digits=9, decimal_places=6, min_value=-90, max_value=90)
    longitude = serializers.DecimalField(
        max_digits=9, decimal_places=6, min_value=-180, max_value=180
    )
    accuracy_m = serializers.DecimalField(
        max_digits=9, decimal_places=2, min_value=0, required=False, allow_null=True, default=None
    )
    location_source = serializers.ChoiceField(choices=LocationFields.Source.choices)
    location_consent = serializers.BooleanField()
    pin_confirmed = serializers.BooleanField()

    def validate(self, attrs):
        if not attrs["location_consent"] or not attrs["pin_confirmed"]:
            raise serializers.ValidationError(
                "Installation location consent and a confirmed pin are required."
            )
        if attrs["location_source"] == "manual" and attrs["accuracy_m"] is not None:
            raise serializers.ValidationError(
                {"accuracy_m": "Manual pins do not have measured GPS accuracy."}
            )
        return attrs


class DecisionSerializer(ReasonSerializer):
    decision = serializers.ChoiceField(choices=["approve", "reject"])


class LifecycleSerializer(ReasonSerializer):
    action = serializers.ChoiceField(choices=["suspend", "reactivate", "retire", "reassign"])
    verified_remaining_ml = StrictIntegerField(min_value=0, required=False)
    verified_pending_grants = StrictIntegerField(min_value=0, required=False)
    supervised_reset_confirmed = serializers.BooleanField(required=False)
    evidence = serializers.CharField(min_length=10, max_length=1000, required=False)

    def validate(self, attrs):
        proof = {
            "verified_remaining_ml",
            "verified_pending_grants",
            "supervised_reset_confirmed",
            "evidence",
        }
        if attrs["action"] == "reassign":
            if proof - set(attrs):
                raise serializers.ValidationError(
                    "Reassignment requires supervised zero-credit evidence."
                )
        elif proof.intersection(attrs):
            raise serializers.ValidationError("Handover evidence applies only to reassignment.")
        return attrs


class QRSerializer(serializers.Serializer):
    version = serializers.IntegerField()
    meter_id = serializers.CharField()
    claim_code = serializers.CharField()
    expires_at = serializers.DateTimeField()


class ClaimCodeSerializer(serializers.Serializer):
    meter_id = serializers.CharField()
    claim_code = serializers.CharField()
    claim_code_expires_at = serializers.DateTimeField()
    qr_payload = QRSerializer()


class ProvisionResponseSerializer(ClaimCodeSerializer):
    device_credential = serializers.CharField()


class CredentialSerializer(serializers.Serializer):
    meter_id = serializers.CharField()
    device_credential = serializers.CharField()


class LifecycleResponseSerializer(serializers.Serializer):
    meter_id = serializers.CharField()
    activation = serializers.ChoiceField(choices=Device.Activation.choices)
    device_credential = serializers.CharField(required=False)
    claim_code = serializers.CharField(required=False)
    claim_code_expires_at = serializers.DateTimeField(required=False)
    qr_payload = QRSerializer(required=False)


class ClaimSerializer(serializers.ModelSerializer):
    meter_id = serializers.CharField(source="device_id")

    class Meta:
        model = MeterClaim
        fields = [
            "id",
            "meter_id",
            "customer",
            "status",
            "submitted_at",
            "decided_at",
            "decided_by",
            "decision_reason",
            *LOCATION_FIELDS,
        ]


class InstallationSerializer(serializers.ModelSerializer):
    meter_id = serializers.CharField(source="device_id")

    class Meta:
        model = Installation
        fields = [
            "id",
            "meter_id",
            "customer",
            "claim",
            "approved_by",
            "valid_from",
            "valid_to",
            "end_reason",
            *LOCATION_FIELDS,
        ]


class MeterSerializer(serializers.ModelSerializer):
    current_installation = serializers.SerializerMethodField()
    connectivity = serializers.SerializerMethodField()
    supply_state = serializers.SerializerMethodField()
    freshness = serializers.SerializerMethodField()
    freshness_reason = serializers.SerializerMethodField()
    data_stale = serializers.SerializerMethodField()
    telemetry = serializers.SerializerMethodField()
    firmware_version = serializers.CharField(read_only=True)
    reconciliation_required = serializers.BooleanField(default=False, read_only=True)
    supply_authorized = serializers.SerializerMethodField()
    desired_enabled = serializers.SerializerMethodField()

    def get_desired_enabled(self, obj) -> bool:
        from apps.operations.models import ControlState

        state = ControlState.objects.filter(device=obj).first()
        return state.desired_enabled if state else True

    def get_supply_authorized(self, obj) -> bool:
        from apps.operations.accounting import authorized_supply

        state = self.state(obj)
        return authorized_supply(obj, state["snapshot"], state["freshness"] == "fresh")

    last_seen_at = serializers.DateTimeField(default=None, allow_null=True, read_only=True)

    def state(self, obj):
        if not hasattr(self, "_states"):
            self._states = {}
        if obj.pk not in self._states:
            request = self.context.get("request")
            self._states[obj.pk] = state_for(obj, request.user if request else None)
        return self._states[obj.pk]

    def get_connectivity(self, obj) -> str:
        return self.state(obj)["connectivity"]

    def get_supply_state(self, obj) -> str:
        return self.state(obj)["supply_state"]

    def get_freshness(self, obj) -> str:
        return self.state(obj)["freshness"]

    def get_freshness_reason(self, obj) -> str:
        return self.state(obj)["freshness_reason"]

    def get_data_stale(self, obj) -> bool:
        return self.state(obj)["data_stale"]

    @extend_schema_field(SnapshotSerializer(allow_null=True))
    def get_telemetry(self, obj):
        snapshot = self.state(obj)["snapshot"]
        return SnapshotSerializer(snapshot).data if snapshot else None

    @extend_schema_field(InstallationSerializer(allow_null=True))
    def get_current_installation(self, obj):
        current = obj.current_installations
        return InstallationSerializer(current[0]).data if current else None

    class Meta:
        model = Device
        fields = [
            "meter_id",
            "serial_number",
            "hardware_model",
            "activation",
            "created_at",
            "current_installation",
            "connectivity",
            "supply_state",
            "supply_authorized",
            "desired_enabled",
            "last_seen_at",
            "firmware_version",
            "freshness",
            "freshness_reason",
            "data_stale",
            "telemetry",
            "reconciliation_required",
        ]


class EventSerializer(serializers.ModelSerializer):
    class Meta:
        model = DeviceEvent
        fields = ["id", "actor", "action", "reason", "details", "created_at"]


class ClaimFilterSerializer(StrictSerializer):
    status = serializers.ChoiceField(choices=MeterClaim.Status.choices, required=False)


class MapFilterSerializer(StrictSerializer):
    district = serializers.CharField(max_length=100, required=False)
    activation = serializers.ChoiceField(choices=Device.Activation.choices, required=False)
