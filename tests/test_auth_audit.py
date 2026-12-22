import json
from pathlib import Path
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from ui.audit import AuditError, AuditLog
from ui.auth import AuthConfig, AuthenticationError, AuthorizationError, authenticate
from ui.server import Handler, validate_bind


class AuthTests(unittest.TestCase):
    def test_trusted_proxy_rejects_basic_and_spoofed_group(self):
        config = AuthConfig("trusted-proxy", "cozystack-cluster-admin")
        with self.assertRaises(AuthenticationError):
            authenticate({"Authorization": "Basic ignored"}, config)
        with self.assertRaises(AuthorizationError):
            authenticate({"X-Forwarded-User": "intruder", "X-Forwarded-Groups": "tenant-root-admin"}, config, "127.0.0.1")

    def test_trusted_proxy_rejects_non_loopback_header_spoofing(self):
        with self.assertRaises(AuthenticationError):
            authenticate(
                {"X-Forwarded-User": "attacker", "X-Forwarded-Groups": "cozystack-cluster-admin"},
                AuthConfig("trusted-proxy", "cozystack-cluster-admin"),
                "10.244.1.15",
            )

    def test_trusted_proxy_requires_loopback_bind(self):
        with self.assertRaises(AuthenticationError):
            validate_bind(AuthConfig("trusted-proxy", "cozystack-cluster-admin"), "0.0.0.0")

    def test_trusted_proxy_accepts_only_authorized_principal(self):
        identity = authenticate(
            {"X-Forwarded-Preferred-Username": "miguel", "X-Forwarded-Groups": "tenant-root-admin,cozystack-cluster-admin"},
            AuthConfig("trusted-proxy", "cozystack-cluster-admin"),
            "127.0.0.1",
        )
        self.assertEqual(identity.principal, "miguel")
        self.assertEqual(identity.mode, "trusted-proxy")


class FailingAudit:
    def record(self, **unused):
        raise AuditError("unavailable")


class AuditTests(unittest.TestCase):
    def test_file_audit_excludes_payload_and_exports_records(self):
        with tempfile.TemporaryDirectory() as directory:
            audit = AuditLog(Path(directory) / "audit.jsonl")
            audit.record(principal="miguel", auth_mode="trusted-proxy", action="plan", operation="enable", outcome="ready", module="etcd", resource_version="42")
            records = audit.export()
        self.assertEqual(records[0]["principal"], "miguel")
        self.assertNotIn("payload", records[0])

    def test_audit_failure_blocks_apply_before_mutation(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.auth_config = AuthConfig("trusted-proxy", "cozystack-cluster-admin")
        server.password = "unused"
        server.audit = FailingAudit()
        server.modules = {"etcd": SimpleNamespace(id="etcd", dependencies=[], data={"activation": {"kind": "tenant-flag"}, "dependencies": [], "verification": "test"})}
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        request = Request(
            f"http://127.0.0.1:{server.server_port}/api/apply",
            data=json.dumps({"module": "etcd", "operation": "enable", "revision": "preview"}).encode(),
            headers={"Content-Type": "application/json", "X-Cozy-Action": "admin", "X-Forwarded-User": "miguel", "X-Forwarded-Groups": "cozystack-cluster-admin"},
        )
        change = {"runnable": True, "revision": "preview", "patch": {"metadata": {"resourceVersion": "7"}}}
        try:
            with patch("ui.server.kubectl_status", return_value={"modules": {"etcd": {"state": "disabled", "healthy": None}}}), patch("ui.server.prepare_change", return_value=change), patch("ui.server.apply_change") as apply:
                with self.assertRaises(HTTPError) as error:
                    urlopen(request, timeout=5)
                self.assertEqual(error.exception.code, 503)
                error.exception.close()
                apply.assert_not_called()
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

    def test_stale_preview_is_audited_without_payload(self):
        with tempfile.TemporaryDirectory() as directory:
            server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            server.auth_config = AuthConfig("trusted-proxy", "cozystack-cluster-admin")
            server.password = "unused"
            server.audit = AuditLog(Path(directory) / "audit.jsonl")
            server.modules = {"etcd": SimpleNamespace(id="etcd", dependencies=[], data={"activation": {"kind": "tenant-flag"}, "dependencies": [], "verification": "test"})}
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            request = Request(
                f"http://127.0.0.1:{server.server_port}/api/apply",
                data=json.dumps({"module": "etcd", "operation": "enable", "revision": "stale"}).encode(),
                headers={"Content-Type": "application/json", "X-Cozy-Action": "admin", "X-Forwarded-User": "miguel", "X-Forwarded-Groups": "cozystack-cluster-admin"},
            )
            change = {"runnable": True, "revision": "fresh", "patch": {"metadata": {"resourceVersion": "7"}}}
            try:
                with patch("ui.server.kubectl_status", return_value={"modules": {"etcd": {"state": "disabled", "healthy": None}}}), patch("ui.server.prepare_change", return_value=change), patch("ui.server.apply_change", side_effect=ValueError("stale")):
                    with self.assertRaises(HTTPError) as error:
                        urlopen(request, timeout=5)
                    self.assertEqual(error.exception.code, 400)
                    error.exception.close()
            finally:
                server.shutdown()
                server.server_close()
                thread.join()
            records = server.audit.export()
        self.assertEqual(records[-1]["outcome"], "failed")
        self.assertEqual(records[-1]["resourceVersion"], "7")
        self.assertNotIn("revision", records[-1])


if __name__ == "__main__":
    unittest.main()
