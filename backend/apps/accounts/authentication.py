from django.utils import timezone
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.authentication import JWTAuthentication

from .models import AuthSession


class SessionJWTAuthentication(JWTAuthentication):
    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        if not user.is_phone_verified or validated_token.get("version") != user.auth_version:
            raise AuthenticationFailed("Session is unavailable.")
        session_id = validated_token.get("sid")
        # UUID validation also prevents malformed signed claims becoming server errors.
        from uuid import UUID

        try:
            session_id = UUID(str(session_id))
        except ValueError as exc:
            raise AuthenticationFailed("Session is unavailable.") from exc
        if not AuthSession.objects.filter(
            pk=session_id, user=user, revoked_at__isnull=True, expires_at__gt=timezone.now()
        ).exists():
            raise AuthenticationFailed("Session is unavailable.")
        return user
