import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock
from urllib.error import HTTPError

from gpu.providers.lifecycle import (
    JsonTransport,
    ProviderError,
    RentalLimits,
    RentalSpec,
    RunPodAdapter,
    VastAdapter,
    read_secret,
)


class Response:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode()

    def read(self, size):
        return self.payload

    def __enter__(self):
        return self

    def __exit__(self, *unused):
        return False


class EmptyResponse(Response):
    def __init__(self):
        self.payload = b""


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.spec = RentalSpec(
            name="cozy-modules-gpu-test",
            gpu="NVIDIA RTX A4000",
            image="nvidia/cuda:12.4.1-base-ubuntu22.04",
            disk_gb=10,
            limits=RentalLimits(max_hourly_usd=0.50, max_total_usd=1.0, ttl_minutes=30),
        )

    def transport(self, payload):
        opener = Mock()
        opener.open.return_value = Response(payload)
        return JsonTransport("https://provider.invalid", "secret", opener), opener

    def test_rejects_budget_that_exceeds_total(self):
        limits = RentalLimits(max_hourly_usd=20, max_total_usd=1, ttl_minutes=60)
        with self.assertRaises(ProviderError):
            limits.validate()

    def test_vast_offer_query_applies_hard_hourly_cap(self):
        transport, opener = self.transport({"offers": [{"id": 10}]})
        offers = VastAdapter(transport).search_offers(self.spec)
        self.assertEqual(offers, [{"id": 10}])
        url = opener.open.call_args.args[0].full_url
        self.assertIn("dph_total", url)
        self.assertNotIn("secret", url)

    def test_vast_launch_and_destroy_require_confirmation(self):
        transport, opener = self.transport({"success": True, "new_contract": 42})
        self.assertEqual(VastAdapter(transport).launch(7, self.spec), 42)
        request = opener.open.call_args.args[0]
        self.assertEqual(request.get_method(), "PUT")
        self.assertTrue(request.full_url.endswith("/api/v0/asks/7/"))
        transport, opener = self.transport({"success": True})
        VastAdapter(transport).destroy(42)
        self.assertEqual(opener.open.call_args.args[0].get_method(), "DELETE")

    def test_vast_execution_accepts_only_bounded_single_line_commands(self):
        transport, _ = self.transport({"result_url": "https://logs.invalid/result"})
        self.assertEqual(VastAdapter(transport).execute(42, "nvidia-smi"), "https://logs.invalid/result")
        with self.assertRaises(ProviderError):
            VastAdapter(transport).execute(42, "first\nsecond")

    def test_runpod_launch_uses_idempotency_and_stop_at(self):
        transport, opener = self.transport({"id": "abc123"})
        self.assertEqual(
            RunPodAdapter(transport).launch(self.spec, start_ssh=True, command="sleep infinity", ports=("8000/http",)),
            "abc123",
        )
        request = opener.open.call_args.args[0]
        self.assertEqual(request.get_method(), "POST")
        self.assertTrue(request.full_url.endswith("/v2/pods"))
        self.assertTrue(request.get_header("Idempotency-key"))
        payload = json.loads(request.data)
        self.assertIn("stopAt", payload)
        self.assertEqual(payload["gpu"]["count"], 1)
        self.assertTrue(payload["startSsh"])
        self.assertEqual(payload["cmd"], ["sleep infinity"])
        self.assertEqual(payload["ports"], ["22/tcp", "8000/http"])

    def test_runpod_rejects_unexpected_pod_identifier(self):
        transport, _ = self.transport({})
        with self.assertRaises(ProviderError):
            RunPodAdapter(transport).destroy("../other")

    def test_runpod_accepts_empty_delete_response(self):
        opener = Mock()
        opener.open.return_value = EmptyResponse()
        RunPodAdapter(JsonTransport("https://provider.invalid", "secret", opener)).destroy("abc123")

    def test_runpod_ssh_key_replacement_rejects_invalid_key(self):
        transport, _ = self.transport({})
        with self.assertRaises(ProviderError):
            RunPodAdapter(transport).replace_ssh_keys(["not a public key"])

    def test_secret_reader_enforces_private_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "key"
            path.write_text("token")
            path.chmod(0o600)
            self.assertEqual(read_secret(path), "token")
            path.chmod(0o644)
            with self.assertRaises(ProviderError):
                read_secret(path)

    def test_http_error_keeps_safe_detail_and_drops_token_like_text(self):
        opener = Mock()
        opener.open.side_effect = HTTPError("https://provider.invalid", 400, "Bad", {}, io.BytesIO(b'{"message":"invalid GPU"}'))
        with self.assertRaisesRegex(ProviderError, "invalid GPU"):
            JsonTransport("https://provider.invalid", "secret", opener).request("GET", "/bad")
        opener.open.side_effect = HTTPError("https://provider.invalid", 400, "Bad", {}, io.BytesIO(b'{"message":"token bad"}'))
        with self.assertRaisesRegex(ProviderError, r"HTTP 400\."):
            JsonTransport("https://provider.invalid", "secret", opener).request("GET", "/bad")


if __name__ == "__main__":
    unittest.main()
