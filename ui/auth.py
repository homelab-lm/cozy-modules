"""Authentication boundaries for the Cozy Modules administrator service."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import hmac
import os
import re
from typing import Mapping


PRINCIPAL = re.compile(r"^[A-Za-z0-9._@-]{1,128}$")


class AuthenticationError(ValueError):
    """The request did not carry a trusted identity."""


class AuthorizationError(ValueError):
    """The authenticated identity cannot administer modules."""


@dataclass(frozen=True)
class Identity:
    principal: str
    groups: tuple[str, ...]
    mode: str


@dataclass(frozen=True)
class AuthConfig:
    mode: str
    admin_group: str
    basic_password: str = ""

    @classmethod
    def from_environment(cls) -> "AuthConfig":
        mode = os.environ.get("COZY_MODULES_AUTH_MODE", "basic-emergency")
        group = os.environ.get("COZY_MODULES_ADMIN_GROUP", "cozystack-cluster-admin")
        password = os.environ.get("COZY_MODULES_PASSWORD", "")
        if mode not in {"trusted-proxy", "basic-emergency"}:
            raise AuthenticationError("COZY_MODULES_AUTH_MODE is invalid")
        if not PRINCIPAL.fullmatch(group):
            raise AuthenticationError("COZY_MODULES_ADMIN_GROUP is invalid")
        if mode == "basic-emergency" and len(password) < 24:
            raise AuthenticationError("COZY_MODULES_PASSWORD must contain at least 24 characters")
        return cls(mode=mode, admin_group=group, basic_password=password)


def authenticate(headers: Mapping[str, str], config: AuthConfig, peer_host: str | None = None) -> Identity:
    if config.mode == "trusted-proxy":
        return _trusted_proxy_identity(headers, config, peer_host)
    return _emergency_identity(headers, config)


def _trusted_proxy_identity(headers: Mapping[str, str], config: AuthConfig, peer_host: str | None) -> Identity:
    if peer_host not in {"127.0.0.1", "::1"}:
        raise AuthenticationError("Trusted proxy traffic must originate from loopback")
    if headers.get("Authorization", "").lower().startswith("basic "):
        raise AuthenticationError("Basic authentication is disabled for the OIDC endpoint")
    principal = headers.get("X-Forwarded-Preferred-Username") or headers.get("X-Forwarded-User", "")
    if not PRINCIPAL.fullmatch(principal):
        raise AuthenticationError("Trusted proxy identity is missing or invalid")
    groups = tuple(sorted({item.strip() for item in headers.get("X-Forwarded-Groups", "").split(",") if item.strip()}))
    if config.admin_group not in groups:
        raise AuthorizationError("The authenticated identity is not in the administrator group")
    return Identity(principal=principal, groups=groups, mode=config.mode)


def _emergency_identity(headers: Mapping[str, str], config: AuthConfig) -> Identity:
    expected = "Basic " + base64.b64encode(("admin:" + config.basic_password).encode()).decode()
    if not hmac.compare_digest(headers.get("Authorization", "").encode(), expected.encode()):
        raise AuthenticationError("Emergency credentials are required")
    return Identity(principal="emergency-admin", groups=(config.admin_group,), mode=config.mode)
