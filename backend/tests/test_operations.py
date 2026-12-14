import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from apps.billing import services as billing
from apps.billing.models import CreditGrant, LedgerEntry
from apps.devices.models import Device
from apps.devices.services import lifecycle
from apps.operations import services
from apps.operations.accounting import snapshot_verified
from apps.operations.models import Acknowledgement, ReconciliationCase, SupplyCommand, UtilityHold
from apps.operations.serializers import AckSerializer
from apps.telemetry.authentication import DevicePrincipal
from apps.telemetry.models import TelemetrySnapshot
from apps.telemetry.serializers import TelemetryInputSerializer
from apps.telemetry.services import ingest
from django.core.cache import cache
from django.db import IntegrityError, close_old_connections, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied
from rest_framework.test import APIClient
from simulators.device import RetryableError, Simulator

from tests.test_billing import SETTINGS, BillingFixtures
from tests.test_devices import PROOF
from tests.test_telemetry import TelemetryFixtures


class Transport:
    def __init__(self, client):
        self.client = client
        self.lose_ack = False

    def send(self, body):
        response = self.client.post("/api/v1/device/telemetry/", body, format="json")
        assert response.status_code == 200, response.data
        return response.json()

    def poll(self):
        response = self.client.get("/api/v1/device/commands/")
        assert response.status_code == 200, response.data
        return response.json()

    def ack(self, body):
        response = self.client.post("/api/v1/device/ack/", body, format="json")
        assert response.status_code == 200, response.data
        if self.lose_ack:
            self.lose_ack = False
            raise RetryableError()
        return response.json()


@override_settings(**SETTINGS)
class OperationsTests(BillingFixtures, TestCase):
    def setUp(self):
        cache.clear()
        self.setup_billing()
        self.boot_id = str(uuid4())
        self.client = APIClient()
        self.client.credentials(
            HTTP_AUTHORIZATION="Device " + self.provisioned["device_credential"]
        )
        self.transport = Transport(self.client)
        self.transport.send(self.reading())

    def reading(self, **changes):
        return TelemetryFixtures.payload(self, **changes)

    def paid(self):
        payment = self.payment()
        result = billing.process_callback(self.validated(self.event(payment)))
        self.assertEqual(result["status"], 200)
        return CreditGrant.objects.get(payment=payment)

    def ack_body(self, grant, **changes):
        return {
            "device_id": "CW-0001",
            "ack_id": str(uuid4()),
            "kind": "grant",
            "target_id": str(grant.pk),
            "attempt": grant.delivery_attempt,
            "result": "applied",
            "grant_sequence": grant.sequence,
            "last_applied_grant_seq": grant.sequence,
            "total_ml": 0,
            "credit_ml": grant.amount_ml,
            "credit_after_apply_ml": grant.amount_ml,
            "pump_commanded": True,
            "safety_locked": False,
            **changes,
        }

    def ack(self, body):
        return self.client.post("/api/v1/device/ack/", body, format="json")

    def command(self, action="disable", **extra):
        return services.create_command(
            self.admin, "CW-0001", action, "Supervised test", uuid4(), **extra
        )[0]

    def command_ack(self, command, **changes):
        return {
            "device_id": "CW-0001",
            "ack_id": str(uuid4()),
            "kind": "command",
            "target_id": str(command.pk),
            "command_sequence": command.sequence,
            "attempt": 1,
            "result": "applied",
            "last_applied_grant_seq": 0,
            "total_ml": 0,
            "credit_ml": 0,
            "pump_commanded": False,
            "safety_locked": False,
            **changes,
        }

    def test_grants_repeat_with_stable_identity_until_ack(self):
        grant = self.paid()
        first = self.transport.poll()["grants"]
        self.assertEqual(first, self.transport.poll()["grants"])
        self.assertEqual(str(grant.pk), first[0]["grant_id"])
        self.assertEqual(self.ack(self.ack_body(grant)).status_code, 200)
        self.assertEqual(self.transport.poll()["grants"], [])
        grant.refresh_from_db()
        self.assertEqual(grant.state, "applied")

    def test_duplicate_ack_is_immutable_and_does_not_double_credit(self):
        grant = self.paid()
        self.transport.poll()
        body = self.ack_body(grant)
        self.assertEqual(self.ack(body).status_code, 200)
        self.assertTrue(self.ack(body).data["duplicate"])
        alternate = {**body, "ack_id": str(uuid4())}
        self.assertTrue(self.ack(alternate).data["duplicate"])
        self.assertEqual(Acknowledgement.objects.count(), 1)
        self.assertEqual(LedgerEntry.objects.count(), 1)

    def test_conflicting_ack_opens_durable_case(self):
        grant = self.paid()
        self.transport.poll()
        body = self.ack_body(grant)
        self.ack(body)
        self.assertEqual(self.ack({**body, "credit_ml": 9000}).status_code, 409)
        self.assertTrue(ReconciliationCase.objects.filter(code="ack_conflict").exists())

    def test_undelivered_ack_is_rejected(self):
        grant = self.paid()
        self.assertEqual(self.ack(self.ack_body(grant)).status_code, 409)
        grant.refresh_from_db()
        self.assertEqual(grant.state, "issued")

    def test_wrong_balance_is_rejected_without_rewriting_device(self):
        grant = self.paid()
        self.transport.poll()
        self.assertEqual(self.ack(self.ack_body(grant, credit_ml=9999)).status_code, 409)
        self.assertEqual(TelemetrySnapshot.objects.get().credit_ml, 0)

    def test_grants_must_be_acknowledged_in_order(self):
        self.paid()
        second = self.paid()
        self.transport.poll()
        self.assertEqual(
            self.ack(
                self.ack_body(second, credit_ml=10000, credit_after_apply_ml=10000)
            ).status_code,
            409,
        )

    def test_known_unacknowledged_sequence_is_redelivered(self):
        grant = self.paid()
        self.transport.poll()
        self.transport.send(self.reading(seq=2, credit_ml=5000, last_applied_grant_seq=1))
        self.assertEqual(self.transport.poll()["grants"][0]["grant_id"], str(grant.pk))
        self.assertFalse(ReconciliationCase.objects.exists())

    def test_unknown_sequence_blocks_delivery(self):
        self.paid()
        self.transport.send(self.reading(seq=2, credit_ml=5000, last_applied_grant_seq=99))
        self.assertEqual(self.transport.poll()["grants"], [])
        self.assertTrue(ReconciliationCase.objects.filter(code="unknown_grant_sequence").exists())

    def test_disable_is_pending_until_ack_and_has_active_hold(self):
        command = self.command()
        self.assertIsNone(command.hold.confirmed_at)
        self.assertTrue(command.hold.active)
        self.assertEqual(self.transport.poll()["commands"][0]["command_id"], str(command.pk))
        body = self.command_ack(command)
        self.assertEqual(self.ack(body).status_code, 200)
        self.assertTrue(self.ack(body).data["duplicate"])
        command.refresh_from_db()
        self.assertEqual(command.state, "applied")
        self.assertIsNotNone(command.hold.confirmed_at)

    def test_expiry_never_removes_the_hold(self):
        command = self.command()
        self.transport.poll()
        SupplyCommand.objects.filter(pk=command.pk).update(
            expires_at=timezone.now() - timedelta(seconds=1),
            issued_at=timezone.now() - timedelta(seconds=100),
        )
        self.assertEqual(self.transport.poll()["commands"], [])
        self.assertEqual(self.ack(self.command_ack(command)).status_code, 409)
        self.assertTrue(UtilityHold.objects.get().active)

    def test_clear_hold_requires_matching_ack(self):
        disabled = self.command()
        self.transport.poll()
        self.ack(self.command_ack(disabled))
        clear = self.command("clear_hold", hold_id=disabled.hold_id)
        self.assertTrue(UtilityHold.objects.get().active)
        self.transport.poll()
        self.assertEqual(self.ack(self.command_ack(clear)).status_code, 200)
        self.assertFalse(UtilityHold.objects.get().active)

    def test_command_idempotency_and_roles(self):
        key = uuid4()
        args = (self.admin, "CW-0001", "disable", "Test", key)
        first, _ = services.create_command(*args)
        second, created = services.create_command(*args)
        self.assertFalse(created)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(UtilityHold.objects.count(), 1)
        with self.assertRaises(PermissionDenied):
            services.create_command(self.customer, "CW-0001", "disable", "Test", uuid4())

    def test_ack_device_identity_is_enforced(self):
        grant = self.paid()
        self.transport.poll()
        self.assertEqual(self.ack(self.ack_body(grant, device_id="CW-9999")).status_code, 403)

    def test_rejected_grant_is_not_automatically_reissued(self):
        grant = self.paid()
        self.transport.poll()
        body = self.ack_body(
            grant,
            result="rejected",
            reason="Storage unavailable",
            credit_ml=0,
            last_applied_grant_seq=0,
        )
        self.assertEqual(self.ack(body).status_code, 200)
        self.assertEqual(self.transport.poll()["grants"], [])
        services.reconcile(
            self.admin,
            "CW-0001",
            "retry_grant",
            str(grant.pk),
            "Storage checked",
            "Inspection report",
            uuid4(),
        )
        work = self.transport.poll()["grants"][0]
        self.assertEqual(work["attempt"], 2)
        self.assertEqual(work["grant_id"], str(grant.pk))

    def test_fresh_verified_zero_handover_preserves_counters(self):
        lifecycle(self.admin, "CW-0001", "suspend", "Preparing handover")
        result = lifecycle(
            self.admin,
            "CW-0001",
            "reassign",
            "Verified handover",
            **PROOF,
        )
        self.assertEqual(result["activation"], "provisioned")
        self.assertNotEqual(result["device_credential"], self.provisioned["device_credential"])
        self.assertEqual(self.client.get("/api/v1/device/commands/").status_code, 401)

    def test_simulator_lost_ack_reboot_offline_cutoff_and_recovery(self):
        self.paid()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "meter.json"
            sim = Simulator(path, "CW-0001")
            sim.state["boot_counter"] = 2
            sim.process_work(self.transport.poll())
            self.transport.lose_ack = True
            with self.assertRaises(RetryableError):
                sim.flush_acks(self.transport)
            self.assertEqual(sim.state["credit_ml"], 5000)
            sim = Simulator(path, "CW-0001")
            sim.flush_acks(self.transport)
            self.assertEqual(Acknowledgement.objects.count(), 1)
            sim.record(2000)
            self.assertEqual(sim.state["credit_ml"], 3000)
            sim = Simulator(path, "CW-0001")
            sim.record(9000)
            self.assertEqual(sim.state["credit_ml"], 0)
            self.assertFalse(sim.eligible())
            sim.sync(self.transport)
            self.assertTrue(
                snapshot_verified(Device.objects.get(), TelemetrySnapshot.objects.get())
            )
            self.paid()
            sim.sync(self.transport)
            self.assertEqual(sim.state["credit_ml"], 5000)
            sim.record(1000)
            sim.sync(self.transport)
            self.assertEqual(sim.state["credit_ml"], 4000)

    def test_simulator_payment_does_not_clear_safety_or_utility_hold(self):
        self.paid()
        self.command()
        with tempfile.TemporaryDirectory() as folder:
            sim = Simulator(Path(folder) / "meter.json", "CW-0001")
            sim.state["boot_counter"] = 2
            sim.state["safety_locked"] = True
            sim.process_work(self.transport.poll())
            sim.flush_acks(self.transport)
            sim.record(5000)
            self.assertEqual(sim.state["credit_ml"], 5000)
            self.assertFalse(sim.eligible())
            hold = UtilityHold.objects.get()
            self.command("clear_hold", hold_id=hold.pk)
            sim.process_work(self.transport.poll())
            sim.flush_acks(self.transport)
            self.assertTrue(sim.state["safety_locked"])
            self.assertFalse(sim.eligible())

    def test_applied_snapshot_reports_verified_authority_separately_from_feedback(self):
        grant = self.paid()
        self.transport.poll()
        self.ack(self.ack_body(grant))
        self.transport.send(
            self.reading(seq=2, credit_ml=4000, total_ml=1000, last_applied_grant_seq=1)
        )
        self.assertTrue(self.transport.poll()["supply_authorized"])
        self.assertIsNone(TelemetrySnapshot.objects.get().pump_observed)

    def test_residual_does_not_charge_paid_credit(self):
        grant = self.paid()
        self.transport.poll()
        self.ack(self.ack_body(grant))
        self.transport.send(
            self.reading(
                seq=2, credit_ml=4000, total_ml=1010, residual_ml=10, last_applied_grant_seq=1
            )
        )
        self.assertTrue(snapshot_verified(Device.objects.get(), TelemetrySnapshot.objects.get()))

    def test_held_capture_release_preserves_receipt_and_is_idempotent(self):
        payment = self.payment()
        lifecycle(self.admin, "CW-0001", "suspend", "Before capture")
        billing.process_callback(self.validated(self.event(payment)))
        lifecycle(self.admin, "CW-0001", "reactivate", "Eligible again")
        key = uuid4()
        args = (
            self.admin,
            "CW-0001",
            "release_payment",
            str(payment.pk),
            "Capture verified",
            "Provider and installation checked",
            key,
        )
        outcome = services.reconcile(*args)
        self.assertEqual(services.reconcile(*args), outcome)
        self.assertEqual(CreditGrant.objects.count(), 1)
        entries = LedgerEntry.objects.filter(payment=payment)
        self.assertEqual(entries.count(), 2)
        self.assertEqual(sum(row.amount_rwf for row in entries), 500)
        self.assertEqual(entries.get(kind="payment_received").disposition, "held")
        self.assertEqual(entries.get(kind="credit_released").amount_rwf, 0)

    def test_late_expired_capture_requires_explicit_release(self):
        payment = self.payment()
        with patch(
            "apps.billing.services.timezone.now",
            return_value=payment.expires_at + timedelta(seconds=1),
        ):
            self.assertEqual(
                billing.process_callback(self.validated(self.event(payment)))["status"], 409
            )
        self.assertEqual(CreditGrant.objects.count(), 0)
        services.reconcile(
            self.admin,
            "CW-0001",
            "release_payment",
            str(payment.pk),
            "Verified late capture",
            "Provider confirmed receipt",
            uuid4(),
        )
        payment.refresh_from_db()
        self.assertEqual(payment.status, "expired")
        self.assertEqual(payment.fulfillment, "issued")
        self.assertTrue(billing.process_callback(self.validated(self.event(payment)))["duplicate"])
        self.assertEqual(CreditGrant.objects.count(), 1)

    def test_review_requires_current_verified_reading_and_audits_resolution(self):
        grant = self.paid()
        self.transport.poll()
        body = self.ack_body(grant)
        self.ack(body)
        self.ack({**body, "credit_ml": 7000})
        case = ReconciliationCase.objects.get(code="ack_conflict")
        args = (
            self.admin,
            "CW-0001",
            "review_case",
            str(case.pk),
            "Duplicate inspected",
            "Device receipt matched",
            uuid4(),
        )
        from apps.billing.services import BillingConflict

        with self.assertRaises(BillingConflict):
            services.reconcile(*args)
        self.transport.send(self.reading(seq=2, credit_ml=5000, last_applied_grant_seq=1))
        self.assertTrue(services.reconcile(*args)["resolved"])
        self.assertTrue(self.transport.poll()["supply_authorized"])

    def test_ack_receipts_cannot_be_changed_in_database(self):
        grant = self.paid()
        self.transport.poll()
        self.ack(self.ack_body(grant))
        with self.assertRaises(IntegrityError), transaction.atomic():
            Acknowledgement.objects.update(result="rejected")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Acknowledgement.objects.all().delete()

    def test_customer_cannot_control_or_read_reconciliation(self):
        client = TelemetryFixtures.user_client(self, self.customer)
        self.assertEqual(client.get("/api/v1/meters/CW-0001/control/").status_code, 403)
        self.assertEqual(client.get("/api/v1/meters/CW-0001/reconciliation/").status_code, 403)

    def test_old_telemetry_cannot_replace_new_acknowledgement_balance(self):
        first = self.paid()
        self.transport.poll()
        self.ack(self.ack_body(first))
        self.transport.send(
            self.reading(seq=3, total_ml=2000, credit_ml=3000, last_applied_grant_seq=1)
        )
        second = self.paid()
        self.transport.poll()
        self.assertEqual(
            self.ack(
                self.ack_body(second, total_ml=2000, credit_ml=8000, credit_after_apply_ml=8000)
            ).status_code,
            200,
        )
        self.transport.send(
            self.reading(seq=2, total_ml=1000, credit_ml=4000, last_applied_grant_seq=1)
        )
        from apps.operations.models import CreditAccount

        self.assertEqual(CreditAccount.objects.get().observed_credit_ml, 8000)
        self.assertEqual(TelemetrySnapshot.objects.get().seq, 3)

    def test_delayed_reading_stays_with_previous_installation_after_handover(self):
        from apps.devices.services import decide_claim

        self.transport.send(self.reading(seq=3))
        lifecycle(self.admin, "CW-0001", "suspend", "Handover")
        result = lifecycle(self.admin, "CW-0001", "reassign", "Verified empty handover", **PROOF)
        claim = self.service_claim(result, self.other)
        decide_claim(self.operator, claim.pk, "approve", "New installation verified")
        self.client.credentials(HTTP_AUTHORIZATION="Device " + result["device_credential"])
        self.transport.send(self.reading(seq=2))
        from apps.telemetry.models import Telemetry

        self.assertEqual(Telemetry.objects.get(seq=2).installation_id, self.installation.pk)
        new_owner = TelemetryFixtures.user_client(self, self.other)
        self.assertEqual(new_owner.get("/api/v1/meters/CW-0001/telemetry/").data["count"], 0)
        self.transport.send(self.reading(seq=4))
        self.assertEqual(new_owner.get("/api/v1/meters/CW-0001/telemetry/").data["count"], 1)

    def test_simulator_refuses_expired_commands_after_round_trip_delay(self):
        command = self.command()
        work = self.transport.poll()
        work["_round_trip_seconds"] = 3600
        with tempfile.TemporaryDirectory() as folder:
            sim = Simulator(Path(folder) / "meter.json", "CW-0001")
            sim.process_work(work)
            self.assertEqual(sim.state["pending_acks"][0]["result"], "rejected")
            sim.flush_acks(self.transport)
        command.refresh_from_db()
        self.assertEqual(command.state, "rejected")
        self.assertTrue(command.hold.active)


@override_settings(**SETTINGS)
class OperationsConcurrencyTests(BillingFixtures, TransactionTestCase):
    def setUp(self):
        cache.clear()
        self.setup_billing()
        self.boot_id = str(uuid4())
        self.principal = DevicePrincipal(
            "CW-0001", Device.objects.get(pk="CW-0001").credential_hash
        )
        reading = TelemetryInputSerializer(data=TelemetryFixtures.payload(self))
        reading.is_valid(raise_exception=True)
        ingest(self.principal, reading.validated_data)

    def race(self, callback):
        barrier = Barrier(2)

        def worker():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return callback()
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(worker) for _ in range(2)]
            return [future.result(timeout=20) for future in futures]

    def test_concurrent_ack_retries_commit_once(self):
        payment = self.payment()
        billing.process_callback(self.validated(self.event(payment)))
        grant = CreditGrant.objects.get()
        services.poll_work(self.principal)
        serializer = AckSerializer(data=OperationsTests.ack_body(self, grant))
        serializer.is_valid(raise_exception=True)
        results = self.race(lambda: services.acknowledge(self.principal, serializer.validated_data))
        self.assertEqual(sorted(row["duplicate"] for row in results), [False, True])
        self.assertEqual(Acknowledgement.objects.count(), 1)
        self.assertEqual(CreditGrant.objects.get().state, "applied")

    def test_concurrent_disable_key_creates_one_hold_and_command(self):
        key = uuid4()
        results = self.race(
            lambda: services.create_command(self.admin, "CW-0001", "disable", "Same request", key)
        )
        self.assertEqual(sorted(created for _, created in results), [False, True])
        self.assertEqual(UtilityHold.objects.count(), 1)
        self.assertEqual(SupplyCommand.objects.count(), 1)
