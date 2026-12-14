from datetime import timedelta

from django.db import transaction
from django.db.models import Prefetch
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import OpenApiTypes, extend_schema
from rest_framework import generics
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.accounts.permissions import IsAdministrator, IsCustomer, IsTechnician, IsUtilityStaff

from . import serializers as s
from . import services
from .models import (
    Attachment,
    DetectionRule,
    Evidence,
    Incident,
    IncidentEvent,
    Observation,
    ReopenRequest,
    Report,
)
from .uploads import MAX_BODY, BoundedJSONParser, BoundedMultipartParser, TooLarge

READ = [IsCustomer | IsTechnician | IsUtilityStaff]


class UploadView(APIView):
    parser_classes = [BoundedJSONParser, BoundedMultipartParser]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        length = request.META.get("CONTENT_LENGTH", "")
        if length.isdigit() and int(length) > MAX_BODY:
            raise TooLarge()

    def validated(self, request, serializer_type):
        if len(request.FILES.getlist("photo")) > 1:
            raise ValidationError({"photo": "Send at most one photo per request."})
        serializer = serializer_type(data=request.data)
        serializer.is_valid(raise_exception=True)
        return serializer.validated_data


class IncidentList(generics.ListAPIView):
    permission_classes = READ
    serializer_class = s.IncidentSerializer
    queryset = Incident.objects.none()

    @extend_schema(parameters=[s.IncidentFilter])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        serializer = s.IncidentFilter(
            data={
                k: v
                for k, v in self.request.query_params.items()
                if k not in {"page", "page_size", "format"}
            }
        )
        serializer.is_valid(raise_exception=True)
        result = services.scoped(self.request.user)
        for key, value in serializer.validated_data.items():
            result = result.filter(**{("device_id" if key == "meter_id" else key): value})
        return result.order_by("-last_seen_at", "-id")


class IncidentDetail(generics.RetrieveAPIView):
    permission_classes = READ
    serializer_class = s.IncidentSerializer
    lookup_url_kwarg = "incident_id"
    queryset = Incident.objects.none()

    def get_queryset(self):
        return services.scoped(self.request.user)


class ReportCreate(UploadView):
    permission_classes = [IsCustomer]

    @extend_schema(
        request=s.ReportInput, responses={200: s.ReportSerializer, 201: s.ReportSerializer}
    )
    def post(self, request):
        report, created = services.submit_report(
            request.user, **self.validated(request, s.ReportInput)
        )
        return Response(s.ReportSerializer(report).data, status=201 if created else 200)


class EvidenceCreate(UploadView):
    permission_classes = [IsTechnician]

    @extend_schema(
        request=s.EvidenceInput, responses={200: s.EvidenceSerializer, 201: s.EvidenceSerializer}
    )
    def post(self, request, incident_id):
        evidence, created = services.add_evidence(
            request.user, incident_id, **self.validated(request, s.EvidenceInput)
        )
        return Response(s.EvidenceSerializer(evidence).data, status=201 if created else 200)


class ActionView(UploadView):
    permission_classes = READ
    parser_classes = [BoundedJSONParser]

    @extend_schema(request=s.ActionInput, responses=s.ActionOutput)
    def post(self, request, incident_id):
        values = self.validated(request, s.ActionInput)
        incident, event, created = services.act(request.user, incident_id, **values)
        return Response(
            s.ActionOutput(
                {"incident": incident, "event": event, "duplicate": not created},
                context={"request": request},
            ).data
        )


class RelatedList(generics.ListAPIView):
    permission_classes = READ
    related_model = None

    def get_queryset(self):
        incident = get_object_or_404(
            services.scoped(self.request.user), pk=self.kwargs["incident_id"]
        )
        result = self.related_model.objects.filter(incident=incident).order_by("-created_at", "-pk")
        if self.related_model in {Evidence, Report}:
            result = result.prefetch_related(
                Prefetch("attachments", queryset=Attachment.objects.defer("content"))
            )
        return result


class EventList(RelatedList):
    queryset = IncidentEvent.objects.none()
    serializer_class = s.IncidentEventSerializer
    related_model = IncidentEvent


class EvidenceList(RelatedList):
    queryset = Evidence.objects.none()
    serializer_class = s.EvidenceSerializer
    related_model = Evidence


class ReportList(RelatedList):
    queryset = Report.objects.none()
    serializer_class = s.ReportSerializer
    related_model = Report


class ReopenList(RelatedList):
    queryset = ReopenRequest.objects.none()
    serializer_class = s.ReopenSerializer
    related_model = ReopenRequest


class ObservationList(RelatedList):
    queryset = Observation.objects.none()
    serializer_class = s.ObservationSerializer
    related_model = Observation

    def get_queryset(self):
        incident = get_object_or_404(
            services.scoped(self.request.user), pk=self.kwargs["incident_id"]
        )
        return Observation.objects.filter(incident=incident).order_by("-received_at", "-pk")


class AttachmentList(RelatedList):
    queryset = Attachment.objects.none()
    serializer_class = s.AttachmentSerializer
    related_model = Attachment

    def get_queryset(self):
        return super().get_queryset().defer("content")


class AttachmentContent(APIView):
    permission_classes = READ

    @extend_schema(
        responses={
            (200, "image/png"): OpenApiTypes.BINARY,
            (200, "image/jpeg"): OpenApiTypes.BINARY,
        }
    )
    @transaction.atomic
    def get(self, request, incident_id, attachment_id):
        incident = get_object_or_404(
            services.scoped(request.user).select_for_update(of=("self",)), pk=incident_id
        )
        attachment = get_object_or_404(Attachment, pk=attachment_id, incident=incident)
        response = HttpResponse(bytes(attachment.content), content_type=attachment.content_type)
        extension = "png" if attachment.content_type == "image/png" else "jpg"
        response["Content-Disposition"] = f'attachment; filename="{attachment.pk}.{extension}"'
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "default-src 'none'"
        return response


class TechnicianList(generics.ListAPIView):
    permission_classes = [IsUtilityStaff]
    serializer_class = s.TechnicianSerializer
    queryset = User.objects.filter(
        role="technician", is_active=True, is_phone_verified=True
    ).order_by("display_name", "pk")

    def get_queryset(self):
        from apps.portal.scope import branch_scope

        return branch_scope(super().get_queryset(), self.request.user)


class RuleList(generics.ListAPIView):
    permission_classes = [IsUtilityStaff]
    serializer_class = s.RuleSerializer
    queryset = DetectionRule.objects.order_by("-effective_from", "-version")

    @extend_schema(request=s.RuleInput, responses={201: s.RuleSerializer})
    @transaction.atomic
    def post(self, request):
        if not IsAdministrator().has_permission(request, self):
            from rest_framework.exceptions import PermissionDenied

            raise PermissionDenied()
        actor = services.actor_for(request.user)
        if actor.role != "administrator":
            from rest_framework.exceptions import PermissionDenied

            raise PermissionDenied()
        serializer = s.RuleInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        if values.get("effective_from", timezone.now()) < timezone.now() - timedelta(seconds=5):
            raise ValidationError({"effective_from": "New policies cannot be backdated."})
        rule = DetectionRule.objects.create(created_by=actor, **values)
        return Response(s.RuleSerializer(rule).data, status=201)
