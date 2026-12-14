import json
import logging
from unittest.mock import patch
from uuid import UUID, uuid4

from common.logging import SafeJSONFormatter
from common.pagination import StandardPagination
from django.contrib.auth import get_user_model
from django.db import DatabaseError, IntegrityError, transaction
from django.test import SimpleTestCase, TestCase, override_settings
from rest_framework.test import APIClient, APIRequestFactory


class HealthTests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def test_health_and_readiness(self):
        for path in ("health", "ready"):
            response = self.client.get(f"/api/v1/{path}/")
            self.assertEqual(response.status_code, 200)
            UUID(response["X-Request-ID"])

    def test_database_failure_is_safe_but_liveness_survives(self):
        with patch("common.health.connection.cursor", side_effect=DatabaseError("password=secret")):
            self.assertEqual(self.client.get("/api/v1/health/").status_code, 200)
            response = self.client.get("/api/v1/ready/")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "database_unavailable")
        self.assertNotIn("secret", response.content.decode())
        self.assertEqual(response.json()["request_id"], response["X-Request-ID"])

    def test_request_id_validation(self):
        request_id = str(uuid4())
        response = self.client.get("/api/v1/health/", HTTP_X_REQUEST_ID=request_id)
        self.assertEqual(response["X-Request-ID"], request_id)
        response = self.client.get("/api/v1/health/", HTTP_X_REQUEST_ID="untrusted text")
        UUID(response["X-Request-ID"])

    @override_settings(DEBUG=False, SECURE_SSL_REDIRECT=False)
    def test_unknown_route_is_structured(self):
        response = self.client.get("/api/v1/missing/")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"]["code"], "not_found")

    def test_schema_requires_authentication(self):
        response = self.client.get("/api/v1/schema/")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["error"]["code"], "not_authenticated")

    def test_authenticated_schema_and_docs_render(self):
        user = get_user_model().objects.create_user("+250781234568", is_phone_verified=True)
        self.client.force_authenticate(user)
        response = self.client.get("/api/v1/schema/", HTTP_ACCEPT="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertIn("/api/v1/ready/", json.loads(response.content)["paths"])
        response = self.client.get("/api/v1/docs/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "swagger-ui")


class UserIntegrityTests(TestCase):
    def test_password_hashing_and_defaults(self):
        user = get_user_model().objects.create_user("+250781234567", "some-test-password")
        user.refresh_from_db()
        self.assertTrue(user.check_password("some-test-password"))
        self.assertEqual(user.role, "customer")
        self.assertFalse(user.is_phone_verified)

    def test_database_enforces_phone_and_role(self):
        user = get_user_model().objects.create_user("+250781234567")
        for changes in ({"role": "owner"}, {"phone": "0781234567"}):
            with self.assertRaises(IntegrityError), transaction.atomic():
                get_user_model().objects.filter(pk=user.pk).update(**changes)
        with self.assertRaises(IntegrityError), transaction.atomic():
            get_user_model().objects.create(phone=user.phone)


class UtilityTests(SimpleTestCase):
    def test_logs_do_not_emit_secrets_from_messages_exceptions_or_extras(self):
        record = logging.LogRecord(
            "third.party", logging.ERROR, "", 1, "password=secret Authorization=token", (), None
        )
        record.password = "secret"
        result = SafeJSONFormatter().format(record)
        self.assertNotIn("secret", result)
        self.assertNotIn("token", result)
        self.assertEqual(json.loads(result)["event"], "application_log")

    def test_pagination_is_bounded(self):
        from rest_framework.request import Request

        paginator = StandardPagination()
        request = Request(APIRequestFactory().get("/", {"page_size": 100000}))
        page = paginator.paginate_queryset(list(range(200)), request)
        self.assertEqual(len(page), 100)
