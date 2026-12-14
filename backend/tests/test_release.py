import copy
from datetime import UTC, datetime, timedelta
from io import StringIO
from unittest.mock import patch

from apps.billing.models import CreditGrant, LedgerEntry
from apps.notifications.models import Notification, WarningState
from apps.notifications.services import thresholds
from apps.notifications.usage import usage
from apps.portal.models import AlertPolicy, AuditEntry
from apps.portal.services import create_alert_policy
from apps.telemetry.models import (
    AccountingObservation,
    ReconciliationIssue,
    Telemetry,
    TelemetrySnapshot,
)
from common.acceptance import assess_hardware
from common.demo import demo_name
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from tests import test_operations as operation_tests
from tests import test_telemetry as telemetry_tests
from tests.test_billing import SETTINGS, BillingFixtures


@override_settings(**SETTINGS)
class ReleaseTests(BillingFixtures, TestCase):
    reading = telemetry_tests.TelemetryFixtures.payload
    paid = operation_tests.OperationsTests.paid

    def setUp(self):
        operation_tests.OperationsTests.setUp(self)

    def age_readings(self):
        Telemetry.objects.update(received_at=timezone.now() - timedelta(days=31))

    def retain(self, **kwargs):
        output = StringIO()
        call_command("retain_telemetry", stdout=output, **kwargs)
        return output.getvalue()

    def test_retention_dry_run_and_boundary_use_server_receipt_time(self):
        self.age_readings()
        self.assertIn("Dry run: 1", self.retain())
        self.assertEqual(Telemetry.objects.count(), 1)
        self.retain(apply=True)
        self.assertEqual(Telemetry.objects.count(), 0)
        self.assertEqual(AccountingObservation.objects.count(), 1)
        self.assertEqual(TelemetrySnapshot.objects.count(), 1)
        self.transport.send(self.reading(seq=2, recorded_at="2000-01-01T00:00:00Z"))
        self.retain(apply=True)
        self.assertEqual(Telemetry.objects.count(), 1)
        with self.assertRaises(CommandError):
            self.retain(batch_size=0)

    def test_retention_preserves_exact_usage_and_historical_replay_identity(self):
        start = datetime(2026, 1, 1, tzinfo=UTC)
        first = self.reading(seq=2, recorded_at=start.isoformat().replace("+00:00", "Z"))
        second = self.reading(
            seq=3,
            total_ml=500,
            total_pulses=225,
            recorded_at=(start + timedelta(seconds=5)).isoformat().replace("+00:00", "Z"),
        )
        self.transport.send(first)
        self.transport.send(second)
        bounds = {"start": start, "end": start + timedelta(days=1), "timezone": "Africa/Kigali"}
        before = usage(self.installation, bounds)
        self.age_readings()
        before = usage(self.installation, bounds)
        self.retain(apply=True, batch_size=1)
        self.assertEqual(usage(self.installation, bounds), before)
        self.assertEqual(before["observed_volume_ml"], 500)
        self.assertTrue(self.transport.send(first)["duplicate"])
        changed = copy.deepcopy(first)
        changed["flow_lpm"] = "1.000"
        self.assertEqual(
            self.client.post("/api/v1/device/telemetry/", changed, format="json").status_code, 409
        )
        self.assertTrue(ReconciliationIssue.objects.filter(code="event_conflict").exists())

    def test_retention_rollback_never_deletes_before_accounting_archive(self):
        self.age_readings()
        with patch(
            "apps.telemetry.models.AccountingObservation.objects.bulk_create",
            side_effect=RuntimeError,
        ):
            with self.assertRaises(RuntimeError):
                self.retain(apply=True)
        self.assertEqual(Telemetry.objects.count(), 1)
        self.assertEqual(AccountingObservation.objects.count(), 0)

    def test_retained_receipts_are_immutable_and_preserve_financial_audit(self):
        self.paid()
        counts = (
            CreditGrant.objects.count(),
            LedgerEntry.objects.count(),
            AuditEntry.objects.count(),
        )
        self.age_readings()
        self.retain(apply=True)
        self.assertEqual(
            counts,
            (CreditGrant.objects.count(), LedgerEntry.objects.count(), AuditEntry.objects.count()),
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            AccountingObservation.objects.update(total_ml=999)
        with self.assertRaises(IntegrityError), transaction.atomic():
            AccountingObservation.objects.all().delete()
        self.assertIn("removed 0", self.retain(apply=True))

    def test_late_counter_rollback_is_rejected_after_archival(self):
        self.transport.send(self.reading(seq=3, total_ml=1000, total_pulses=450))
        self.age_readings()
        self.retain(apply=True)
        response = self.client.post(
            "/api/v1/device/telemetry/",
            self.reading(seq=2, total_ml=2000, total_pulses=900),
            format="json",
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(Telemetry.objects.count(), 0)

    def test_cached_device_verification_still_revokes_rotation_immediately(self):
        from apps.devices.services import rotate_credential
        from django.contrib.auth.hashers import check_password
        from django.core.cache import cache

        cache.clear()
        with patch("apps.telemetry.authentication.check_password", wraps=check_password) as verify:
            self.assertEqual(self.client.get("/api/v1/device/commands/").status_code, 200)
            self.assertEqual(self.client.get("/api/v1/device/commands/").status_code, 200)
            self.assertEqual(verify.call_count, 1)
            replacement = rotate_credential(
                self.admin, "CW-0001", "Rotate a cached device credential immediately."
            )
            self.assertEqual(self.client.get("/api/v1/device/commands/").status_code, 401)
            self.client.credentials(HTTP_AUTHORIZATION="Device " + replacement["device_credential"])
            self.assertEqual(self.client.get("/api/v1/device/commands/").status_code, 200)

    @override_settings(CORS_ALLOWED_ORIGINS=["https://portal.example.test"])
    def test_browser_cors_allows_explicit_origin_and_auth_headers_only(self):
        client = APIClient()
        headers = {
            "HTTP_ACCESS_CONTROL_REQUEST_METHOD": "POST",
            "HTTP_ACCESS_CONTROL_REQUEST_HEADERS": "authorization,idempotency-key,content-type",
        }
        response = client.options(
            "/api/v1/payments/mock/", HTTP_ORIGIN="https://portal.example.test", **headers
        )
        self.assertEqual(response["Access-Control-Allow-Origin"], "https://portal.example.test")
        self.assertNotIn("Access-Control-Allow-Credentials", response)
        denied = client.options(
            "/api/v1/payments/mock/", HTTP_ORIGIN="https://evil.example.test", **headers
        )
        self.assertNotIn("Access-Control-Allow-Origin", denied)
        self.assertEqual(
            client.get("/api/v1/auth/me/", HTTP_ORIGIN="https://portal.example.test").status_code,
            401,
        )

    @override_settings(
        SECURE_SSL_REDIRECT=True, SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https")
    )
    def test_https_redirect_and_trusted_proxy_request(self):
        client = APIClient()
        self.assertEqual(client.get("/api/v1/health/").status_code, 301)
        self.assertEqual(
            client.get("/api/v1/health/", HTTP_X_FORWARDED_PROTO="https").status_code, 200
        )

    def test_demo_reset_names_refuse_main_database_and_unsafe_identifiers(self):
        for name in ["cashwater", "postgres", "cashwater_demo_live", "cashwater_demo_x;drop", ""]:
            with self.assertRaises(ValueError):
                demo_name(name, "cashwater_demo_live")
        self.assertEqual(demo_name("cashwater_demo_trial", "cashwater"), "cashwater_demo_trial")
        with self.assertRaises(CommandError):
            call_command("seed_demo")

    def test_threshold_version_effective_date_and_one_warning_per_credit_cycle(self):
        future = create_alert_policy(
            self.admin,
            50,
            "Future threshold must not apply early.",
            timezone.now() + timedelta(days=1),
        )
        active = create_alert_policy(
            self.admin, 20, "Apply a calibrated twenty percent warning threshold."
        )
        state, _ = WarningState.objects.update_or_create(
            installation=self.installation, defaults={"grant_sequence": 1, "baseline_ml": 5000}
        )
        thresholds(state, 1000, 4000, 1, timezone.now())
        thresholds(state, 900, 4100, 1, timezone.now())
        notice = Notification.objects.get(kind="low_credit")
        self.assertEqual(notice.data["threshold_policy_version"], active.pk)
        self.assertEqual(notice.data["threshold_percent"], 20)
        self.assertNotEqual(active.pk, future.pk)
        self.assertEqual(Notification.objects.filter(kind="low_credit").count(), 1)
        summary = self.user_client(self.customer).get("/api/v1/meters/CW-0001/summary/").data
        self.assertEqual(summary["low_threshold_ml"], 1000)
        self.assertEqual(summary["low_threshold_policy_version"], active.pk)
        with self.assertRaises(IntegrityError), transaction.atomic():
            AlertPolicy.objects.filter(pk=active.pk).update(low_credit_percent=90)

    def test_threshold_api_permissions_and_audit(self):
        client = self.user_client(self.operator)
        payload = {"low_credit_percent": 15, "reason": "Recorded prototype threshold adjustment."}
        self.assertEqual(client.post("/api/v1/portal/alert-policies/", payload).status_code, 403)
        client = self.user_client(self.admin)
        self.assertEqual(client.post("/api/v1/portal/alert-policies/", payload).status_code, 201)
        self.assertTrue(
            AuditEntry.objects.filter(
                action="config.alert_policy_created", actor_id=self.admin.pk
            ).exists()
        )

    @override_settings(DEBUG=False, LAN_HTTPS_MODE=True, SECURE_SSL_REDIRECT=False)
    def test_lan_prototype_can_use_mock_payments_with_debug_pages_disabled(self):
        self.paid()
        from apps.accounts.services import require_simulation

        require_simulation()

    def test_maintenance_is_idempotent_and_bounded(self):
        self.age_readings()
        call_command("maintain_backend", stdout=StringIO())
        call_command("maintain_backend", stdout=StringIO())
        self.assertEqual(AccountingObservation.objects.count(), 1)
        with self.assertRaises(CommandError):
            call_command("maintain_backend", interval=0)

    user_client = telemetry_tests.TelemetryFixtures.user_client

    def test_portal_district_supply_fault_severity_and_measured_totals(self):
        client = self.user_client(self.operator)
        self.assertEqual(
            client.get("/api/v1/portal/meters/", {"severity": "critical"}).status_code, 400
        )
        self.transport.send(
            self.reading(seq=2, total_ml=500, total_pulses=225, pump_observed=False)
        )
        self.assertEqual(
            client.get(
                "/api/v1/portal/meters/",
                {"district": self.installation.district, "supply": "disabled", "fault": "none"},
            ).data["count"],
            1,
        )
        self.assertEqual(client.get("/api/v1/portal/map/", {"district": "Absent"}).data["count"], 0)
        self.assertEqual(
            client.get("/api/v1/portal/incidents/", {"severity": "critical"}).status_code, 200
        )
        result = client.get("/api/v1/portal/metrics/").data
        self.assertEqual(result["usage"]["observed_volume_ml"], 500)
        self.assertEqual(result["fleet"]["pending"], 0)


class AcceptanceMeasurementTests(SimpleTestCase):
    def measurements(self):
        keys = [
            "operator",
            "measured_at",
            "firmware_version",
            "mobile_version",
            "portal_version",
            "network",
            "evidence_reference",
        ]
        data = dict.fromkeys(keys, "recorded-test-metadata")
        data.update(
            {
                "telemetry_display_seconds": [10] * 19 + [11],
                "topup_display_seconds": [1] * 20,
                "calibration_pours": [{"reference_ml": 500, "measured_ml": 525}] * 3,
                "cutoff_trials": [{"seconds": 1, "residual_ml": 10}] * 10,
            }
        )
        for key in [
            "manual_power_off",
            "offline_credit_enforcement",
            "reboot_no_duplicate_credit",
            "payment_does_not_clear_safety",
            "low_voltage_dry_enclosure_supervised",
        ]:
            data[key] = True
        return data

    def test_targets_accept_boundary_values_and_reject_missing_evidence(self):
        self.assertFalse(assess_hardware({})["accepted"])
        self.assertTrue(assess_hardware(self.measurements())["accepted"])
        data = self.measurements()
        data["telemetry_display_seconds"][0] = 11
        self.assertFalse(assess_hardware(data)["accepted"])

    def test_physical_tolerances_and_nonfinite_or_boolean_measurements_cannot_pass(self):
        for field, value in [
            ("cutoff_trials", [{"seconds": 1.01, "residual_ml": 0}] * 10),
            ("calibration_pours", [{"reference_ml": 500, "measured_ml": 526}] * 3),
            ("topup_display_seconds", [float("nan")] * 20),
            ("topup_display_seconds", [True] * 20),
        ]:
            data = self.measurements()
            data[field] = value
            self.assertFalse(assess_hardware(data)["accepted"])
