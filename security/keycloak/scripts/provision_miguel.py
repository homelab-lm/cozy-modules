#!/usr/bin/env python3
"""Create or verify Miguel's Keycloak account after Cozystack configures realm cozy."""

from __future__ import annotations

import argparse
import base64
import json
from pathlib import Path
import subprocess
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


REALM = "cozy"
GROUP = "cozystack-cluster-admin"
USERNAME = "miguel"


class ProvisionError(RuntimeError):
    """A safe, credential-free provisioning failure."""


def request(base_url: str, path: str, *, host: str, token: str | None = None,
            form: dict[str, str] | None = None, body: dict | None = None,
            method: str = "GET") -> tuple[int, dict, dict[str, str]]:
    headers = {"Host": host, "Accept": "application/json"}
    payload = None
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if form is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        payload = urlencode(form).encode()
    if body is not None:
        headers["Content-Type"] = "application/json"
        payload = json.dumps(body, separators=(",", ":")).encode()
    try:
        with urlopen(Request(base_url + path, data=payload, headers=headers, method=method), timeout=15) as response:
            raw = response.read()
            return response.status, json.loads(raw) if raw else {}, dict(response.headers.items())
    except HTTPError as error:
        raise ProvisionError(f"Keycloak returned HTTP {error.code} for {path}") from None
    except (URLError, OSError, TimeoutError):
        raise ProvisionError(f"Keycloak request failed for {path}") from None


def admin_token(base_url: str, host: str, kubeconfig: Path) -> str:
    secret = json.loads(subprocess.check_output([
        "kubectl", "--kubeconfig", str(kubeconfig), "-n", "cozy-keycloak", "get", "secret",
        "keycloak-credentials", "-o", "json",
    ], text=True))
    password = base64.b64decode(secret["data"]["password"]).decode()
    _, payload, _ = request(
        base_url,
        "/realms/master/protocol/openid-connect/token",
        host=host,
        form={"grant_type": "password", "client_id": "admin-cli", "username": "admin", "password": password},
        method="POST",
    )
    token = payload.get("access_token")
    if not isinstance(token, str):
        raise ProvisionError("Keycloak did not issue an administrator token")
    return token


def find_one(base_url: str, path: str, token: str, host: str, key: str, value: str) -> dict | None:
    _, items, _ = request(base_url, path, host=host, token=token)
    if not isinstance(items, list):
        raise ProvisionError(f"Keycloak returned an invalid list for {path}")
    return next((item for item in items if item.get(key) == value), None)


def provision(base_url: str, host: str, kubeconfig: Path, password_file: Path,
              reset_existing: bool) -> dict[str, bool]:
    password = password_file.read_text(encoding="utf-8").strip()
    if len(password) < 24:
        raise ProvisionError("The local password file must contain a strong password")
    token = admin_token(base_url, host, kubeconfig)
    request(base_url, f"/admin/realms/{REALM}", host=host, token=token)
    group = find_one(base_url, f"/admin/realms/{REALM}/groups?search={GROUP}", token, host, "name", GROUP)
    if not group or not isinstance(group.get("id"), str):
        raise ProvisionError(f"The {GROUP} group is not configured in realm {REALM}")
    user = find_one(base_url, f"/admin/realms/{REALM}/users?username={USERNAME}&exact=true", token, host, "username", USERNAME)
    created = user is None
    if created:
        _, _, headers = request(
            base_url,
            f"/admin/realms/{REALM}/users",
            host=host,
            token=token,
            body={"username": USERNAME, "enabled": True, "emailVerified": True},
            method="POST",
        )
        location = headers.get("Location", "")
        user_id = location.rsplit("/", 1)[-1]
        if not user_id:
            raise ProvisionError("Keycloak did not return the new user ID")
    else:
        user_id = user.get("id")
        if not isinstance(user_id, str):
            raise ProvisionError("Existing user has no Keycloak ID")
    if created or reset_existing:
        request(
            base_url,
            f"/admin/realms/{REALM}/users/{user_id}/reset-password",
            host=host,
            token=token,
            body={"type": "password", "temporary": False, "value": password},
            method="PUT",
        )
    _, groups, _ = request(base_url, f"/admin/realms/{REALM}/users/{user_id}/groups", host=host, token=token)
    if not any(item.get("id") == group["id"] for item in groups):
        request(
            base_url,
            f"/admin/realms/{REALM}/users/{user_id}/groups/{group['id']}",
            host=host,
            token=token,
            method="PUT",
        )
    _, groups, _ = request(base_url, f"/admin/realms/{REALM}/users/{user_id}/groups", host=host, token=token)
    member = any(item.get("id") == group["id"] for item in groups)
    return {"created": created, "groupMembershipVerified": member, "passwordSet": created or reset_existing}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:18080")
    parser.add_argument("--host", required=True)
    parser.add_argument("--kubeconfig", type=Path, required=True)
    parser.add_argument("--password-file", type=Path, required=True)
    parser.add_argument("--reset-existing-password", action="store_true")
    args = parser.parse_args()
    try:
        result = provision(args.base_url.rstrip("/"), args.host, args.kubeconfig, args.password_file, args.reset_existing_password)
    except (OSError, subprocess.CalledProcessError, KeyError, ProvisionError) as error:
        print(str(error))
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
