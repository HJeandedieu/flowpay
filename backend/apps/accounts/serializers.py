from common.serializers import StrictSerializer
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from .models import OTPChallenge, User
from .phone import normalize_phone


class PhoneField(serializers.CharField):
    def __init__(self, **kwargs):
        super().__init__(max_length=32, **kwargs)

    def to_internal_value(self, data):
        if not isinstance(data, str):
            raise serializers.ValidationError("Phone numbers must be strings.")
        value = super().to_internal_value(data)
        try:
            return normalize_phone(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc


def check_new_password(password, user=None):
    try:
        validate_password(password, user=user)
    except DjangoValidationError as exc:
        raise serializers.ValidationError(exc.messages) from exc
    return password


class RegisterSerializer(StrictSerializer):
    phone = PhoneField()
    password = serializers.CharField(max_length=128, trim_whitespace=False, write_only=True)
    display_name = serializers.CharField(max_length=100, required=False, allow_blank=True)

    def validate(self, attrs):
        check_new_password(
            attrs["password"],
            User(phone=attrs["phone"], display_name=attrs.get("display_name", "")),
        )
        return attrs


class LoginSerializer(StrictSerializer):
    phone = PhoneField()
    password = serializers.CharField(max_length=128, trim_whitespace=False, write_only=True)


class OTPRequestSerializer(StrictSerializer):
    phone = PhoneField()
    purpose = serializers.ChoiceField(choices=OTPChallenge.Purpose.choices)


class OTPVerifySerializer(StrictSerializer):
    challenge_id = serializers.UUIDField()
    code = serializers.RegexField(r"^[0-9]{6}$", trim_whitespace=False, write_only=True)


class PasswordResetSerializer(OTPVerifySerializer):
    new_password = serializers.CharField(max_length=128, trim_whitespace=False, write_only=True)

    def validate_new_password(self, value):
        return check_new_password(value)


class RefreshSerializer(StrictSerializer):
    refresh = serializers.CharField(max_length=4096, trim_whitespace=False, write_only=True)


class ProfileUpdateSerializer(StrictSerializer):
    display_name = serializers.CharField(max_length=100, allow_blank=True)


class UserSerializer(serializers.Serializer):
    branch_id = serializers.CharField(read_only=True)
    id = serializers.UUIDField()
    phone = serializers.CharField()
    display_name = serializers.CharField()
    role = serializers.ChoiceField(choices=User.Role.choices)
    is_phone_verified = serializers.BooleanField()
    date_joined = serializers.DateTimeField()


class ChallengeSerializer(serializers.Serializer):
    challenge_id = serializers.UUIDField()
    expires_in = serializers.IntegerField()
    detail = serializers.CharField()


class DetailSerializer(serializers.Serializer):
    detail = serializers.CharField()


class TokenPairSerializer(serializers.Serializer):
    access = serializers.CharField()
    refresh = serializers.CharField()
    token_type = serializers.CharField()
    access_expires_in = serializers.IntegerField()
    session_expires_at = serializers.DateTimeField()
    user = UserSerializer()
