import hashlib
import hmac
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from io import StringIO
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from apps.accounts.services import login, update_account
from apps.billing import services
from apps.billing.models import (
    CallbackAnomaly,
    CreditGrant,
    LedgerEntry,
    MeterGrantSequence,
    Payment,
    PaymentException,
    ProviderEvent,
    Tariff,
)
from apps.billing.serializers import CallbackSerializer
from apps.devices.services import lifecycle
from django.core.cache import cache
from django.core.management import call_command
from django.db import IntegrityError, close_old_connections, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.exceptions import APIException
from rest_framework.test import APIClient

from tests.test_devices import FAST_HASHERS, PASSWORD, DeviceFixtures

PROVIDER_SECRET = "test-only-provider-secret-not-a-live-key-12893"
SETTINGS = {
    "DEBUG": True,
    "MOCK_PAYMENTS_ENABLED": True,
    "MOCK_PAYMENT_SECRET": PROVIDER_SECRET,
    "PASSWORD_HASHERS": FAST_HASHERS,
}


class BillingFixtures(DeviceFixtures):
    def setup_billing(self):
        self.make_users()
        self.provisioned, self.claim, self.installation = self.approved()
        self.tariff = services.create_tariff(self.admin, 100, "Demo price for tests.")

    def payment(self, amount=500, key=None):
        return services.create_payment(self.customer, "CW-0001", amount, key or uuid4())[0]

    def event(self, payment, **changes):
        return {
            "event_id": str(uuid4()),
            "provider_ref": payment.provider_ref,
            "status": "successful",
            "amount_rwf": payment.amount_rwf,
            "currency": "RWF",
            **changes,
        }

    def validated(self, event):
        serializer = CallbackSerializer(data=event)
        serializer.is_valid(raise_exception=True)
        return serializer.validated_data


@override_settings(**SETTINGS)
class BillingAPITests(BillingFixtures, TestCase):
    def setUp(self):
        cache.clear()
        self.setup_billing()
        self.client = APIClient()
        self.as_user(self.customer)

    def as_user(self, user):
        self.client.credentials(
            HTTP_AUTHORIZATION="Bearer " + login(user.phone, PASSWORD)["access"]
        )

    def post(self, path, body, **headers):
        return self.client.post("/api/v1/" + path + "/", body, format="json", **headers)

    def get(self, path, **query):
        return self.client.get("/api/v1/" + path + "/", query)

    def callback(
        self, payload, stamp=None, secret=PROVIDER_SECRET, raw=None, signature=None, **headers
    ):
        raw = (
            raw
            if raw is not None
            else json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        )
        stamp = str(int(time.time()) if stamp is None else stamp)
        signature = (
            signature
            or hmac.new(secret.encode(), stamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
        )
        return self.client.post(
            "/api/v1/payments/webhook/",
            raw,
            content_type="application/json",
            HTTP_X_MOCK_TIMESTAMP=stamp,
            HTTP_X_MOCK_SIGNATURE=signature,
            **headers,
        )

    def test_preview_and_success_create_one_exact_credit_grant_and_receipt(self):
        preview = self.post("payments/preview", {"meter_id": "CW-0001", "amount_rwf": 500})
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.data["volume_ml"], 5000)
        response = self.post(
            "payments/mock",
            {"meter_id": "CW-0001", "amount_rwf": 500, "tariff_version": self.tariff.pk},
            HTTP_IDEMPOTENCY_KEY=str(uuid4()),
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.data["credit_status"], "payment_pending")
        self.assertIn("/checkout/", response.data["checkout_url"])
        payment = Payment.objects.get(pk=response.data["id"])
        self.assertEqual(self.callback(self.event(payment)).status_code, 200)
        grant = CreditGrant.objects.get()
        self.assertEqual(grant.amount_ml, 5000)
        self.assertEqual(grant.sequence, 1)
        self.assertEqual(grant.installation_id, self.installation.pk)
        self.assertEqual(LedgerEntry.objects.get().amount_rwf, 500)
        receipt = self.get(f"payments/{payment.pk}/receipt")
        self.assertEqual(receipt.status_code, 200)
        self.assertEqual(receipt.data["status"], "successful")
        self.assertEqual(receipt.data["credit_status"], "credit_pending")
        self.assertTrue(receipt.data["money_received"])
        self.assertIsNone(receipt.data["grant"]["applied_at"])
        pending = self.get("meters/CW-0001/credit")
        self.assertEqual(pending.data["pending_credit_ml"], 5000)
        self.assertIsNone(pending.data["reported_credit_ml"])
        self.assertFalse(pending.data["supply_authorized"])

    def test_pending_and_failed_callbacks_never_issue_credit(self):
        payment = self.payment()
        for status in ("pending", "failed"):
            self.assertEqual(self.callback(self.event(payment, status=status)).status_code, 200)
        self.assertFalse(CreditGrant.objects.exists())
        self.assertFalse(LedgerEntry.objects.exists())
        self.assertEqual(self.get(f"payments/{payment.pk}/receipt").status_code, 409)
        self.assertEqual(self.get(f"payments/{payment.pk}").data["status"], "failed")

    def test_exact_and_new_event_duplicate_success_never_double_credit(self):
        payment = self.payment()
        event = self.event(payment)
        first = self.callback(event)
        self.assertFalse(first.data["duplicate"])
        self.assertTrue(self.callback(event).data["duplicate"])
        self.assertTrue(self.callback(self.event(payment)).data["duplicate"])
        self.assertEqual(CreditGrant.objects.count(), 1)
        self.assertEqual(LedgerEntry.objects.count(), 1)
        self.assertEqual(MeterGrantSequence.objects.get().last_sequence, 1)
        self.assertEqual(ProviderEvent.objects.get(event_id=event["event_id"]).deliveries, 2)
        self.assertTrue(ProviderEvent.objects.get(event_id=event["event_id"]).duplicate)

    def test_idempotent_purchase_returns_original_and_conflicting_payload_fails(self):
        key = str(uuid4())
        body = {"meter_id": "CW-0001", "amount_rwf": 500}
        first = self.post("payments/mock", body, HTTP_IDEMPOTENCY_KEY=key)
        second = self.post("payments/mock", body, HTTP_IDEMPOTENCY_KEY=key)
        self.assertEqual((first.status_code, second.status_code), (201, 200))
        self.assertEqual(first.data["id"], second.data["id"])
        self.assertEqual(
            self.post(
                "payments/mock", body | {"amount_rwf": 600}, HTTP_IDEMPOTENCY_KEY=key
            ).status_code,
            409,
        )
        lifecycle(self.admin, "CW-0001", "suspend", "Hold new purchases.")
        self.assertEqual(
            self.post("payments/mock", body, HTTP_IDEMPOTENCY_KEY=key).status_code, 200
        )
        self.assertEqual(Payment.objects.count(), 1)

    def test_idempotency_key_is_customer_scoped(self):
        key = uuid4()
        self.payment(key=key)
        provisioned = self.provision("CW-0002", "SERIAL-2")
        claim = self.service_claim(provisioned, self.other)
        from apps.devices.services import decide_claim

        decide_claim(self.operator, claim.pk, "approve", "Verified second owner.")
        payment, created = services.create_payment(self.other, "CW-0002", 500, key)
        self.assertTrue(created)
        self.assertEqual(payment.customer_id, self.other.pk)
        self.assertEqual(Payment.objects.count(), 2)

    def test_amount_validation_unknown_fields_and_key_header(self):
        for amount in (0, -1, True, "500", 500.0, 1_000_001):
            self.assertEqual(
                self.post(
                    "payments/mock",
                    {"meter_id": "CW-0001", "amount_rwf": amount},
                    HTTP_IDEMPOTENCY_KEY=str(uuid4()),
                ).status_code,
                400,
            )
        for extra in (
            {"status": "successful"},
            {"customer": str(self.other.pk)},
            {"volume_ml": 999999},
        ):
            self.assertEqual(
                self.post(
                    "payments/mock",
                    {"meter_id": "CW-0001", "amount_rwf": 500, **extra},
                    HTTP_IDEMPOTENCY_KEY=str(uuid4()),
                ).status_code,
                400,
            )
        body = {"meter_id": "CW-0001", "amount_rwf": 500}
        self.assertEqual(self.post("payments/mock", body).status_code, 400)
        self.assertEqual(
            self.post("payments/mock", body, HTTP_IDEMPOTENCY_KEY="invalid").status_code, 400
        )
        self.assertFalse(Payment.objects.exists())

    def test_rounding_and_zero_volume_are_explicit(self):
        services.create_tariff(self.admin, 3, "Fractional conversion demo.")
        response = self.post("payments/preview", {"meter_id": "CW-0001", "amount_rwf": 1})
        self.assertEqual(response.data["volume_ml"], 333)
        services.create_tariff(self.admin, 1_000_000, "High-price input validation demo.")
        self.assertEqual(
            self.post("payments/preview", {"meter_id": "CW-0001", "amount_rwf": 1}).status_code, 400
        )

    def test_tariff_versions_are_immutable_scheduled_and_frozen_in_purchase(self):
        payment = self.payment()
        newer = services.create_tariff(self.admin, 200, "New demo rate.")
        self.assertEqual(self.callback(self.event(payment)).status_code, 200)
        self.assertEqual(CreditGrant.objects.get().amount_ml, 5000)
        self.assertEqual(self.get(f"payments/{payment.pk}").data["tariff_version"], self.tariff.pk)
        self.assertEqual(
            self.post(
                "payments/mock",
                {"meter_id": "CW-0001", "amount_rwf": 500, "tariff_version": self.tariff.pk},
                HTTP_IDEMPOTENCY_KEY=str(uuid4()),
            ).status_code,
            409,
        )
        when = timezone.now() + timedelta(hours=1)
        scheduled = services.create_tariff(self.admin, 300, "Scheduled demo rate.", when)
        self.assertEqual(services.current_tariff().pk, newer.pk)
        self.assertEqual(services.current_tariff(when).pk, scheduled.pk)
        for model, changes in (
            (Tariff, {"price_rwf_per_liter": 1}),
            (Payment, {"volume_ml": 9999}),
            (CreditGrant, {"amount_ml": 9999}),
            (LedgerEntry, {"amount_rwf": 1}),
        ):
            with self.assertRaises(IntegrityError), transaction.atomic():
                model.objects.all().update(**changes)
        with self.assertRaises(IntegrityError), transaction.atomic():
            LedgerEntry.objects.all().delete()

    def test_only_admin_creates_tariffs_and_backdating_is_rejected(self):
        body = {"price_rwf_per_liter": 150, "reason": "Versioned rate."}
        for user in (self.customer, self.operator, self.technician):
            self.as_user(user)
            self.assertEqual(self.post("tariffs", body).status_code, 403)
        self.as_user(self.admin)
        self.assertEqual(self.post("tariffs", body).status_code, 201)
        old = (timezone.now() - timedelta(days=1)).isoformat()
        self.assertEqual(self.post("tariffs", body | {"effective_from": old}).status_code, 400)
        self.assertEqual(
            self.client.patch("/api/v1/tariffs/", body, format="json").status_code, 405
        )

    def test_no_effective_tariff_or_disabled_provider_fails_safely(self):
        with patch("apps.billing.services.current_tariff", side_effect=services.BillingUnavailable):
            self.assertEqual(
                self.post(
                    "payments/preview", {"meter_id": "CW-0001", "amount_rwf": 500}
                ).status_code,
                503,
            )
        with self.settings(MOCK_PAYMENTS_ENABLED=False):
            self.assertEqual(
                self.post(
                    "payments/mock",
                    {"meter_id": "CW-0001", "amount_rwf": 500},
                    HTTP_IDEMPOTENCY_KEY=str(uuid4()),
                ).status_code,
                503,
            )
        self.assertFalse(Payment.objects.exists())

    def test_only_current_customer_of_active_meter_can_purchase(self):
        self.as_user(self.other)
        self.assertEqual(
            self.post("payments/preview", {"meter_id": "CW-0001", "amount_rwf": 500}).status_code,
            404,
        )
        self.as_user(self.customer)
        lifecycle(self.admin, "CW-0001", "suspend", "Utility hold.")
        self.assertEqual(
            self.post(
                "payments/mock",
                {"meter_id": "CW-0001", "amount_rwf": 500},
                HTTP_IDEMPOTENCY_KEY=str(uuid4()),
            ).status_code,
            409,
        )
        self.as_user(self.operator)
        self.assertEqual(
            self.post(
                "payments/mock",
                {"meter_id": "CW-0001", "amount_rwf": 500},
                HTTP_IDEMPOTENCY_KEY=str(uuid4()),
            ).status_code,
            403,
        )

    def test_callback_requires_correct_signature_timestamp_and_raw_bytes(self):
        payment = self.payment()
        event = self.event(payment)
        self.assertEqual(self.post("payments/webhook", event).status_code, 401)
        self.assertEqual(self.callback(event, secret="wrong-secret").status_code, 401)
        for stamp in (int(time.time()) - 301, int(time.time()) + 301):
            self.assertEqual(self.callback(event, stamp=stamp).status_code, 401)
        raw = json.dumps(event).encode()
        stamp = str(int(time.time()))
        signature = hmac.new(
            PROVIDER_SECRET.encode(), stamp.encode() + b"." + raw, hashlib.sha256
        ).hexdigest()
        self.assertEqual(
            self.callback(event, stamp=stamp, raw=raw + b" ", signature=signature).status_code, 401
        )
        self.assertFalse(ProviderEvent.objects.exists())
        self.assertFalse(CreditGrant.objects.exists())

    def test_callback_amount_currency_unknown_reference_and_replay_changes_are_flagged(self):
        payment = self.payment()
        for changes, status in (
            ({"amount_rwf": 501}, 409),
            ({"currency": "USD"}, 409),
            ({"provider_ref": "mock-unknown"}, 404),
        ):
            self.assertEqual(self.callback(self.event(payment, **changes)).status_code, status)
        event = self.event(payment)
        self.assertEqual(self.callback(event).status_code, 200)
        self.assertEqual(self.callback(event | {"amount_rwf": 999}).status_code, 409)
        self.assertEqual(CreditGrant.objects.count(), 1)
        self.assertEqual(CallbackAnomaly.objects.count(), 4)
        self.assertEqual(CreditGrant.objects.get().amount_ml, 5000)

    def test_rejected_event_duplicate_preserves_error_and_deduplicates_anomaly(self):
        payment = self.payment()
        event = self.event(payment, currency="USD")
        for _ in range(2):
            self.assertEqual(self.callback(event).status_code, 409)
        self.assertEqual(CallbackAnomaly.objects.get().occurrences, 2)
        self.assertEqual(ProviderEvent.objects.get().deliveries, 2)
        self.assertFalse(LedgerEntry.objects.exists())

    def test_terminal_states_never_roll_back(self):
        payment = self.payment()
        self.callback(self.event(payment))
        self.assertEqual(self.callback(self.event(payment, status="failed")).status_code, 409)
        payment.refresh_from_db()
        self.assertEqual(payment.status, "successful")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Payment.objects.filter(pk=payment.pk).update(
                status="pending", fulfillment="pending", completed_at=None
            )
        self.assertEqual(CreditGrant.objects.count(), 1)

    def test_expiry_is_enforced_without_job_and_late_capture_is_held(self):
        payment = self.payment()
        future = payment.expires_at + timedelta(seconds=1)
        with patch("django.utils.timezone.now", return_value=future):
            self.assertEqual(self.get(f"payments/{payment.pk}").data["status"], "expired")
            self.assertEqual(self.get(f"payments/{payment.pk}").data["fulfillment"], "none")
            self.assertEqual(self.get("payments", status="pending").data["count"], 0)
            self.assertEqual(self.get("payments", status="expired").data["count"], 1)
            self.assertEqual(self.callback(self.event(payment)).status_code, 409)
            self.assertEqual(self.callback(self.event(payment)).status_code, 409)
        payment.refresh_from_db()
        self.assertEqual(payment.status, "expired")
        self.assertEqual(payment.fulfillment, "exception")
        self.assertFalse(CreditGrant.objects.exists())
        self.assertEqual(LedgerEntry.objects.count(), 1)
        self.assertEqual(LedgerEntry.objects.get().disposition, "held")
        self.assertEqual(self.get(f"payments/{payment.pk}/receipt").status_code, 200)

    def test_expiry_command_is_repeatable_and_failed_late_callback_grants_nothing(self):
        payment = self.payment()
        with patch(
            "django.utils.timezone.now", return_value=payment.expires_at + timedelta(seconds=1)
        ):
            call_command("expire_payments", stdout=StringIO())
            call_command("expire_payments", stdout=StringIO())
            self.assertEqual(self.callback(self.event(payment, status="failed")).status_code, 409)
        self.assertFalse(LedgerEntry.objects.exists())
        self.assertFalse(CreditGrant.objects.exists())

    def test_meter_retirement_and_account_suspension_hold_capture_without_wrong_grant(self):
        payment = self.payment()
        lifecycle(self.admin, "CW-0001", "retire", "Installation removed before callback.")
        self.assertEqual(self.callback(self.event(payment)).status_code, 200)
        payment.refresh_from_db()
        self.assertEqual(payment.fulfillment, "exception")
        self.assertEqual(PaymentException.objects.get().code, "binding_ineligible")
        self.assertFalse(CreditGrant.objects.exists())
        self.assertEqual(LedgerEntry.objects.get().disposition, "held")

    def test_customer_suspension_between_checkout_and_callback_is_held(self):
        payment = self.payment()
        update_account(self.customer.pk, {"is_active": False})
        self.assertEqual(self.callback(self.event(payment)).status_code, 200)
        self.assertFalse(CreditGrant.objects.exists())
        self.assertEqual(PaymentException.objects.count(), 1)

    def test_held_payment_does_not_automatically_release_on_duplicate_callback(self):
        payment = self.payment()
        lifecycle(self.admin, "CW-0001", "suspend", "Hold during checkout.")
        self.callback(self.event(payment))
        lifecycle(self.admin, "CW-0001", "reactivate", "Hold resolved.")
        self.assertTrue(self.callback(self.event(payment)).data["duplicate"])
        self.assertFalse(CreditGrant.objects.exists())

    def test_callback_failure_rolls_back_payment_grant_counter_ledger_and_event(self):
        payment = self.payment()
        event = self.validated(self.event(payment))
        with patch(
            "apps.billing.services.received_entry", side_effect=RuntimeError("Ledger write failed")
        ):
            with self.assertRaises(RuntimeError):
                services.process_callback(event)
        payment.refresh_from_db()
        self.assertEqual(payment.status, "pending")
        for model in (CreditGrant, LedgerEntry, ProviderEvent, MeterGrantSequence):
            self.assertFalse(model.objects.exists())
        self.assertEqual(services.process_callback(event)["status"], 200)
        self.assertEqual(CreditGrant.objects.get().sequence, 1)

    def test_sequential_successful_purchases_issue_distinct_ordered_grants(self):
        for amount in (500, 1000):
            payment = self.payment(amount)
            self.assertEqual(self.callback(self.event(payment)).status_code, 200)
        self.assertEqual(
            list(CreditGrant.objects.order_by("sequence").values_list("sequence", "amount_ml")),
            [(1, 5000), (2, 10000)],
        )
        self.assertEqual(self.get("meters/CW-0001/credit").data["pending_credit_ml"], 15000)

    def test_receipts_history_checkout_and_staff_financial_data_are_scoped(self):
        payment = self.payment()
        self.callback(self.event(payment))
        self.assertEqual(self.get("payments").data["count"], 1)
        self.as_user(self.other)
        self.assertEqual(self.get("payments").data["count"], 0)
        for path in (
            f"payments/{payment.pk}",
            f"payments/{payment.pk}/receipt",
            f"payments/{payment.pk}/checkout",
            "meters/CW-0001/credit",
        ):
            self.assertEqual(self.get(path).status_code, 404)
        for user in (self.customer, self.technician):
            self.as_user(user)
            for path in (
                "billing/ledger",
                "billing/callbacks",
                "billing/anomalies",
                "billing/exceptions",
            ):
                self.assertEqual(self.get(path).status_code, 403)
        self.as_user(self.operator)
        self.assertEqual(self.get("billing/ledger").data["count"], 1)
        self.assertEqual(self.get("billing/callbacks").data["count"], 1)
        self.assertEqual(
            self.client.patch(
                f"/api/v1/payments/{payment.pk}/", {"status": "successful"}, format="json"
            ).status_code,
            405,
        )

    def test_signed_malformed_duplicate_key_nonfinite_and_oversized_bodies_are_rejected(self):
        for raw in (b'{"event_id":1,"event_id":2}', b'{"amount_rwf":NaN}', b"\xff", b"[]"):
            self.assertEqual(self.callback({}, raw=raw).status_code, 400)
        self.assertEqual(self.callback({}, raw=b" " * 16_385).status_code, 413)
        self.assertFalse(ProviderEvent.objects.exists())

    def test_history_filters_and_pending_receipt(self):
        payment = self.payment()
        self.assertEqual(
            self.get("payments", meter_id="CW-0001", status="pending").data["count"], 1
        )
        self.assertEqual(self.get("payments", status="invalid").status_code, 400)
        self.assertEqual(
            self.get(
                "payments", created_from="2026-12-14T00:00:00Z", created_to="2026-12-13T00:00:00Z"
            ).status_code,
            400,
        )
        self.assertEqual(self.get(f"payments/{payment.pk}/receipt").status_code, 409)

    def test_grants_are_not_delivered_or_marked_applied_in_stage5(self):
        self.callback(self.event(self.payment()))
        device = APIClient()
        device.credentials(HTTP_AUTHORIZATION="Device " + self.provisioned["device_credential"])
        self.assertEqual(device.get("/api/v1/device/commands/").data["grants"], [])
        self.assertEqual(CreditGrant.objects.get().state, "issued")


@override_settings(**SETTINGS)
class BillingConcurrencyTests(BillingFixtures, TransactionTestCase):
    def setUp(self):
        cache.clear()
        self.setup_billing()

    def race(self, actions):
        barrier = Barrier(2)

        def worker(action):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return action()
            except APIException as exc:
                return exc.status_code
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(worker, action) for action in actions]
            return [future.result(timeout=30) for future in futures]

    def test_concurrent_customer_retries_create_one_payment(self):
        key = uuid4()

        def create():
            return services.create_payment(self.customer, "CW-0001", 500, key)[1]

        self.assertCountEqual(self.race([create, create]), [True, False])
        self.assertEqual(Payment.objects.count(), 1)

    def test_concurrent_same_event_creates_one_grant_and_ledger(self):
        event = self.validated(self.event(self.payment()))

        def process():
            return services.process_callback(event)

        results = self.race([process, process])
        self.assertTrue(all(result["status"] == 200 for result in results))
        self.assertEqual(sum(result["duplicate"] for result in results), 1)
        self.assertEqual(CreditGrant.objects.count(), 1)
        self.assertEqual(LedgerEntry.objects.count(), 1)

    def test_concurrent_distinct_success_events_for_same_payment_issue_one_grant(self):
        payment = self.payment()
        first, second = self.validated(self.event(payment)), self.validated(self.event(payment))
        self.race(
            [lambda: services.process_callback(first), lambda: services.process_callback(second)]
        )
        self.assertEqual(CreditGrant.objects.count(), 1)
        self.assertEqual(LedgerEntry.objects.count(), 1)

    def test_concurrent_success_and_failure_have_one_terminal_outcome(self):
        payment = self.payment()
        first = self.validated(self.event(payment))
        second = self.validated(self.event(payment, status="failed"))
        results = self.race(
            [lambda: services.process_callback(first), lambda: services.process_callback(second)]
        )
        self.assertCountEqual([result["status"] for result in results], [200, 409])
        payment.refresh_from_db()
        self.assertEqual(CreditGrant.objects.count(), 1 if payment.status == "successful" else 0)

    def test_concurrent_payments_get_unique_device_sequences(self):
        first, second = self.payment(), self.payment()
        one, two = self.validated(self.event(first)), self.validated(self.event(second))
        results = self.race(
            [lambda: services.process_callback(one), lambda: services.process_callback(two)]
        )
        self.assertTrue(all(result["status"] == 200 for result in results))
        self.assertEqual(
            list(CreditGrant.objects.order_by("sequence").values_list("sequence", flat=True)),
            [1, 2],
        )

    def test_concurrent_reused_event_id_with_different_amount_accepts_only_valid_content(self):
        payment = self.payment()
        first = self.validated(self.event(payment))
        second = first | {"amount_rwf": 501}
        results = self.race(
            [lambda: services.process_callback(first), lambda: services.process_callback(second)]
        )
        self.assertLessEqual(CreditGrant.objects.count(), 1)
        self.assertEqual(ProviderEvent.objects.count(), 1)
        self.assertTrue(any(result["status"] == 409 for result in results))
