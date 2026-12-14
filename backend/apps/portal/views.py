import csv
import hashlib
import io
import json

from django.db import IntegrityError, transaction
from django.db.models import Case, CharField, F, Value, When
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import OpenApiTypes, extend_schema
from rest_framework import generics
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.accounts.permissions import IsAdministrator, IsTechnician, IsUtilityStaff
from apps.accounts.serializers import UserSerializer
from apps.accounts.services import update_account
from apps.billing.models import CreditGrant, PaymentException
from apps.devices.models import Device, Installation
from apps.devices.serializers import InstallationSerializer
from apps.incidents.models import ACTIVE, TERMINAL, Incident
from apps.incidents.serializers import IncidentSerializer
from apps.incidents.services import scoped

from . import queries, services
from . import serializers as s
from .audit import actor_context, consistent_snapshot
from .models import AlertPolicy, AuditEntry, Branch, DevicePolicy
from .scope import branch_scope

REGISTRY_FILTERS = {
    "branch_id",
    "meter_id",
    "search",
    "activation",
    "connectivity",
    "district",
    "supply",
    "fault",
}
DATED_FILTERS = {"branch_id", "meter_id", "created_from", "created_to"}


def filters(request, allowed=None):
    values = {
        k: v for k, v in request.query_params.items() if k not in {"page", "page_size", "format"}
    }
    if allowed is not None and set(values) - set(allowed):
        raise ValidationError("Filter does not apply to this resource.")
    serializer = s.PortalFilter(data=values)
    serializer.is_valid(raise_exception=True)
    if (
        request.user.role == "operator"
        and serializer.validated_data.get("branch_id", request.user.branch_id)
        != request.user.branch_id
    ):
        from rest_framework.exceptions import NotFound

        raise NotFound()
    return serializer.validated_data


class FleetMetrics(APIView):
    permission_classes = [IsUtilityStaff]

    @extend_schema(parameters=[s.PortalFilter], responses=OpenApiTypes.OBJECT)
    @consistent_snapshot
    def get(self, request):
        return Response(
            queries.metrics(
                request.user,
                filters(request, {"branch_id", "meter_id", "created_from", "created_to"}),
            )
        )


class Registry(generics.ListAPIView):
    permission_classes = [IsUtilityStaff]
    serializer_class = s.RegistrySerializer
    queryset = Device.objects.none()

    @extend_schema(parameters=[s.PortalFilter])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        return queries.registry(self.request.user, filters(self.request, REGISTRY_FILTERS))


class MeterDetail(generics.RetrieveAPIView):
    permission_classes = [IsUtilityStaff]
    serializer_class = s.RegistrySerializer
    queryset = Device.objects.none()
    lookup_url_kwarg = "meter_id"

    def get_queryset(self):
        return queries.registry(self.request.user, filters(self.request, REGISTRY_FILTERS))


class MapRecords(generics.ListAPIView):
    permission_classes = [IsUtilityStaff]
    serializer_class = InstallationSerializer
    queryset = Installation.objects.none()

    @extend_schema(parameters=[s.PortalFilter])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        devices = queries.registry(
            self.request.user, filters(self.request, REGISTRY_FILTERS)
        ).values("pk")
        return Installation.objects.filter(device_id__in=devices, valid_to__isnull=True).order_by(
            "device_id"
        )


class PortalIncidents(generics.ListAPIView):
    permission_classes = [IsUtilityStaff | IsTechnician]
    serializer_class = IncidentSerializer
    queryset = Incident.objects.none()

    @extend_schema(parameters=[s.PortalFilter])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        values = filters(self.request, DATED_FILTERS | {"status", "severity"})
        result = scoped(self.request.user)
        result = queries.device_scope(result, self.request.user, values)
        if values.get("severity"):
            result = result.filter(priority=values["severity"])
        if values.get("status"):
            if values["status"] not in ACTIVE + TERMINAL:
                raise ValidationError("Unknown incident status.")
            result = result.filter(status=values["status"])
        else:
            result = result.filter(status__in=ACTIVE)
        if values.get("status") in TERMINAL or any(
            k in self.request.query_params for k in ["created_from", "created_to"]
        ):
            result = result.filter(
                created_at__gte=values["created_from"], created_at__lt=values["created_to"]
            )
        return result.order_by("-last_seen_at", "-id")


class ExceptionQueue(generics.ListAPIView):
    permission_classes = [IsUtilityStaff]
    serializer_class = s.PortalExceptionSerializer
    queryset = PaymentException.objects.none()

    def get_queryset(self):
        values = filters(self.request, DATED_FILTERS)
        return (
            queries.device_scope(
                PaymentException.objects.filter(resolved_at__isnull=True),
                self.request.user,
                values,
                "payment__device__branch_id",
                "payment__device_id",
            )
            .filter(created_at__gte=values["created_from"], created_at__lt=values["created_to"])
            .order_by("-created_at", "-pk")
        )


class GrantQueue(generics.ListAPIView):
    permission_classes = [IsUtilityStaff]
    serializer_class = s.PortalGrantSerializer
    queryset = CreditGrant.objects.none()

    def get_queryset(self):
        values = filters(self.request, DATED_FILTERS | {"status"})
        status = values.get("status", "exception")
        if status not in {"issued", "applied", "exception"}:
            raise ValidationError("Invalid grant state.")
        return (
            queries.device_scope(
                CreditGrant.objects.filter(state=status), self.request.user, values
            )
            .filter(issued_at__gte=values["created_from"], issued_at__lt=values["created_to"])
            .order_by("-issued_at", "-pk")
        )


class AuditHistory(generics.ListAPIView):
    permission_classes = [IsUtilityStaff]
    serializer_class = s.AuditSerializer
    queryset = AuditEntry.objects.none()

    @extend_schema(parameters=[s.PortalFilter])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        values = filters(self.request, DATED_FILTERS | {"search"})
        result = branch_scope(AuditEntry.objects.all(), self.request.user)
        if values.get("branch_id"):
            result = result.filter(branch_id=values["branch_id"])
        if values.get("search"):
            result = result.filter(action__icontains=values["search"])
        if values.get("meter_id"):
            result = result.filter(data__meter_id=values["meter_id"])
        return result.filter(
            created_at__gte=values["created_from"], created_at__lt=values["created_to"]
        ).order_by("-created_at", "-id")


class Branches(generics.ListAPIView):
    permission_classes = [IsUtilityStaff]
    serializer_class = s.BranchSerializer
    queryset = Branch.objects.all().order_by("code")

    def get_queryset(self):
        return (
            super().get_queryset().filter(pk=self.request.user.branch_id)
            if self.request.user.role == "operator"
            else super().get_queryset()
        )

    @extend_schema(request=s.BranchInput, responses={201: s.BranchSerializer})
    @transaction.atomic
    def post(self, request):
        if not IsAdministrator().has_permission(request, self):
            from rest_framework.exceptions import PermissionDenied

            raise PermissionDenied()
        values = s.BranchInput(data=request.data)
        values.is_valid(raise_exception=True)
        reason = values.validated_data.pop("reason")
        try:
            with actor_context(request.user, reason):
                branch = Branch.objects.create(**values.validated_data)
        except IntegrityError:
            raise ValidationError("Branch code is already in use.") from None
        return Response(s.BranchSerializer(branch).data, status=201)


class StaffChange(APIView):
    permission_classes = [IsAdministrator]

    @extend_schema(request=s.StaffInput, responses=UserSerializer)
    @transaction.atomic
    def patch(self, request, user_id):
        values = s.StaffInput(data=request.data)
        values.is_valid(raise_exception=True)
        changes = values.validated_data
        reason = changes.pop("reason")
        if "branch_id" in changes and not Branch.objects.filter(pk=changes["branch_id"]).exists():
            raise ValidationError("Unknown branch.")
        get_object_or_404(User, pk=user_id)
        with actor_context(request.user, reason):
            user = update_account(user_id, changes)
        return Response(UserSerializer(user).data)


class Configuration(APIView):
    permission_classes = [IsUtilityStaff]

    @extend_schema(responses=s.PolicySerializer(many=True))
    def get(self, request, meter_id):
        device = get_object_or_404(queries.registry(request.user, {}), pk=meter_id)
        return Response(
            s.PolicySerializer(
                DevicePolicy.objects.filter(device=device).order_by("-sequence")[:100], many=True
            ).data
        )

    @extend_schema(request=s.PolicyInput, responses={201: s.PolicySerializer})
    def post(self, request, meter_id):
        if not IsAdministrator().has_permission(request, self):
            from rest_framework.exceptions import PermissionDenied

            raise PermissionDenied()
        serializer = s.PolicyInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        policy = services.create_policy(request.user, meter_id, **serializer.validated_data)
        return Response(s.PolicySerializer(policy).data, status=201)


def csv_cell(value):
    if value is None:
        return ""
    if isinstance(value, str):
        stripped = value.lstrip(" \t\r\n\ufeff\u200b")
        if stripped.startswith(("=", "+", "-", "@")) or any(c in value for c in "\r\n\t"):
            return "'" + value
    return str(value)


class Export(APIView):
    permission_classes = [IsUtilityStaff | IsTechnician]

    @extend_schema(parameters=[s.PortalFilter], responses={(200, "text/csv"): OpenApiTypes.STR})
    def get(self, request, resource):
        permitted = {
            "registry": {
                "branch_id",
                "meter_id",
                "search",
                "activation",
                "connectivity",
                "district",
                "supply",
                "fault",
            },
            "incidents": {"branch_id", "meter_id", "status", "created_from", "created_to"},
            "payments": {"branch_id", "meter_id", "status", "created_from", "created_to"},
            "audit": {"branch_id", "meter_id", "search", "created_from", "created_to"},
        }
        if resource not in permitted:
            raise ValidationError("Unknown export resource.")
        values = filters(request, permitted[resource])
        actor = request.user
        if actor.role == "technician" and resource != "incidents":
            from rest_framework.exceptions import PermissionDenied

            raise PermissionDenied()
        if resource == "registry":
            data = queries.registry(actor, values).values_list(
                "meter_id", "branch_id", "serial_number", "activation"
            )
            headers = ["meter_id", "branch", "serial", "activation"]
        elif resource == "incidents":
            data = queries.device_scope(scoped(actor), actor, values)
            if values.get("status"):
                data = data.filter(status=values["status"])
            data = (
                data.filter(
                    created_at__gte=values["created_from"], created_at__lt=values["created_to"]
                )
                .order_by("created_at", "pk")
                .values_list("id", "device_id", "category", "status", "description")
            )
            headers = ["id", "meter_id", "category", "status", "description"]
        elif resource == "payments":
            from apps.billing.selectors import payments_for

            data = (
                queries.device_scope(payments_for(actor), actor, values)
                .filter(created_at__gte=values["created_from"], created_at__lt=values["created_to"])
                .annotate(
                    export_status=Case(
                        When(
                            status="pending", expires_at__lte=timezone.now(), then=Value("expired")
                        ),
                        default=F("status"),
                        output_field=CharField(),
                    ),
                    export_fulfillment=Case(
                        When(status="pending", expires_at__lte=timezone.now(), then=Value("none")),
                        default=F("fulfillment"),
                        output_field=CharField(),
                    ),
                )
            )
            if values.get("status"):
                if values["status"] not in {"pending", "successful", "failed", "expired"}:
                    raise ValidationError("Unknown payment state.")
                data = data.filter(export_status=values["status"])
            data = data.values_list(
                "id", "device_id", "amount_rwf", "volume_ml", "export_status", "export_fulfillment"
            )
            headers = ["id", "meter_id", "amount_rwf", "volume_ml", "status", "fulfillment"]
        elif resource == "audit":
            data = branch_scope(AuditEntry.objects.all(), actor).filter(
                created_at__gte=values["created_from"], created_at__lt=values["created_to"]
            )
            if values.get("branch_id"):
                data = data.filter(branch_id=values["branch_id"])
            if values.get("meter_id"):
                data = data.filter(data__meter_id=values["meter_id"])
            if values.get("search"):
                data = data.filter(action__icontains=values["search"])
            data = data.order_by("id").values_list(
                "id",
                "created_at",
                "branch_id",
                "actor_id",
                "action",
                "resource_type",
                "resource_id",
                "reason",
                "outcome",
            )
            headers = [
                "id",
                "at",
                "branch",
                "actor_id",
                "action",
                "type",
                "resource_id",
                "reason",
                "outcome",
            ]
        else:
            raise ValidationError("Choose registry, payments, incidents or audit export.")
        rows = list(data[:5001])
        if len(rows) > 5000:
            raise ValidationError("Export is limited to 5000 rows; narrow the filters.")
        stream = io.StringIO(newline="")
        writer = csv.writer(stream)
        writer.writerow(headers)
        writer.writerows([[csv_cell(cell) for cell in row] for row in rows])
        audit_hash = hashlib.sha256(
            json.dumps(request.query_params.dict(), sort_keys=True).encode()
        ).hexdigest()
        AuditEntry.objects.create(
            branch_id=actor.branch_id if actor.role != "administrator" else values.get("branch_id"),
            actor_id=actor.pk,
            actor_role=actor.role,
            action="report.exported",
            resource_type=resource,
            resource_id=resource,
            data={"row_count": len(rows), "filter_hash": audit_hash},
        )
        response = HttpResponse(stream.getvalue(), content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="{resource}.csv"'
        response["Cache-Control"] = "private, no-store"
        response["X-Export-Row-Count"] = str(len(rows))
        return response


class AlertPolicies(generics.ListAPIView):
    permission_classes = [IsUtilityStaff]
    serializer_class = s.AlertPolicySerializer
    queryset = AlertPolicy.objects.order_by("-effective_from", "-version")

    @extend_schema(request=s.AlertPolicyInput, responses={201: s.AlertPolicySerializer})
    def post(self, request):
        if not IsAdministrator().has_permission(request, self):
            from rest_framework.exceptions import PermissionDenied

            raise PermissionDenied()
        serializer = s.AlertPolicyInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(
            s.AlertPolicySerializer(
                services.create_alert_policy(request.user, **serializer.validated_data)
            ).data,
            status=201,
        )
