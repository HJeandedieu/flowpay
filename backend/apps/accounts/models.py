import uuid

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.core.validators import RegexValidator
from django.db import models
from django.utils.crypto import salted_hmac

from apps.portal.models import default_branch

from .phone import normalize_phone


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, phone, password=None, **extra_fields):
        user = self.model(phone=normalize_phone(phone), **extra_fields)
        if user.branch_id == "prototype":
            from apps.portal.models import Branch

            Branch.objects.get_or_create(
                code="prototype", defaults={"name": "Prototype utility branch"}
            )
        user.full_clean(exclude=["password"])
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, phone, password, **extra_fields):
        extra_fields.update(
            is_staff=True, is_superuser=True, role="administrator", is_phone_verified=True
        )
        return self.create_user(phone, password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin):
    branch = models.ForeignKey("portal.Branch", default=default_branch, on_delete=models.PROTECT)

    class Role(models.TextChoices):
        CUSTOMER = "customer", "Customer"
        ADMINISTRATOR = "administrator", "Administrator"
        OPERATOR = "operator", "Operator"
        TECHNICIAN = "technician", "Technician"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    phone = models.CharField(
        max_length=13,
        unique=True,
        validators=[
            RegexValidator(r"^\+2507[0-9]{8}$", "Use a canonical +2507XXXXXXXX phone number.")
        ],
    )
    role = models.CharField(max_length=16, choices=Role.choices, default=Role.CUSTOMER)
    is_phone_verified = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    display_name = models.CharField(max_length=100, blank=True)
    auth_version = models.PositiveIntegerField(default=0, editable=False)
    date_joined = models.DateTimeField(auto_now_add=True)
    objects = UserManager()
    USERNAME_FIELD = "phone"
    REQUIRED_FIELDS = []

    def save(self, *args, **kwargs):
        if self.branch_id == "prototype":
            from apps.portal.models import Branch

            Branch.objects.get_or_create(
                code="prototype", defaults={"name": "Prototype utility branch"}
            )
        return super().save(*args, **kwargs)

    def _get_session_auth_hash(self, secret=None):
        return salted_hmac(
            "cashwater.cookie.session",
            f"{self.password}:{self.auth_version}",
            secret=secret,
            algorithm="sha256",
        ).hexdigest()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    role__in=["customer", "administrator", "operator", "technician"]
                ),
                name="user_valid_role",
            ),
            models.CheckConstraint(
                condition=models.Q(phone__regex=r"^\+2507[0-9]{8}$"), name="user_canonical_phone"
            ),
        ]


class AuthSession(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="auth_sessions")
    refresh_jti = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)


class OTPChallenge(models.Model):
    class Purpose(models.TextChoices):
        VERIFY_PHONE = "verify_phone", "Verify phone"
        PASSWORD_RESET = "password_reset", "Reset password"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, null=True, on_delete=models.CASCADE)
    subject_key = models.CharField(max_length=64, db_index=True)
    purpose = models.CharField(max_length=16, choices=Purpose.choices)
    code_hash = models.CharField(max_length=128)
    attempts = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(attempts__lte=5), name="otp_attempt_limit"),
            models.CheckConstraint(
                condition=models.Q(purpose__in=["verify_phone", "password_reset"]),
                name="otp_valid_purpose",
            ),
        ]


class AuthRateLimit(models.Model):
    """Persistent per-phone windows; keys are HMACs rather than raw phone numbers."""

    key = models.CharField(primary_key=True, max_length=64)
    window_started_at = models.DateTimeField()
    count = models.PositiveIntegerField(default=0)
