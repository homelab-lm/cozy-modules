import io
import json
import unittest
from unittest.mock import Mock
from urllib.error import HTTPError

from gpu.providers.lifecycle import ProviderError
from gpu.providers.openai_consumer import InferenceEndpoint, OpenAIConsumer


class Response:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode()

    def read(self, size):
        return self.payload

    def __enter__(self):
        return self

    def __exit__(self, *unused):
        return False


class OpenAIConsumerTests(unittest.TestCase):
    def endpoint(self, base_url="https://provider.example/v1"):
        return InferenceEndpoint(base_url, "tiny-model")

    def consumer(self, responses):
        opener = Mock()
        opener.open.side_effect = [Response(item) for item in responses]
        return OpenAIConsumer(self.endpoint(), "secret", opener), opener

    def test_normalizes_v1_and_uses_bearer_auth(self):
        consumer, opener = self.consumer([{"data": [{"id": "tiny-model"}]}])
        self.assertEqual(consumer.list_models(), ["tiny-model"])
        request = opener.open.call_args.args[0]
        self.assertEqual(request.full_url, "https://provider.example/v1/models")
        self.assertEqual(request.get_header("Authorization"), "Bearer secret")

    def test_runs_small_chat_completion(self):
        consumer, opener = self.consumer(
            [{"data": [{"id": "tiny-model"}]}, {"id": "chat-1", "model": "tiny-model", "choices": [{"message": {"content": "healthy"}}]}]
        )
        self.assertIn("tiny-model", consumer.list_models())
        result = consumer.chat("Reply with healthy.", max_tokens=8)
        self.assertEqual(result.content, "healthy")
        request = opener.open.call_args.args[0]
        self.assertEqual(json.loads(request.data)["max_tokens"], 8)
        self.assertNotIn("secret", request.data.decode())

    def test_rejects_unsafe_endpoint(self):
        for url in ("http://provider.example/v1", "https://token@provider.example/v1", "https://provider.example/other"):
            with self.assertRaises(ProviderError):
                self.endpoint(url).validate()

    def test_allows_http_only_for_explicit_loopback_tunnel(self):
        InferenceEndpoint("http://127.0.0.1:8000/v1", "tiny-model", True).validate()
        with self.assertRaises(ProviderError):
            InferenceEndpoint("http://127.0.0.1:8000/v1", "tiny-model").validate()
        with self.assertRaises(ProviderError):
            InferenceEndpoint("http://10.0.0.5:8000/v1", "tiny-model", True).validate()

    def test_allows_external_http_only_with_explicit_test_flag(self):
        InferenceEndpoint("http://provider.example/v1", "tiny-model", allow_insecure_http=True).validate()
        with self.assertRaises(ProviderError):
            InferenceEndpoint("http://provider.example/v1", "tiny-model").validate()

    def test_redacts_untrusted_http_errors(self):
        opener = Mock()
        opener.open.side_effect = HTTPError(
            "https://provider.example/v1/models",
            401,
            "Unauthorized",
            {},
            io.BytesIO(b'{"error":{"message":"secret rejected"}}'),
        )
        consumer = OpenAIConsumer(self.endpoint(), "secret", opener)
        with self.assertRaisesRegex(ProviderError, r"HTTP 401\.$"):
            consumer.list_models()


if __name__ == "__main__":
    unittest.main()
