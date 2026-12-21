"""Explicit account-wide access helpers kept outside normal rental lifecycle."""

from .lifecycle import JsonTransport, ProviderError, VAST_ORIGIN


class RunPodAccountAccess:
    """Replace public SSH keys only when the caller preserves the current list."""

    def __init__(self, transport: JsonTransport):
        if transport.origin != "https://api.runpod.io":
            raise ProviderError("RunPod account access requires the official HTTPS origin.")
        self.transport = transport

    def list_ssh_keys(self) -> list[str]:
        keys = self.transport.request("GET", "/v2/account/ssh-keys").get("keys")
        if not isinstance(keys, list) or any(not isinstance(key, str) for key in keys):
            raise ProviderError("RunPod response did not include SSH keys.")
        return keys

    def replace_ssh_keys(self, keys: list[str]) -> None:
        if not keys or len(keys) > 20 or any(not key.startswith("ssh-") or "\n" in key for key in keys):
            raise ProviderError("SSH key replacement must contain valid public keys.")
        self.transport.request("PUT", "/v2/account/ssh-keys", body={"keys": keys})


class VastAccountAccess:
    """Explicit Vast account key management kept outside rental lifecycle."""

    def __init__(self, transport: JsonTransport):
        if transport.origin != VAST_ORIGIN:
            raise ProviderError("Vast account access requires the official HTTPS origin.")
        self.transport = transport

    def list_ssh_keys(self) -> list[dict[str, object]]:
        data = self.transport.request("GET", "/api/v0/ssh/")
        if not isinstance(data, list) or any(not isinstance(key, dict) for key in data):
            raise ProviderError("Vast response did not include SSH keys.")
        return data

    def add_ssh_key(self, public_key: str) -> int:
        if not public_key.startswith("ssh-") or "\n" in public_key:
            raise ProviderError("SSH key must be a one-line public key.")
        data = self.transport.request("POST", "/api/v0/ssh", body={"ssh_key": public_key})
        key = data.get("key") if isinstance(data, dict) else None
        key_id = key.get("id") if isinstance(key, dict) else None
        if data.get("success") is not True or not isinstance(key_id, int):
            raise ProviderError("Vast did not confirm SSH key creation.")
        return key_id

    def delete_ssh_key(self, key_id: int) -> None:
        if not isinstance(key_id, int) or key_id <= 0:
            raise ProviderError("SSH key ID must be positive.")
        data = self.transport.request("DELETE", f"/api/v0/ssh/{key_id}")
        if not isinstance(data, dict) or data.get("success") is not True:
            raise ProviderError("Vast did not confirm SSH key deletion.")
