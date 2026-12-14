from common.periods import window
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import generics
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsCustomer
from apps.accounts.serializers import UserSerializer
from apps.devices.models import Installation
from apps.devices.selectors import meters_for

from . import serializers as s
from .models import Notification
from .summaries import summary
from .usage import usage


def filters(request, serializer_type, paginated=False):
    ignored = {"page", "page_size"} if paginated else set()
    serializer = serializer_type(
        data={k: v for k, v in request.query_params.items() if k not in ignored}
    )
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


class SummaryView(APIView):
    permission_classes = [IsCustomer]

    @extend_schema(parameters=[s.SummaryFilter], responses=s.SummaryOutput)
    @transaction.atomic
    def get(self, request, meter_id):
        values = filters(request, s.SummaryFilter)
        device = get_object_or_404(
            meters_for(request.user).select_for_update(of=("self",)), pk=meter_id
        )
        return Response(
            s.SummaryOutput(
                summary(device, request.user, values["timezone"], request),
                context={"request": request},
            ).data
        )


class UsageView(APIView):
    permission_classes = [IsCustomer]

    @extend_schema(parameters=[s.UsageFilter], responses=s.UsageHistoryOutput)
    def get(self, request, meter_id):
        values = filters(request, s.UsageFilter)
        installations = Installation.objects.filter(device_id=meter_id, customer=request.user)
        if "installation_id" in values:
            installation = get_object_or_404(installations, pk=values["installation_id"])
        else:
            installation = installations.order_by("-valid_from", "-pk").first()
            if installation is None:
                raise NotFound()
        bounds = window(values["period"], values.get("date"), values["timezone"])
        return Response(
            s.UsageHistoryOutput(
                {
                    "meter_id": meter_id,
                    "installation_id": str(installation.pk),
                    "installation_ended": installation.valid_to is not None,
                    **usage(installation, bounds),
                }
            ).data
        )


class NotificationListView(generics.ListAPIView):
    permission_classes = [IsCustomer]
    serializer_class = s.NotificationSerializer
    queryset = Notification.objects.none()

    @extend_schema(parameters=[s.NotificationFilter])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        values = filters(self.request, s.NotificationFilter, True)
        result = Notification.objects.filter(recipient=self.request.user).select_related(
            "installation"
        )
        if "unread" in values:
            result = result.filter(read_at__isnull=values["unread"])
        if "kind" in values:
            result = result.filter(kind=values["kind"])
        return result.order_by("-created_at", "-id")


class UnreadView(APIView):
    permission_classes = [IsCustomer]

    @extend_schema(responses=s.NotificationCount)
    def get(self, request):
        filters(request, s.ReadInput)
        return Response(
            {
                "unread_count": Notification.objects.filter(
                    recipient=request.user, read_at__isnull=True
                ).count(),
                "poll_after_seconds": 15,
            }
        )


class ReadView(APIView):
    permission_classes = [IsCustomer]

    @extend_schema(request=s.ReadInput, responses=s.NotificationSerializer)
    def post(self, request, notification_id):
        serializer = s.ReadInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        notification = get_object_or_404(
            Notification.objects.select_related("installation"),
            pk=notification_id,
            recipient=request.user,
        )
        Notification.objects.filter(
            pk=notification.pk, recipient=request.user, read_at__isnull=True
        ).update(read_at=timezone.now())
        notification.refresh_from_db()
        return Response(s.NotificationSerializer(notification).data)


class PrivacyView(APIView):
    permission_classes = [IsCustomer]

    @extend_schema(responses=s.PrivacyOutput)
    def get(self, request):
        filters(request, s.ReadInput)
        return Response(
            {
                "profile": UserSerializer(request.user).data,
                "notification_channel": "in_app",
                "default_timezone": "Africa/Kigali",
                "data_stored": [
                    "phone_and_profile",
                    "installation_location",
                    "meter_readings",
                    "payments_and_credit",
                    "notifications_and_read_state",
                    "incident_reports_and_service_history",
                    "authorized_report_and_work_photos",
                ],
                "access": (
                    "Customer APIs expose your own records. Authorized utility staff manage "
                    "installations, accounting and service operations."
                ),
                "routes": {
                    "profile": "/api/v1/auth/me/",
                    "payments": "/api/v1/payments/",
                    "notifications": "/api/v1/notifications/",
                    "installations": "/api/v1/installations/",
                },
            }
        )
