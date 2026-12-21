#!/usr/bin/env python3
"""Create or verify Miguel's Keycloak account after Cozystack configures realm cozy."""

from __future__ import annotations

import argparse
import base64
import json
from pathlib import Path
import stat
import subprocess
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


REALM = "cozy"
GROUP = "cozystack-cluster-admin"
USERNAME = "miguel"


class ProvisionError(RuntimeError):
    """A safe, credential-free provisioning failure."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, target):
        return None


OPENER = build_opener(NoRedirect())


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
        with OPENER.open(Request(base_url + path, data=payload, headers=headers, method=method), timeout=15) as response:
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


def private_value(path: Path, description: str) -> str:
    if stat.S_IMODE(path.stat().st_mode) not in {0o400, 0o600}:
        raise ProvisionError(f"The local {description} file must have mode 400 or 600")
    value = path.read_text(encoding="utf-8").strip()
    if not value:
        raise ProvisionError(f"The local {description} file is empty")
    return value


def provision(base_url: str, host: str, kubeconfig: Path, password_file: Path,
              reset_existing: bool, email_file: Path) -> dict[str, bool]:
    password = private_value(password_file, "password")
    if len(password) < 24:
        raise ProvisionError("The local password file must contain a strong password")
    email = private_value(email_file, "email")
    if "@" not in email or len(email) > 254:
        raise ProvisionError("The local email file is invalid")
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
            body={
                "username": USERNAME,
                "enabled": True,
                "firstName": "Miguel",
                "lastName": "Lomeli",
                "email": email,
                "emailVerified": True,
            },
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
    _, user_record, _ = request(base_url, f"/admin/realms/{REALM}/users/{user_id}", host=host, token=token)
    user_record.update({
        "firstName": "Miguel",
        "lastName": "Lomeli",
        "email": email,
        "emailVerified": True,
        "requiredActions": [action for action in user_record.get("requiredActions", []) if action != "UPDATE_PROFILE"],
    })
    request(
        base_url,
        f"/admin/realms/{REALM}/users/{user_id}",
        host=host,
        token=token,
        body=user_record,
        method="PUT",
    )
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
    _, user_record, _ = request(base_url, f"/admin/realms/{REALM}/users/{user_id}", host=host, token=token)
    profile_verified = (
        user_record.get("firstName") == "Miguel"
        and user_record.get("lastName") == "Lomeli"
        and user_record.get("email") == email
        and user_record.get("emailVerified") is True
        and "UPDATE_PROFILE" not in user_record.get("requiredActions", [])
    )
    return {
        "created": created,
        "groupMembershipVerified": member,
        "passwordSet": created or reset_existing,
        "profileVerified": profile_verified,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:18080")
    parser.add_argument("--host", required=True)
    parser.add_argument("--kubeconfig", type=Path, required=True)
    parser.add_argument("--password-file", type=Path, required=True)
    parser.add_argument("--email-file", type=Path, required=True)
    parser.add_argument("--reset-existing-password", action="store_true")
    args = parser.parse_args()
    try:
        base_url = local_base_url(args.base_url)
        result = provision(
            base_url,
            args.host,
            args.kubeconfig,
            args.password_file,
            args.reset_existing_password,
            args.email_file,
        )
    except ProvisionError as error:
        print(str(error))
        return 2
    except (OSError, subprocess.CalledProcessError, KeyError, ValueError):
        print("Keycloak provisioning failed")
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


def local_base_url(value: str) -> str:
    parsed = urlsplit(value)
    if (
        parsed.scheme != "http"
        or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
        or parsed.username
        or parsed.password
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
    ):
        raise ProvisionError("Base URL must be a loopback HTTP port-forward URL")
    try:
        port = parsed.port
    except ValueError:
        raise ProvisionError("Base URL must contain a valid port") from None
    if port is None or not 1 <= port <= 65535:
        raise ProvisionError("Base URL must contain a valid port")
    return value.rstrip("/")


if __name__ == "__main__":
    raise SystemExit(main())
