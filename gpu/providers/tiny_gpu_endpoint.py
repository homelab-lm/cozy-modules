"""Minimal authenticated OpenAI-compatible endpoint for a real CUDA forward pass."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from typing import Callable


@dataclass(frozen=True)
class EndpointState:
    token: str
    model: str
    device: str
    infer: Callable[[str], float]


class TorchLinearModel:
    """A deterministic tiny PyTorch model kept entirely on the selected device."""

    def __init__(self, require_cuda: bool):
        try:
            import torch
        except ImportError as error:
            raise RuntimeError("PyTorch is required for the GPU endpoint.") from error
        if require_cuda and not torch.cuda.is_available():
            raise RuntimeError("CUDA is required but unavailable.")
        self.torch = torch
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        torch.manual_seed(7)
        self.layer = torch.nn.Linear(4, 1).to(self.device).eval()

    def __call__(self, prompt: str) -> float:
        values = [(ord(char) if char else 0) / 255 for char in prompt[:4].ljust(4)]
        vector = self.torch.tensor([values], dtype=self.torch.float32, device=self.device)
        with self.torch.inference_mode():
            output = self.layer(vector)
        return float(output.squeeze().detach().cpu().item())


def make_handler(state: EndpointState) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_GET(self):
            if not self._authorized():
                return self._json(401, {"error": {"message": "unauthorized"}})
            if self.path == "/healthz":
                return self._json(200, {"status": "ok", "device": state.device})
            if self.path == "/v1/models":
                return self._json(200, {"object": "list", "data": [{"id": state.model, "object": "model"}]})
            return self._json(404, {"error": {"message": "not found"}})

        def do_POST(self):
            if not self._authorized():
                return self._json(401, {"error": {"message": "unauthorized"}})
            if self.path != "/v1/chat/completions":
                return self._json(404, {"error": {"message": "not found"}})
            payload = self._body()
            if payload is None:
                return self._json(400, {"error": {"message": "invalid JSON"}})
            if payload.get("model") != state.model:
                return self._json(400, {"error": {"message": "unknown model"}})
            prompt = self._prompt(payload.get("messages"))
            if prompt is None:
                return self._json(400, {"error": {"message": "a user message is required"}})
            value = state.infer(prompt)
            return self._json(
                200,
                {
                    "id": "gpu-forward",
                    "object": "chat.completion",
                    "model": state.model,
                    "choices": [{"index": 0, "message": {"role": "assistant", "content": f"gpu-forward={value:.6f}"}, "finish_reason": "stop"}],
                },
            )

        def _authorized(self) -> bool:
            value = self.headers.get("Authorization", "").encode("utf-8")
            return hmac.compare_digest(value, f"Bearer {state.token}".encode("utf-8"))

        def _body(self) -> dict | None:
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 16384:
                    return None
                body = json.loads(self.rfile.read(size))
            except (ValueError, json.JSONDecodeError):
                return None
            return body if isinstance(body, dict) else None

        @staticmethod
        def _prompt(messages: object) -> str | None:
            if not isinstance(messages, list):
                return None
            for message in messages:
                if isinstance(message, dict) and message.get("role") == "user" and isinstance(message.get("content"), str):
                    return message["content"][:2048]
            return None

        def _json(self, status: int, payload: dict) -> None:
            body = json.dumps(payload, separators=(",", ":")).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return Handler


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--model", default="tiny-gpu-linear")
    parser.add_argument("--allow-cpu", action="store_true")
    args = parser.parse_args(argv)
    token = os.environ.get("COZY_ENDPOINT_TOKEN", "")
    if not token or len(token) > 4096 or any(char.isspace() for char in token):
        raise RuntimeError("COZY_ENDPOINT_TOKEN must be a private one-line token.")
    model = TorchLinearModel(require_cuda=not args.allow_cpu)
    server = ThreadingHTTPServer((args.host, args.port), make_handler(EndpointState(token, args.model, model.device, model)))
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
