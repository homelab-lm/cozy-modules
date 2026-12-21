"""Small OpenAI-compatible client for provider-backed inference endpoints."""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .lifecycle import MAX_RESPONSE_BYTES, ProviderError, read_secret


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, target):
        return None


@dataclass(frozen=True)
class InferenceEndpoint:
    base_url: str
    model: str
    allow_loopback_http: bool = False
    allow_insecure_http: bool = False

    def validate(self) -> None:
        parsed = urlparse(self.base_url)
        loopback_http = parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost", "::1"}
        explicit_http = parsed.scheme == "http" and self.allow_insecure_http
        if (
            (parsed.scheme != "https" and not ((self.allow_loopback_http and loopback_http) or explicit_http))
            or not parsed.netloc
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise ProviderError("Inference endpoint must be an HTTPS URL without credentials or query data.")
        if parsed.path.rstrip("/") not in {"", "/v1"}:
            raise ProviderError("Inference endpoint path must be empty or /v1.")
        if not self.model or len(self.model) > 160 or any(char.isspace() for char in self.model):
            raise ProviderError("Inference model must be a non-empty identifier.")

    @property
    def api_url(self) -> str:
        return self.base_url.rstrip("/") + ("" if self.base_url.rstrip("/").endswith("/v1") else "/v1")


@dataclass(frozen=True)
class InferenceResult:
    model: str
    response_id: str
    content: str


class OpenAIConsumer:
    """Calls an existing endpoint without creating, altering, or exposing it."""

    def __init__(self, endpoint: InferenceEndpoint, token: str, opener: Any | None = None):
        endpoint.validate()
        if not token or len(token) > 4096 or any(char.isspace() for char in token):
            raise ProviderError("Inference credential is invalid.")
        self.endpoint = endpoint
        self.token = token
        self.opener = opener or build_opener(NoRedirect())

    def list_models(self) -> list[str]:
        data = self._request("GET", "/models")
        rows = data.get("data")
        if not isinstance(rows, list):
            raise ProviderError("Inference endpoint did not return a model list.")
        models = [row.get("id") for row in rows if isinstance(row, dict) and isinstance(row.get("id"), str)]
        if not models:
            raise ProviderError("Inference endpoint did not return a usable model.")
        return models

    def chat(self, prompt: str, *, max_tokens: int = 24) -> InferenceResult:
        if not prompt or len(prompt) > 2048 or "\x00" in prompt:
            raise ProviderError("Prompt must contain between 1 and 2048 characters.")
        if not 1 <= max_tokens <= 128:
            raise ProviderError("Maximum tokens must be between 1 and 128.")
        data = self._request(
            "POST",
            "/chat/completions",
            {
                "model": self.endpoint.model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0,
                "max_tokens": max_tokens,
            },
        )
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise ProviderError("Inference endpoint did not return a completion.")
        message = choices[0].get("message")
        content = message.get("content") if isinstance(message, dict) else None
        response_id = data.get("id")
        model = data.get("model", self.endpoint.model)
        if not isinstance(content, str) or not content or not isinstance(response_id, str) or not isinstance(model, str):
            raise ProviderError("Inference endpoint returned an invalid completion.")
        return InferenceResult(model=model, response_id=response_id, content=content)

    def _request(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = json.dumps(body, separators=(",", ":")).encode() if body is not None else None
        headers = {
            "Accept": "application/json",
            "Authorization": "Bearer " + self.token,
            "User-Agent": "cozy-modules-inference/0.1",
        }
        if payload is not None:
            headers["Content-Type"] = "application/json"
        request = Request(self.endpoint.api_url + path, data=payload, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=30) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
        except HTTPError as error:
            raw = error.read(4097)
            error.close()
            raise ProviderError(self._http_error(error.code, raw)) from None
        except (URLError, OSError, TimeoutError):
            raise ProviderError("Inference endpoint request failed.") from None
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ProviderError("Inference endpoint response exceeded the size limit.")
        try:
            data = json.loads(raw)
        except ValueError as error:
            raise ProviderError("Inference endpoint returned invalid JSON.") from error
        if not isinstance(data, dict):
            raise ProviderError("Inference endpoint returned an unexpected response.")
        return data

    @staticmethod
    def _http_error(status: int, raw: bytes) -> str:
        try:
            data = json.loads(raw)
        except ValueError:
            return f"Inference endpoint returned HTTP {status}."
        detail = data.get("error") if isinstance(data, dict) else None
        if isinstance(detail, dict):
            detail = detail.get("message")
        if isinstance(detail, str) and "token" not in detail.lower() and "key" not in detail.lower():
            return f"Inference endpoint returned HTTP {status}: {detail[:240]}"
        return f"Inference endpoint returned HTTP {status}."


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--credential", help="Private file containing the endpoint bearer token.")
    parser.add_argument("--prompt", default="Reply with the word healthy.")
    parser.add_argument("--max-tokens", type=int, default=24)
    parser.add_argument("--allow-loopback-http", action="store_true")
    parser.add_argument("--allow-insecure-http", action="store_true", help="Permit a one-time disposable HTTP provider test.")
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args(argv)

    endpoint = InferenceEndpoint(
        args.endpoint,
        args.model,
        args.allow_loopback_http,
        args.allow_insecure_http,
    )
    endpoint.validate()
    if not args.execute:
        print(json.dumps({"mode": "preview", "endpoint": endpoint.api_url, "model": endpoint.model}, sort_keys=True))
        return 0
    if not args.credential:
        raise ProviderError("--credential is required with --execute.")
    consumer = OpenAIConsumer(endpoint, read_secret(args.credential))
    models = consumer.list_models()
    if endpoint.model not in models:
        raise ProviderError("Configured model was not returned by the endpoint.")
    result = consumer.chat(args.prompt, max_tokens=args.max_tokens)
    print(json.dumps(asdict(result), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
