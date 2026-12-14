import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from apps.telemetry.models import Telemetry, TelemetrySnapshot
from django.conf import settings
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings
from simulators.device import HTTPTransport, RetryableError, Simulator, SimulatorError, state_lock

from tests.test_devices import FAST_HASHERS
from tests.test_telemetry import TelemetryFixtures


class SimulatorTests(SimpleTestCase):
    def setUp(self):
        self.base = Path(settings.BASE_DIR) / ".local"
        self.temporary = TemporaryDirectory(prefix="sim-test-", dir=self.base)
        self.path = Path(self.temporary.name) / "state.json"

    def tearDown(self):
        assert self.path.parent.resolve().is_relative_to(self.base.resolve())
        self.temporary.cleanup()

    def test_reboot_restores_credit_counters_queue_and_new_boot_identity(self):
        first = Simulator(self.path, "CW-0001", initial_credit_ml=1000)
        payload = first.record(300)
        reboot = Simulator(self.path, "CW-0001")
        self.assertEqual(reboot.state["boot_counter"], 2)
        self.assertNotEqual(reboot.state["boot_id"], payload["boot_id"])
        self.assertEqual(reboot.state["credit_ml"], 700)
        self.assertEqual(reboot.state["total_ml"], 300)
        self.assertEqual(reboot.state["queue"], [payload])
        self.assertEqual(reboot.record(200)["seq"], 1)
        self.assertEqual(reboot.state["total_ml"], 500)

    def test_local_cutoff_never_makes_credit_negative(self):
        simulator = Simulator(self.path, "CW-0001", initial_credit_ml=500)
        payload = simulator.record(1000)
        self.assertEqual(payload["credit_ml"], 0)
        self.assertEqual(payload["total_ml"], 500)
        self.assertFalse(payload["pump_commanded"])
        self.assertEqual(simulator.record(1000)["total_ml"], 500)

    def test_queue_is_bounded_and_cumulative_measurement_survives_dropped_history(self):
        simulator = Simulator(self.path, "CW-0001", initial_credit_ml=1000, queue_limit=2)
        for _ in range(3):
            simulator.record(100)
        self.assertEqual(len(simulator.state["queue"]), 2)
        self.assertEqual(simulator.state["dropped_readings"], 1)
        self.assertEqual(simulator.state["queue"][-1]["total_ml"], 300)

    def test_corruption_and_meter_mismatch_never_silently_reset_state(self):
        simulator = Simulator(self.path, "CW-0001", initial_credit_ml=1000)
        simulator.record(100)
        original = self.path.read_bytes()
        with self.assertRaises(SimulatorError):
            Simulator(self.path, "CW-0002")
        self.assertEqual(self.path.read_bytes(), original)
        envelope = json.loads(original)
        envelope["state"]["credit_ml"] = 999999
        self.path.write_text(json.dumps(envelope), encoding="utf-8")
        corrupt = self.path.read_bytes()
        with self.assertRaises(SimulatorError):
            Simulator(self.path, "CW-0001")
        self.assertEqual(self.path.read_bytes(), corrupt)

    def test_failed_requests_keep_exact_payload_and_counters_for_retry(self):
        simulator = Simulator(self.path, "CW-0001", initial_credit_ml=500)
        payload = simulator.record(100)

        class BrokenTransport:
            def send(self, data):
                raise RetryableError()

        with self.assertRaises(RetryableError):
            simulator.flush(BrokenTransport(), retries=0)
        reboot = Simulator(self.path, "CW-0001")
        self.assertEqual(reboot.state["queue"], [payload])
        self.assertEqual(reboot.state["credit_ml"], 400)

    def test_retry_after_is_respected_without_regenerating_event(self):
        simulator = Simulator(self.path, "CW-0001")
        payload = simulator.record()
        sleeps, sent = [], []

        class Transport:
            def send(self, data):
                sent.append(data)
                if len(sent) == 1:
                    raise RetryableError(10)
                return {"accepted": True}

        simulator.flush(Transport(), sleep=sleeps.append)
        self.assertGreaterEqual(sleeps[0], 10)
        self.assertEqual(sent, [payload, payload])
        self.assertEqual(simulator.state["queue"], [])

    def test_http_requires_explicit_loopback_opt_in(self):
        credential = "CW-0001." + "x" * 43
        for url in (
            "http://127.0.0.1:8000/api/v1/",
            "http://example.com/api/v1/",
            "https://user:pass@example.com/",
        ):
            with self.assertRaises(SimulatorError):
                HTTPTransport(url, credential)
        HTTPTransport("http://127.0.0.1:8000/api/v1/", credential, True)
        with self.assertRaises(SimulatorError):
            HTTPTransport("http://example.com/", credential, True)

    def test_single_process_state_lock(self):
        with state_lock(self.path), self.assertRaises(SimulatorError), state_lock(self.path):
            pass

    def test_poll_retries_throttling_and_honors_retry_after(self):
        transport = HTTPTransport("https://localhost/api/v1/", "CW-0001." + "x" * 43)
        with (
            patch.object(
                transport,
                "request",
                side_effect=[RetryableError(10), {"grants": [], "commands": []}],
            ),
            patch("simulators.device.time.sleep") as sleep,
        ):
            self.assertEqual(transport.poll()["grants"], [])
            self.assertGreaterEqual(sleep.call_args.args[0], 10)


@override_settings(DEBUG=True, PASSWORD_HASHERS=FAST_HASHERS)
class SimulatorIntegrationTests(TelemetryFixtures, TestCase):
    def setUp(self):
        cache.clear()
        self.setup_device()
        self.base = Path(settings.BASE_DIR) / ".local"
        self.temporary = TemporaryDirectory(prefix="sim-api-test-", dir=self.base)
        self.path = Path(self.temporary.name) / "state.json"

    def tearDown(self):
        assert self.path.parent.resolve().is_relative_to(self.base.resolve())
        self.temporary.cleanup()

    def adapter(self, lose_first=False):
        owner = self

        class Transport:
            calls = 0

            def send(self, data):
                self.calls += 1
                response = owner.send(data)
                owner.assertEqual(response.status_code, 200, response.content)
                if lose_first and self.calls == 1:
                    raise RetryableError()
                return response.data

        return Transport()

    def test_lost_acknowledgement_retries_do_not_duplicate_consumption(self):
        simulator = Simulator(self.path, "CW-0001", initial_credit_ml=1000)
        simulator.record(100)
        simulator.flush(self.adapter(lose_first=True), sleep=lambda _: None)
        self.assertEqual(Telemetry.objects.count(), 1)
        self.assertEqual(TelemetrySnapshot.objects.get().total_ml, 100)
        self.assertEqual(simulator.state["credit_ml"], 900)

    def test_offline_reboot_and_out_of_order_flush_preserve_latest(self):
        offline = Simulator(self.path, "CW-0001", initial_credit_ml=1000)
        offline.record(100)
        offline.record(100)
        online = Simulator(self.path, "CW-0001")
        online.record(100)
        transport = self.adapter()
        online.flush(transport, newest_first=True)
        online.replay(transport)
        self.assertEqual(Telemetry.objects.count(), 3)
        self.assertEqual(TelemetrySnapshot.objects.get().boot_counter, 2)
        self.assertEqual(TelemetrySnapshot.objects.get().total_ml, 300)
        self.assertEqual(TelemetrySnapshot.objects.get().credit_ml, 700)
        self.assertEqual(online.state["queue"], [])
