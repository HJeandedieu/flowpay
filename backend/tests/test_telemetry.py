import copy
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from io import StringIO
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from apps.accounts.services import login
from apps.devices.models import Device
from apps.devices.services import lifecycle, rotate_credential
from apps.telemetry import services
from apps.telemetry.authentication import DevicePrincipal
from apps.telemetry.models import (
    ConnectionEvent,
    DeviceBoot,
    ReconciliationIssue,
    Telemetry,
    TelemetrySnapshot,
)
from apps.telemetry.serializers import TelemetryInputSerializer
from django.core.cache import cache
from django.core.management import call_command
from django.db import IntegrityError, close_old_connections, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.exceptions import APIException
from rest_framework.test import APIClient

from tests.test_devices import FAST_HASHERS, PASSWORD, PROOF, DeviceFixtures


class TelemetryFixtures(DeviceFixtures):
    def setup_device(self, assigned=True):
        self.make_users()
        if assigned:
            self.provisioned, self.claim, self.installation = self.approved()
        else:
            self.provisioned = self.provision()
        self.boot_id = str(uuid4())
        self.client = APIClient()
        self.client.credentials(
            HTTP_AUTHORIZATION="Device " + self.provisioned["device_credential"]
        )

    def payload(self, **changes):
        return {
            "device_id": "CW-0001",
            "boot_id": self.boot_id,
            "boot_counter": 1,
            "seq": 1,
            "recorded_at": timezone.now().isoformat().replace("+00:00", "Z"),
            "total_pulses": 0,
            "total_ml": 0,
            "credit_ml": 0,
            "last_applied_grant_seq": 0,
            "flow_lpm": "0.000",
            "pump_commanded": False,
            "pump_observed": None,
            "safety_locked": False,
            "fault": None,
            "firmware_version": "test-1",
            **changes,
        }

    def send(self, payload):
        return self.client.post("/api/v1/device/telemetry/", payload, format="json")

    def user_client(self, user):
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION="Bearer " + login(user.phone, PASSWORD)["access"])
        return client

    def principal(self):
        return DevicePrincipal("CW-0001", Device.objects.get(pk="CW-0001").credential_hash)

    def validated(self, payload):
        serializer = TelemetryInputSerializer(data=payload)
        serializer.is_valid(raise_exception=True)
        return serializer.validated_data


@override_settings(DEBUG=True, PASSWORD_HASHERS=FAST_HASHERS)
class TelemetryAPITests(TelemetryFixtures, TestCase):
    def setUp(self):
        cache.clear()
        self.setup_device()

    def test_device_authentication_is_separate_from_user_sessions(self):
        anonymous = APIClient()
        self.assertEqual(
            anonymous.post("/api/v1/device/telemetry/", self.payload(), format="json").status_code,
            401,
        )
        self.assertEqual(
            self.user_client(self.admin).get("/api/v1/device/commands/").status_code, 401
        )
        self.assertEqual(self.client.get("/api/v1/auth/me/").status_code, 401)
        for credential in ("bad", "CW-0001." + "x" * 43, "CW-9999." + "x" * 43):
            anonymous.credentials(HTTP_AUTHORIZATION="Device " + credential)
            self.assertEqual(anonymous.get("/api/v1/device/commands/").status_code, 401)
        self.assertFalse(Telemetry.objects.exists())

    def test_cross_device_payload_and_query_selectors_are_rejected(self):
        self.assertEqual(self.send(self.payload(device_id="CW-0002")).status_code, 403)
        self.assertEqual(
            self.client.get("/api/v1/device/commands/?device_id=CW-0002").status_code, 400
        )
        self.assertIsNone(Device.objects.get(pk="CW-0001").last_seen_at)

    def test_rotation_retirement_and_in_flight_old_credentials_are_rejected(self):
        old = self.principal()
        rotated = rotate_credential(self.admin, "CW-0001", "Replace credential.")
        self.assertEqual(self.send(self.payload()).status_code, 401)
        with self.assertRaises(APIException):
            services.ingest(old, self.validated(self.payload()))
        self.client.credentials(HTTP_AUTHORIZATION="Device " + rotated["device_credential"])
        self.assertEqual(self.send(self.payload()).status_code, 200)
        lifecycle(self.admin, "CW-0001", "retire", "Device removed.")
        self.assertEqual(self.client.get("/api/v1/device/commands/").status_code, 401)

    def test_accepted_reading_populates_customer_snapshot_without_authorizing_credit(self):
        response = self.send(
            self.payload(
                total_ml=500,
                total_pulses=225,
                credit_ml=4500,
                last_applied_grant_seq=1,
                pump_commanded=True,
            )
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(response.data["latest"])
        detail = self.user_client(self.customer).get("/api/v1/meters/CW-0001/").data
        self.assertEqual(detail["connectivity"], "online")
        self.assertEqual(detail["freshness"], "fresh")
        self.assertEqual(detail["telemetry"]["total_ml"], 500)
        self.assertEqual(detail["supply_state"], "unknown")
        self.assertFalse(detail["supply_authorized"])
        self.assertFalse(detail["telemetry"]["credit_verified"])
        self.assertEqual(Device.objects.get(pk="CW-0001").firmware_version, "test-1")

    def test_duplicates_do_not_refresh_measurements_or_double_count(self):
        data = self.payload(total_ml=100, total_pulses=45)
        self.assertEqual(self.send(data).status_code, 200)
        snapshot = TelemetrySnapshot.objects.get()
        original_received = snapshot.received_at
        with patch(
            "django.utils.timezone.now", return_value=original_received + timedelta(seconds=25)
        ):
            response = self.send(data)
            self.assertTrue(response.data["duplicate"])
            detail = self.user_client(self.customer).get("/api/v1/meters/CW-0001/").data
            self.assertEqual(detail["connectivity"], "online")
            self.assertTrue(detail["data_stale"])
        snapshot.refresh_from_db()
        self.assertEqual(snapshot.received_at, original_received)
        self.assertEqual(Telemetry.objects.count(), 1)
        self.assertEqual(snapshot.total_ml, 100)

    def test_changed_replay_records_persistent_deduplicated_exception(self):
        data = self.payload()
        self.send(data)
        for _ in range(2):
            self.assertEqual(self.send(data | {"total_ml": 10}).status_code, 409)
        issue = ReconciliationIssue.objects.get()
        self.assertEqual(issue.code, "event_conflict")
        self.assertEqual(issue.occurrences, 2)
        self.assertTrue(
            self.user_client(self.customer)
            .get("/api/v1/meters/CW-0001/")
            .data["reconciliation_required"]
        )
        self.assertEqual(TelemetrySnapshot.objects.get().total_ml, 0)
        self.assertEqual(Telemetry.objects.count(), 1)

    def test_counter_and_grant_regressions_and_unexplained_credit_are_rejected(self):
        self.send(
            self.payload(total_ml=100, total_pulses=45, credit_ml=500, last_applied_grant_seq=2)
        )
        for changes in (
            {"total_ml": 99},
            {"total_pulses": 44},
            {"last_applied_grant_seq": 1},
            {"credit_ml": 501},
        ):
            data = (
                self.payload(
                    seq=2, total_ml=100, total_pulses=45, credit_ml=500, last_applied_grant_seq=2
                )
                | changes
            )
            self.assertEqual(self.send(data).status_code, 409)
        self.assertEqual(Telemetry.objects.count(), 1)
        self.assertEqual(TelemetrySnapshot.objects.get().credit_ml, 500)

    def test_late_readings_are_retained_without_rolling_back_snapshot(self):
        newer = self.payload(seq=3, total_ml=300, total_pulses=135, firmware_version="new")
        self.send(newer)
        response = self.send(
            self.payload(seq=1, total_ml=100, total_pulses=45, firmware_version="old")
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data["latest"])
        self.assertEqual(Telemetry.objects.count(), 2)
        self.assertEqual(TelemetrySnapshot.objects.get().total_ml, 300)
        self.assertEqual(Device.objects.get(pk="CW-0001").firmware_version, "new")
        self.assertEqual(
            self.send(self.payload(seq=2, total_ml=400, total_pulses=180)).status_code, 409
        )

    def test_reboot_sequence_restarts_but_persistent_counters_do_not(self):
        self.send(self.payload(total_ml=100, total_pulses=45))
        reboot = self.payload(
            boot_counter=2, boot_id=str(uuid4()), seq=1, total_ml=200, total_pulses=90
        )
        self.assertEqual(self.send(reboot).status_code, 200)
        self.assertEqual(
            self.send(self.payload(seq=2, total_ml=150, total_pulses=67)).status_code, 200
        )
        self.assertEqual(TelemetrySnapshot.objects.get().boot_counter, 2)
        reset = reboot | {
            "boot_id": str(uuid4()),
            "boot_counter": 3,
            "total_ml": 0,
            "total_pulses": 0,
        }
        self.assertEqual(self.send(reset).status_code, 409)

    def test_boot_counter_uuid_mappings_cannot_be_reused(self):
        self.send(self.payload())
        self.assertEqual(self.send(self.payload(boot_id=str(uuid4()), seq=2)).status_code, 409)
        self.assertEqual(self.send(self.payload(boot_counter=2)).status_code, 409)
        self.assertEqual(DeviceBoot.objects.count(), 1)

    def test_malformed_fields_and_unknown_fields_fail_before_storage(self):
        for changes in (
            {"seq": 0},
            {"boot_counter": -1},
            {"total_ml": -1},
            {"total_ml": True},
            {"seq": "1"},
            {"seq": 1.0},
            {"credit_ml": 9_007_199_254_740_992},
            {"flow_lpm": "Infinity"},
            {"flow_lpm": "-1"},
            {"flow_lpm": "0.0001"},
            {"pump_commanded": "true"},
            {"firmware_version": ""},
            {"fault": "leak"},
            {"recorded_at": "2026-12-13T12:00:00"},
            {"unexpected": 1},
        ):
            self.assertEqual(self.send(self.payload() | changes).status_code, 400, changes)
        self.assertFalse(Telemetry.objects.exists())

    def test_body_limit_nonfinite_duplicate_keys_and_media_type(self):
        route = "/api/v1/device/telemetry/"
        self.assertEqual(
            self.client.post(route, b" " * 16_385, content_type="application/json").status_code, 413
        )
        for raw in (b'{"seq":1,"seq":2}', b'{"total_ml":NaN}', b'{"x":', b"\xff"):
            self.assertEqual(
                self.client.post(route, raw, content_type="application/json").status_code, 400
            )
        self.assertEqual(
            self.client.post(route, "body", content_type="text/plain").status_code, 415
        )
        self.assertFalse(Telemetry.objects.exists())

    def test_unsynchronized_future_and_queued_old_clock_are_not_fresh(self):
        customer = self.user_client(self.customer)
        for seq, timestamp, freshness in (
            (1, None, "unknown"),
            (
                2,
                (timezone.now() + timedelta(hours=1)).isoformat().replace("+00:00", "Z"),
                "unknown",
            ),
            (3, (timezone.now() - timedelta(hours=1)).isoformat().replace("+00:00", "Z"), "stale"),
        ):
            self.assertEqual(
                self.send(self.payload(seq=seq, recorded_at=timestamp)).status_code, 200
            )
            detail = customer.get("/api/v1/meters/CW-0001/").data
            self.assertEqual(detail["connectivity"], "online")
            self.assertEqual(detail["freshness"], freshness)

    def test_physical_state_requires_fresh_feedback_not_a_command(self):
        customer = self.user_client(self.customer)
        for seq, observed, expected in (
            (1, None, "unknown"),
            (2, True, "enabled"),
            (3, False, "disabled"),
        ):
            self.send(self.payload(seq=seq, pump_commanded=True, pump_observed=observed))
            self.assertEqual(customer.get("/api/v1/meters/CW-0001/").data["supply_state"], expected)
        at = timezone.now() + timedelta(seconds=21)
        with patch("django.utils.timezone.now", return_value=at):
            detail = customer.get("/api/v1/meters/CW-0001/").data
            self.assertEqual(detail["connectivity"], "offline")
            self.assertEqual(detail["supply_state"], "unknown")

    def test_poll_updates_contact_without_fabricating_new_readings_or_work(self):
        response = self.client.get("/api/v1/device/commands/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["commands"], [])
        self.assertEqual(response.data["grants"], [])
        self.assertFalse(response.data["supply_authorized"])
        self.assertIsNotNone(Device.objects.get(pk="CW-0001").last_seen_at)
        self.assertFalse(Telemetry.objects.exists())

    def test_offline_status_is_immediate_and_maintenance_events_are_idempotent(self):
        self.send(self.payload())
        at = Device.objects.get(pk="CW-0001").last_seen_at + timedelta(seconds=20)
        with patch("django.utils.timezone.now", return_value=at):
            detail = self.user_client(self.customer).get("/api/v1/meters/CW-0001/").data
            self.assertEqual(detail["connectivity"], "offline")
            self.assertEqual(ConnectionEvent.objects.count(), 0)
            self.assertEqual(services.mark_offline_devices(), 1)
            self.assertEqual(services.mark_offline_devices(), 0)
            call_command("mark_offline_devices", stdout=StringIO())
            self.assertEqual(ConnectionEvent.objects.filter(kind="offline").count(), 1)
            self.assertEqual(self.client.get("/api/v1/device/commands/").status_code, 200)
            self.assertEqual(ConnectionEvent.objects.filter(kind="recovered").count(), 1)
            detail = self.user_client(self.customer).get("/api/v1/meters/CW-0001/").data
            self.assertEqual(detail["connectivity"], "online")
            self.assertTrue(detail["data_stale"])

    def test_recovery_records_missed_outage_even_without_maintenance(self):
        self.send(self.payload())
        with patch(
            "django.utils.timezone.now", return_value=timezone.now() + timedelta(seconds=21)
        ):
            self.client.get("/api/v1/device/commands/")
        self.assertEqual(ConnectionEvent.objects.count(), 2)

    def test_never_seen_and_retired_devices_do_not_generate_offline_alerts(self):
        self.assertEqual(services.mark_offline_devices(), 0)
        self.send(self.payload())
        lifecycle(self.admin, "CW-0001", "retire", "Removed device.")
        with patch(
            "django.utils.timezone.now", return_value=timezone.now() + timedelta(seconds=21)
        ):
            self.assertEqual(services.mark_offline_devices(), 0)

    def test_history_issues_and_connection_events_respect_role_and_owner(self):
        data = self.payload()
        self.send(data)
        self.send(data | {"total_ml": 1})
        owner = self.user_client(self.customer)
        self.assertEqual(owner.get("/api/v1/meters/CW-0001/telemetry/").data["count"], 1)
        self.assertEqual(
            self.user_client(self.other).get("/api/v1/meters/CW-0001/telemetry/").status_code, 404
        )
        self.assertEqual(
            self.user_client(self.technician).get("/api/v1/meters/CW-0001/telemetry/").status_code,
            403,
        )
        for path in ("telemetry-issues", "connection-events"):
            self.assertEqual(owner.get(f"/api/v1/meters/CW-0001/{path}/").status_code, 403)
            self.assertEqual(
                self.user_client(self.operator).get(f"/api/v1/meters/CW-0001/{path}/").status_code,
                200,
            )

    def test_telemetry_installation_scope_hides_preclaim_readings_from_customer(self):
        # The current fixture is assigned. A second provisioned device reports before assignment.
        from apps.devices.services import decide_claim

        second = self.provision("CW-0002", "SERIAL-2")
        self.client.credentials(HTTP_AUTHORIZATION="Device " + second["device_credential"])
        self.send(self.payload(device_id="CW-0002"))
        claim = self.service_claim(second)
        decide_claim(self.operator, claim.pk, "approve", "Verified installation.")
        owner = self.user_client(self.customer)
        self.assertIsNone(owner.get("/api/v1/meters/CW-0002/").data["telemetry"])
        self.assertEqual(owner.get("/api/v1/meters/CW-0002/telemetry/").data["count"], 0)
        self.send(self.payload(device_id="CW-0002", seq=2))
        self.assertIsNotNone(owner.get("/api/v1/meters/CW-0002/").data["telemetry"])
        self.assertEqual(owner.get("/api/v1/meters/CW-0002/telemetry/").data["count"], 1)

    def test_installed_telemetry_disables_legacy_manual_handover(self):
        lifecycle(self.admin, "CW-0001", "suspend", "Prepare handover.")
        with self.assertRaises(APIException) as error:
            lifecycle(self.admin, "CW-0001", "reassign", "Zero state asserted.", **PROOF)
        self.assertEqual(error.exception.status_code, 409)

    def test_database_counter_constraints(self):
        self.send(self.payload())
        for model in (Telemetry, TelemetrySnapshot):
            with self.assertRaises(IntegrityError), transaction.atomic():
                model.objects.update(total_ml=-1)

    def test_audit_failure_rolls_back_ingestion_and_contact(self):
        with patch(
            "apps.telemetry.services.TelemetrySnapshot.objects.update_or_create",
            side_effect=RuntimeError("write failed"),
        ):
            with self.assertRaises(RuntimeError):
                services.ingest(self.principal(), self.validated(self.payload()))
        self.assertFalse(Telemetry.objects.exists())
        self.assertIsNone(Device.objects.get(pk="CW-0001").last_seen_at)


@override_settings(DEBUG=True, PASSWORD_HASHERS=FAST_HASHERS)
class TelemetryConcurrencyTests(TelemetryFixtures, TransactionTestCase):
    def setUp(self):
        cache.clear()
        self.setup_device()

    def race(self, payloads):
        barrier = Barrier(2)
        principal = self.principal()

        def worker(data):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return services.ingest(principal, self.validated(data))
            except APIException as exc:
                return exc.status_code
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(worker, payload) for payload in payloads]
            return [future.result(timeout=30) for future in futures]

    def test_duplicate_concurrent_delivery_creates_one_event(self):
        data = self.payload(total_ml=100, total_pulses=45)
        result = self.race([data, copy.deepcopy(data)])
        self.assertEqual(sum(row["duplicate"] for row in result), 1)
        self.assertEqual(Telemetry.objects.count(), 1)

    def test_concurrent_new_and_old_readings_preserve_latest(self):
        result = self.race(
            [self.payload(seq=1), self.payload(seq=2, total_ml=100, total_pulses=45)]
        )
        self.assertTrue(all(isinstance(row, dict) for row in result))
        self.assertEqual(TelemetrySnapshot.objects.get().seq, 2)
        self.assertEqual(Telemetry.objects.count(), 2)

    def test_conflicting_concurrent_replay_accepts_one_payload(self):
        data = self.payload()
        result = self.race([data, data | {"total_ml": 100, "total_pulses": 45}])
        self.assertEqual(sum(isinstance(row, dict) for row in result), 1)
        self.assertIn(409, result)
        self.assertEqual(ReconciliationIssue.objects.count(), 1)
