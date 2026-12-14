from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import generics
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.accounts.permissions import IsCustomer, IsUtilityStaff
from apps.devices.selectors import meters_for

from . import serializers as s
from . import services
from .authentication import DeviceAuthentication, IsDevice
from .models import ConnectionEvent, ReconciliationIssue, Telemetry
from .parsers import BodyTooLarge, DeviceJSONParser


class DeviceView(APIView):
    authentication_classes = [DeviceAuthentication]
    permission_classes = [IsDevice]
    parser_classes = [DeviceJSONParser]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "device"

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        length = request.META.get("CONTENT_LENGTH")
        if length and length.isdigit() and int(length) > 16_384:
            raise BodyTooLarge()
        if request.method == "GET" and length and length != "0":
            raise ValidationError("Device polling does not accept a request body.")
        if request.query_params:
            raise ValidationError("Device routes do not accept query selectors.")


class TelemetryView(DeviceView):
    @extend_schema(request=s.TelemetryInputSerializer, responses=s.AcceptedSerializer)
    def post(self, request):
        serializer = s.TelemetryInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(
            s.AcceptedSerializer(services.ingest(request.user, serializer.validated_data)).data
        )


class PollView(DeviceView):
    @extend_schema(responses=s.PollSerializer)
    def get(self, request):
        return Response(s.PollSerializer(services.poll(request.user)).data)


class HistoryView(generics.ListAPIView):
    permission_classes = [IsCustomer | IsUtilityStaff]
    queryset = Telemetry.objects.none()
    serializer_class = s.TelemetrySerializer

    def get_queryset(self):
        device = get_object_or_404(meters_for(self.request.user), pk=self.kwargs["meter_id"])
        queryset = Telemetry.objects.filter(device=device)
        if self.request.user.role == "customer":
            queryset = queryset.filter(installation=device.current_installations[0])
        return queryset.order_by("-boot_counter", "-seq")


class IssueListView(generics.ListAPIView):
    permission_classes = [IsUtilityStaff]
    queryset = ReconciliationIssue.objects.none()
    serializer_class = s.IssueSerializer

    def get_queryset(self):
        device = get_object_or_404(meters_for(self.request.user), pk=self.kwargs["meter_id"])
        return ReconciliationIssue.objects.filter(device=device).order_by("-last_seen_at", "-id")


class ConnectionListView(generics.ListAPIView):
    permission_classes = [IsUtilityStaff]
    queryset = ConnectionEvent.objects.none()
    serializer_class = s.ConnectionEventSerializer

    def get_queryset(self):
        device = get_object_or_404(meters_for(self.request.user), pk=self.kwargs["meter_id"])
        return ConnectionEvent.objects.filter(device=device).order_by("-observed_at", "-id")
