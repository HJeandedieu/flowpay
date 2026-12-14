from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from io import StringIO
from threading import Barrier
from uuid import uuid4

from apps.accounts import services
from apps.accounts.models import AuthRateLimit, AuthSession, OTPChallenge, User
from apps.accounts.permissions import IsAdministrator, IsCustomer, IsTechnician, IsUtilityStaff
from django.contrib.admin.models import LogEntry
from django.contrib.auth.hashers import check_password
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import close_old_connections
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.exceptions import APIException
from rest_framework.response import Response
from rest_framework.test import APIClient, APIRequestFactory
from rest_framework.views import APIView
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

PASSWORD = "River!Tank-Demo-8427"
NEW_PASSWORD = "Changed!River-Demo-9351"
PHONE = "+250781234567"
FAST_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@override_settings(DEBUG=True, SIMULATED_OTP_ENABLED=True, PASSWORD_HASHERS=FAST_HASHERS)
class AccountAPITests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()

    def post(self, route, data):
        return self.client.post(f"/api/v1/auth/{route}/", data, format="json")

    def create_user(self, **kwargs):
        return User.objects.create_user(PHONE, PASSWORD, is_phone_verified=True, **kwargs)

    def register(self):
        response = self.post("register", {"phone": "0781234567", "password": PASSWORD})
        self.assertEqual(response.status_code, 201, response.content)
        return OTPChallenge.objects.get(pk=response.data["challenge_id"])

    def verify(self, challenge, code=None, route="otp/verify", **extra):
        return self.post(
            route,
            {
                "challenge_id": str(challenge.pk),
                "code": code or services.simulated_code(challenge.pk),
                **extra,
            },
        )

    def login(self, phone=PHONE, password=PASSWORD):
        response = self.post("login", {"phone": phone, "password": password})
        self.assertEqual(response.status_code, 200, response.content)
        return response.data

    def me(self, access):
        return self.client.get("/api/v1/auth/me/", HTTP_AUTHORIZATION="Bearer " + access)

    def request_challenge(self, purpose="password_reset", phone=PHONE):
        response = self.post("otp/request", {"phone": phone, "purpose": purpose})
        self.assertEqual(response.status_code, 202, response.content)
        return OTPChallenge.objects.get(pk=response.data["challenge_id"])

    def test_registration_verification_login_and_own_profile(self):
        challenge = self.register()
        user = User.objects.get(phone=PHONE)
        self.assertEqual(user.role, "customer")
        self.assertFalse(user.is_phone_verified)
        self.assertNotEqual(challenge.code_hash, services.simulated_code(challenge.pk))
        self.assertTrue(check_password(services.simulated_code(challenge.pk), challenge.code_hash))
        response = self.post("login", {"phone": PHONE, "password": PASSWORD})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.verify(challenge).status_code, 200)
        pair = self.login(phone="00250781234567")
        self.assertEqual(pair["user"]["phone"], PHONE)
        self.assertEqual(pair["user"]["role"], "customer")
        self.assertNotIn("password", pair["user"])
        self.assertEqual(self.me(pair["access"]).data["id"], str(user.pk))
        self.assertEqual(self.verify(challenge).status_code, 400)

    def test_equivalent_numbers_cannot_register_twice(self):
        self.register()
        for phone in (PHONE, "250781234567", "078 123 4567", "(+250) 781-234-567"):
            with self.subTest(phone=phone):
                response = self.post("register", {"phone": phone, "password": NEW_PASSWORD})
                self.assertEqual(response.status_code, 409)
        self.assertEqual(User.objects.count(), 1)
        self.assertTrue(User.objects.get().check_password(PASSWORD))

    def test_malformed_phone_and_weak_password_rejected(self):
        for phone in (
            "+254781234567",
            "078123456",
            "07812345678",
            "+25078１２３４５６７",
            250781234567,
        ):
            with self.subTest(phone=phone):
                response = self.post("register", {"phone": phone, "password": PASSWORD})
                self.assertEqual(response.status_code, 400)
        for password in ("12345678", "short", "password"):
            self.assertEqual(
                self.post("register", {"phone": PHONE, "password": password}).status_code, 400
            )
        self.assertFalse(User.objects.exists())

    def test_registration_rejects_privileged_and_unknown_fields(self):
        for name, value in (
            ("role", "administrator"),
            ("is_staff", True),
            ("is_superuser", True),
            ("is_phone_verified", True),
            ("is_active", True),
            ("groups", [1]),
        ):
            self.assertEqual(
                self.post(
                    "register", {"phone": PHONE, "password": PASSWORD, name: value}
                ).status_code,
                400,
            )
        self.assertFalse(User.objects.exists())

    def test_password_cannot_be_the_phone_or_display_name(self):
        self.assertEqual(
            self.post("register", {"phone": PHONE, "password": PHONE}).status_code, 400
        )
        response = self.post(
            "register",
            {"phone": PHONE, "display_name": "RiverTankDemo", "password": "RiverTankDemo!"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(User.objects.exists())

    def test_five_bad_guesses_lock_challenge_and_persist_attempts(self):
        challenge = self.register()
        correct = services.simulated_code(challenge.pk)
        wrong = "999999" if correct != "999999" else "888888"
        for _ in range(5):
            self.assertEqual(self.verify(challenge, wrong).status_code, 400)
        self.assertEqual(self.verify(challenge).status_code, 400)
        challenge.refresh_from_db()
        self.assertEqual(challenge.attempts, 5)
        self.assertFalse(User.objects.get().is_phone_verified)

    def test_expired_unknown_and_replaced_challenges_fail(self):
        challenge = self.register()
        OTPChallenge.objects.filter(pk=challenge.pk).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        self.assertEqual(self.verify(challenge).status_code, 400)
        response = self.post("otp/verify", {"challenge_id": str(uuid4()), "code": "000000"})
        self.assertEqual(response.status_code, 400)
        newer = self.request_challenge("verify_phone")
        latest = self.request_challenge("verify_phone")
        self.assertEqual(self.verify(newer).status_code, 400)
        self.assertEqual(self.verify(latest).status_code, 200)

    def test_otp_cannot_be_used_for_another_purpose(self):
        challenge = self.register()
        response = self.verify(challenge, route="password/reset", new_password=NEW_PASSWORD)
        self.assertEqual(response.status_code, 400)
        self.assertTrue(User.objects.get().check_password(PASSWORD))
        self.assertEqual(self.verify(challenge).status_code, 200)

    def test_otp_requests_do_not_reveal_missing_inactive_or_ineligible_accounts(self):
        self.create_user(is_active=False)
        first = self.request_challenge()
        second = self.request_challenge(phone="0781234568")
        self.assertIsNone(first.user_id)
        self.assertIsNone(second.user_id)
        self.assertEqual(
            self.verify(first, route="password/reset", new_password=NEW_PASSWORD).status_code, 400
        )
        self.assertEqual(
            self.verify(second, route="password/reset", new_password=NEW_PASSWORD).status_code, 400
        )

    def test_otp_is_never_returned_over_http_and_local_command_is_guarded(self):
        challenge = self.register()
        response = self.post("otp/request", {"phone": PHONE, "purpose": "verify_phone"})
        self.assertEqual(set(response.data), {"challenge_id", "expires_in", "detail"})
        current = OTPChallenge.objects.get(pk=response.data["challenge_id"])
        output = StringIO()
        call_command("show_otp", str(current.pk), stdout=output)
        self.assertEqual(output.getvalue().strip(), services.simulated_code(current.pk))
        with self.settings(SIMULATED_OTP_ENABLED=False), self.assertRaises(CommandError):
            call_command("show_otp", str(current.pk), stdout=StringIO())
        with self.settings(DEBUG=False), self.assertRaises(CommandError):
            call_command("show_otp", str(current.pk), stdout=StringIO())
        with self.assertRaises(CommandError):
            call_command("show_otp", str(challenge.pk), stdout=StringIO())

    def test_simulation_disabled_does_not_create_account(self):
        with self.settings(SIMULATED_OTP_ENABLED=False):
            response = self.post("register", {"phone": PHONE, "password": PASSWORD})
        self.assertEqual(response.status_code, 503)
        self.assertFalse(User.objects.exists())

    def test_login_errors_are_generic_and_phone_rate_limit_survives_failures(self):
        user = self.create_user()
        unknown = self.post("login", {"phone": "0781234568", "password": PASSWORD})
        wrong = self.post("login", {"phone": PHONE, "password": "incorrect"})
        user.is_active = False
        user.save(update_fields=["is_active"])
        inactive = self.post("login", {"phone": PHONE, "password": PASSWORD})
        for response in (unknown, wrong, inactive):
            self.assertEqual(response.status_code, 401)
        self.assertEqual(wrong.data["error"], unknown.data["error"])
        self.assertEqual(wrong.data["error"], inactive.data["error"])
        for _ in range(8):
            self.assertEqual(
                self.post("login", {"phone": PHONE, "password": "incorrect"}).status_code, 401
            )
        blocked = self.post("login", {"phone": PHONE, "password": "incorrect"})
        self.assertEqual(blocked.status_code, 429)
        self.assertIn("Retry-After", blocked)
        self.assertTrue(AuthRateLimit.objects.filter(count=10).exists())

    def test_otp_phone_quota_and_ip_quota(self):
        for _ in range(5):
            self.request_challenge(phone="0781234568")
        self.assertEqual(
            self.post(
                "otp/request", {"phone": "0781234568", "purpose": "verify_phone"}
            ).status_code,
            429,
        )
        for _ in range(24):
            self.assertEqual(self.post("login", {}).status_code, 400)
        self.assertEqual(self.post("login", {}).status_code, 429)

    def test_refresh_rotates_without_extending_session_and_replay_fails(self):
        self.create_user()
        pair = self.login()
        old_exp = RefreshToken(pair["refresh"])["exp"]
        response = self.post("refresh", {"refresh": pair["refresh"]})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertNotEqual(pair["refresh"], response.data["refresh"])
        self.assertEqual(RefreshToken(response.data["refresh"])["exp"], old_exp)
        self.assertEqual(self.post("refresh", {"refresh": pair["refresh"]}).status_code, 401)
        self.assertEqual(self.me(response.data["access"]).status_code, 200)

    def test_logout_revokes_its_session_immediately_but_not_other_sessions(self):
        self.create_user()
        first, second = self.login(), self.login()
        self.assertEqual(self.post("logout", {"refresh": first["refresh"]}).status_code, 204)
        self.assertEqual(self.me(first["access"]).status_code, 401)
        self.assertEqual(self.post("refresh", {"refresh": first["refresh"]}).status_code, 401)
        self.assertEqual(self.me(second["access"]).status_code, 200)

    def test_expired_malformed_and_wrong_token_types_rejected(self):
        self.create_user()
        pair = self.login()
        access = AccessToken(pair["access"])
        access.set_exp(lifetime=timedelta(seconds=-1))
        refresh = RefreshToken(pair["refresh"])
        refresh.set_exp(lifetime=timedelta(seconds=-1))
        for token in ("nonsense", str(access), pair["refresh"]):
            self.assertEqual(self.me(token).status_code, 401)
        for token in ("nonsense", str(refresh), pair["access"]):
            self.assertEqual(self.post("refresh", {"refresh": token}).status_code, 401)
        AuthSession.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.me(pair["access"]).status_code, 401)
        self.assertEqual(self.post("refresh", {"refresh": pair["refresh"]}).status_code, 401)

    def test_password_recovery_revokes_all_sessions_and_cannot_be_reused(self):
        self.create_user()
        pairs = [self.login(), self.login()]
        challenge = self.request_challenge()
        self.assertEqual(
            self.verify(challenge, route="password/reset", new_password=NEW_PASSWORD).status_code,
            200,
        )
        for pair in pairs:
            self.assertEqual(self.me(pair["access"]).status_code, 401)
            self.assertEqual(self.post("refresh", {"refresh": pair["refresh"]}).status_code, 401)
        self.assertFalse(AuthSession.objects.filter(revoked_at__isnull=True).exists())
        self.assertEqual(
            self.post("login", {"phone": PHONE, "password": PASSWORD}).status_code, 401
        )
        self.login(password=NEW_PASSWORD)
        self.assertEqual(
            self.verify(challenge, route="password/reset", new_password=PASSWORD).status_code, 400
        )

    def test_weak_reset_does_not_consume_code(self):
        self.create_user()
        challenge = self.request_challenge()
        self.assertEqual(
            self.verify(challenge, route="password/reset", new_password="short").status_code, 400
        )
        challenge.refresh_from_db()
        self.assertIsNone(challenge.consumed_at)
        self.assertEqual(
            self.verify(challenge, route="password/reset", new_password=NEW_PASSWORD).status_code,
            200,
        )

    def test_suspension_role_changes_and_password_changes_revoke_access(self):
        user = self.create_user()
        pair = self.login()
        services.update_account(user.pk, {"is_active": False})
        self.assertEqual(self.me(pair["access"]).status_code, 401)
        services.update_account(user.pk, {"is_active": True})
        self.assertEqual(self.me(pair["access"]).status_code, 401)
        pair = self.login()
        services.update_account(user.pk, {"role": "operator"})
        self.assertEqual(self.me(pair["access"]).status_code, 401)
        self.assertEqual(self.post("refresh", {"refresh": pair["refresh"]}).status_code, 401)
        pair = self.login()
        user.refresh_from_db()
        user.set_password(NEW_PASSWORD)
        user.save(update_fields=["password"])
        self.assertEqual(self.me(pair["access"]).status_code, 401)
        self.assertEqual(self.post("refresh", {"refresh": pair["refresh"]}).status_code, 401)

    def test_profile_is_self_only_and_cannot_change_access_or_phone(self):
        user = self.create_user()
        other = User.objects.create_user("0781234568", PASSWORD, is_phone_verified=True)
        pair = self.login()
        authorization = {"HTTP_AUTHORIZATION": "Bearer " + pair["access"]}
        response = self.client.get(f"/api/v1/auth/me/?user_id={other.pk}", **authorization)
        self.assertEqual(response.data["id"], str(user.pk))
        for data in (
            {"role": "administrator"},
            {"phone": other.phone},
            {"is_active": False},
            {"password": NEW_PASSWORD},
            {"is_superuser": True},
            {"user_id": str(other.pk)},
        ):
            response = self.client.patch("/api/v1/auth/me/", data, format="json", **authorization)
            self.assertEqual(response.status_code, 400)
        response = self.client.patch(
            "/api/v1/auth/me/", {"display_name": "Aline"}, format="json", **authorization
        )
        self.assertEqual(response.status_code, 200)
        user.refresh_from_db()
        self.assertEqual(user.display_name, "Aline")
        self.assertEqual(user.role, "customer")
        self.assertEqual(other.display_name, "")

    def test_public_auth_ignores_stale_bearer_but_private_routes_do_not(self):
        self.create_user()
        self.client.credentials(HTTP_AUTHORIZATION="Bearer expired")
        self.assertEqual(
            self.post("login", {"phone": PHONE, "password": PASSWORD}).status_code, 200
        )
        self.assertEqual(self.client.get("/api/v1/auth/me/").status_code, 401)

    def test_role_matrix_uses_live_role_and_never_superuser_override(self):
        permissions = {
            IsAdministrator: {"administrator"},
            IsUtilityStaff: {"administrator", "operator"},
            IsCustomer: {"customer"},
            IsTechnician: {"technician"},
        }
        for index, role in enumerate(User.Role.values):
            user = User.objects.create_user(
                f"+25078123456{index}",
                PASSWORD,
                role=role,
                is_phone_verified=True,
                is_superuser=True,
            )
            pair = services.login(user.phone, PASSWORD)
            for permission, allowed in permissions.items():

                class ProtectedView(APIView):
                    permission_classes = [permission]

                    def get(self, request):
                        return Response({"ok": True})

                request = APIRequestFactory().get(
                    "/", HTTP_AUTHORIZATION="Bearer " + pair["access"]
                )
                response = ProtectedView.as_view()(request)
                self.assertEqual(response.status_code, 200 if role in allowed else 403)
            response = ProtectedView.as_view()(APIRequestFactory().get("/"))
            self.assertEqual(response.status_code, 401)


@override_settings(DEBUG=True, SIMULATED_OTP_ENABLED=True, PASSWORD_HASHERS=FAST_HASHERS)
class StaffAdministrationTests(TestCase):
    def setUp(self):
        cache.clear()
        self.client = Client()
        self.admin = User.objects.create_superuser("0781234560", PASSWORD)

    def test_only_verified_active_administrators_enter_admin(self):
        for index, role in enumerate(("customer", "operator", "technician")):
            user = User.objects.create_user(
                f"+25078123456{index + 1}",
                PASSWORD,
                role=role,
                is_staff=True,
                is_superuser=True,
                is_phone_verified=True,
            )
            self.client.force_login(user)
            self.assertEqual(self.client.get("/admin/accounts/user/").status_code, 302)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get("/admin/accounts/user/").status_code, 200)

    def test_admin_sign_in_normalizes_phone_and_requires_verified_staff(self):
        response = self.client.post(
            "/admin/login/?next=/admin/",
            {
                "username": "0781234560",
                "password": PASSWORD,
                "next": "/admin/",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.get("/admin/accounts/user/").status_code, 200)
        self.assertEqual(self.client.get("/api/v1/docs/").status_code, 200)
        self.assertEqual(self.client.get("/api/v1/schema/").status_code, 200)
        self.assertEqual(self.client.get("/api/v1/auth/me/").status_code, 401)
        self.client.logout()
        services.update_account(self.admin.pk, {"is_phone_verified": False})
        self.client.post(
            "/admin/login/?next=/admin/",
            {
                "username": "0781234560",
                "password": PASSWORD,
                "next": "/admin/",
            },
        )
        self.assertEqual(self.client.get("/admin/accounts/user/").status_code, 302)

    def test_administrator_without_framework_superuser_flag_can_manage_accounts(self):
        user = User.objects.create_user(
            "0781234567", PASSWORD, role="administrator", is_phone_verified=True, is_staff=True
        )
        self.client.force_login(user)
        self.assertFalse(user.is_superuser)
        self.assertEqual(self.client.get("/admin/accounts/user/").status_code, 200)
        self.assertEqual(self.client.get("/admin/accounts/user/add/").status_code, 200)

    def test_admin_creates_staff_and_changes_revoke_sessions_with_audit(self):
        self.client.force_login(self.admin)
        response = self.client.post(
            "/admin/accounts/user/add/",
            {
                "phone": "0781234567",
                "display_name": "Operator",
                "role": "operator",
                "password1": PASSWORD,
                "password2": PASSWORD,
                "is_active": "on",
                "is_phone_verified": "on",
                "_save": "Save",
            },
        )
        self.assertEqual(response.status_code, 302)
        user = User.objects.get(phone=PHONE)
        self.assertFalse(user.is_staff)
        pair = services.login(PHONE, PASSWORD)
        response = self.client.post(
            f"/admin/accounts/user/{user.pk}/change/",
            {
                "display_name": "Technician",
                "role": "technician",
                "is_phone_verified": "on",
                "is_active": "on",
                "_save": "Save",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(AuthSession.objects.get(user=user).revoked_at)
        api = APIClient()
        self.assertEqual(
            api.get("/api/v1/auth/me/", HTTP_AUTHORIZATION="Bearer " + pair["access"]).status_code,
            401,
        )
        user.refresh_from_db()
        self.assertEqual(user.role, "technician")
        self.assertTrue(LogEntry.objects.filter(user=self.admin, object_id=str(user.pk)).exists())
        self.assertEqual(
            self.client.post(
                f"/admin/accounts/user/{user.pk}/delete/", {"post": "yes"}
            ).status_code,
            403,
        )

    def test_admin_cookie_session_is_invalidated_by_access_changes(self):
        self.client.force_login(self.admin)
        services.update_account(self.admin.pk, {"is_active": False})
        services.update_account(self.admin.pk, {"is_active": True})
        self.assertEqual(self.client.get("/admin/").status_code, 302)


@override_settings(DEBUG=True, SIMULATED_OTP_ENABLED=True, PASSWORD_HASHERS=FAST_HASHERS)
class AccountConcurrencyTests(TransactionTestCase):
    def setUp(self):
        cache.clear()

    def race(self, action):
        barrier = Barrier(2)

        def worker():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                action()
                return "success"
            except APIException as exc:
                return exc.status_code
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(worker) for _ in range(2)]
            return [future.result(timeout=30) for future in futures]

    def test_concurrent_refresh_accepts_only_one_rotation(self):
        User.objects.create_user(PHONE, PASSWORD, is_phone_verified=True)
        pair = services.login(PHONE, PASSWORD)
        results = self.race(lambda: services.change_refresh(pair["refresh"]))
        self.assertCountEqual(results, ["success", 401])

    def test_concurrent_otp_consumption_succeeds_once(self):
        challenge = services.register(PHONE, PASSWORD)
        results = self.race(
            lambda: services.consume_otp(
                challenge.pk, services.simulated_code(challenge.pk), "verify_phone"
            )
        )
        self.assertCountEqual(results, ["success", 400])

    def test_concurrent_registration_creates_one_customer(self):
        results = self.race(lambda: services.register(PHONE, PASSWORD))
        self.assertCountEqual(results, ["success", 409])
        self.assertEqual(User.objects.filter(phone=PHONE).count(), 1)
