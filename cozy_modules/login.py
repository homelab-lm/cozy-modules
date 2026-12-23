"""Perform a bounded, secret-safe OIDC browser login verification."""

from __future__ import annotations

import base64
import json
import ssl
import subprocess
import time
from datetime import datetime, timezone
from html.parser import HTMLParser
from http.cookiejar import CookieJar
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlencode, urljoin
from urllib.request import HTTPSHandler, HTTPCookieProcessor, Request, build_opener
from urllib.error import HTTPError, URLError


class LoginError(RuntimeError):
    """The bounded OIDC verification could not establish an administrator session."""


KUBECTL_TIMEOUT_SECONDS = 10
HTTP_TIMEOUT_SECONDS = 30
LOGIN_READY_TIMEOUT_SECONDS = 120
LOGIN_RETRY_DELAY_SECONDS = 5


class _LoginFormParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.forms: list[dict[str, Any]] = []
        self._current: dict[str, Any] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "form":
            self._current = {"action": values.get("action", ""), "fields": {}, "hasPassword": False}
        elif tag == "input" and self._current is not None:
            name = values.get("name")
            if name:
                self._current["fields"][name] = values.get("value", "")
            if values.get("type", "").lower() == "password":
                self._current["hasPassword"] = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "form" and self._current is not None:
            self.forms.append(self._current)
            self._current = None


def verify_login(profile: Mapping[str, Any], kubeconfig: Path) -> dict[str, Any]:
    """Sign in once using the declared bootstrap user and return sanitized evidence."""
    delivery = _mapping(profile.get("delivery"), "profile.delivery")
    manager = _mapping(delivery.get("manager"), "profile.delivery.manager")
    auth = _mapping(delivery.get("auth"), "profile.delivery.auth")
    bootstrap = _mapping(auth.get("bootstrapUser"), "profile.delivery.auth.bootstrapUser")
    ingress = _mapping(delivery.get("ingress"), "profile.delivery.ingress")
    verification = _mapping(profile.get("verification", {}), "profile.verification")
    if bootstrap.get("enabled") is not True:
        raise LoginError("bootstrap user login verification is disabled")
    username = _required_string(bootstrap, "username", "profile.delivery.auth.bootstrapUser")
    password_secret = _required_string(bootstrap, "passwordSecretName", "profile.delivery.auth.bootstrapUser")
    password_key = bootstrap.get("passwordSecretKey", "password")
    if not isinstance(password_key, str) or not password_key:
        raise LoginError("profile.delivery.auth.bootstrapUser.passwordSecretKey must be non-empty")
    namespace = _required_string(manager, "namespace", "profile.delivery.manager")
    host = _required_string(ingress, "host", "profile.delivery.ingress")
    password = _secret_text(kubeconfig, namespace, password_secret, password_key)
    ca_namespace, ca_name, ca_key = _ca_secret(profile, verification, manager, ingress)
    ca_certificate = _secret_text(kubeconfig, ca_namespace, ca_name, ca_key)
    issuer = _mapping(auth.get("proxy"), "profile.delivery.auth.proxy")
    issuer_url = _required_string(issuer, "issuerURL", "profile.delivery.auth.proxy")
    return _verify_with_retry(host, issuer_url, username, password, ca_certificate)


def _verify_with_retry(host: str, issuer_url: str, username: str, password: str, ca_certificate: str) -> dict[str, Any]:
    deadline = time.monotonic() + LOGIN_READY_TIMEOUT_SECONDS
    while True:
        try:
            return _verify_once(host, issuer_url, username, password, ca_certificate)
        except _TransientLoginError as error:
            if time.monotonic() >= deadline:
                raise LoginError("OIDC login endpoint did not become ready before the timeout") from error
            time.sleep(LOGIN_RETRY_DELAY_SECONDS)


def _verify_once(host: str, issuer_url: str, username: str, password: str, ca_certificate: str) -> dict[str, Any]:
    """Run one authenticated browser-equivalent exchange using only in-memory data."""

    base_url = f"https://{host}"
    identity_url = f"{base_url}/api/identity"
    opener = _opener(ca_certificate)
    try:
        login_page = opener.open(Request(identity_url, method="GET"), timeout=HTTP_TIMEOUT_SECONDS)
        try:
            login_url = login_page.geturl()
            form = _login_form(login_page.read().decode("utf-8", errors="replace"))
        finally:
            login_page.close()
    except (HTTPError, URLError, TimeoutError, OSError) as error:
        raise _TransientLoginError from error
    _same_https_origin(login_url, issuer_url, "Keycloak login page")
    fields = form["fields"]
    fields["username"] = username
    fields["password"] = password
    action = urljoin(login_url, form["action"])
    try:
        _same_https_origin(action, issuer_url, "Keycloak login form")
        response = opener.open(
            Request(action, data=urlencode(fields).encode(), method="POST"),
            timeout=HTTP_TIMEOUT_SECONDS,
        )
        response.close()
        identity_response = opener.open(Request(identity_url, method="GET"), timeout=HTTP_TIMEOUT_SECONDS)
        try:
            status = identity_response.getcode()
            identity = json.loads(identity_response.read())
        finally:
            identity_response.close()
    except (HTTPError, URLError, TimeoutError, OSError, json.JSONDecodeError) as error:
        raise _TransientLoginError from error
    if status != 200 or not isinstance(identity, dict):
        raise LoginError("manager identity endpoint did not return HTTP 200")
    if identity.get("principal") != username or identity.get("authMode") != "trusted-proxy":
        raise LoginError("manager identity does not confirm the bootstrap trusted-proxy principal")
    return {
        "success": True,
        "verifiedAt": datetime.now(timezone.utc).isoformat(),
        "identityURL": identity_url,
        "loginHost": _host(login_url),
        "principal": username,
        "authMode": "trusted-proxy",
        "status": status,
    }


class _TransientLoginError(LoginError):
    """A readiness condition that may resolve while the manager is starting."""


def _mapping(value: Any, location: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise LoginError(f"{location} must be an object")
    return value


def _required_string(value: Mapping[str, Any], key: str, location: str) -> str:
    item = value.get(key)
    if not isinstance(item, str) or not item or item.startswith("<required:"):
        raise LoginError(f"{location}.{key} must be configured")
    return item


def _ca_secret(
    profile: Mapping[str, Any],
    verification: Mapping[str, Any],
    manager: Mapping[str, Any],
    ingress: Mapping[str, Any],
) -> tuple[str, str, str]:
    configured = verification.get("caSecret")
    if isinstance(configured, Mapping):
        return (
            _required_string(configured, "namespace", "profile.verification.caSecret"),
            _required_string(configured, "name", "profile.verification.caSecret"),
            _required_string(configured, "key", "profile.verification.caSecret"),
        )
    return (
        _required_string(manager, "namespace", "profile.delivery.manager"),
        _required_string(ingress, "tlsSecretName", "profile.delivery.ingress"),
        "tls.crt",
    )


def _secret_text(kubeconfig: Path, namespace: str, name: str, key: str) -> str:
    template = "{{index .data %s}}" % json.dumps(key)
    command = [
        "kubectl", "--kubeconfig", str(kubeconfig), "get", "secret", name,
        "--namespace", namespace, "--output", f"go-template={template}",
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False, timeout=KUBECTL_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired as error:
        raise LoginError("timed out reading the declared login verification Secret") from error
    if result.returncode != 0 or not result.stdout.strip():
        raise LoginError(f"cannot read declared login verification Secret {namespace}/{name}")
    try:
        return base64.b64decode(result.stdout.strip(), validate=True).decode("utf-8")
    except (ValueError, UnicodeDecodeError) as error:
        raise LoginError(f"declared login verification Secret {namespace}/{name} has invalid text data") from error


def _opener(ca_certificate: str):
    context = ssl.create_default_context()
    try:
        context.load_verify_locations(cadata=ca_certificate)
    except ssl.SSLError as error:
        raise LoginError("declared login verification CA is not a valid certificate") from error
    return build_opener(HTTPCookieProcessor(CookieJar()), HTTPSHandler(context=context))


def _login_form(document: str) -> dict[str, Any]:
    parser = _LoginFormParser()
    parser.feed(document)
    for form in parser.forms:
        if form["hasPassword"] and form["action"]:
            return form
    raise LoginError("Keycloak login form was not found")


def _host(url: str) -> str:
    from urllib.parse import urlsplit

    return urlsplit(url).hostname or ""


def _same_https_origin(value: str, issuer_url: str, label: str) -> None:
    from urllib.parse import urlsplit

    parsed = urlsplit(value)
    issuer = urlsplit(issuer_url)
    if parsed.scheme != "https" or parsed.hostname != issuer.hostname or parsed.port != issuer.port:
        raise LoginError(f"{label} does not match the configured HTTPS issuer origin")
