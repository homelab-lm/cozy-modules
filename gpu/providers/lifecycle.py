"""Small, dependency-free clients for short-lived GPU provider tests.

The clients use provider-neutral limits before sending a mutating request. They
never read credentials from source control and leave long-running reconciliation
to the caller.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import stat
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler
from uuid import uuid4


MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_TEST_BUDGET_USD = 20.0


class ProviderError(RuntimeError):
    """A provider operation failed without disclosing response contents."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, target):
        return None


@dataclass(frozen=True)
class RentalLimits:
    max_hourly_usd: float
    max_total_usd: float
    ttl_minutes: int

    def validate(self) -> None:
        if not 0 < self.max_hourly_usd <= MAX_TEST_BUDGET_USD:
            raise ProviderError("The hourly limit must be between 0 and 20 USD.")
        if not 0 < self.max_total_usd <= MAX_TEST_BUDGET_USD:
            raise ProviderError("The total limit must be between 0 and 20 USD.")
        if not 1 <= self.ttl_minutes <= 60:
            raise ProviderError("The test TTL must be between 1 and 60 minutes.")
        if self.max_hourly_usd * self.ttl_minutes / 60 > self.max_total_usd:
            raise ProviderError("The total limit cannot cover the requested TTL.")


@dataclass(frozen=True)
class RentalSpec:
    name: str
    gpu: str
    image: str
    disk_gb: int
    limits: RentalLimits

    def validate(self) -> None:
        if not self.name.startswith("cozy-modules-") or len(self.name) > 63:
            raise ProviderError("The name must use the cozy-modules prefix.")
        if not self.gpu or not self.image or not 5 <= self.disk_gb <= 50:
            raise ProviderError("GPU, image, and a disk between 5 and 50 GiB are required.")
        self.limits.validate()


def read_secret(path: str | Path) -> str:
    credential = Path(path).expanduser()
    try:
        mode = stat.S_IMODE(credential.stat().st_mode)
        value = credential.read_text(encoding="ascii").strip()
    except OSError as error:
        raise ProviderError("Credential file is unavailable.") from error
    if mode & 0o077 or not value or len(value) > 4096 or any(char.isspace() for char in value):
        raise ProviderError("Credential file must be private and contain one token.")
    return value


class JsonTransport:
    def __init__(self, origin: str, token: str, opener: Any | None = None):
        self.origin = origin.rstrip("/")
        self.token = token
        self.opener = opener or build_opener(NoRedirect())

    def request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        query: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        url = self.origin + path
        if query:
            url += "?" + urlencode(query)
        headers = {
            "Accept": "application/json",
            "Authorization": "Bearer " + self.token,
            "User-Agent": "cozy-modules-gpu/0.1",
        }
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        payload = None
        if body is not None:
            payload = json.dumps(body, separators=(",", ":")).encode()
            headers["Content-Type"] = "application/json"
        request = Request(url, data=payload, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=30) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
        except HTTPError as error:
            raw = error.read(4097)
            error.close()
            raise ProviderError(self._http_error(error.code, raw)) from None
        except (URLError, OSError, TimeoutError):
            raise ProviderError("Provider request failed.") from None
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ProviderError("Provider response exceeded the size limit.")
        if not raw:
            return {}
        try:
            data = json.loads(raw)
        except ValueError as error:
            raise ProviderError("Provider returned invalid JSON.") from error
        if not isinstance(data, dict):
            raise ProviderError("Provider returned an unexpected JSON response.")
        return data

    @staticmethod
    def _http_error(status: int, raw: bytes) -> str:
        """Expose a short provider reason while retaining no credential material."""
        try:
            data = json.loads(raw)
        except ValueError:
            return f"Provider returned HTTP {status}."
        if not isinstance(data, dict):
            return f"Provider returned HTTP {status}."
        detail = next((data.get(key) for key in ("message", "detail", "error") if isinstance(data.get(key), str)), "")
        detail = detail.replace("\n", " ").replace("\r", " ")[:240]
        if detail and "Bearer " not in detail and "token" not in detail.lower() and "key" not in detail.lower():
            return f"Provider returned HTTP {status}: {detail}"
        return f"Provider returned HTTP {status}."


class VastAdapter:
    """Vast instance lifecycle using only documented instance endpoints."""

    def __init__(self, transport: JsonTransport):
        self.transport = transport

    def list_instances(self) -> list[dict[str, Any]]:
        data = self.transport.request("GET", "/api/v1/instances/", query={"limit": 100})
        rows = data.get("instances")
        if not isinstance(rows, list):
            raise ProviderError("Vast response did not include an instance list.")
        return [row for row in rows if isinstance(row, dict)]

    def search_offers(self, spec: RentalSpec) -> list[dict[str, Any]]:
        spec.validate()
        query = {
            "q": json.dumps({
                "gpu_name": {"eq": spec.gpu},
                "num_gpus": {"eq": 1},
                "verified": {"eq": True},
                "rentable": {"eq": True},
                "rented": {"eq": False},
                "dph_total": {"lte": spec.limits.max_hourly_usd},
                "allocated_storage": spec.disk_gb,
                "type": "ondemand",
                "order": [["dph_total", "asc"]],
                "limit": 10,
            }, separators=(",", ":")),
        }
        data = self.transport.request("GET", "/api/v0/bundles/", query=query)
        rows = data.get("offers")
        if not isinstance(rows, list):
            raise ProviderError("Vast response did not include offers.")
        return [row for row in rows if isinstance(row, dict)]

    def launch(self, offer_id: int, spec: RentalSpec) -> int:
        spec.validate()
        if not isinstance(offer_id, int) or offer_id <= 0:
            raise ProviderError("Offer ID must be positive.")
        payload = {
            "client_id": "me",
            "image": spec.image,
            "disk": spec.disk_gb,
            "label": spec.name,
            "runtype": "ssh_direct",
            "env": {},
            "onstart": "",
            "cancel_unavail": True,
        }
        data = self.transport.request("PUT", f"/api/v0/asks/{offer_id}/", body=payload)
        instance_id = data.get("new_contract")
        if data.get("success") is not True or not isinstance(instance_id, int):
            raise ProviderError("Vast did not confirm instance creation.")
        return instance_id

    def stop(self, instance_id: int) -> None:
        self._state(instance_id, "stopped")

    def start(self, instance_id: int) -> None:
        self._state(instance_id, "running")

    def destroy(self, instance_id: int) -> None:
        self._require_id(instance_id)
        data = self.transport.request("DELETE", f"/api/v0/instances/{instance_id}/")
        if data.get("success") is not True:
            raise ProviderError("Vast did not confirm instance deletion.")

    def execute(self, instance_id: int, command: str) -> str:
        """Start a bounded remote command and return its provider result URL."""
        self._require_id(instance_id)
        if not command or len(command) > 512 or "\n" in command:
            raise ProviderError("Command must be a single line of at most 512 characters.")
        data = self.transport.request(
            "PUT",
            f"/api/v0/instances/command/{instance_id}",
            body={"command": command},
        )
        url = data.get("result_url")
        if not isinstance(url, str) or not url.startswith("https://"):
            raise ProviderError("Vast did not return a safe command result URL.")
        return url

    def _state(self, instance_id: int, state: str) -> None:
        self._require_id(instance_id)
        data = self.transport.request("PUT", f"/api/v0/instances/{instance_id}/", body={"state": state})
        if data.get("success") is not True:
            raise ProviderError("Vast did not confirm the instance state change.")

    @staticmethod
    def _require_id(instance_id: int) -> None:
        if not isinstance(instance_id, int) or instance_id <= 0:
            raise ProviderError("Instance ID must be positive.")


class RunPodAdapter:
    """RunPod v2 Pod lifecycle with an idempotency key on creation."""

    def __init__(self, transport: JsonTransport):
        self.transport = transport

    def list_pods(self) -> list[dict[str, Any]]:
        data = self.transport.request("GET", "/v2/pods")
        rows = data.get("data", data.get("pods", data))
        if isinstance(rows, list):
            return [row for row in rows if isinstance(row, dict)]
        raise ProviderError("RunPod response did not include a Pod list.")

    def list_ssh_keys(self) -> list[str]:
        data = self.transport.request("GET", "/v2/account/ssh-keys")
        keys = data.get("keys")
        if not isinstance(keys, list) or any(not isinstance(key, str) for key in keys):
            raise ProviderError("RunPod response did not include SSH keys.")
        return keys

    def replace_ssh_keys(self, keys: list[str]) -> None:
        if not keys or len(keys) > 20 or any(not key.startswith("ssh-") or "\n" in key for key in keys):
            raise ProviderError("SSH key replacement must contain valid public keys.")
        self.transport.request("PUT", "/v2/account/ssh-keys", body={"keys": keys})

    def launch(
        self,
        spec: RentalSpec,
        *,
        start_ssh: bool = False,
        command: str | None = None,
        ports: tuple[str, ...] = (),
    ) -> str:
        spec.validate()
        payload = {
            "name": spec.name,
            "image": spec.image,
            "gpu": {"id": spec.gpu, "count": 1},
            "disk": spec.disk_gb,
            "stopAt": self._stop_at(spec.limits.ttl_minutes),
        }
        if command:
            if "\n" in command or len(command) > 512:
                raise ProviderError("Container command must be one line of at most 512 characters.")
            payload["entrypoint"] = ["/bin/bash", "-lc"]
            payload["cmd"] = [command]
        if any(not port.endswith(("/http", "/tcp")) for port in ports):
            raise ProviderError("Ports must declare an http or tcp protocol.")
        if start_ssh:
            payload["startSsh"] = True
            ports = ("22/tcp", *ports)
        if ports:
            payload["ports"] = list(dict.fromkeys(ports))
        data = self.transport.request(
            "POST",
            "/v2/pods",
            body=payload,
            idempotency_key=str(uuid4()),
        )
        pod_id = data.get("id", data.get("pod", {}).get("id"))
        if not isinstance(pod_id, str) or not pod_id:
            raise ProviderError("RunPod did not confirm Pod creation.")
        return pod_id

    def stop(self, pod_id: str) -> None:
        self._action(pod_id, "stop")

    def start(self, pod_id: str) -> None:
        self._action(pod_id, "start")

    def destroy(self, pod_id: str) -> None:
        self._require_id(pod_id)
        self.transport.request("DELETE", f"/v2/pods/{pod_id}")

    def _action(self, pod_id: str, action: str) -> None:
        self._require_id(pod_id)
        self.transport.request("POST", f"/v2/pods/{pod_id}/action", body={"action": action})

    @staticmethod
    def _stop_at(ttl_minutes: int) -> str:
        from datetime import datetime, timedelta, timezone
        return (datetime.now(timezone.utc) + timedelta(minutes=ttl_minutes)).isoformat().replace("+00:00", "Z")

    @staticmethod
    def _require_id(pod_id: str) -> None:
        if not pod_id or any(char not in "abcdefghijklmnopqrstuvwxyz0123456789-" for char in pod_id):
            raise ProviderError("Pod ID has an invalid format.")
