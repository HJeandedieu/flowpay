from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import generics
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from apps.accounts.permissions import IsAdministrator, IsCustomer, IsUtilityStaff

from . import selectors, services
from . import serializers as s
from .models import Device, DeviceEvent, Installation, MeterClaim

READ_PERMISSIONS = [IsCustomer | IsUtilityStaff]


class ProvisionView(APIView):
    permission_classes = [IsAdministrator]

    @extend_schema(request=s.ProvisionSerializer, responses={201: s.ProvisionResponseSerializer})
    def post(self, request):
        serializer = s.ProvisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.provision(request.user, **serializer.validated_data)
        return Response(s.ProvisionResponseSerializer(result).data, status=201)


class ClaimCodeView(APIView):
    permission_classes = [IsAdministrator]

    @extend_schema(request=s.ReasonSerializer, responses=s.ClaimCodeSerializer)
    def post(self, request, meter_id):
        serializer = s.ReasonSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(
            s.ClaimCodeSerializer(
                services.reissue_code(request.user, meter_id, **serializer.validated_data)
            ).data
        )


class CredentialView(APIView):
    permission_classes = [IsAdministrator]

    @extend_schema(request=s.ReasonSerializer, responses=s.CredentialSerializer)
    def post(self, request, meter_id):
        serializer = s.ReasonSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(
            s.CredentialSerializer(
                services.rotate_credential(request.user, meter_id, **serializer.validated_data)
            ).data
        )


class SubmitClaimView(APIView):
    permission_classes = [IsCustomer]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "claims"

    @extend_schema(request=s.ClaimInputSerializer, responses={201: s.ClaimSerializer})
    def post(self, request):
        serializer = s.ClaimInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        claim = services.submit_claim(request.user, **serializer.validated_data)
        return Response(s.ClaimSerializer(claim).data, status=201)


class ClaimListView(generics.ListAPIView):
    queryset = MeterClaim.objects.none()
    permission_classes = READ_PERMISSIONS
    serializer_class = s.ClaimSerializer

    @extend_schema(parameters=[s.ClaimFilterSerializer])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        filters = s.ClaimFilterSerializer(
            data={
                key: value
                for key, value in self.request.query_params.items()
                if key not in {"page", "page_size", "format"}
            }
        )
        filters.is_valid(raise_exception=True)
        return selectors.claims_for(self.request.user).filter(**filters.validated_data)


class ClaimDetailView(generics.RetrieveAPIView):
    queryset = MeterClaim.objects.none()
    permission_classes = READ_PERMISSIONS
    serializer_class = s.ClaimSerializer
    lookup_url_kwarg = "claim_id"

    def get_queryset(self):
        return selectors.claims_for(self.request.user)


class DecisionView(APIView):
    permission_classes = [IsUtilityStaff]

    @extend_schema(request=s.DecisionSerializer, responses=s.ClaimSerializer)
    def post(self, request, claim_id):
        serializer = s.DecisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        claim = services.decide_claim(request.user, claim_id, **serializer.validated_data)
        return Response(s.ClaimSerializer(claim).data)


class MeterListView(generics.ListAPIView):
    queryset = Device.objects.none()
    permission_classes = READ_PERMISSIONS
    serializer_class = s.MeterSerializer

    def get_queryset(self):
        return selectors.meters_for(self.request.user)


class MeterDetailView(generics.RetrieveAPIView):
    queryset = Device.objects.none()
    permission_classes = READ_PERMISSIONS
    serializer_class = s.MeterSerializer
    lookup_field = "meter_id"

    def get_queryset(self):
        return selectors.meters_for(self.request.user)


class InstallationListView(generics.ListAPIView):
    queryset = Installation.objects.none()
    permission_classes = READ_PERMISSIONS
    serializer_class = s.InstallationSerializer

    def get_queryset(self):
        return selectors.installations_for(self.request.user)


class InstallationDetailView(generics.RetrieveAPIView):
    queryset = Installation.objects.none()
    permission_classes = READ_PERMISSIONS
    serializer_class = s.InstallationSerializer
    lookup_url_kwarg = "installation_id"

    def get_queryset(self):
        return selectors.installations_for(self.request.user)


class MapView(generics.ListAPIView):
    queryset = Installation.objects.none()
    permission_classes = [IsUtilityStaff]
    serializer_class = s.InstallationSerializer

    @extend_schema(parameters=[s.MapFilterSerializer])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        filters = s.MapFilterSerializer(
            data={
                key: value
                for key, value in self.request.query_params.items()
                if key not in {"page", "page_size", "format"}
            }
        )
        filters.is_valid(raise_exception=True)
        queryset = selectors.installations_for(self.request.user).filter(valid_to__isnull=True)
        if "district" in filters.validated_data:
            queryset = queryset.filter(district__iexact=filters.validated_data["district"])
        if "activation" in filters.validated_data:
            queryset = queryset.filter(device__activation=filters.validated_data["activation"])
        return queryset.order_by("device_id")


class LifecycleView(APIView):
    permission_classes = [IsUtilityStaff]

    @extend_schema(request=s.LifecycleSerializer, responses=s.LifecycleResponseSerializer)
    def post(self, request, meter_id):
        serializer = s.LifecycleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = services.lifecycle(request.user, meter_id, **serializer.validated_data)
        return Response(s.LifecycleResponseSerializer(result).data)


class EventListView(generics.ListAPIView):
    queryset = DeviceEvent.objects.none()
    permission_classes = [IsUtilityStaff]
    serializer_class = s.EventSerializer

    def get_queryset(self):
        device = get_object_or_404(
            selectors.meters_for(self.request.user), pk=self.kwargs["meter_id"]
        )
        return DeviceEvent.objects.filter(device=device).order_by("-created_at", "-id")
