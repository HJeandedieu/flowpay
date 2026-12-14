import io
from datetime import timedelta
from io import StringIO
from unittest.mock import patch
from uuid import uuid4

from apps.accounts.models import User
from apps.accounts.services import update_account
from apps.billing import services as billing
from apps.billing.models import CreditGrant
from apps.billing.services import BillingConflict
from apps.devices.models import Device
from apps.devices.services import lifecycle
from apps.incidents import services
from apps.incidents.models import (
    Attachment,
    DetectionRule,
    Evidence,
    Incident,
    IncidentEvent,
    Observation,
    ReopenRequest,
    Report,
)
from apps.notifications.models import Notification
from apps.operations.models import SupplyCommand, UtilityHold
from apps.operations.services import create_command
from apps.telemetry.models import TelemetrySnapshot
from apps.telemetry.services import mark_offline_devices
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from PIL import Image, PngImagePlugin
from rest_framework.test import APIClient

from tests import test_operations as stage6
from tests.test_billing import SETTINGS as BILLING_SETTINGS
from tests.test_billing import BillingFixtures
from tests.test_devices import FAST_HASHERS, PASSWORD, PROOF, DeviceFixtures
from tests.test_telemetry import TelemetryFixtures

SETTINGS = {"DEBUG": True, "PASSWORD_HASHERS": FAST_HASHERS}


def photo(width=10, height=10, mime="image/png", kind="PNG"):
    output = io.BytesIO()
    image = Image.new("RGB", (width, height), "blue")
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("private_comment", "Location metadata should be stripped")
    image.save(output, format=kind, pnginfo=metadata if kind == "PNG" else None)
    return SimpleUploadedFile("meter.png", output.getvalue(), content_type=mime)


class IncidentFixtures(DeviceFixtures):
    def setup_incidents(self):
        cache.clear()
        self.make_users()
        self.provisioned, self.claim, self.installation = self.approved()
        self.other_tech = User.objects.create_user(
            "0781234505", PASSWORD, role="technician", is_phone_verified=True
        )

    def client_for(self, user):
        return TelemetryFixtures.user_client(self, user)

    def report(
        self,
        user=None,
        key=None,
        description="Water is leaking around the installed meter.",
        image=None,
        expected=201,
    ):
        data = {
            "meter_id": "CW-0001",
            "category": "leak",
            "description": description,
            "idempotency_key": str(key or uuid4()),
        }
        if image:
            data["photo"] = image
        response = self.client_for(user or self.customer).post(
            "/api/v1/incidents/reports/", data, format="multipart" if image else "json"
        )
        self.assertEqual(response.status_code, expected, response.data)
        return response

    def action(self, user, incident, action, expected=200, key=None, **extra):
        response = self.client_for(user).post(
            f"/api/v1/incidents/{incident.pk}/actions/",
            {
                "action": action,
                "reason": "Supervised incident action with recorded evidence.",
                "idempotency_key": str(key or uuid4()),
                **extra,
            },
            format="json",
        )
        self.assertEqual(response.status_code, expected, response.data)
        incident.refresh_from_db()
        return response

    def make_report(self, image=None):
        result = self.report(image=image)
        return Incident.objects.get(pk=result.data["incident"])

    def assign(self, incident, technician=None):
        self.action(self.operator, incident, "triage", priority="high")
        self.action(
            self.operator, incident, "assign", technician_id=str((technician or self.technician).pk)
        )

    def work_evidence(self, incident, user=None, image=None, key=None, expected=201):
        data = {
            "notes": "Replaced the damaged connection and checked the meter.",
            "idempotency_key": str(key or uuid4()),
        }
        if image:
            data["photo"] = image
        response = self.client_for(user or self.technician).post(
            f"/api/v1/incidents/{incident.pk}/evidence/add/",
            data,
            format="multipart" if image else "json",
        )
        self.assertEqual(response.status_code, expected, response.data)
        return response

    def completed_job(self, incident):
        self.assign(incident)
        self.action(self.technician, incident, "accept")
        self.action(self.technician, incident, "start")
        self.work_evidence(incident)
        self.action(self.technician, incident, "complete")

    def close(self, incident):
        self.action(
            self.operator,
            incident,
            "verify",
            verification_notes="Field checks and repair evidence were verified.",
        )
        self.action(self.operator, incident, "resolve")
        self.action(self.operator, incident, "close")


@override_settings(**SETTINGS)
class WorkflowTests(IncidentFixtures, TestCase):
    def setUp(self):
        self.setup_incidents()

    def test_full_technician_and_operator_workflow_notifies_and_audits(self):
        incident = self.make_report()
        self.completed_job(incident)
        self.assertEqual(incident.status, "completed")
        self.close(incident)
        self.assertEqual(incident.status, "closed")
        self.assertEqual(Evidence.objects.count(), 1)
        self.assertEqual(
            list(IncidentEvent.objects.order_by("created_at").values_list("action", flat=True)),
            [
                "reported",
                "triage",
                "assign",
                "accept",
                "start",
                "evidence_added",
                "complete",
                "verify",
                "resolve",
                "close",
            ],
        )
        self.assertTrue(
            Notification.objects.filter(
                kind="incident", target__incident_id=str(incident.pk)
            ).exists()
        )
        self.assertEqual(
            self.client_for(self.technician).get(f"/api/v1/incidents/{incident.pk}/").status_code,
            404,
        )

    def test_customer_report_is_idempotent_and_repeated_category_deduplicates(self):
        key = uuid4()
        first = self.report(key=key)
        second = self.report(key=key, expected=200)
        self.assertEqual(first.data["id"], second.data["id"])
        self.report(
            key=key, description="A different report reused the request identity.", expected=409
        )
        self.report()
        self.assertEqual(Incident.objects.count(), 1)
        self.assertEqual(Report.objects.count(), 2)
        self.assertEqual(Incident.objects.get().observation_count, 2)
        self.assertEqual(Observation.objects.count(), 2)
        self.assertGreaterEqual(
            Incident.objects.get().last_seen_at, Report.objects.latest("created_at").created_at
        )

    def test_invalid_transitions_and_role_actions_fail(self):
        incident = self.make_report()
        self.action(
            self.operator, incident, "assign", expected=409, technician_id=str(self.technician.pk)
        )
        self.action(self.customer, incident, "triage", expected=403)
        self.action(self.operator, incident, "resolve", expected=409)
        self.action(self.operator, incident, "close", expected=409)
        self.assign(incident)
        self.action(self.operator, incident, "start", expected=403)
        self.action(self.technician, incident, "start", expected=409)
        self.action(self.technician, incident, "accept")
        self.action(self.technician, incident, "start")
        self.action(self.technician, incident, "complete", expected=409)
        self.assertEqual(incident.status, "in_progress")

    def test_action_replay_does_not_repeat_audit_or_notifications(self):
        incident = self.make_report()
        key = uuid4()
        first = self.action(self.operator, incident, "triage", key=key)
        count = Notification.objects.count()
        second = self.action(self.operator, incident, "triage", key=key)
        self.assertTrue(second.data["duplicate"])
        self.assertEqual(first.data["event"]["id"], second.data["event"]["id"])
        self.assertEqual(Notification.objects.count(), count)
        self.action(self.operator, incident, "dismiss", key=key, expected=409)

    def test_unassigned_technicians_and_other_customers_cannot_read_job(self):
        incident = self.make_report(image=photo())
        routes = [
            f"incidents/{incident.pk}/",
            f"incidents/{incident.pk}/events/",
            f"incidents/{incident.pk}/attachments/",
            f"incidents/{incident.pk}/reports/",
            f"incidents/{incident.pk}/observations/",
        ]
        for user in [self.other, self.technician, self.other_tech]:
            client = self.client_for(user)
            for route in routes:
                self.assertEqual(client.get("/api/v1/" + route).status_code, 404)
            self.assertEqual(client.get("/api/v1/incidents/").data["count"], 0)
        self.report(user=self.other, expected=404)
        self.assign(incident)
        data = self.client_for(self.technician).get(f"/api/v1/incidents/{incident.pk}/").data
        self.assertEqual(data["contact"]["phone"], self.customer.phone)
        self.assertNotIn("password", str(data))
        self.assertEqual(
            self.client_for(self.customer).get(f"/api/v1/incidents/{incident.pk}/").data["contact"],
            {},
        )

    def test_reassignment_revokes_old_access_and_requires_new_evidence(self):
        incident = self.make_report(image=photo())
        attachment = Attachment.objects.get()
        self.assign(incident)
        self.action(self.technician, incident, "accept")
        self.action(self.technician, incident, "start")
        self.work_evidence(incident)
        self.action(self.operator, incident, "assign", technician_id=str(self.other_tech.pk))
        self.assertEqual(
            self.client_for(self.technician)
            .get(f"/api/v1/incidents/{incident.pk}/attachments/{attachment.pk}/content/")
            .status_code,
            404,
        )
        self.action(self.other_tech, incident, "accept")
        self.action(self.other_tech, incident, "start")
        self.action(self.other_tech, incident, "complete", expected=409)
        self.work_evidence(incident, self.other_tech)
        self.action(self.other_tech, incident, "complete")

    def test_rework_requires_a_new_assignment_evidence_round(self):
        incident = self.make_report()
        self.completed_job(incident)
        self.action(self.operator, incident, "return_for_rework")
        self.action(self.technician, incident, "accept")
        self.action(self.technician, incident, "start")
        self.action(self.technician, incident, "complete", expected=409)
        self.work_evidence(incident)
        self.action(self.technician, incident, "complete")
        self.close(incident)

    def test_customer_reopening_requires_recorded_staff_decision(self):
        incident = self.make_report()
        self.action(self.operator, incident, "dismiss")
        self.action(self.customer, incident, "reopen", expected=403)
        key = uuid4()
        self.action(self.customer, incident, "request_reopen", key=key)
        self.action(self.customer, incident, "request_reopen", key=key)
        self.assertEqual(incident.status, "dismissed")
        self.action(self.customer, incident, "request_reopen", expected=409)
        request = ReopenRequest.objects.get()
        self.action(self.operator, incident, "reject_reopen", reopen_request_id=str(request.pk))
        request.refresh_from_db()
        self.assertEqual(request.status, "rejected")
        self.action(self.customer, incident, "request_reopen")
        pending = ReopenRequest.objects.get(status="pending")
        self.action(self.operator, incident, "approve_reopen", reopen_request_id=str(pending.pk))
        self.assertEqual(incident.status, "triaged")
        self.assertEqual(incident.cycle, 2)
        self.assertIsNone(incident.assigned_to)

    def test_triaged_no_visit_resolution_still_requires_verification(self):
        incident = self.make_report()
        self.action(self.operator, incident, "triage")
        self.action(self.operator, incident, "resolve", expected=409)
        self.close(incident)

    def test_new_active_incident_prevents_reopening_old_duplicate(self):
        old = self.make_report()
        self.action(self.operator, old, "dismiss")
        self.make_report()
        self.action(self.operator, old, "reopen", expected=409)

    def test_inactive_or_wrong_role_technician_cannot_be_assigned(self):
        incident = self.make_report()
        self.action(self.operator, incident, "triage")
        self.action(
            self.operator, incident, "assign", expected=400, technician_id=str(self.customer.pk)
        )
        update_account(self.technician.pk, {"is_active": False})
        self.action(
            self.operator, incident, "assign", expected=400, technician_id=str(self.technician.pk)
        )

    def test_account_revocation_applies_to_existing_technician_session(self):
        incident = self.make_report()
        self.assign(incident)
        client = self.client_for(self.technician)
        update_account(self.technician.pk, {"is_active": False})
        self.assertEqual(client.get(f"/api/v1/incidents/{incident.pk}/").status_code, 401)

    def test_location_snapshot_and_audit_records_are_immutable(self):
        incident = self.make_report()
        old_address = incident.location["address"]
        self.installation.address = "Changed installation address after reporting"
        self.installation.save(update_fields=["address"])
        incident.refresh_from_db()
        self.assertEqual(incident.location["address"], old_address)
        for model, values in [
            (IncidentEvent, {"reason": "Changed audit reason"}),
            (Report, {"description": "Changed initial report"}),
            (Incident, {"location": {}}),
        ]:
            with self.assertRaises(IntegrityError), transaction.atomic():
                model.objects.update(**values)

    def test_rule_api_is_administrator_only_and_append_only(self):
        body = {
            "reason": "Calibrated prototype policy for the test fixture.",
            "calibration_note": "Bench calibration recorded with reference flow.",
            "calibrated": True,
        }
        for user in [self.customer, self.technician, self.operator]:
            self.assertEqual(
                self.client_for(user)
                .post("/api/v1/incidents/rules/", body, format="json")
                .status_code,
                403,
            )
        response = self.client_for(self.admin).post("/api/v1/incidents/rules/", body, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        with self.assertRaises(IntegrityError), transaction.atomic():
            DetectionRule.objects.filter(pk=response.data["version"]).update(high_flow_seconds=100)

    def test_active_incident_blocks_handover_then_history_stays_with_old_owner(self):
        incident = self.make_report()
        self.boot_id = str(uuid4())
        device_client = APIClient()
        device_client.credentials(
            HTTP_AUTHORIZATION="Device " + self.provisioned["device_credential"]
        )
        self.assertEqual(
            device_client.post(
                "/api/v1/device/telemetry/", TelemetryFixtures.payload(self), format="json"
            ).status_code,
            200,
        )
        lifecycle(self.admin, "CW-0001", "suspend", "Preparing supervised handover")
        with self.assertRaises(BillingConflict):
            lifecycle(self.admin, "CW-0001", "reassign", "Verified supervised handover", **PROOF)
        self.action(self.operator, incident, "dismiss")
        result = lifecycle(
            self.admin, "CW-0001", "reassign", "Verified supervised handover", **PROOF
        )
        claim = self.service_claim(result, self.other)
        from apps.devices.services import decide_claim

        decide_claim(self.operator, claim.pk, "approve", "New installation was verified")
        self.assertEqual(
            self.client_for(self.customer).get(f"/api/v1/incidents/{incident.pk}/").status_code, 200
        )
        self.assertEqual(
            self.client_for(self.other).get(f"/api/v1/incidents/{incident.pk}/").status_code, 404
        )

    def test_retirement_revokes_technician_access_and_new_assignment(self):
        incident = self.make_report(image=photo())
        attachment = Attachment.objects.get()
        self.assign(incident)
        lifecycle(self.admin, "CW-0001", "retire", "Meter was removed from service")
        self.assertEqual(
            self.client_for(self.technician).get(f"/api/v1/incidents/{incident.pk}/").status_code,
            404,
        )
        self.assertEqual(
            self.client_for(self.technician)
            .get(f"/api/v1/incidents/{incident.pk}/attachments/{attachment.pk}/content/")
            .status_code,
            404,
        )
        self.action(
            self.operator, incident, "assign", technician_id=str(self.other_tech.pk), expected=409
        )


@override_settings(**SETTINGS)
class PhotoTests(IncidentFixtures, TestCase):
    def setUp(self):
        self.setup_incidents()

    def test_photo_is_reencoded_private_and_scope_checked(self):
        result = self.report(image=photo())
        incident = Incident.objects.get(pk=result.data["incident"])
        content_url = result.data["attachments"][0]["content_url"]
        response = self.client_for(self.customer).get(content_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertIn("attachment", response["Content-Disposition"])
        with Image.open(io.BytesIO(response.content)) as decoded:
            self.assertNotIn("private_comment", decoded.info)
        for user in [self.other, self.technician, self.other_tech]:
            self.assertEqual(self.client_for(user).get(content_url).status_code, 404)
        self.assertEqual(APIClient().get(content_url).status_code, 401)
        self.assign(incident)
        self.assertEqual(self.client_for(self.technician).get(content_url).status_code, 200)

    def test_jpeg_is_supported_and_photo_replay_does_not_duplicate(self):
        key = uuid4()
        first = self.report(image=photo(kind="JPEG", mime="image/jpeg"), key=key)
        second = self.report(image=photo(kind="JPEG", mime="image/jpeg"), key=key, expected=200)
        self.assertEqual(first.data["id"], second.data["id"])
        self.assertEqual(Attachment.objects.count(), 1)

    def test_fake_photo_and_mime_mismatch_are_rejected(self):
        for upload in [
            SimpleUploadedFile("photo.svg", b"<svg>script</svg>", content_type="image/svg+xml"),
            SimpleUploadedFile("photo.jpg", b"not an image", content_type="image/jpeg"),
            photo(mime="image/jpeg"),
        ]:
            self.report(image=upload, expected=400)
        self.assertEqual(Attachment.objects.count(), 0)
        self.assertEqual(Report.objects.count(), 0)

    def test_byte_dimension_and_request_limits(self):
        self.report(image=photo(width=4097, height=1), expected=400)
        self.report(
            image=SimpleUploadedFile(
                "large.png", b"x" * (2 * 1024 * 1024 + 1), content_type="image/png"
            ),
            expected=400,
        )
        self.report(
            image=SimpleUploadedFile(
                "large.png", b"x" * (3 * 1024 * 1024 + 1), content_type="image/png"
            ),
            expected=413,
        )
        self.assertEqual(Attachment.objects.count(), 0)

    def test_multiple_files_and_animated_images_are_rejected(self):
        data = {
            "meter_id": "CW-0001",
            "category": "leak",
            "description": "Customer reports a leaking meter.",
            "idempotency_key": str(uuid4()),
            "photo": [photo(), photo()],
        }
        response = self.client_for(self.customer).post(
            "/api/v1/incidents/reports/", data, format="multipart"
        )
        self.assertEqual(response.status_code, 400)
        output = io.BytesIO()
        Image.new("RGB", (2, 2), "red").save(
            output, "PNG", save_all=True, append_images=[Image.new("RGB", (2, 2), "blue")]
        )
        self.report(
            image=SimpleUploadedFile("animated.png", output.getvalue(), content_type="image/png"),
            expected=400,
        )

    def test_photo_failure_rolls_back_report_and_notification(self):
        with patch(
            "apps.incidents.services.event", side_effect=RuntimeError("Simulated audit failure")
        ):
            with self.assertRaises(RuntimeError):
                self.report(image=photo())
        self.assertEqual(Attachment.objects.count(), 0)
        self.assertEqual(Report.objects.count(), 0)
        self.assertEqual(Notification.objects.count(), 0)

    def test_reusing_photo_request_key_with_changed_photo_is_conflict(self):
        key = uuid4()
        self.report(image=photo(), key=key)
        self.report(image=photo(width=20), key=key, expected=409)
        self.assertEqual(Attachment.objects.count(), 1)
        self.assertEqual(Report.objects.count(), 1)

    def test_sanitizing_preserves_orientation_and_palette_transparency(self):
        output = io.BytesIO()
        exif = Image.Exif()
        exif[274] = 6
        Image.new("RGB", (2, 3), "blue").save(output, "JPEG", exif=exif)
        result = self.report(
            image=SimpleUploadedFile("portrait.jpg", output.getvalue(), content_type="image/jpeg")
        )
        attachment = result.data["attachments"][0]
        self.assertEqual((attachment["width"], attachment["height"]), (3, 2))
        content = self.client_for(self.customer).get(attachment["content_url"]).content
        with Image.open(io.BytesIO(content)) as decoded:
            self.assertEqual(decoded.size, (3, 2))
            self.assertFalse(decoded.getexif())
        output = io.BytesIO()
        palette = Image.new("P", (2, 2))
        palette.putpalette([255, 0, 0, 0, 0, 255] + [0] * 762)
        palette.putdata([0, 1, 1, 1])
        palette.save(output, "PNG", transparency=0)
        result = self.report(
            image=SimpleUploadedFile("palette.png", output.getvalue(), content_type="image/png")
        )
        content = (
            self.client_for(self.customer).get(result.data["attachments"][0]["content_url"]).content
        )
        with Image.open(io.BytesIO(content)) as decoded:
            self.assertEqual(decoded.mode, "RGBA")
            self.assertEqual(decoded.getpixel((0, 0))[3], 0)


@override_settings(**SETTINGS)
class DetectionTests(TelemetryFixtures, TestCase):
    def setUp(self):
        cache.clear()
        self.setup_device()
        self.rule = DetectionRule.objects.create(
            reason="Fast sustained detector test configuration.",
            calibration_note="Prototype test fixture, no field calibration claimed.",
            high_flow_seconds=10,
            disabled_flow_seconds=10,
            coast_down_seconds=5,
            no_flow_seconds=10,
            min_samples=3,
            max_gap_seconds=10,
        )
        self.base = timezone.now()

    def sample(self, seq, seconds, **changes):
        at = self.base + timedelta(seconds=seconds)
        with patch("django.utils.timezone.now", return_value=at):
            response = self.send(
                self.payload(seq=seq, recorded_at=at.isoformat().replace("+00:00", "Z"), **changes)
            )
        self.assertEqual(response.status_code, 200, response.data)
        return response

    def test_sustained_high_flow_creates_one_incident_without_disabling(self):
        for seq in range(1, 6):
            self.sample(
                seq,
                (seq - 1) * 5,
                flow_lpm="30.000",
                pump_commanded=True,
                total_ml=(seq - 1) * 2500,
            )
        incident = Incident.objects.get(category="abnormal_flow")
        self.assertEqual(incident.rule_id, self.rule.pk)
        self.assertEqual(incident.observation_count, 3)
        self.assertEqual(Incident.objects.count(), 1)
        self.assertFalse(UtilityHold.objects.exists())
        self.assertFalse(SupplyCommand.objects.exists())
        self.assertEqual(Device.objects.get().activation, "active")

    def test_transient_high_flow_and_missing_samples_do_not_prove_sustained_fault(self):
        self.sample(1, 0, flow_lpm="30.000", pump_commanded=True)
        self.sample(2, 5, flow_lpm="0.000", pump_commanded=True)
        self.sample(3, 10, flow_lpm="30.000", pump_commanded=True)
        self.sample(4, 30, flow_lpm="30.000", pump_commanded=True)
        self.sample(5, 35, flow_lpm="30.000", pump_commanded=True)
        self.assertFalse(Incident.objects.filter(category="abnormal_flow").exists())

    def test_disabled_flow_waits_for_coast_down_and_sustained_evidence(self):
        for seq, second in enumerate([0, 5, 10], 1):
            self.sample(seq, second, flow_lpm="0.500", total_ml=seq * 50)
        self.assertFalse(Incident.objects.filter(category="unexpected_flow").exists())
        self.sample(4, 15, flow_lpm="0.500", total_ml=200)
        self.assertEqual(Incident.objects.filter(category="unexpected_flow").count(), 1)

    def test_backend_no_flow_requires_independent_on_feedback(self):
        for seq, second in enumerate([0, 5, 10], 1):
            self.sample(seq, second, pump_commanded=True, pump_observed=None, credit_ml=1000)
        self.assertFalse(Incident.objects.filter(category="no_flow").exists())
        for seq, second in enumerate([15, 20, 25], 4):
            self.sample(seq, second, pump_commanded=True, pump_observed=True, credit_ml=1000)
        self.assertEqual(Incident.objects.filter(category="no_flow").count(), 1)
        self.assertFalse(Incident.objects.filter(category="abnormal_flow").exists())

    def test_local_no_flow_is_immediate_and_distinct_from_unexpected_flow(self):
        self.sample(1, 0, safety_locked=True, fault="no_flow")
        self.sample(2, 5, safety_locked=True, fault="no_flow")
        self.assertEqual(Incident.objects.filter(category="no_flow").count(), 1)
        self.sample(3, 10, safety_locked=True, fault="unexpected_flow")
        self.assertEqual(Incident.objects.filter(category="unexpected_flow").count(), 1)

    def test_closed_persistent_fault_does_not_generate_new_ticket_until_clear(self):
        self.sample(1, 0, fault="no_flow", safety_locked=True)
        incident = Incident.objects.get()
        services.act(
            self.admin,
            incident.pk,
            "dismiss",
            "Operator recorded inspection and disposition.",
            uuid4(),
        )
        self.sample(2, 5, fault="no_flow", safety_locked=True)
        self.assertEqual(Incident.objects.count(), 1)
        self.sample(3, 10)
        self.sample(4, 15, fault="no_flow", safety_locked=True)
        self.assertEqual(Incident.objects.count(), 2)

    def test_active_fault_recurrence_updates_same_ticket(self):
        self.sample(1, 0, fault="no_flow")
        self.sample(2, 5)
        self.sample(3, 10, fault="no_flow")
        self.assertEqual(Incident.objects.count(), 1)
        self.assertTrue(IncidentEvent.objects.filter(action="condition_recurred").exists())

    def test_calibrated_pulse_mismatch_is_invalid_reading_not_leak(self):
        DetectionRule.objects.create(
            reason="Calibrated pulse test policy.",
            calibration_note="Bench measured 450 pulses per liter for this fixture.",
            calibrated=True,
            effective_from=self.base,
        )
        self.sample(1, 0)
        self.sample(2, 5, total_ml=1000, total_pulses=0)
        self.assertEqual(Incident.objects.get().category, "invalid_reading")

    def test_calibrated_consistent_pulses_do_not_create_invalid_reading(self):
        DetectionRule.objects.create(
            reason="Calibrated pulse test policy.",
            calibration_note="Bench measured 450 pulses per liter for this fixture.",
            calibrated=True,
            effective_from=self.base,
        )
        self.sample(1, 0)
        self.sample(2, 5, total_ml=1000, total_pulses=450)
        self.assertFalse(Incident.objects.filter(category="invalid_reading").exists())

    def test_uncalibrated_policy_does_not_claim_pulse_mismatch(self):
        self.sample(1, 0)
        self.sample(2, 5, total_ml=1000, total_pulses=0)
        self.assertFalse(Incident.objects.filter(category="invalid_reading").exists())

    def test_counter_conflict_creates_deduplicated_invalid_reading_evidence(self):
        self.sample(1, 0, total_ml=10)
        payload = self.payload(seq=2, total_ml=5)
        self.assertEqual(self.send(payload).status_code, 409)
        self.assertEqual(self.send(payload).status_code, 409)
        incident = Incident.objects.get(category="invalid_reading")
        self.assertEqual(Observation.objects.filter(incident=incident).count(), 1)

    def test_rule_change_resets_candidate_window_and_keeps_old_version(self):
        self.sample(1, 0, pump_commanded=True, flow_lpm="30.000")
        self.sample(2, 5, pump_commanded=True, flow_lpm="30.000")
        replacement = DetectionRule.objects.create(
            reason="Replacement threshold test policy.",
            calibration_note="Prototype threshold adjustment with recorded evidence.",
            high_flow_lpm="100.000",
        )
        self.sample(3, 10, pump_commanded=True, flow_lpm="30.000")
        self.assertFalse(Incident.objects.filter(category="abnormal_flow").exists())
        self.sample(4, 15, fault="no_flow")
        self.assertEqual(Incident.objects.get(category="no_flow").rule_id, replacement.pk)
        self.assertTrue(DetectionRule.objects.filter(pk=self.rule.pk).exists())

    def test_offline_heartbeat_and_recovery_are_distinct_episodes(self):
        self.sample(1, 0)
        with patch("django.utils.timezone.now", return_value=self.base + timedelta(seconds=30)):
            mark_offline_devices()
            mark_offline_devices()
        incident = Incident.objects.get(category="offline")
        self.assertEqual(incident.observation_count, 1)
        services.act(
            self.admin,
            incident.pk,
            "dismiss",
            "Communication outage was inspected by the utility.",
            uuid4(),
        )
        self.sample(2, 35)
        with patch("django.utils.timezone.now", return_value=self.base + timedelta(seconds=65)):
            mark_offline_devices()
        self.assertEqual(Incident.objects.filter(category="offline").count(), 2)

    def test_fault_scan_and_notification_replay_do_not_duplicate_sources(self):
        self.sample(1, 0, fault="no_flow")
        for _ in range(2):
            call_command("detect_faults", stdout=StringIO())
            call_command("process_notifications", stdout=StringIO())
        self.assertEqual(Incident.objects.count(), 1)
        self.assertEqual(Observation.objects.count(), 1)
        self.assertEqual(Notification.objects.filter(kind="incident").count(), 1)

    def test_incident_resolution_does_not_clear_device_safety_or_utility_hold(self):
        self.sample(1, 0, fault="no_flow", safety_locked=True)
        incident = Incident.objects.get()
        create_command(
            self.admin, "CW-0001", "disable", "Inspection isolation remains active.", uuid4()
        )
        services.act(
            self.admin, incident.pk, "triage", "Issue was reviewed by the utility.", uuid4()
        )
        services.act(
            self.admin,
            incident.pk,
            "verify",
            "Inspection evidence was verified.",
            uuid4(),
            verification_notes="Recorded operator inspection evidence for disposition.",
        )
        services.act(
            self.admin, incident.pk, "resolve", "Utility recorded the resolution outcome.", uuid4()
        )
        services.act(
            self.admin, incident.pk, "close", "Utility closed the service record.", uuid4()
        )
        self.assertTrue(TelemetrySnapshot.objects.get().safety_locked)
        self.assertTrue(UtilityHold.objects.get().active)


@override_settings(**BILLING_SETTINGS)
class LeakSupplyTests(BillingFixtures, TestCase):
    setUp = stage6.OperationsTests.setUp
    reading = stage6.OperationsTests.reading
    ack = stage6.OperationsTests.ack
    ack_body = stage6.OperationsTests.ack_body

    def test_suspected_leak_alone_preserves_verified_supply_eligibility(self):
        payment = self.payment(amount=2000)
        billing.process_callback(self.validated(self.event(payment)))
        grant = CreditGrant.objects.get()
        self.transport.poll()
        self.assertEqual(self.ack(self.ack_body(grant)).status_code, 200)
        DetectionRule.objects.create(
            reason="Sustained high flow with valid paid credit.",
            calibration_note="Prototype flow threshold for an accounting consistency test.",
            high_flow_seconds=10,
            min_samples=3,
            max_gap_seconds=10,
        )
        base = timezone.now()
        for seq, second in enumerate([5, 10, 15], 2):
            at = base + timedelta(seconds=second)
            total = (seq - 1) * 2500
            with patch("django.utils.timezone.now", return_value=at):
                self.transport.send(
                    self.reading(
                        seq=seq,
                        recorded_at=at.isoformat().replace("+00:00", "Z"),
                        total_ml=total,
                        total_pulses=total * 450 // 1000,
                        credit_ml=20000 - total,
                        last_applied_grant_seq=1,
                        flow_lpm="30.000",
                        pump_commanded=True,
                    )
                )
        self.assertEqual(Incident.objects.filter(category="abnormal_flow").count(), 1)
        with patch("django.utils.timezone.now", return_value=base + timedelta(seconds=16)):
            result = self.transport.poll()
        self.assertTrue(result["supply_authorized"])
        self.assertFalse(result["policy"]["reconciliation_locked"])
        self.assertFalse(UtilityHold.objects.exists())
        self.assertEqual(result["commands"], [])


@override_settings(**SETTINGS)
class IncidentConcurrencyTests(IncidentFixtures, TransactionTestCase):
    race = stage6.OperationsConcurrencyTests.race

    def setUp(self):
        self.setup_incidents()

    def test_competing_report_retries_create_one_report_and_attachment(self):
        key = uuid4()
        results = self.race(
            lambda: services.submit_report(
                self.customer,
                "CW-0001",
                "leak",
                "Customer reports water leaking at the meter.",
                key,
            )
        )
        self.assertEqual(sorted(created for _, created in results), [False, True])
        self.assertEqual(Report.objects.count(), 1)
        self.assertEqual(Incident.objects.count(), 1)

    def test_competing_assignments_with_same_key_create_one_event(self):
        report, _ = services.submit_report(
            self.customer,
            "CW-0001",
            "leak",
            "Customer reports water leaking at the meter.",
            uuid4(),
        )
        services.act(
            self.operator,
            report.incident_id,
            "triage",
            "Operator inspected and triaged the report.",
            uuid4(),
        )
        key = uuid4()
        results = self.race(
            lambda: services.act(
                self.operator,
                report.incident_id,
                "assign",
                "Technician assignment based on recorded triage.",
                key,
                technician_id=self.technician.pk,
            )
        )
        self.assertEqual(sorted(created for _, _, created in results), [False, True])
        self.assertEqual(IncidentEvent.objects.filter(action="assign").count(), 1)
