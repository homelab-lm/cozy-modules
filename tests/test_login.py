from __future__ import annotations

import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from cozy_modules.login import LoginError, _login_form, verify_login


class _Response:
    def __init__(self, url: str, body: bytes, status: int = 200) -> None:
        self._url = url
        self._body = body
        self._status = status

    def geturl(self) -> str:
        return self._url

    def read(self) -> bytes:
        return self._body

    def getcode(self) -> int:
        return self._status

    def close(self) -> None:
        return None


class _Opener:
    def __init__(self, principal: str = "bootstrap-admin") -> None:
        self.requests = []
        self.principal = principal

    def open(self, request, timeout: int):
        self.requests.append(request)
        if len(self.requests) == 1:
            return _Response(
                "https://keycloak.example.test/realms/cozy/protocol/openid-connect/auth",
                b'<form action="/login-actions/authenticate"><input name="session_code" value="safe"><input name="username"><input type="password" name="password"></form>',
            )
        if len(self.requests) == 2:
            return _Response("https://modules.example.test/", b"")
        return _Response(
            "https://modules.example.test/api/identity",
            json.dumps({"principal": self.principal, "authMode": "trusted-proxy"}).encode(),
        )


def _profile() -> dict:
    return {
        "delivery": {
            "manager": {"namespace": "cozy-modules-system"},
            "auth": {
                "proxy": {"issuerURL": "https://keycloak.example.test/realms/cozy"},
                "bootstrapUser": {
                    "enabled": True,
                    "username": "bootstrap-admin",
                    "passwordSecretName": "bootstrap-password",
                    "passwordSecretKey": "password",
                },
            },
            "ingress": {"host": "modules.example.test", "tlsSecretName": "modules-tls"},
        },
        "verification": {"caSecret": {"namespace": "cozy-modules-system", "name": "modules-ca", "key": "ca.crt"}},
    }


class LoginTests(TestCase):
    def test_parser_keeps_hidden_fields_and_identifies_password_form(self) -> None:
        form = _login_form('<form action="/a"><input name="state" value="one"><input type="password" name="password"></form>')
        self.assertEqual(form["action"], "/a")
        self.assertEqual(form["fields"], {"state": "one", "password": ""})

    def test_oidc_login_returns_sanitized_identity_evidence(self) -> None:
        opener = _Opener()
        with patch("cozy_modules.login._secret_text", side_effect=["only-in-memory-password", "public CA only"]), patch(
            "cozy_modules.login._opener", return_value=opener
        ):
            evidence = verify_login(_profile(), Path("/tmp/kubeconfig"))
        self.assertEqual(evidence["principal"], "bootstrap-admin")
        self.assertTrue(evidence["success"])
        self.assertEqual(evidence["authMode"], "trusted-proxy")
        self.assertEqual(evidence["status"], 200)
        self.assertEqual(len(opener.requests), 3)
        self.assertNotIn("password", json.dumps(evidence))

    def test_identity_mismatch_is_not_accepted(self) -> None:
        with patch("cozy_modules.login._secret_text", side_effect=["only-in-memory-password", "public CA only"]), patch(
            "cozy_modules.login._opener", return_value=_Opener(principal="wrong-user")
        ):
            with self.assertRaisesRegex(LoginError, "does not confirm"):
                verify_login(_profile(), Path("/tmp/kubeconfig"))

    def test_wrong_login_host_is_rejected_before_password_post(self) -> None:
        opener = _Opener()
        profile = _profile()
        profile["delivery"]["auth"]["proxy"]["issuerURL"] = "https://another.example.test/realms/cozy"
        with patch("cozy_modules.login._secret_text", side_effect=["only-in-memory-password", "public CA only"]), patch(
            "cozy_modules.login._opener", return_value=opener
        ):
            with self.assertRaisesRegex(LoginError, "does not match"):
                verify_login(profile, Path("/tmp/kubeconfig"))
        self.assertEqual(len(opener.requests), 1)


if __name__ == "__main__":
    import unittest

    unittest.main()
