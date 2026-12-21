"""Run LiteLLM against a local OpenAI-compatible backend without cluster changes."""

from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from threading import Thread
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


PROVIDERS = Path(__file__).resolve().parents[1]
CONFIG = PROVIDERS / "fixtures" / "litellm-openai-proxy.yaml"
UPSTREAM_KEY = "upstream-test-key"
MASTER_KEY = "proxy-test-key"


class Backend(BaseHTTPRequestHandler):
    requests = 0

    def log_message(self, format, *args):
        return

    def do_POST(self):
        if self.path != "/v1/chat/completions" or self.headers.get("Authorization") != f"Bearer {UPSTREAM_KEY}":
            self.send_error(401)
            return
        Backend.requests += 1
        body = json.dumps(
            {
                "id": "mock-chat",
                "model": "remote-test",
                "choices": [{"message": {"content": "healthy"}}],
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def free_port() -> int:
    with socket.socket() as connection:
        connection.bind(("127.0.0.1", 0))
        return connection.getsockname()[1]


def request(url: str, *, token: str | None = None, body: dict | None = None) -> tuple[int, bytes]:
    payload = json.dumps(body).encode() if body else None
    headers = {"Content-Type": "application/json"} if payload else {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        with urlopen(Request(url, data=payload, headers=headers), timeout=3) as response:
            return response.status, response.read()
    except HTTPError as error:
        return error.code, error.read()
    except URLError:
        return 0, b""


def wait_for_proxy(port: int, proxy: subprocess.Popen[str]) -> None:
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        status, _ = request(f"http://127.0.0.1:{port}/health/liveliness")
        if status == 200:
            return
        if proxy.poll() is not None:
            output = proxy.stdout.read()[-1200:] if proxy.stdout else ""
            for secret in (UPSTREAM_KEY, MASTER_KEY):
                output = output.replace(secret, "[REDACTED]")
            raise RuntimeError(f"LiteLLM exited before healthy: {output}")
        time.sleep(0.5)
    raise RuntimeError("LiteLLM did not become healthy.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--command", nargs="+", default=["litellm"])
    args = parser.parse_args(argv)
    if not CONFIG.is_file():
        raise RuntimeError("LiteLLM test configuration is missing.")

    backend_port = free_port()
    proxy_port = free_port()
    backend = ThreadingHTTPServer(("127.0.0.1", backend_port), Backend)
    Thread(target=backend.serve_forever, daemon=True).start()
    environment = {
        **os.environ,
        "UPSTREAM_BASE_URL": f"http://127.0.0.1:{backend_port}/v1",
        "UPSTREAM_API_KEY": UPSTREAM_KEY,
        "LITELLM_MASTER_KEY": MASTER_KEY,
        "LITELLM_LOG": "ERROR",
    }
    command = [*args.command, "--config", str(CONFIG), "--host", "127.0.0.1", "--port", str(proxy_port), "--telemetry", "False"]
    proxy = subprocess.Popen(command, env=environment, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        wait_for_proxy(proxy_port, proxy)
        status, raw = request(
            f"http://127.0.0.1:{proxy_port}/v1/chat/completions",
            token=MASTER_KEY,
            body={"model": "remote-test", "messages": [{"role": "user", "content": "Reply healthy."}], "max_tokens": 8},
        )
        payload = json.loads(raw)
        content = payload["choices"][0]["message"]["content"]
        if status != 200 or content != "healthy" or Backend.requests != 1:
            raise RuntimeError("LiteLLM did not forward the expected OpenAI-compatible request.")
        print(json.dumps({"backendRequests": Backend.requests, "completion": content, "status": status}, sort_keys=True))
        return 0
    finally:
        proxy.terminate()
        try:
            proxy.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proxy.kill()
            proxy.wait(timeout=10)
        backend.shutdown()


if __name__ == "__main__":
    raise SystemExit(main())
