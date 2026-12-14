import re
from dataclasses import dataclass

from django.contrib.auth.hashers import check_password, make_password
from django.core.cache import cache
from django.utils.crypto import salted_hmac
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed, Throttled
from rest_framework.permissions import BasePermission
from rest_framework.throttling import SimpleRateThrottle

from apps.devices.models import Device


class DeviceIPThrottle(SimpleRateThrottle):
    scope = "device_auth"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


@dataclass(frozen=True)
class DevicePrincipal:
    device_id: str
    credential_stamp: str
    is_authenticated: bool = True

    @property
    def pk(self):
        return self.device_id


class DeviceAuthentication(BaseAuthentication):
    def authenticate(self, request):
        throttle = DeviceIPThrottle()
        if not throttle.allow_request(request, None):
            raise Throttled(wait=throttle.wait())
        header = get_authorization_header(request).split()
        if not header or header[0].lower() != b"device":
            return None
        failure = AuthenticationFailed("Invalid device credentials.")
        if len(header) != 2 or len(header[1]) > 128:
            raise failure
        try:
            raw = header[1].decode("ascii")
        except UnicodeDecodeError as exc:
            raise failure from exc
        if not re.fullmatch(r"CW-[0-9]{4,12}\.[A-Za-z0-9_-]{43}", raw):
            raise failure
        device = Device.objects.filter(pk=raw.split(".", 1)[0]).first()
        if device is None:
            make_password(raw)
            raise failure
        if device.activation == Device.Activation.RETIRED:
            raise failure
        # A short positive cache avoids repeating the expensive password KDF every 5s.
        # Read the current DB stamp on every request: rotation invalidates immediately.
        key = (
            "device-verified:"
            + salted_hmac(
                "cashwater.device-verification",
                raw + ":" + device.credential_hash,
                algorithm="sha256",
            ).hexdigest()
        )
        if cache.get(key) is not True:
            if not check_password(raw, device.credential_hash):
                raise failure
            cache.set(key, True, timeout=60)
        return DevicePrincipal(device.pk, device.credential_hash), None

    def authenticate_header(self, request):
        return "Device"


class IsDevice(BasePermission):
    def has_permission(self, request, view):
        return isinstance(request.user, DevicePrincipal)
