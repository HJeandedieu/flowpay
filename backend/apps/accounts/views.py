from django.db import transaction
from drf_spectacular.utils import extend_schema
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from . import serializers as s
from . import services
from .models import OTPChallenge, User


class PublicAuthView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth"

    def get_authenticate_header(self, request):
        return "Bearer"


def challenge_response(challenge, status):
    return Response(
        {
            "challenge_id": challenge.id,
            "expires_in": 300,
            "detail": "If the account is eligible, a verification code is available.",
        },
        status=status,
    )


class RegisterView(PublicAuthView):
    @extend_schema(request=s.RegisterSerializer, responses={201: s.ChallengeSerializer})
    def post(self, request):
        serializer = s.RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        challenge = services.register(**serializer.validated_data)
        return challenge_response(challenge, 201)


class OTPRequestView(PublicAuthView):
    @extend_schema(request=s.OTPRequestSerializer, responses={202: s.ChallengeSerializer})
    def post(self, request):
        serializer = s.OTPRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return challenge_response(services.request_otp(**serializer.validated_data), 202)


class OTPVerifyView(PublicAuthView):
    @extend_schema(request=s.OTPVerifySerializer, responses=s.DetailSerializer)
    def post(self, request):
        serializer = s.OTPVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        services.consume_otp(**serializer.validated_data, purpose=OTPChallenge.Purpose.VERIFY_PHONE)
        return Response({"detail": "Phone verified. You can now sign in."})


class PasswordResetView(PublicAuthView):
    @extend_schema(request=s.PasswordResetSerializer, responses=s.DetailSerializer)
    def post(self, request):
        serializer = s.PasswordResetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        services.consume_otp(
            **serializer.validated_data, purpose=OTPChallenge.Purpose.PASSWORD_RESET
        )
        return Response({"detail": "Password reset. Sign in with your new password."})


class LoginView(PublicAuthView):
    @extend_schema(request=s.LoginSerializer, responses=s.TokenPairSerializer)
    def post(self, request):
        serializer = s.LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        pair = services.login(**serializer.validated_data)
        return Response(s.TokenPairSerializer(pair).data)


class RefreshView(PublicAuthView):
    @extend_schema(request=s.RefreshSerializer, responses=s.TokenPairSerializer)
    def post(self, request):
        serializer = s.RefreshSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        pair = services.change_refresh(serializer.validated_data["refresh"])
        return Response(s.TokenPairSerializer(pair).data)


class LogoutView(PublicAuthView):
    @extend_schema(request=s.RefreshSerializer, responses={204: None})
    def post(self, request):
        serializer = s.RefreshSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        services.change_refresh(serializer.validated_data["refresh"], logout=True)
        return Response(status=204)


class MeView(APIView):
    @extend_schema(responses=s.UserSerializer)
    def get(self, request):
        return Response(s.UserSerializer(request.user).data)

    @extend_schema(request=s.ProfileUpdateSerializer, responses=s.UserSerializer)
    def patch(self, request):
        serializer = s.ProfileUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        with transaction.atomic():
            user = User.objects.select_for_update().get(pk=request.user.pk)
            user.display_name = serializer.validated_data["display_name"]
            user.save(update_fields=["display_name"])
        return Response(s.UserSerializer(user).data)
