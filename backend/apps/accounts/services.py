import secrets
from datetime import timedelta
from uuid import UUID

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac
from rest_framework.exceptions import APIException, AuthenticationFailed, Throttled, ValidationError
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.utils import get_md5_hash_password

from .models import AuthRateLimit, AuthSession, OTPChallenge, User


class Conflict(APIException):
    status_code = 409
    default_code = "conflict"
    default_detail = "An account with this phone already exists. Sign in or request verification."


class OTPUnavailable(APIException):
    status_code = 503
    default_code = "otp_delivery_unavailable"
    default_detail = "Simulated OTP delivery is not enabled on this server."


def require_simulation():
    if not (settings.DEBUG or settings.LAN_HTTPS_MODE) or not settings.SIMULATED_OTP_ENABLED:
        raise OTPUnavailable()


def subject_key(phone):
    return salted_hmac("cashwater.auth.subject", phone, algorithm="sha256").hexdigest()


def enforce_phone_limit(phone, scope, limit, seconds=900):
    key = salted_hmac("cashwater.auth.rate", scope + ":" + phone, algorithm="sha256").hexdigest()
    now = timezone.now()
    with transaction.atomic():
        window, _ = AuthRateLimit.objects.select_for_update().get_or_create(
            key=key, defaults={"window_started_at": now}
        )
        if window.window_started_at + timedelta(seconds=seconds) <= now:
            window.window_started_at, window.count = now, 0
        blocked = window.count >= limit
        if not blocked:
            window.count += 1
            window.save(update_fields=["count", "window_started_at"])
        wait = max(
            1, int((window.window_started_at + timedelta(seconds=seconds) - now).total_seconds())
        )
    # Raise after the transaction, so attempted requests remain counted.
    if blocked:
        raise Throttled(wait=wait)


def simulated_code(challenge_id):
    digest = salted_hmac(
        "cashwater.simulated.otp", str(challenge_id), algorithm="sha256"
    ).hexdigest()
    return f"{int(digest, 16) % 1_000_000:06d}"


@transaction.atomic
def issue_challenge(phone, purpose):
    require_simulation()
    user = User.objects.select_for_update().filter(phone=phone, is_active=True).first()
    eligible = user is not None and (
        (purpose == OTPChallenge.Purpose.VERIFY_PHONE and not user.is_phone_verified)
        or (purpose == OTPChallenge.Purpose.PASSWORD_RESET and user.is_phone_verified)
    )
    now = timezone.now()
    key = subject_key(phone)
    OTPChallenge.objects.filter(subject_key=key, purpose=purpose, consumed_at__isnull=True).update(
        consumed_at=now
    )
    challenge = OTPChallenge(
        user=user if eligible else None,
        subject_key=key,
        purpose=purpose,
        expires_at=now + timedelta(minutes=5),
    )
    challenge.code_hash = make_password(simulated_code(challenge.id))
    challenge.save()
    return challenge


def register(phone, password, display_name=""):
    require_simulation()
    enforce_phone_limit(phone, "otp", 5)
    try:
        with transaction.atomic():
            user = User(phone=phone, display_name=display_name)
            user.set_password(password)
            user.save(force_insert=True)
            return issue_challenge(phone, OTPChallenge.Purpose.VERIFY_PHONE)
    except IntegrityError as exc:
        if User.objects.filter(phone=phone).exists():
            raise Conflict() from exc
        raise


def request_otp(phone, purpose):
    require_simulation()
    enforce_phone_limit(phone, "otp", 5)
    return issue_challenge(phone, purpose)


def revoke_sessions(user):
    """Caller holds the user row lock; access and refresh revoke together."""
    AuthSession.objects.filter(user=user, revoked_at__isnull=True).update(revoked_at=timezone.now())
    tokens = OutstandingToken.objects.filter(user=user, blacklistedtoken__isnull=True)
    BlacklistedToken.objects.bulk_create(
        [BlacklistedToken(token=token) for token in tokens], ignore_conflicts=True
    )


def consume_otp(challenge_id, code, purpose, new_password=None):
    require_simulation()
    failure = ValidationError("Invalid or unavailable verification code.")
    initial = OTPChallenge.objects.filter(pk=challenge_id).values("user_id").first()
    if not initial:
        # Do work even when the random challenge identifier is absent.
        make_password(code)
        raise failure
    success = False
    with transaction.atomic():
        user = (
            User.objects.select_for_update().filter(pk=initial["user_id"]).first()
            if initial["user_id"]
            else None
        )
        challenge = OTPChallenge.objects.select_for_update().get(pk=challenge_id)
        now = timezone.now()
        available = (
            challenge.consumed_at is None and challenge.expires_at > now and challenge.attempts < 5
        )
        matches = check_password(code, challenge.code_hash)
        eligible = (
            user is not None
            and user.is_active
            and (
                (purpose == OTPChallenge.Purpose.VERIFY_PHONE and not user.is_phone_verified)
                or (purpose == OTPChallenge.Purpose.PASSWORD_RESET and user.is_phone_verified)
            )
        )
        if available:
            challenge.attempts += 1
            if matches and eligible and challenge.purpose == purpose:
                if new_password is not None:
                    try:
                        validate_password(new_password, user=user)
                    except DjangoValidationError as exc:
                        raise ValidationError({"new_password": exc.messages}) from exc
                    user.set_password(new_password)
                    user.auth_version += 1
                    user.save(update_fields=["password", "auth_version"])
                    revoke_sessions(user)
                    OTPChallenge.objects.filter(user=user, consumed_at__isnull=True).update(
                        consumed_at=now
                    )
                else:
                    user.is_phone_verified = True
                    user.save(update_fields=["is_phone_verified"])
                challenge.consumed_at = now
                success = True
            challenge.save(update_fields=["attempts", "consumed_at"])
    if not success:
        raise failure


def token_pair(user, session):
    refresh = RefreshToken()
    refresh[api_settings.USER_ID_CLAIM] = str(user.pk)
    refresh[api_settings.REVOKE_TOKEN_CLAIM] = get_md5_hash_password(user.password)
    refresh["sid"] = str(session.pk)
    refresh["version"] = user.auth_version
    # Rotation does not extend the absolute session lifetime.
    refresh["exp"] = int(session.expires_at.timestamp())
    refresh.outstand()
    session.refresh_jti = refresh["jti"]
    session.save(update_fields=["refresh_jti"])
    access = refresh.access_token
    access["exp"] = min(access["exp"], refresh["exp"])
    return {
        "access": str(access),
        "refresh": str(refresh),
        "token_type": "Bearer",
        "access_expires_in": access["exp"] - int(timezone.now().timestamp()),
        "session_expires_at": session.expires_at,
        "user": user,
    }


def login(phone, password):
    enforce_phone_limit(phone, "login", 10)
    with transaction.atomic():
        user = User.objects.select_for_update().filter(phone=phone).first()
        if user is None:
            make_password(password)
            valid = False
        else:
            valid = user.check_password(password)
        if not valid or not user.is_active or not user.is_phone_verified:
            raise AuthenticationFailed("Invalid credentials or account unavailable.")
        session = AuthSession.objects.create(
            user=user,
            refresh_jti=secrets.token_hex(16),
            expires_at=timezone.now() + api_settings.REFRESH_TOKEN_LIFETIME,
        )
        return token_pair(user, session)


def change_refresh(raw, logout=False):
    try:
        refresh = RefreshToken(raw)
        user_id = UUID(str(refresh.get(api_settings.USER_ID_CLAIM)))
        session_id = UUID(str(refresh.get("sid")))
        with transaction.atomic():
            user = User.objects.select_for_update().filter(pk=user_id).first()
            session = (
                AuthSession.objects.select_for_update().filter(pk=session_id, user=user).first()
            )
            if (
                user is None
                or session is None
                or not user.is_active
                or not user.is_phone_verified
                or session.revoked_at is not None
                or session.expires_at <= timezone.now()
                or refresh.get("version") != user.auth_version
                or refresh.get(api_settings.REVOKE_TOKEN_CLAIM)
                != get_md5_hash_password(user.password)
                or session.refresh_jti != refresh.get("jti")
            ):
                raise AuthenticationFailed("Session is unavailable.")
            refresh.blacklist()
            if logout:
                session.revoked_at = timezone.now()
                session.save(update_fields=["revoked_at"])
                return None
            return token_pair(user, session)
    except (TokenError, ValueError, TypeError, KeyError) as exc:
        raise AuthenticationFailed("Session is unavailable.") from exc


@transaction.atomic
def update_account(user_id, changes):
    """Staff administration entry point. Caller must enforce administrator permission."""
    user = User.objects.select_for_update().get(pk=user_id)
    allowed = {"display_name", "role", "is_active", "is_phone_verified", "branch_id"}
    if set(changes) - allowed:
        raise ValueError("Unsupported account change.")
    access_changed = any(
        getattr(user, field) != value for field, value in changes.items() if field != "display_name"
    )
    for field, value in changes.items():
        setattr(user, field, value)
    user.is_staff = user.role == User.Role.ADMINISTRATOR
    if access_changed:
        user.auth_version += 1
        revoke_sessions(user)
        OTPChallenge.objects.filter(user=user, consumed_at__isnull=True).update(
            consumed_at=timezone.now()
        )
    user.full_clean(exclude=["password"])
    user.save()
    return user
