from datetime import UTC, datetime, timedelta
from io import StringIO
from unittest.mock import patch
from uuid import uuid4

from apps.billing import services as billing
from apps.billing.models import CreditGrant
from apps.devices.services import decide_claim, lifecycle
from apps.notifications.models import Notification, WarningState
from apps.notifications.services import incident_update, refresh_notifications
from apps.notifications.usage import usage
from apps.operations import services as operations
from apps.operations.serializers import AckSerializer
from apps.operations.services import create_command
from apps.telemetry.models import Telemetry
from apps.telemetry.serializers import TelemetryInputSerializer
from apps.telemetry.services import ingest, mark_offline_devices
from common.periods import window
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from tests import test_operations as stage6
from tests.test_billing import SETTINGS, BillingFixtures
from tests.test_devices import PROOF
from tests.test_telemetry import TelemetryFixtures


@override_settings(**SETTINGS)
class NotificationTests(BillingFixtures, TestCase):
    setUp = stage6.OperationsTests.setUp
    reading = stage6.OperationsTests.reading
    paid = stage6.OperationsTests.paid
    ack_body = stage6.OperationsTests.ack_body
    ack = stage6.OperationsTests.ack

    def customer_client(self, user=None):
        return TelemetryFixtures.user_client(self, user or self.customer)

    def apply(self, **changes):
        grant = self.paid()
        self.transport.poll()
        response = self.ack(self.ack_body(grant, **changes))
        self.assertEqual(response.status_code, 200, response.data)
        return grant

    def report(self, seq, credit, total, grant_seq=1, **changes):
        return self.transport.send(
            self.reading(
                seq=seq,
                credit_ml=credit,
                total_ml=total,
                last_applied_grant_seq=grant_seq,
                **changes,
            )
        )

    def count(self, kind):
        return Notification.objects.filter(kind=kind).count()

    def test_5_liters_warns_once_at_500_ml_then_zero(self):
        self.apply()
        self.report(2, 501, 4499)
        self.assertEqual(self.count("low_credit"), 0)
        self.report(3, 500, 4500)
        self.report(4, 400, 4600)
        self.assertEqual(self.count("low_credit"), 1)
        self.report(5, 0, 5000)
        self.report(6, 0, 5000)
        self.assertEqual(self.count("zero_credit"), 1)
        self.assertEqual(self.count("topup_applied"), 1)
        notification = Notification.objects.get(kind="zero_credit")
        self.assertEqual(notification.target["screen"], "purchase")
        self.assertEqual(notification.target["meter_id"], "CW-0001")
        self.assertNotIn("closed", notification.message)

    def test_single_jump_to_zero_emits_both_alerts_once_under_replay(self):
        self.apply()
        payload = self.reading(seq=2, credit_ml=0, total_ml=5000, last_applied_grant_seq=1)
        self.transport.send(payload)
        self.transport.send(payload)
        for _ in range(3):
            refresh_notifications()
        self.assertEqual(self.count("low_credit"), 1)
        self.assertEqual(self.count("zero_credit"), 1)
        self.assertEqual(self.count("topup_applied"), 1)

    def test_topup_with_one_liter_remaining_sets_six_liter_baseline(self):
        self.apply()
        self.report(2, 1000, 4000)
        self.apply(total_ml=4000, credit_ml=6000, credit_after_apply_ml=6000)
        self.assertEqual(WarningState.objects.get().baseline_ml, 6000)
        self.report(3, 601, 9399, 2)
        self.assertEqual(self.count("low_credit"), 0)
        self.report(4, 600, 9400, 2)
        self.assertEqual(self.count("low_credit"), 1)
        self.assertEqual(Notification.objects.get(kind="low_credit").data["threshold_ml"], 600)

    def test_new_topup_rearms_alerts_and_survives_job_reruns(self):
        self.apply()
        self.report(2, 500, 4500)
        self.apply(total_ml=4500, credit_ml=5500, credit_after_apply_ml=5500)
        self.report(3, 550, 9450, 2)
        refresh_notifications()
        self.assertEqual(self.count("low_credit"), 2)
        self.assertEqual(WarningState.objects.get().baseline_ml, 5500)

    def test_acknowledgement_alone_establishes_baseline_and_low_alert(self):
        self.apply(total_ml=4600, total_ml_at_apply=0, credit_ml=400, credit_after_apply_ml=5000)
        self.assertEqual(WarningState.objects.get().baseline_ml, 5000)
        self.assertEqual(self.count("low_credit"), 1)
        self.assertEqual(self.count("zero_credit"), 0)

    def test_duplicate_ack_does_not_reset_baseline_or_read_state(self):
        grant = self.paid()
        self.transport.poll()
        body = self.ack_body(grant)
        self.ack(body)
        self.report(2, 500, 4500)
        notification = Notification.objects.get(kind="low_credit")
        self.customer_client().post(f"/api/v1/notifications/{notification.pk}/read/", {})
        self.ack(body)
        refresh_notifications()
        self.assertEqual(self.count("low_credit"), 1)
        notification.refresh_from_db()
        self.assertIsNotNone(notification.read_at)

    def test_known_telemetry_ahead_of_ack_waits_for_verified_credit(self):
        grant = self.paid()
        self.transport.poll()
        self.report(2, 500, 4500)
        self.assertEqual(Notification.objects.count(), 0)
        self.assertEqual(
            self.ack(
                self.ack_body(
                    grant,
                    total_ml=4500,
                    total_ml_at_apply=0,
                    credit_ml=500,
                    credit_after_apply_ml=5000,
                )
            ).status_code,
            200,
        )
        self.assertEqual(self.count("low_credit"), 1)

    def test_initial_zero_and_unbacked_credit_do_not_alert(self):
        self.assertEqual(Notification.objects.count(), 0)
        self.report(2, 500, 0, grant_seq=1)
        refresh_notifications()
        self.assertEqual(self.count("low_credit"), 0)
        self.assertEqual(self.count("zero_credit"), 0)

    def test_rejected_grant_never_notifies_topup_applied(self):
        grant = self.paid()
        self.transport.poll()
        self.assertEqual(
            self.ack(
                self.ack_body(grant, result="rejected", reason="Local storage failed", credit_ml=0)
            ).status_code,
            200,
        )
        self.assertEqual(self.count("topup_applied"), 0)

    def test_offline_notifications_are_once_per_outage(self):
        later = timezone.now() + timedelta(seconds=60)
        with patch("apps.telemetry.services.timezone.now", return_value=later):
            mark_offline_devices()
            mark_offline_devices()
            self.assertEqual(self.count("offline"), 1)
            self.report(2, 0, 0, grant_seq=0)
        with patch(
            "apps.telemetry.services.timezone.now", return_value=later + timedelta(seconds=60)
        ):
            mark_offline_devices()
            self.assertEqual(self.count("offline"), 2)
        self.assertIn("unconfirmed", Notification.objects.filter(kind="offline").first().message)

    def test_fault_notice_is_one_per_fault_episode(self):
        self.report(2, 0, 0, 0, safety_locked=True, fault="no_flow")
        self.report(3, 0, 0, 0, safety_locked=True, fault="no_flow")
        refresh_notifications()
        self.assertEqual(self.count("incident"), 1)
        self.report(4, 0, 0, 0)
        self.report(5, 0, 0, 0, safety_locked=True, fault="no_flow")
        self.assertEqual(self.count("incident"), 2)

    def test_incident_transition_integration_deduplicates(self):
        incident = uuid4()
        assigned_event = uuid4()
        for _ in range(2):
            incident_update(
                self.installation,
                incident,
                "assigned",
                "A technician was assigned.",
                assigned_event,
            )
        incident_update(
            self.installation, incident, "resolved", "The utility resolved your incident.", uuid4()
        )
        self.assertEqual(self.count("incident"), 2)

    def test_notification_list_filters_and_read_are_owned_and_idempotent(self):
        self.apply()
        self.report(2, 0, 5000)
        customer = self.customer_client()
        result = customer.get("/api/v1/notifications/?unread=true&kind=low_credit")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.data["count"], 1)
        notification_id = result.data["results"][0]["id"]
        route = f"/api/v1/notifications/{notification_id}/read/"
        first = customer.post(route, {})
        second = customer.post(route, {})
        self.assertEqual(first.data["read_at"], second.data["read_at"])
        self.assertEqual(
            customer.get("/api/v1/notifications/unread-count/").data["unread_count"], 2
        )
        other = self.customer_client(self.other)
        self.assertEqual(other.get("/api/v1/notifications/").data["count"], 0)
        self.assertEqual(other.post(route, {}).status_code, 404)

    def test_notification_and_summary_permissions(self):
        for user in [self.admin, self.operator, self.technician]:
            client = self.customer_client(user)
            self.assertEqual(client.get("/api/v1/notifications/").status_code, 403)
            self.assertEqual(client.get("/api/v1/meters/CW-0001/summary/").status_code, 403)
        self.assertEqual(APIClient().get("/api/v1/notifications/").status_code, 401)
        self.assertEqual(self.client.get("/api/v1/notifications/").status_code, 401)

    def test_summary_separates_pending_credit_ack_balance_and_physical_feedback(self):
        grant = self.paid()
        customer = self.customer_client()
        before = customer.get("/api/v1/meters/CW-0001/summary/")
        self.assertEqual(before.status_code, 200, before.data)
        self.assertEqual(before.data["pending_credit_ml"], 5000)
        self.assertEqual(before.data["reported_credit_ml"], 0)
        self.transport.poll()
        self.ack(self.ack_body(grant))
        after = customer.get("/api/v1/meters/CW-0001/summary/").data
        self.assertEqual(after["pending_credit_ml"], 0)
        self.assertEqual(after["reported_credit_ml"], 5000)
        self.assertEqual(after["credit_source"], "acknowledgement")
        self.assertTrue(after["credit_verified"])
        self.assertFalse(after["supply_authorized"])
        self.assertEqual(after["meter"]["supply_state"], "unknown")

    def test_summary_has_current_flow_usage_and_disable_reasons(self):
        self.apply()
        self.report(2, 4000, 1000, flow_lpm="0.600", safety_locked=True)
        create_command(self.operator, "CW-0001", "disable", "Inspection hold", uuid4())
        data = self.customer_client().get("/api/v1/meters/CW-0001/summary/").data
        self.assertEqual(data["flow_lpm"], "0.600")
        self.assertIn("utility_hold", data["disable_reasons"])
        self.assertIn("local_safety_lock", data["disable_reasons"])
        self.assertEqual(data["today_usage"]["observed_volume_ml"], 1000)
        self.assertTrue(data["today_usage"]["incomplete"])

    def test_history_scope_and_notification_target_survive_reassignment(self):
        self.apply()
        self.report(2, 0, 5000)
        lifecycle(self.admin, "CW-0001", "suspend", "Handover")
        result = lifecycle(self.admin, "CW-0001", "reassign", "Verified zero balance", **PROOF)
        claim = self.service_claim(result, self.other)
        decide_claim(self.operator, claim.pk, "approve", "New owner verified")
        old_owner = self.customer_client()
        self.assertEqual(old_owner.get("/api/v1/meters/CW-0001/summary/").status_code, 404)
        self.assertEqual(
            old_owner.get("/api/v1/meters/CW-0001/usage/").data["observed_volume_ml"], 5000
        )
        self.assertEqual(
            self.customer_client(self.other)
            .get(f"/api/v1/meters/CW-0001/usage/?installation_id={self.installation.pk}")
            .status_code,
            404,
        )
        notifications = old_owner.get("/api/v1/notifications/").data["results"]
        self.assertTrue(all(row["target"]["screen"] == "notification" for row in notifications))
        new_owner = self.customer_client(self.other)
        self.assertEqual(new_owner.get("/api/v1/notifications/").data["count"], 0)
        data = new_owner.get("/api/v1/meters/CW-0001/summary/").data
        self.assertIsNone(data["reported_credit_ml"])
        self.assertEqual(data["today_usage"]["reading_count"], 0)
        self.assertEqual(old_owner.get("/api/v1/payments/").data["count"], 1)
        self.assertEqual(new_owner.get("/api/v1/payments/").data["count"], 0)

    def test_strict_filters_and_privacy_profile(self):
        client = self.customer_client()
        for path in [
            "notifications/?recipient=else",
            "meters/CW-0001/summary/?timezone=bad/zone",
            "meters/CW-0001/usage/?period=year",
            "meters/CW-0001/usage/?date=bad",
            "payments/?date=2026-12-13",
            "payments/?period=day&created_from=2026-12-13T00:00:00Z",
        ]:
            self.assertEqual(client.get("/api/v1/" + path).status_code, 400)
        privacy = client.get("/api/v1/customer/privacy/")
        self.assertEqual(privacy.status_code, 200)
        self.assertEqual(privacy.data["profile"]["id"], str(self.customer.pk))
        self.assertNotIn("password", privacy.data["profile"])

    def test_payment_period_is_half_open_and_keeps_owner_scope(self):
        anchor = timezone.now().astimezone(UTC).replace(
            hour=21, minute=59, second=0, microsecond=0
        ) + timedelta(days=1)
        with patch("apps.billing.services.timezone.now", return_value=anchor):
            first = self.payment()
        with patch(
            "apps.billing.services.timezone.now", return_value=anchor + timedelta(minutes=1)
        ):
            self.payment()
        data = (
            self.customer_client()
            .get(
                f"/api/v1/payments/?period=day&date={anchor.date().isoformat()}&timezone=Africa/Kigali"
            )
            .data
        )
        self.assertEqual(data["count"], 1)
        self.assertEqual(data["results"][0]["id"], str(first.pk))
        self.assertEqual(data["window"]["end"], anchor.replace(hour=22, minute=0))

    def test_notification_replay_command_is_idempotent(self):
        self.apply()
        self.report(2, 0, 5000)
        for _ in range(2):
            call_command("process_notifications", stdout=StringIO())
        self.assertEqual(Notification.objects.count(), 3)

    def test_notification_failure_rolls_back_reading_and_warning_flags(self):
        self.apply()
        payload = self.reading(seq=2, credit_ml=0, total_ml=5000, last_applied_grant_seq=1)
        with patch(
            "apps.notifications.services.publish", side_effect=RuntimeError("Simulated failure")
        ):
            with self.assertRaises(RuntimeError):
                self.transport.send(payload)
        self.assertFalse(Telemetry.objects.filter(seq=2).exists())
        self.assertFalse(WarningState.objects.get().low_sent)
        self.transport.send(payload)
        self.assertEqual(self.count("low_credit"), 1)
        self.assertEqual(self.count("zero_credit"), 1)

    def test_notification_source_and_read_receipt_are_immutable(self):
        self.apply()
        notification = Notification.objects.get()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Notification.objects.filter(pk=notification.pk).update(recipient=self.other)
        self.customer_client().post(f"/api/v1/notifications/{notification.pk}/read/", {})
        with self.assertRaises(IntegrityError), transaction.atomic():
            Notification.objects.filter(pk=notification.pk).update(read_at=None)


@override_settings(**SETTINGS)
class NotificationConcurrencyTests(BillingFixtures, TransactionTestCase):
    setUp = stage6.OperationsConcurrencyTests.setUp
    race = stage6.OperationsConcurrencyTests.race

    def test_competing_zero_readings_create_one_pair_of_alerts(self):
        payment = self.payment()
        billing.process_callback(self.validated(self.event(payment)))
        grant = CreditGrant.objects.get()
        operations.poll_work(self.principal)
        ack = AckSerializer(data=stage6.OperationsTests.ack_body(self, grant))
        ack.is_valid(raise_exception=True)
        operations.acknowledge(self.principal, ack.validated_data)
        reading = TelemetryInputSerializer(
            data=TelemetryFixtures.payload(
                self, seq=2, total_ml=5000, credit_ml=0, last_applied_grant_seq=1
            )
        )
        reading.is_valid(raise_exception=True)
        results = self.race(lambda: ingest(self.principal, reading.validated_data))
        self.assertEqual(sorted(row["duplicate"] for row in results), [False, True])
        self.assertEqual(Notification.objects.filter(kind="low_credit").count(), 1)
        self.assertEqual(Notification.objects.filter(kind="zero_credit").count(), 1)


class WindowTests(SimpleTestCase):
    def test_out_of_range_date_is_validation_error(self):
        with self.assertRaises(ValidationError):
            window("day", datetime(9999, 12, 31).date())

    def test_kigali_day_week_and_month_boundaries(self):
        selected = datetime(2026, 12, 13).date()
        self.assertEqual(window("day", selected)["start"], datetime(2026, 12, 12, 22, tzinfo=UTC))
        self.assertEqual(window("week", selected)["start"], datetime(2026, 12, 6, 22, tzinfo=UTC))
        self.assertEqual(window("month", selected)["end"], datetime(2026, 12, 31, 22, tzinfo=UTC))

    def test_dst_day_uses_local_midnights(self):
        bounds = window("day", datetime(2026, 3, 8).date(), "America/New_York")
        self.assertEqual((bounds["end"] - bounds["start"]).total_seconds(), 23 * 3600)


@override_settings(**SETTINGS)
class UsageTests(BillingFixtures, TestCase):
    def setUp(self):
        self.setup_billing()
        self.bounds = window("day", datetime(2026, 12, 12).date())
        self.installation.valid_from = self.bounds["start"] - timedelta(days=1)
        self.installation.save(update_fields=["valid_from"])
        self.boot = uuid4()

    def row(self, seq, stamp, total, residual=0):
        return Telemetry.objects.create(
            device_id="CW-0001",
            installation=self.installation,
            boot_id=self.boot,
            boot_counter=1,
            seq=seq,
            recorded_at=stamp,
            received_at=stamp or timezone.now(),
            total_pulses=total,
            total_ml=total,
            residual_ml=residual,
            credit_ml=0,
            last_applied_grant_seq=0,
            flow_lpm=0,
            pump_commanded=False,
            pump_observed=None,
            safety_locked=False,
            fault=None,
            firmware_version="usage-test",
            payload_hash="0" * 64,
        )

    def test_cumulative_volume_residual_and_missing_boundaries_are_explicit(self):
        self.row(1, self.bounds["start"] + timedelta(hours=1), 1000)
        self.row(2, self.bounds["start"] + timedelta(hours=2), 3020, 20)
        result = usage(self.installation, self.bounds)
        self.assertEqual(result["observed_volume_ml"], 2020)
        self.assertEqual(result["chargeable_volume_ml"], 2000)
        self.assertEqual(result["residual_volume_ml"], 20)
        self.assertIn("missing_boundary_readings", result["reasons"])
        self.assertIn("telemetry_gap", result["reasons"])

    def test_empty_period_does_not_claim_zero_usage_is_complete(self):
        result = usage(self.installation, self.bounds)
        self.assertEqual(result["observed_volume_ml"], 0)
        self.assertTrue(result["incomplete"])
        self.assertIn("no_measurements", result["reasons"])

    def test_unsynchronized_and_regressing_timestamps_are_flagged(self):
        self.row(1, None, 0)
        self.row(2, self.bounds["start"] + timedelta(hours=2), 100)
        self.row(3, self.bounds["start"] + timedelta(hours=1), 200)
        # Put the unsynchronized reading's server timestamp in the selected period.
        Telemetry.objects.filter(seq=1).update(received_at=self.bounds["start"])
        result = usage(self.installation, self.bounds)
        self.assertIn("unsynchronized_clock", result["reasons"])
        self.assertIn("inconsistent_observation_time", result["reasons"])

    def test_cross_midnight_volume_is_not_invented_in_day_buckets(self):
        bounds = window("week", datetime(2026, 12, 12).date())
        midnight = self.bounds["start"]
        self.row(1, midnight - timedelta(minutes=1), 100)
        self.row(2, midnight + timedelta(minutes=1), 1100)
        result = usage(self.installation, bounds)
        self.assertEqual(result["observed_volume_ml"], 1000)
        self.assertEqual(result["unallocated_daily_volume_ml"], 1000)
        self.assertIn("unallocated_day_boundary_interval", result["reasons"])

    def test_closing_boundary_does_not_double_count_next_day(self):
        self.row(1, self.bounds["start"], 0)
        self.row(2, self.bounds["end"], 1000)
        result = usage(self.installation, self.bounds)
        self.assertEqual(result["observed_volume_ml"], 1000)
        self.assertEqual(result["days"][0]["observed_volume_ml"], 1000)
        self.assertNotIn("missing_boundary_readings", result["reasons"])
