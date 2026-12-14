from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiTypes, extend_schema
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsAdministrator, IsUtilityStaff
from apps.devices.selectors import meters_for
from apps.telemetry.views import DeviceView

from . import serializers as s
from . import services
from .models import ReconciliationCase, SupplyCommand, UtilityHold


class AckView(DeviceView):
    @extend_schema(request=s.AckSerializer, responses=s.AckAccepted)
    def post(self, request):
        serializer = s.AckSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(services.acknowledge(request.user, serializer.validated_data))


class ControlView(APIView):
    permission_classes = [IsUtilityStaff]

    @extend_schema(responses=s.ControlOutput)
    def get(self, request, meter_id):
        device = get_object_or_404(meters_for(request.user), pk=meter_id)
        return Response(
            {
                "commands": s.CommandSerializer(
                    SupplyCommand.objects.filter(device=device).order_by("-sequence")[:100],
                    many=True,
                ).data,
                "holds": s.HoldSerializer(
                    UtilityHold.objects.filter(device=device).order_by("-created_at")[:100],
                    many=True,
                ).data,
            }
        )

    @extend_schema(
        request=s.CommandInput, responses={200: s.CommandSerializer, 201: s.CommandSerializer}
    )
    def post(self, request, meter_id):
        serializer = s.CommandInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        command, created = services.create_command(
            request.user, meter_id, **serializer.validated_data
        )
        return Response(s.CommandSerializer(command).data, status=201 if created else 200)


class ReconciliationView(APIView):
    permission_classes = [IsUtilityStaff]

    @extend_schema(responses=s.CaseSerializer(many=True))
    def get(self, request, meter_id):
        device = get_object_or_404(meters_for(request.user), pk=meter_id)
        return Response(
            s.CaseSerializer(
                ReconciliationCase.objects.filter(device=device).order_by("-created_at")[:100],
                many=True,
            ).data
        )

    @extend_schema(request=s.ReconcileInput, responses=OpenApiTypes.OBJECT)
    def post(self, request, meter_id):
        self.permission_classes = [IsAdministrator]
        self.check_permissions(request)
        serializer = s.ReconcileInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(services.reconcile(request.user, meter_id, **serializer.validated_data))
