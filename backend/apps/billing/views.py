from uuid import UUID

from common.errors import envelope
from common.health import ErrorSerializer
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsAdministrator, IsCustomer, IsUtilityStaff
from apps.devices.selectors import meters_for
from apps.operations.accounting import authorized_supply, snapshot_verified
from apps.telemetry.status import state_for

from . import selectors, services
from . import serializers as s
from .authentication import CallbackJSONParser, IsMockProvider, ProviderAuthentication
from .models import (
    CallbackAnomaly,
    CreditGrant,
    LedgerEntry,
    Payment,
    PaymentException,
    ProviderEvent,
    Tariff,
)

READ_PERMISSIONS = [IsCustomer | IsUtilityStaff]


class TariffListView(generics.ListAPIView):
    queryset = Tariff.objects.order_by("-version")
    serializer_class = s.TariffSerializer
    permission_classes = READ_PERMISSIONS

    def get_permissions(self):
        return [IsAdministrator()] if self.request.method == "POST" else super().get_permissions()

    @extend_schema(request=s.TariffInputSerializer, responses={201: s.TariffSerializer})
    def post(self, request):
        serializer = s.TariffInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(
            s.TariffSerializer(
                services.create_tariff(request.user, **serializer.validated_data)
            ).data,
            status=201,
        )


class CurrentTariffView(APIView):
    permission_classes = READ_PERMISSIONS

    @extend_schema(responses=s.TariffSerializer)
    def get(self, request):
        return Response(s.TariffSerializer(services.current_tariff()).data)


class PreviewView(APIView):
    permission_classes = [IsCustomer]

    @extend_schema(request=s.PreviewInputSerializer, responses=s.PreviewSerializer)
    def post(self, request):
        serializer = s.PreviewInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(
            s.PreviewSerializer(services.preview(request.user, **serializer.validated_data)).data
        )


class CreatePaymentView(APIView):
    permission_classes = [IsCustomer]

    @extend_schema(
        request=s.PurchaseSerializer,
        parameters=[
            OpenApiParameter(
                "Idempotency-Key",
                str,
                OpenApiParameter.HEADER,
                required=True,
                description="Customer-scoped UUID; preserve on retries.",
            )
        ],
        responses={201: s.PaymentSerializer, 200: s.PaymentSerializer},
    )
    def post(self, request):
        serializer = s.PurchaseSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            key = UUID(request.headers.get("Idempotency-Key", ""))
        except ValueError as exc:
            raise ValidationError({"Idempotency-Key": "A UUID header is required."}) from exc
        payment, created = services.create_payment(
            request.user, idempotency_key=key, **serializer.validated_data
        )
        payment = selectors.payments_for(request.user).get(pk=payment.pk)
        return Response(
            s.PaymentSerializer(payment, context={"request": request}).data,
            status=201 if created else 200,
        )


class CallbackView(APIView):
    authentication_classes = [ProviderAuthentication]
    permission_classes = [IsMockProvider]
    parser_classes = [CallbackJSONParser]
    throttle_classes = []  # Authentication enforces the pre-HMAC IP quota.

    @extend_schema(
        request=s.CallbackSerializer,
        parameters=[
            OpenApiParameter("X-Mock-Timestamp", str, OpenApiParameter.HEADER, required=True)
        ],
        responses={
            200: s.CallbackAcceptedSerializer,
            401: ErrorSerializer,
            404: ErrorSerializer,
            409: ErrorSerializer,
            413: ErrorSerializer,
        },
    )
    def post(self, request):
        if request.query_params:
            raise ValidationError("Callbacks do not accept query parameters.")
        serializer = s.CallbackSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.process_callback(serializer.validated_data)
        if result["status"] != 200:
            return Response(
                envelope(
                    result["code"],
                    "Callback requires reconciliation.",
                    request,
                    {"duplicate": result["duplicate"]},
                ),
                status=result["status"],
            )
        return Response({"received": True, "duplicate": result["duplicate"]})


class PaymentListView(generics.ListAPIView):
    queryset = Payment.objects.none()
    serializer_class = s.PaymentSerializer
    permission_classes = READ_PERMISSIONS

    @extend_schema(parameters=[s.PaymentFilterSerializer])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        filters = s.PaymentFilterSerializer(
            data={
                key: value
                for key, value in self.request.query_params.items()
                if key not in {"page", "page_size", "format"}
            }
        )
        filters.is_valid(raise_exception=True)
        values = filters.validated_data
        queryset = selectors.payments_for(self.request.user)
        if "period" in values:
            from common.periods import window

            self.period_window = window(
                values["period"], values.get("date"), values.get("timezone", "Africa/Kigali")
            )
            queryset = queryset.filter(
                created_at__gte=self.period_window["start"],
                created_at__lt=self.period_window["end"],
            )
        if "meter_id" in values:
            queryset = queryset.filter(device_id=values["meter_id"])
        if "status" in values:
            status = values["status"]
            if status == "pending":
                queryset = queryset.filter(status="pending", expires_at__gt=timezone.now())
            elif status == "expired":
                queryset = queryset.filter(
                    Q(status="expired") | Q(status="pending", expires_at__lte=timezone.now())
                )
            else:
                queryset = queryset.filter(status=status)
        if "created_from" in values:
            queryset = queryset.filter(created_at__gte=values["created_from"])
        if "created_to" in values:
            queryset = queryset.filter(created_at__lte=values["created_to"])
        return queryset

    def get_paginated_response(self, data):
        response = super().get_paginated_response(data)
        if hasattr(self, "period_window"):
            response.data["window"] = self.period_window
        return response


class PaymentDetailView(generics.RetrieveAPIView):
    queryset = Payment.objects.none()
    serializer_class = s.PaymentSerializer
    permission_classes = READ_PERMISSIONS
    lookup_url_kwarg = "payment_id"

    def get_queryset(self):
        return selectors.payments_for(self.request.user)


class ReceiptView(PaymentDetailView):
    def get_object(self):
        payment = super().get_object()
        if not payment.money_received:
            raise services.BillingConflict("No verified mock capture receipt is available yet.")
        return payment


class PendingCreditView(APIView):
    permission_classes = READ_PERMISSIONS

    @extend_schema(responses=s.PendingCreditSerializer)
    def get(self, request, meter_id):
        device = get_object_or_404(meters_for(request.user), pk=meter_id)
        current = device.current_installations[0] if device.current_installations else None
        pending = (
            CreditGrant.objects.filter(
                device=device, installation=current, state="issued"
            ).aggregate(total=Sum("amount_ml"))["total"]
            or 0
        )
        snapshot = getattr(device, "telemetry_snapshot", None)
        if snapshot and (current is None or snapshot.installation_id != current.pk):
            snapshot = None
        return Response(
            s.PendingCreditSerializer(
                {
                    "meter_id": meter_id,
                    "pending_credit_ml": pending,
                    "reported_credit_ml": snapshot.credit_ml if snapshot else None,
                    "reported_credit_verified": snapshot_verified(device, snapshot),
                    "last_reported_at": snapshot.received_at if snapshot else None,
                    "supply_authorized": authorized_supply(
                        device, snapshot, state_for(device, request.user)["freshness"] == "fresh"
                    ),
                }
            ).data
        )


class FinancialScopeMixin:
    branch_path = "payment__device__branch_id"

    def get_queryset(self):
        from apps.portal.scope import branch_scope

        return branch_scope(super().get_queryset(), self.request.user, self.branch_path)


class LedgerView(FinancialScopeMixin, generics.ListAPIView):
    queryset = LedgerEntry.objects.order_by("-created_at", "-id")
    serializer_class = s.LedgerSerializer
    permission_classes = [IsUtilityStaff]


class EventView(FinancialScopeMixin, generics.ListAPIView):
    queryset = ProviderEvent.objects.order_by("-received_at", "-event_id")
    serializer_class = s.ProviderEventSerializer
    permission_classes = [IsUtilityStaff]


class AnomalyView(FinancialScopeMixin, generics.ListAPIView):
    branch_path = "event__payment__device__branch_id"
    queryset = CallbackAnomaly.objects.order_by("-last_seen_at", "-id")
    serializer_class = s.AnomalySerializer
    permission_classes = [IsUtilityStaff]


class ExceptionView(FinancialScopeMixin, generics.ListAPIView):
    queryset = PaymentException.objects.order_by("-created_at", "-id")
    serializer_class = s.ExceptionSerializer
    permission_classes = [IsUtilityStaff]
