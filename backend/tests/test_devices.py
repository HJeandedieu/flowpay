from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from apps.accounts.models import User
from apps.accounts.services import login, update_account
from apps.devices import services
from apps.devices.models import ClaimCode, Device, DeviceEvent, Installation, MeterClaim
from django.contrib.auth.hashers import check_password
from django.core.cache import cache
from django.db import IntegrityError, close_old_connections, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.exceptions import APIException
from rest_framework.test import APIClient

PASSWORD = "Demo!RiverTank-7249"
FAST_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
LOCATION = {
    "address": "Prototype laboratory",
    "district": "Demo District",
    "sector": "Demo Sector",
    "cell": "Demo Cell",
    "village": "Demo Village",
    "latitude": "-1.944100",
    "longitude": "30.061900",
    "accuracy_m": None,
    "location_source": "manual",
    "location_consent": True,
    "pin_confirmed": True,
}
PROOF = {
    "verified_remaining_ml": 0,
    "verified_pending_grants": 0,
    "supervised_reset_confirmed": True,
    "evidence": "Supervised ESP reset, empty credit counters, no grants issued in this prototype.",
}


class DeviceFixtures:
    def make_users(self):
        self.admin = User.objects.create_user(
            "0781234500", PASSWORD, role="administrator", is_phone_verified=True
        )
        self.operator = User.objects.create_user(
            "0781234501", PASSWORD, role="operator", is_phone_verified=True
        )
        self.customer = User.objects.create_user("0781234502", PASSWORD, is_phone_verified=True)
        self.other = User.objects.create_user("0781234503", PASSWORD, is_phone_verified=True)
        self.technician = User.objects.create_user(
            "0781234504", PASSWORD, role="technician", is_phone_verified=True
        )

    def provision(self, meter_id="CW-0001", serial="SERIAL-1"):
        return services.provision(
            self.admin, meter_id, serial, "ESP prototype", "Provision lab device."
        )

    def service_claim(self, provisioned, customer=None, **location):
        return services.submit_claim(
            customer or self.customer,
            provisioned["meter_id"],
            provisioned["claim_code"],
            **(LOCATION | location),
        )

    def approved(self):
        provisioned = self.provision()
        claim = self.service_claim(provisioned)
        services.decide_claim(
            self.operator, claim.pk, "approve", "Identity and installation pin reviewed."
        )
        return provisioned, claim, Installation.objects.get(claim=claim)


@override_settings(DEBUG=True, PASSWORD_HASHERS=FAST_HASHERS)
class DeviceAPITests(DeviceFixtures, TestCase):
    def setUp(self):
        cache.clear()
        self.make_users()
        self.client = APIClient()

    def as_user(self, user):
        self.client.credentials(
            HTTP_AUTHORIZATION="Bearer " + login(user.phone, PASSWORD)["access"]
        )

    def post(self, path, data):
        return self.client.post("/api/v1/" + path + "/", data, format="json")

    def get(self, path, **params):
        return self.client.get("/api/v1/" + path + "/", params)

    def test_only_administrator_provisions_unique_identity_and_one_time_secrets(self):
        data = {
            "meter_id": "CW-0001",
            "serial_number": "serial-1",
            "hardware_model": "ESP",
            "reason": "Provision test hardware.",
        }
        for user in (self.customer, self.operator, self.technician):
            self.as_user(user)
            self.assertEqual(self.post("devices/provision", data).status_code, 403)
        self.as_user(self.admin)
        response = self.post("devices/provision", data)
        self.assertEqual(response.status_code, 201, response.content)
        device = Device.objects.get()
        code = ClaimCode.objects.get()
        self.assertEqual(device.serial_number, "SERIAL-1")
        self.assertEqual(response.data["qr_payload"]["claim_code"], response.data["claim_code"])
        self.assertTrue(check_password(response.data["claim_code"], code.code_hash))
        self.assertTrue(check_password(response.data["device_credential"], device.credential_hash))
        self.assertTrue(response.data["device_credential"].startswith("CW-0001."))
        self.assertGreater(code.expires_at, timezone.now() + timedelta(hours=23))
        detail = self.get("meters/CW-0001")
        for secret in (
            response.data["claim_code"],
            response.data["device_credential"],
            device.credential_hash,
        ):
            self.assertNotIn(secret, detail.content.decode())
        self.assertNotIn("credential_hash", detail.data)

    def test_duplicate_ids_and_normalized_serials_do_not_replace_credentials(self):
        provisioned = self.provision()
        original = Device.objects.get().credential_hash
        self.as_user(self.admin)
        for meter_id, serial in (("CW-0001", "SERIAL-2"), ("CW-0002", "serial-1")):
            response = self.post(
                "devices/provision",
                {
                    "meter_id": meter_id,
                    "serial_number": serial,
                    "hardware_model": "ESP",
                    "reason": "Duplicate attempt.",
                },
            )
            self.assertEqual(response.status_code, 409)
        self.assertEqual(Device.objects.get().credential_hash, original)
        self.assertTrue(check_password(provisioned["device_credential"], original))
        for meter_id, serial in (("CW-X", "VALID"), ("CW-0002", "not/a/serial")):
            self.assertEqual(
                self.post(
                    "devices/provision",
                    {
                        "meter_id": meter_id,
                        "serial_number": serial,
                        "hardware_model": "ESP",
                        "reason": "Bad identifier.",
                    },
                ).status_code,
                400,
            )

    def test_credential_rotation_is_admin_only_and_audited_without_secret(self):
        provisioned = self.provision()
        self.as_user(self.operator)
        self.assertEqual(
            self.post(
                "devices/CW-0001/credential/rotate", {"reason": "Lost credential."}
            ).status_code,
            403,
        )
        self.as_user(self.admin)
        response = self.post("devices/CW-0001/credential/rotate", {"reason": "Lost credential."})
        self.assertEqual(response.status_code, 200)
        device = Device.objects.get()
        self.assertFalse(check_password(provisioned["device_credential"], device.credential_hash))
        self.assertTrue(check_password(response.data["device_credential"], device.credential_hash))
        events = self.get("meters/CW-0001/events")
        self.assertNotIn(response.data["device_credential"], events.content.decode())
        self.assertEqual(events.data["results"][0]["action"], "credential_rotated")

    def test_manual_pin_claim_approval_and_map_do_not_authorize_supply(self):
        provisioned = self.provision()
        self.as_user(self.customer)
        response = self.post(
            "devices/claim",
            {**LOCATION, "meter_id": "CW-0001", "claim_code": provisioned["claim_code"]},
        )
        self.assertEqual(response.status_code, 201, response.content)
        claim_id = response.data["id"]
        self.assertEqual(response.data["status"], "pending")
        self.assertEqual(self.get("meters").data["count"], 0)
        self.assertEqual(self.get("claims").data["count"], 1)
        self.as_user(self.operator)
        self.assertEqual(self.get("claims", status="pending").data["count"], 1)
        self.assertEqual(self.get("fleet/map").data["count"], 0)
        response = self.post(
            f"claims/{claim_id}/decision",
            {"decision": "approve", "reason": "Address and pin verified."},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "approved")
        installation = Installation.objects.get()
        self.assertEqual(str(installation.claim_id), str(claim_id))
        self.assertIsNone(installation.accuracy_m)
        self.assertEqual(self.get("fleet/map").data["results"][0]["latitude"], LOCATION["latitude"])
        self.as_user(self.customer)
        detail = self.get("meters/CW-0001")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.data["activation"], "active")
        self.assertEqual(detail.data["connectivity"], "unknown")
        self.assertEqual(detail.data["supply_state"], "unknown")
        self.assertFalse(detail.data["supply_authorized"])
        self.assertIsNone(detail.data["last_seen_at"])

    def test_gps_accuracy_is_preserved(self):
        provisioned = self.provision()
        claim = self.service_claim(provisioned, location_source="gps", accuracy_m="3.50")
        services.decide_claim(self.operator, claim.pk, "approve", "Verified GPS installation.")
        self.assertEqual(str(Installation.objects.get().accuracy_m), "3.50")

    def test_invalid_locations_and_privileged_fields_do_not_consume_code(self):
        provisioned = self.provision()
        self.as_user(self.customer)
        for changes in (
            {"latitude": "91"},
            {"longitude": "181"},
            {"accuracy_m": "-1"},
            {"location_consent": False},
            {"pin_confirmed": False},
            {"location_source": "unknown"},
            {"accuracy_m": "2"},
            {"customer": str(self.other.pk)},
            {"activation": "active"},
        ):
            response = self.post(
                "devices/claim",
                {
                    **LOCATION,
                    **changes,
                    "meter_id": "CW-0001",
                    "claim_code": provisioned["claim_code"],
                },
            )
            self.assertEqual(response.status_code, 400, response.content)
        self.assertFalse(MeterClaim.objects.exists())
        self.assertIsNone(ClaimCode.objects.get().used_at)

    def test_invalid_and_expired_codes_are_rejected_generically(self):
        provisioned = self.provision()
        self.as_user(self.customer)
        wrong = self.post(
            "devices/claim", {**LOCATION, "meter_id": "CW-0001", "claim_code": "wrong"}
        )
        absent = self.post(
            "devices/claim", {**LOCATION, "meter_id": "CW-9999", "claim_code": "wrong"}
        )
        self.assertEqual(wrong.status_code, 400)
        self.assertEqual(wrong.data["error"], absent.data["error"])
        ClaimCode.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        response = self.post(
            "devices/claim",
            {**LOCATION, "meter_id": "CW-0001", "claim_code": provisioned["claim_code"]},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIsNone(ClaimCode.objects.get().used_at)

    def test_reissue_invalidates_old_code_and_pending_claim_consumes_new_code_once(self):
        provisioned = self.provision()
        self.as_user(self.admin)
        replacement = self.post(
            "devices/CW-0001/claim-code", {"reason": "Code expired or was lost."}
        )
        self.assertEqual(replacement.status_code, 200)
        self.as_user(self.customer)
        self.assertEqual(
            self.post(
                "devices/claim",
                {**LOCATION, "meter_id": "CW-0001", "claim_code": provisioned["claim_code"]},
            ).status_code,
            400,
        )
        data = {**LOCATION, "meter_id": "CW-0001", "claim_code": replacement.data["claim_code"]}
        self.assertEqual(self.post("devices/claim", data).status_code, 201)
        self.assertEqual(self.post("devices/claim", data).status_code, 400)
        self.as_user(self.other)
        self.assertEqual(self.post("devices/claim", data).status_code, 400)
        self.as_user(self.admin)
        self.assertEqual(
            self.post("devices/CW-0001/claim-code", {"reason": "Try while pending."}).status_code,
            409,
        )
        self.assertEqual(MeterClaim.objects.count(), 1)

    def test_rejection_retains_history_and_requires_new_code(self):
        provisioned = self.provision()
        claim = self.service_claim(provisioned)
        self.as_user(self.operator)
        response = self.post(
            f"claims/{claim.pk}/decision",
            {"decision": "reject", "reason": "Installation pin needs correction."},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Device.objects.get().activation, "provisioned")
        self.assertFalse(Installation.objects.exists())
        self.as_user(self.customer)
        self.assertEqual(
            self.post(
                "devices/claim",
                {**LOCATION, "meter_id": "CW-0001", "claim_code": provisioned["claim_code"]},
            ).status_code,
            400,
        )
        self.assertEqual(
            self.get(f"claims/{claim.pk}").data["decision_reason"],
            "Installation pin needs correction.",
        )
        replacement = services.reissue_code(self.admin, "CW-0001", "Corrected installation claim.")
        new_claim = self.service_claim(replacement, self.other)
        self.assertNotEqual(new_claim.pk, claim.pk)
        self.assertEqual(MeterClaim.objects.count(), 2)

    def test_cross_account_reads_and_technician_location_access_are_denied(self):
        _, claim, installation = self.approved()
        self.as_user(self.other)
        self.assertEqual(self.get("meters/CW-0001").status_code, 404)
        self.assertEqual(self.get(f"claims/{claim.pk}").status_code, 404)
        self.assertEqual(self.get(f"installations/{installation.pk}").status_code, 404)
        for path in ("meters", "claims", "installations"):
            self.assertEqual(self.get(path).data["count"], 0)
        self.assertEqual(self.get("fleet/map").status_code, 403)
        self.assertEqual(self.get("meters/CW-0001/events").status_code, 403)
        self.as_user(self.technician)
        for path in (
            "meters",
            "claims",
            "installations",
            "fleet/map",
            "meters/CW-0001",
            f"claims/{claim.pk}",
            f"installations/{installation.pk}",
        ):
            self.assertEqual(self.get(path).status_code, 403)

    def test_only_staff_decide_with_reason_and_terminal_decisions_cannot_repeat(self):
        claim = self.service_claim(self.provision())
        self.as_user(self.customer)
        data = {"decision": "approve", "reason": "Customer cannot approve."}
        self.assertEqual(self.post(f"claims/{claim.pk}/decision", data).status_code, 403)
        self.as_user(self.operator)
        self.assertEqual(
            self.post(f"claims/{claim.pk}/decision", {"decision": "approve"}).status_code, 400
        )
        self.assertEqual(self.post(f"claims/{claim.pk}/decision", data).status_code, 200)
        self.assertEqual(self.post(f"claims/{claim.pk}/decision", data).status_code, 409)
        self.assertEqual(
            self.post(
                f"claims/{claim.pk}/decision", {"decision": "reject", "reason": "Too late."}
            ).status_code,
            409,
        )
        self.assertEqual(self.post(f"claims/{uuid4()}/decision", data).status_code, 404)
        self.assertEqual(Installation.objects.count(), 1)

    def test_approval_requires_customer_still_active_verified_and_customer_role(self):
        claim = self.service_claim(self.provision())
        update_account(self.customer.pk, {"is_active": False})
        self.as_user(self.operator)
        response = self.post(
            f"claims/{claim.pk}/decision", {"decision": "approve", "reason": "Review account."}
        )
        self.assertEqual(response.status_code, 409)
        self.assertFalse(Installation.objects.exists())
        self.assertEqual(MeterClaim.objects.get().status, "pending")

    def test_map_filters_and_claim_filter_validation(self):
        self.approved()
        self.as_user(self.operator)
        self.assertEqual(
            self.get("fleet/map", district="demo district", activation="active").data["count"], 1
        )
        self.assertEqual(self.get("fleet/map", district="Elsewhere").data["count"], 0)
        self.assertEqual(self.get("fleet/map", activation="suspended").data["count"], 0)
        self.assertEqual(self.get("fleet/map", activation="bad").status_code, 400)
        self.assertEqual(self.get("fleet/map", customer="someone").status_code, 400)
        self.assertEqual(self.get("claims", status="pending").data["count"], 0)
        self.assertEqual(self.get("claims", status="approved").data["count"], 1)
        self.assertEqual(self.get("claims", status="bad").status_code, 400)

    def test_claim_and_installation_snapshots_cannot_be_edited(self):
        _, claim, installation = self.approved()
        self.as_user(self.customer)
        for path in (f"claims/{claim.pk}", f"installations/{installation.pk}"):
            self.assertEqual(
                self.client.patch("/api/v1/" + path + "/", {"latitude": "10"}).status_code, 405
            )
        self.assertEqual(str(Installation.objects.get().latitude), LOCATION["latitude"])

    def test_suspend_and_reactivate_preserve_binding_and_do_not_enable_supply(self):
        self.approved()
        self.as_user(self.operator)
        self.assertEqual(
            self.post(
                "devices/CW-0001/lifecycle", {"action": "suspend", "reason": "Utility hold."}
            ).status_code,
            200,
        )
        self.assertEqual(
            self.post(
                "devices/CW-0001/lifecycle", {"action": "suspend", "reason": "Repeat."}
            ).status_code,
            409,
        )
        self.assertEqual(Installation.objects.filter(valid_to__isnull=True).count(), 1)
        self.as_user(self.customer)
        self.assertEqual(self.get("meters/CW-0001").data["activation"], "suspended")
        self.as_user(self.operator)
        self.assertEqual(
            self.post(
                "devices/CW-0001/lifecycle", {"action": "reactivate", "reason": "Hold resolved."}
            ).status_code,
            200,
        )
        self.assertFalse(self.get("meters/CW-0001").data["supply_authorized"])

    def test_retirement_closes_binding_preserves_history_and_disables_credentials(self):
        provisioned, _, installation = self.approved()
        self.as_user(self.admin)
        response = self.post(
            "devices/CW-0001/lifecycle", {"action": "retire", "reason": "Hardware removed."}
        )
        self.assertEqual(response.status_code, 200)
        device = Device.objects.get()
        self.assertEqual(device.activation, "retired")
        self.assertFalse(check_password(provisioned["device_credential"], device.credential_hash))
        for endpoint in ("claim-code", "credential/rotate"):
            self.assertEqual(
                self.post(f"devices/CW-0001/{endpoint}", {"reason": "Retired."}).status_code, 409
            )
        self.assertEqual(
            self.post(
                "devices/CW-0001/lifecycle", {"action": "reactivate", "reason": "Not permitted."}
            ).status_code,
            409,
        )
        self.as_user(self.customer)
        self.assertEqual(self.get("meters/CW-0001").status_code, 404)
        self.assertEqual(self.get(f"installations/{installation.pk}").status_code, 200)

    def test_retiring_pending_device_cancels_claim_and_preserves_reason(self):
        claim = self.service_claim(self.provision())
        self.as_user(self.admin)
        self.assertEqual(
            self.post(
                "devices/CW-0001/lifecycle", {"action": "retire", "reason": "Faulty hardware."}
            ).status_code,
            200,
        )
        claim.refresh_from_db()
        self.assertEqual(claim.status, "cancelled")
        self.assertEqual(claim.decision_reason, "Faulty hardware.")
        self.assertFalse(Installation.objects.exists())

    def test_operator_cannot_retire_reassign_or_reissue_codes(self):
        self.approved()
        self.as_user(self.operator)
        for action in ("retire", "reassign"):
            data = {"action": action, "reason": "Operator not permitted."}
            if action == "reassign":
                data.update(PROOF)
            self.assertEqual(self.post("devices/CW-0001/lifecycle", data).status_code, 403)
        self.assertEqual(
            self.post("devices/CW-0001/claim-code", {"reason": "Not permitted."}).status_code, 403
        )

    def test_reassignment_requires_suspended_device_and_zero_credit_evidence(self):
        self.approved()
        self.as_user(self.admin)
        data = {"action": "reassign", "reason": "New installation."}
        self.assertEqual(self.post("devices/CW-0001/lifecycle", data).status_code, 400)
        self.assertEqual(self.post("devices/CW-0001/lifecycle", data | PROOF).status_code, 409)
        services.lifecycle(self.admin, "CW-0001", "suspend", "Prepare handover.")
        for change in (
            {"verified_remaining_ml": 1},
            {"verified_pending_grants": 1},
            {"supervised_reset_confirmed": False},
        ):
            self.assertEqual(
                self.post("devices/CW-0001/lifecycle", data | PROOF | change).status_code, 409
            )
        self.assertEqual(Installation.objects.filter(valid_to__isnull=True).count(), 1)

    @patch(
        "apps.devices.services.apps.get_app_configs",
        return_value=[SimpleNamespace(label="devices")],
    )
    def test_supervised_reassignment_rotates_secrets_and_never_exposes_new_owner_to_old_owner(
        self, legacy_apps
    ):
        provisioned, old_claim, old_installation = self.approved()
        services.lifecycle(self.admin, "CW-0001", "suspend", "Prepare handover.")
        self.as_user(self.admin)
        response = self.post(
            "devices/CW-0001/lifecycle",
            {"action": "reassign", "reason": "Supervised lab handover.", **PROOF},
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data["activation"], "provisioned")
        self.assertFalse(
            check_password(provisioned["device_credential"], Device.objects.get().credential_hash)
        )
        self.assertTrue(
            check_password(response.data["device_credential"], Device.objects.get().credential_hash)
        )
        new_claim = self.service_claim(
            response.data, self.other, address="Different laboratory", latitude="-2.000000"
        )
        services.decide_claim(
            self.operator, new_claim.pk, "approve", "New customer and pin checked."
        )
        new_installation = Installation.objects.get(claim=new_claim)
        self.assertEqual(Installation.objects.filter(valid_to__isnull=True).count(), 1)
        self.assertEqual(Installation.objects.count(), 2)
        self.as_user(self.customer)
        self.assertEqual(self.get("meters/CW-0001").status_code, 404)
        self.assertEqual(self.get(f"claims/{new_claim.pk}").status_code, 404)
        self.assertEqual(self.get(f"installations/{new_installation.pk}").status_code, 404)
        self.assertEqual(self.get(f"claims/{old_claim.pk}").status_code, 200)
        history = self.get(f"installations/{old_installation.pk}")
        self.assertEqual(history.data["address"], LOCATION["address"])
        self.assertIsNotNone(history.data["valid_to"])
        self.as_user(self.other)
        self.assertEqual(
            self.get("meters/CW-0001").data["current_installation"]["address"],
            "Different laboratory",
        )
        self.assertEqual(self.get(f"installations/{old_installation.pk}").status_code, 404)
        self.assertEqual(
            DeviceEvent.objects.get(action="reassign").details["verified_remaining_ml"], 0
        )

    def test_reassignment_rejects_boolean_credit_counts(self):
        self.approved()
        services.lifecycle(self.admin, "CW-0001", "suspend", "Prepare handover.")
        self.as_user(self.admin)
        response = self.post(
            "devices/CW-0001/lifecycle",
            {
                "action": "reassign",
                "reason": "Supervised handover.",
                **PROOF,
                "verified_remaining_ml": False,
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Installation.objects.filter(valid_to__isnull=True).count(), 1)

    def test_prototype_handover_refuses_production_or_unintegrated_financial_modules(self):
        self.approved()
        services.lifecycle(self.admin, "CW-0001", "suspend", "Prepare handover.")
        self.as_user(self.admin)
        data = {"action": "reassign", "reason": "Supervised handover.", **PROOF}
        with self.settings(DEBUG=False, SECURE_SSL_REDIRECT=False):
            self.assertEqual(self.post("devices/CW-0001/lifecycle", data).status_code, 409)
        with patch(
            "apps.devices.services.apps.get_app_configs",
            return_value=[SimpleNamespace(label="billing")],
        ):
            self.assertEqual(self.post("devices/CW-0001/lifecycle", data).status_code, 409)

    def test_audit_failure_rolls_back_approval_and_provisioning(self):
        claim = self.service_claim(self.provision())
        with patch("apps.devices.services.event", side_effect=RuntimeError("Audit write failed")):
            with self.assertRaises(RuntimeError):
                services.decide_claim(self.operator, claim.pk, "approve", "Reviewed.")
            with self.assertRaises(RuntimeError):
                self.provision("CW-0002", "SERIAL-2")
        self.assertEqual(Device.objects.count(), 1)
        self.assertFalse(Installation.objects.exists())
        self.assertEqual(MeterClaim.objects.get().status, "pending")
        self.assertEqual(Device.objects.get().activation, "pending")

    def test_database_enforces_pending_claim_and_location_constraints(self):
        claim = self.service_claim(self.provision())
        for changes in (
            {"latitude": 100},
            {"location_consent": False},
            {"accuracy_m": -1},
            {"location_source": "manual", "accuracy_m": 2},
            {"status": "invalid"},
        ):
            with self.assertRaises(IntegrityError), transaction.atomic():
                MeterClaim.objects.filter(pk=claim.pk).update(**changes)
        code = ClaimCode.objects.create(
            device=claim.device,
            code_hash="unused",
            expires_at=timezone.now(),
            used_at=timezone.now(),
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            MeterClaim.objects.create(
                device=claim.device, customer=self.other, claim_code=code, **LOCATION
            )

    def test_database_enforces_one_current_installation_and_complete_history(self):
        _, claim, installation = self.approved()
        code = ClaimCode.objects.create(
            device=claim.device,
            code_hash="unused",
            expires_at=timezone.now(),
            used_at=timezone.now(),
        )
        second_claim = MeterClaim.objects.create(
            device=claim.device,
            customer=self.other,
            claim_code=code,
            status="approved",
            decided_at=timezone.now(),
            decided_by=self.operator,
            decision_reason="Reviewed.",
            **LOCATION,
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            Installation.objects.create(
                device=claim.device,
                customer=self.other,
                claim=second_claim,
                approved_by=self.operator,
                valid_from=timezone.now(),
                **LOCATION,
            )
        with self.assertRaises(IntegrityError), transaction.atomic():
            Installation.objects.filter(pk=installation.pk).update(
                end_reason="Ended without a timestamp."
            )

    def test_claim_throttle_and_anonymous_access(self):
        provisioned = self.provision()
        self.assertEqual(self.get("meters").status_code, 401)
        self.assertEqual(self.post("devices/claim", {}).status_code, 401)
        self.as_user(self.customer)
        for _ in range(10):
            self.assertEqual(
                self.post(
                    "devices/claim", {**LOCATION, "meter_id": "CW-0001", "claim_code": "wrong"}
                ).status_code,
                400,
            )
        response = self.post(
            "devices/claim",
            {**LOCATION, "meter_id": "CW-0001", "claim_code": provisioned["claim_code"]},
        )
        self.assertEqual(response.status_code, 429)
        self.assertIn("Retry-After", response)
        self.assertIsNone(ClaimCode.objects.get().used_at)


@override_settings(DEBUG=True, PASSWORD_HASHERS=FAST_HASHERS)
class DeviceConcurrencyTests(DeviceFixtures, TransactionTestCase):
    def setUp(self):
        cache.clear()
        self.make_users()

    def race(self, actions):
        barrier = Barrier(len(actions))

        def worker(action):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                action()
                return "success"
            except APIException as exc:
                return exc.status_code
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=len(actions)) as pool:
            futures = [pool.submit(worker, action) for action in actions]
            return [future.result(timeout=30) for future in futures]

    def test_two_customers_cannot_claim_same_code(self):
        provisioned = self.provision()
        result = self.race(
            [
                lambda: self.service_claim(provisioned, self.customer),
                lambda: self.service_claim(provisioned, self.other),
            ]
        )
        self.assertCountEqual(result, ["success", 400])
        self.assertEqual(MeterClaim.objects.count(), 1)

    def test_competing_approvals_create_one_installation(self):
        claim = self.service_claim(self.provision())
        result = self.race(
            [
                lambda: services.decide_claim(self.admin, claim.pk, "approve", "Reviewed."),
                lambda: services.decide_claim(self.operator, claim.pk, "approve", "Reviewed."),
            ]
        )
        self.assertCountEqual(result, ["success", 409])
        self.assertEqual(Installation.objects.filter(valid_to__isnull=True).count(), 1)

    def test_approval_rejection_race_has_one_terminal_outcome(self):
        claim = self.service_claim(self.provision())
        result = self.race(
            [
                lambda: services.decide_claim(self.admin, claim.pk, "approve", "Reviewed."),
                lambda: services.decide_claim(self.operator, claim.pk, "reject", "Wrong location."),
            ]
        )
        self.assertCountEqual(result, ["success", 409])
        claim.refresh_from_db()
        self.assertEqual(Installation.objects.count(), 1 if claim.status == "approved" else 0)

    def test_retirement_and_approval_cannot_leave_active_binding(self):
        claim = self.service_claim(self.provision())
        result = self.race(
            [
                lambda: services.decide_claim(self.operator, claim.pk, "approve", "Reviewed."),
                lambda: services.lifecycle(self.admin, "CW-0001", "retire", "Device removed."),
            ]
        )
        self.assertIn("success", result)
        self.assertEqual(Device.objects.get().activation, "retired")
        self.assertFalse(Installation.objects.filter(valid_to__isnull=True).exists())
        claim.refresh_from_db()
        self.assertIn(claim.status, {"approved", "cancelled"})

    @patch(
        "apps.devices.services.apps.get_app_configs",
        return_value=[SimpleNamespace(label="devices")],
    )
    def test_competing_handovers_end_ownership_once(self, legacy_apps):
        self.approved()
        services.lifecycle(self.admin, "CW-0001", "suspend", "Prepare handover.")

        def action():
            return services.lifecycle(
                self.admin, "CW-0001", "reassign", "Supervised reset.", **PROOF
            )

        self.assertCountEqual(self.race([action, action]), ["success", 409])
        self.assertEqual(DeviceEvent.objects.filter(action="reassign").count(), 1)
        self.assertEqual(
            ClaimCode.objects.filter(used_at__isnull=True, revoked_at__isnull=True).count(), 1
        )
