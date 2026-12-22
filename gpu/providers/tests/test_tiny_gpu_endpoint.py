from http.server import ThreadingHTTPServer
import json
from threading import Thread
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from gpu.providers.openai_consumer import InferenceEndpoint, OpenAIConsumer
from gpu.providers.tiny_gpu_endpoint import EndpointState, make_handler


class TinyGpuEndpointTests(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            make_handler(EndpointState("test-token", "tiny-gpu-linear", "fake-cuda", lambda prompt: 1.25)),
        )
        Thread(target=self.server.serve_forever, daemon=True).start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def request(self, method, path, body=None, token="test-token"):
        headers = {"Authorization": f"Bearer {token}"}
        payload = json.dumps(body).encode() if body else None
        if payload:
            headers["Content-Type"] = "application/json"
        try:
            with urlopen(Request(self.base_url + path, data=payload, headers=headers, method=method)) as response:
                return response.status, json.loads(response.read())
        except HTTPError as error:
            body = error.read()
            error.close()
            return error.code, json.loads(body)

    def test_lists_model_and_serializes_scalar_completion(self):
        status, models = self.request("GET", "/v1/models")
        self.assertEqual(status, 200)
        self.assertEqual(models["data"][0]["id"], "tiny-gpu-linear")
        status, completion = self.request(
            "POST",
            "/v1/chat/completions",
            {"model": "tiny-gpu-linear", "messages": [{"role": "user", "content": "hello"}]},
        )
        self.assertEqual(status, 200)
        self.assertEqual(completion["choices"][0]["message"]["content"], "gpu-forward=1.250000")
        json.dumps(completion)

    def test_rejects_unknown_model_and_invalid_token(self):
        status, _ = self.request("GET", "/v1/models", token="wrong")
        self.assertEqual(status, 401)
        status, _ = self.request(
            "POST",
            "/v1/chat/completions",
            {"model": "other", "messages": [{"role": "user", "content": "hello"}]},
        )
        self.assertEqual(status, 400)

    def test_direct_consumer_uses_loopback_tunnel_mode(self):
        consumer = OpenAIConsumer(
            InferenceEndpoint(self.base_url + "/v1", "tiny-gpu-linear", allow_loopback_http=True),
            "test-token",
        )
        self.assertEqual(consumer.list_models(), ["tiny-gpu-linear"])
        self.assertEqual(consumer.chat("hello", max_tokens=8).content, "gpu-forward=1.250000")


if __name__ == "__main__":
    unittest.main()
