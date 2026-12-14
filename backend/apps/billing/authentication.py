import hashlib
import hmac
import re
import time
from dataclasses import dataclass

from common.parsers import MAX_BODY, BodyTooLarge, decode_json
from django.conf import settings
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed, Throttled
from rest_framework.parsers import BaseParser
from rest_framework.permissions import BasePermission
from rest_framework.throttling import SimpleRateThrottle

from .services import require_mock


@dataclass(frozen=True)
class MockProvider:
    pk: str = "mock"
    is_authenticated: bool = True


class CallbackIPThrottle(SimpleRateThrottle):
    scope = "mock_callback"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class ProviderAuthentication(BaseAuthentication):
    def authenticate(self, request):
        require_mock()
        throttle = CallbackIPThrottle()
        if not throttle.allow_request(request, None):
            raise Throttled(wait=throttle.wait())
        stamp = request.headers.get("X-Mock-Timestamp", "")
        signature = request.headers.get("X-Mock-Signature", "")
        if not re.fullmatch(r"[0-9]{1,20}", stamp) or not re.fullmatch(r"[0-9a-f]{64}", signature):
            raise AuthenticationFailed("Invalid mock provider authentication.")
        if abs(time.time() - int(stamp)) > 300:
            raise AuthenticationFailed("Invalid mock provider authentication.")
        length = request.META.get("CONTENT_LENGTH", "")
        if length and length.isdigit() and int(length) > MAX_BODY:
            raise BodyTooLarge()
        raw = request.stream.read(MAX_BODY + 1) if request.stream is not None else b""
        if len(raw) > MAX_BODY:
            raise BodyTooLarge()
        expected = hmac.new(
            settings.MOCK_PAYMENT_SECRET.encode(),
            stamp.encode("ascii") + b"." + raw,
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise AuthenticationFailed("Invalid mock provider authentication.")
        request.verified_provider_body = raw
        return MockProvider(), None

    def authenticate_header(self, request):
        return "MockHMAC"


class IsMockProvider(BasePermission):
    def has_permission(self, request, view):
        return isinstance(request.user, MockProvider)


class CallbackJSONParser(BaseParser):
    media_type = "application/json"

    def parse(self, stream, media_type=None, parser_context=None):
        return decode_json(parser_context["request"].verified_provider_body)
