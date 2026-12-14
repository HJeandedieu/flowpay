import hashlib
import hmac
import io
import json
import urllib.error
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.conf import settings
from django.test import SimpleTestCase
from simulators.payments import MockProviderClient, ProviderError, load_event

SECRET = "test-only-separate-provider-secret-not-live"


class ProviderSimulatorTests(SimpleTestCase):
    def setUp(self):
        self.base = Path(settings.BASE_DIR) / ".local"
        self.temporary = TemporaryDirectory(prefix="provider-test-", dir=self.base)
        self.path = Path(self.temporary.name) / "event.json"

    def tearDown(self):
        assert self.path.parent.resolve().is_relative_to(self.base.resolve())
        self.temporary.cleanup()

    def test_event_survives_restart_and_rejects_changed_fields(self):
        first = load_event(self.path, "mock-0001", "successful", 500)
        second = load_event(self.path, "mock-0001", "successful", 500)
        self.assertEqual(first, second)
        self.assertNotIn(SECRET, self.path.read_text())
        with self.assertRaises(ProviderError):
            load_event(self.path, "mock-0001", "failed", 500)
        self.assertEqual(json.loads(self.path.read_text()), first)

    def test_corrupt_state_is_never_replaced(self):
        self.path.write_text("not-json")
        with self.assertRaises(ProviderError):
            load_event(self.path, "mock-0001", "successful", 500)
        self.assertEqual(self.path.read_text(), "not-json")

    def test_requires_secret_and_https_except_explicit_loopback(self):
        for url, secret in (
            ("http://example.com/api/v1/", SECRET),
            ("https://localhost/api/v1/", "short"),
            ("https://user:pass@example.com/", SECRET),
        ):
            with self.assertRaises(ProviderError):
                MockProviderClient(url, secret)
        MockProviderClient("http://127.0.0.1:8000/api/v1/", SECRET, True)

    def test_lost_reply_retries_same_body_with_fresh_signature(self):
        client = MockProviderClient("https://localhost/api/v1/", SECRET)
        event = load_event(self.path, "mock-0001", "successful", 500)
        requests, sleeps = [], []

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self, count):
                return b'{"received":true,"duplicate":true}'

        class Opener:
            def open(self, request, timeout):
                requests.append(request)
                if len(requests) == 1:
                    raise urllib.error.URLError("lost acknowledgement")
                return Response()

        client.opener = Opener()
        with patch("simulators.payments.time.time", side_effect=[1000, 1001]):
            self.assertTrue(client.send(event, sleep=sleeps.append)["duplicate"])
        self.assertEqual(requests[0].data, requests[1].data)
        self.assertNotEqual(
            requests[0].get_header("X-mock-timestamp"), requests[1].get_header("X-mock-timestamp")
        )
        for request in requests:
            stamp = request.get_header("X-mock-timestamp")
            signature = hmac.new(
                SECRET.encode(), stamp.encode() + b"." + request.data, hashlib.sha256
            ).hexdigest()
            self.assertEqual(request.get_header("X-mock-signature"), signature)
        self.assertEqual(len(sleeps), 1)

    def test_permanent_rejection_does_not_retry_or_discard_event(self):
        client = MockProviderClient("https://localhost/api/v1/", SECRET)
        event = load_event(self.path, "mock-0001", "successful", 500)
        error = urllib.error.HTTPError(client.url, 409, "Conflict", {}, io.BytesIO())
        with patch.object(client.opener, "open", side_effect=error) as opener:
            with self.assertRaises(ProviderError):
                client.send(event, sleep=lambda _: None)
            self.assertEqual(opener.call_count, 1)
        self.assertEqual(json.loads(self.path.read_text()), event)
