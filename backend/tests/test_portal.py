import csv
import io
import json
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from apps.accounts.models import User
from apps.billing import services as billing
from apps.devices import services as devices
from apps.devices.models import Device
from apps.incidents import services as incidents
from apps.operations.models import Acknowledgement
from apps.portal.models import AuditEntry, Branch, DevicePolicy
from apps.portal.services import create_policy
from apps.portal.views import csv_cell
from django.db import IntegrityError, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from simulators.device import RetryableError, Simulator

from tests import test_operations as stage6
from tests.test_billing import SETTINGS, BillingFixtures
from tests.test_devices import PASSWORD
from tests.test_telemetry import TelemetryFixtures


@override_settings(**SETTINGS)
class PortalTests(BillingFixtures, TestCase):
    reading = stage6.OperationsTests.reading

    def setUp(self):
        stage6.OperationsTests.setUp(self)
        Branch.objects.create(code="east", name="East branch")
        self.east_operator = User.objects.create_user(
            "0781234506", PASSWORD, role="operator", is_phone_verified=True, branch_id="east"
        )
        self.east_tech = User.objects.create_user(
            "0781234507", PASSWORD, role="technician", is_phone_verified=True, branch_id="east"
        )
        self.east_device = devices.provision(
            self.admin,
            "CW-0002",
            "SERIAL-EAST",
            "ESP",
            "Provision an isolated second branch.",
            branch_id="east",
        )
        claim = self.service_claim(self.east_device, self.other)
        devices.decide_claim(
            self.admin, claim.pk, "approve", "Second branch installation was verified."
        )

    def as_user(self, user):
        return TelemetryFixtures.user_client(self, user)

    def get(self, route, user=None, **params):
        return self.as_user(user or self.operator).get("/api/v1/" + route + "/", params)

    def paid(self, east=False):
        payment = billing.create_payment(
            self.other if east else self.customer, "CW-0002" if east else "CW-0001", 500, uuid4()
        )[0]
        billing.process_callback(self.validated(self.event(payment)))
        return payment

    def report(self, east=False, description="A leaking connection requires utility review."):
        return incidents.submit_report(
            self.other if east else self.customer,
            "CW-0002" if east else "CW-0001",
            "leak",
            description,
            uuid4(),
        )[0].incident

    def test_fleet_metrics_match_scoped_underlying_data(self):
        self.paid()
        self.paid(True)
        self.report()
        self.report(True)
        local = self.get("portal/metrics").data
        remote = self.get("portal/metrics", self.east_operator).data
        all_data = self.get("portal/metrics", self.admin).data
        self.assertEqual(local["fleet"]["total"], 1)
        self.assertEqual(local["fleet"]["online"], 1)
        self.assertEqual(remote["fleet"]["unknown"], 1)
        self.assertEqual(all_data["fleet"]["total"], 2)
        self.assertEqual(local["finance"]["money_received_rwf"], 500)
        self.assertEqual(local["finance"]["pending_credit_ml"], 5000)
        self.assertEqual(all_data["finance"]["money_received_rwf"], 1000)
        self.assertEqual(local["incidents"]["active"], 1)

    def test_registry_search_map_details_and_branch_filter(self):
        self.assertEqual(self.get("portal/meters").data["count"], 1)
        self.assertEqual(self.get("portal/map").data["count"], 1)
        self.assertEqual(self.get("portal/meters", self.admin, branch_id="east").data["count"], 1)
        self.assertEqual(self.get("portal/meters", search="SERIAL-EAST").data["count"], 0)
        self.assertEqual(self.get("portal/meters", search=self.customer.phone).data["count"], 1)
        self.assertEqual(self.get("portal/meters/CW-0002").status_code, 404)
        self.assertEqual(self.get("portal/meters", branch_id="east").status_code, 404)
        self.assertEqual(self.get("portal/metrics", meter_id="CW-0001").data["fleet"]["total"], 1)

    def test_legacy_device_map_claim_and_history_routes_are_branch_scoped(self):
        for route in ["meters", "fleet/map", "claims", "installations"]:
            self.assertEqual(self.get(route).data["count"], 1, route)
        for route in [
            "meters/CW-0002",
            "meters/CW-0002/control",
            "meters/CW-0002/reconciliation",
            "meters/CW-0002/telemetry",
            "meters/CW-0002/connection-events",
        ]:
            self.assertEqual(self.get(route).status_code, 404, route)

    def test_cross_branch_lifecycle_commands_claim_approval_and_assignment_fail(self):
        response = self.as_user(self.operator).post(
            "/api/v1/devices/CW-0002/lifecycle/",
            {"action": "suspend", "reason": "Cross branch operation must be rejected."},
            format="json",
        )
        self.assertEqual(response.status_code, 404)
        response = self.as_user(self.operator).post(
            "/api/v1/meters/CW-0002/control/",
            {
                "action": "disable",
                "reason": "Cross branch operation must be rejected.",
                "idempotency_key": str(uuid4()),
            },
            format="json",
        )
        self.assertEqual(response.status_code, 404)
        incident = self.report()
        incidents.act(
            self.operator, incident.pk, "triage", "Utility triaged the customer report.", uuid4()
        )
        response = self.as_user(self.operator).post(
            f"/api/v1/incidents/{incident.pk}/actions/",
            {
                "action": "assign",
                "reason": "Technician must be within operator branch.",
                "idempotency_key": str(uuid4()),
                "technician_id": str(self.east_tech.pk),
            },
            format="json",
        )
        self.assertEqual(response.status_code, 403)

    def test_financial_history_audit_and_exceptions_do_not_leak_other_branch(self):
        self.paid()
        self.paid(True)
        for route in ["payments", "billing/ledger"]:
            self.assertEqual(self.get(route).data["count"], 1)
            self.assertEqual(self.get(route, self.admin).data["count"], 2)
        values = self.get("portal/audit").data["results"]
        self.assertTrue(values)
        self.assertTrue(all(row["branch"] == "prototype" for row in values))
        self.assertEqual(self.get("portal/audit", branch_id="east").status_code, 404)
        self.assertEqual(self.get("portal/grants", status="issued").data["count"], 1)
        self.assertEqual(
            self.get("portal/grants", status="issued").data["results"][0]["meter_id"], "CW-0001"
        )

    def test_technician_queue_and_export_follow_assignment_not_home_branch(self):
        own = self.report()
        other = self.report(True)
        incidents.act(
            self.operator, own.pk, "triage", "Local issue was triaged for assignment.", uuid4()
        )
        incidents.act(
            self.admin,
            own.pk,
            "assign",
            "Administrator assigns cross branch specialist.",
            uuid4(),
            technician_id=self.east_tech.pk,
        )
        queue = self.get("portal/incidents", self.east_tech)
        self.assertEqual(queue.data["count"], 1)
        self.assertEqual(queue.data["results"][0]["id"], str(own.pk))
        response = self.get("portal/exports/incidents", self.east_tech)
        self.assertEqual(response.status_code, 200)
        self.assertIn(str(own.pk), response.content.decode())
        self.assertNotIn(str(other.pk), response.content.decode())
        self.assertEqual(self.get("portal/exports/payments", self.east_tech).status_code, 403)

    def test_csv_formula_injection_and_scope(self):
        self.report(description='=HYPERLINK("https://example.invalid","click")')
        remote = self.report(True)
        response = self.get("portal/exports/incidents")
        self.assertEqual(response.status_code, 200)
        rows = list(csv.reader(io.StringIO(response.content.decode())))
        self.assertTrue(rows[1][-1].startswith("'="))
        self.assertNotIn(str(remote.pk), response.content.decode())
        self.assertEqual(response["X-Export-Row-Count"], "1")
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertTrue(
            AuditEntry.objects.filter(action="report.exported", actor_id=self.operator.pk).exists()
        )
        for value in [" +SUM(1,2)", "\t@SUM(1,2)", "\ufeff=1+1", "-cmd|evil", "line\nbreak"]:
            self.assertTrue(csv_cell(value).startswith("'"))

    def test_report_dates_unknown_filters_and_export_limits(self):
        start = timezone.now() - timedelta(days=32)
        self.assertEqual(self.get("portal/audit", created_from=start.isoformat()).status_code, 400)
        self.assertEqual(self.get("portal/meters", unsupported="x").status_code, 400)
        self.assertEqual(
            self.get("portal/audit", created_to="0001-01-01T00:00:00Z").status_code, 400
        )
        self.assertEqual(self.get("portal/exports/payments", search="ignored").status_code, 400)
        self.assertEqual(self.get("portal/exports/unknown").status_code, 400)
        with patch("apps.portal.views.list", return_value=[("x",)] * 5001, create=True):
            self.assertEqual(self.get("portal/exports/registry").status_code, 400)

    def test_portal_roles_and_customer_ownership_remain_separate(self):
        for user in [self.customer, self.technician]:
            for route in [
                "portal/metrics",
                "portal/meters",
                "portal/map",
                "portal/audit",
                "portal/branches",
                "portal/payment-exceptions",
            ]:
                self.assertEqual(self.get(route, user).status_code, 403, route)
        self.assertEqual(APIClient().get("/api/v1/portal/metrics/").status_code, 401)
        self.assertEqual(self.get("meters", self.other).data["results"][0]["meter_id"], "CW-0002")

    def test_branch_and_staff_changes_are_admin_only_revoke_old_sessions_and_audit(self):
        body = {
            "code": "north",
            "name": "North branch",
            "reason": "Prototype branch has an explicit utility boundary.",
        }
        self.assertEqual(
            self.as_user(self.operator)
            .post("/api/v1/portal/branches/", body, format="json")
            .status_code,
            403,
        )
        self.assertEqual(
            self.as_user(self.admin)
            .post("/api/v1/portal/branches/", body, format="json")
            .status_code,
            201,
        )
        old = self.as_user(self.operator)
        response = self.as_user(self.admin).patch(
            f"/api/v1/portal/staff/{self.operator.pk}/",
            {"branch_id": "east", "reason": "Operator has moved to the east branch."},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(old.get("/api/v1/portal/meters/").status_code, 401)
        self.operator.refresh_from_db()
        self.assertEqual(self.get("portal/meters").data["results"][0]["meter_id"], "CW-0002")
        self.assertTrue(
            AuditEntry.objects.filter(
                resource_type="accounts_user",
                resource_id=str(self.operator.pk),
                actor_id=self.admin.pk,
                reason__contains="moved",
            ).exists()
        )

    def test_audit_is_transactional_append_only_and_excludes_secrets(self):
        self.paid()
        rows = list(AuditEntry.objects.values())
        dumped = json.dumps(rows, default=str)
        for secret in [
            PASSWORD,
            self.provisioned["device_credential"],
            self.provisioned["claim_code"],
            self.customer.phone,
        ]:
            self.assertNotIn(secret, dumped)
        self.assertTrue(
            AuditEntry.objects.filter(
                action="device.claim_approved", actor_id=self.operator.pk
            ).exists()
        )
        exported = self.get("portal/exports/audit", search="device.claim_approved")
        self.assertEqual(exported.status_code, 200)
        self.assertIn("device.claim_approved", exported.content.decode())
        self.assertNotIn("billing_payment", exported.content.decode())
        before = AuditEntry.objects.count()
        with transaction.atomic():
            devices.lifecycle(
                self.operator,
                "CW-0001",
                "suspend",
                "A rolled back operation should leave no audit.",
            )
            transaction.set_rollback(True)
        self.assertEqual(AuditEntry.objects.count(), before)
        with self.assertRaises(IntegrityError), transaction.atomic():
            AuditEntry.objects.update(reason="Changed audit")
        with self.assertRaises(IntegrityError), transaction.atomic():
            AuditEntry.objects.all().delete()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Device.objects.filter(pk="CW-0001").update(branch_id="east")

    def test_tariff_versions_and_historical_quotes_are_preserved(self):
        payment = self.paid()
        billing.create_tariff(self.admin, 200, "A new version must not rewrite earlier payments.")
        payment.refresh_from_db()
        self.assertEqual(payment.volume_ml, 5000)
        self.assertEqual(payment.tariff_id, self.tariff.pk)
        self.assertTrue(
            AuditEntry.objects.filter(
                action="config.tariff_created", actor_id=self.admin.pk
            ).exists()
        )

    def test_policy_stays_pending_until_device_ack_and_survives_lost_response(self):
        policy = create_policy(
            self.admin,
            "CW-0001",
            "Calibrated configuration for the prototype.",
            pulses_per_liter=500,
        )
        work = self.transport.poll()
        self.assertEqual(work["configurations"][0]["config_id"], str(policy.pk))
        self.assertEqual(self.transport.poll()["configurations"], work["configurations"])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "meter.json"
            sim = Simulator(path, "CW-0001")
            sim.state["safety_locked"] = True
            sim.process_work(work)
            policy.refresh_from_db()
            self.assertEqual(policy.state, "pending")
            self.transport.lose_ack = True
            with self.assertRaises(RetryableError):
                sim.flush_acks(self.transport)
            sim = Simulator(path, "CW-0001")
            self.assertEqual(sim.state["device_settings"]["pulses_per_liter"], 500)
            self.assertTrue(sim.state["safety_locked"])
            sim.flush_acks(self.transport)
            policy.refresh_from_db()
            self.assertEqual(policy.state, "applied")
            self.assertEqual(Acknowledgement.objects.filter(kind="config").count(), 1)
            self.assertEqual(self.transport.poll()["configurations"], [])

    def test_policy_future_supersession_dispatch_and_immutability(self):
        first = create_policy(
            self.admin,
            "CW-0001",
            "Initial future configuration remains undelivered.",
            effective_from=timezone.now() + timedelta(days=1),
        )
        self.assertEqual(self.transport.poll()["configurations"], [])
        second = create_policy(
            self.admin, "CW-0001", "A replacement version supersedes unsent policy."
        )
        first.refresh_from_db()
        self.assertEqual(first.state, "superseded")
        self.transport.poll()
        from apps.billing.services import BillingConflict

        with self.assertRaises(BillingConflict):
            create_policy(
                self.admin, "CW-0001", "Dispatched work cannot be overwritten before ack."
            )
        with self.assertRaises(IntegrityError), transaction.atomic():
            DevicePolicy.objects.filter(pk=second.pk).update(payload={})

    def test_policy_reject_mismatch_undelivered_and_binding_validation(self):
        policy = create_policy(
            self.admin, "CW-0001", "Device configuration requires exact acknowledgement."
        )
        body = {
            "device_id": "CW-0001",
            "ack_id": str(uuid4()),
            "kind": "config",
            "target_id": str(policy.pk),
            "attempt": 1,
            "result": "applied",
            "reason": "",
            "config_sequence": policy.sequence,
            "config_hash": policy.payload_hash,
            "last_applied_grant_seq": 0,
            "total_ml": 0,
            "credit_ml": 0,
            "pump_commanded": False,
            "safety_locked": False,
        }
        self.assertEqual(
            self.client.post("/api/v1/device/ack/", body, format="json").status_code, 409
        )
        self.transport.poll()
        body.update(
            ack_id=str(uuid4()),
            result="rejected",
            reason="Device rejected unsupported calibration.",
        )
        response = self.client.post("/api/v1/device/ack/", body, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        policy.refresh_from_db()
        self.assertEqual(policy.state, "rejected")
        policy2 = create_policy(
            self.admin, "CW-0001", "Pending policy is invalid after retiring the device."
        )
        devices.lifecycle(
            self.admin, "CW-0001", "retire", "Device was removed before configuration delivery."
        )
        policy2.refresh_from_db()
        self.assertEqual(policy2.state, "superseded")

    def test_policy_http_permissions_and_bounds(self):
        route = "/api/v1/portal/meters/CW-0001/configuration/"
        body = {"reason": "Administrator publishes explicit device configuration."}
        self.assertEqual(
            self.as_user(self.operator).post(route, body, format="json").status_code, 403
        )
        self.assertEqual(
            self.as_user(self.admin)
            .post(route, {**body, "pulses_per_liter": 0}, format="json")
            .status_code,
            400,
        )
        self.assertEqual(self.as_user(self.admin).post(route, body, format="json").status_code, 201)

    def test_simulator_configured_pulses_and_no_flow_protection(self):
        with tempfile.TemporaryDirectory() as directory:
            sim = Simulator(Path(directory) / "meter.json", "CW-0001", initial_credit_ml=10000)
            sim.state["device_settings"] = {
                "pulses_per_liter": 500,
                "no_flow_timeout_seconds": 2,
                "coast_down_seconds": 1,
            }
            reading = sim.record(1000)
            self.assertEqual(reading["total_pulses"], 500)
            sim.record(0, interval=2, observed=True)
            self.assertTrue(sim.state["safety_locked"])
            self.assertEqual(sim.state["fault"], "no_flow")

    def test_pending_foreign_claim_cannot_be_approved_by_operator(self):
        device = devices.provision(
            self.admin,
            "CW-0003",
            "SERIAL-THIRD",
            "ESP",
            "Provision another branch device for approval testing.",
            branch_id="east",
        )
        claim = self.service_claim(device, self.other)
        response = self.as_user(self.operator).post(
            f"/api/v1/claims/{claim.pk}/decision/",
            {"decision": "approve", "reason": "Cross branch claim review must be denied."},
            format="json",
        )
        self.assertEqual(response.status_code, 404)
        claim.refresh_from_db()
        self.assertEqual(claim.status, "pending")

    def test_legacy_callback_anomaly_and_held_payment_queues_are_scoped(self):
        payment = billing.create_payment(self.other, "CW-0002", 500, uuid4())[0]
        devices.lifecycle(
            self.admin, "CW-0002", "suspend", "The meter is held pending utility inspection."
        )
        billing.process_callback(self.validated(self.event(payment)))
        billing.process_callback(self.validated(self.event(payment, amount_rwf=501)))
        for route in ["billing/exceptions", "portal/payment-exceptions", "billing/anomalies"]:
            self.assertEqual(self.get(route).data["count"], 0, route)
            self.assertEqual(self.get(route, self.east_operator).data["count"], 1, route)
        self.assertEqual(
            self.get("portal/metrics", self.east_operator).data["finance"]["money_received_rwf"],
            500,
        )

    def test_config_hash_conflict_does_not_mark_configuration_applied(self):
        policy = create_policy(
            self.admin, "CW-0001", "Publish configuration with verifiable payload hash."
        )
        self.transport.poll()
        body = {
            "device_id": "CW-0001",
            "ack_id": str(uuid4()),
            "kind": "config",
            "target_id": str(policy.pk),
            "attempt": 1,
            "result": "applied",
            "config_sequence": policy.sequence,
            "config_hash": "0" * 64,
            "last_applied_grant_seq": 0,
            "total_ml": 0,
            "credit_ml": 0,
            "pump_commanded": False,
            "safety_locked": False,
        }
        self.assertEqual(
            self.client.post("/api/v1/device/ack/", body, format="json").status_code, 409
        )
        policy.refresh_from_db()
        self.assertEqual(policy.state, "pending")

    def test_dispatched_policy_prevents_handover_with_unconfirmed_hardware_settings(self):
        from apps.billing.services import BillingConflict

        from tests.test_devices import PROOF

        create_policy(
            self.admin, "CW-0001", "Dispatched configuration must settle before handover."
        )
        self.transport.poll()
        devices.lifecycle(
            self.admin, "CW-0001", "suspend", "Prepare supervised zero-credit handover."
        )
        with self.assertRaises(BillingConflict):
            devices.lifecycle(
                self.admin,
                "CW-0001",
                "reassign",
                "Supervised handover cannot strand a pending ack.",
                **PROOF,
            )

    def test_stale_operator_object_cannot_mutate_previous_branch(self):
        from apps.accounts.services import update_account
        from rest_framework.exceptions import NotFound

        old = self.operator
        update_account(old.pk, {"branch_id": "east"})
        with self.assertRaises(NotFound):
            devices.lifecycle(
                old, "CW-0001", "suspend", "A stale actor must not bypass the current branch."
            )

    def test_payment_csv_uses_effective_expired_state(self):
        payment = self.payment()
        with patch(
            "django.utils.timezone.now", return_value=payment.expires_at + timedelta(seconds=1)
        ):
            response = self.get("portal/exports/payments")
        self.assertEqual(response.status_code, 200)
        rows = list(csv.reader(io.StringIO(response.content.decode())))
        self.assertEqual(rows[1][4:], ["expired", "none"])


@override_settings(**SETTINGS)
class PolicyConcurrencyTests(BillingFixtures, TransactionTestCase):
    setUp = stage6.OperationsConcurrencyTests.setUp
    race = stage6.OperationsConcurrencyTests.race

    def test_competing_publications_preserve_versions_and_one_pending_policy(self):
        results = self.race(
            lambda: create_policy(
                self.admin, "CW-0001", "Concurrent explicit configuration publication."
            )
        )
        self.assertEqual(sorted(row.sequence for row in results), [1, 2])
        self.assertEqual(DevicePolicy.objects.filter(state="pending").count(), 1)
        self.assertEqual(DevicePolicy.objects.get(sequence=1).state, "superseded")
        self.assertEqual(DevicePolicy.objects.filter(state="pending").get().sequence, 2)
