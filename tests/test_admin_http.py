import base64
import json
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from cozy_modules.catalog import Module
from ui.server import Handler, configure_in_cluster_client


class AdminHTTPTests(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.password = "a-test-password-never-used-in-production"
        self.server.modules = {
            "vast-ai": Module({"id": "vast-ai", "scope": "external", "activation": {"kind": "external"},
                               "dependencies": [], "verification": "Verify external lifecycle"}, Path("vast-ai"))
        }
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.auth = "Basic " + base64.b64encode(("admin:" + self.server.password).encode()).decode()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def request(self, path, authenticated=True, data=None, action=True):
        headers = {"Authorization": self.auth} if authenticated else {}
        if data is not None:
            headers["Content-Type"] = "application/json"
            if action:
                headers["X-Cozy-Action"] = "admin"
        body = json.dumps(data).encode() if data is not None else None
        return urlopen(Request(self.url + path, data=body, headers=headers), timeout=5)

    def test_authentication_and_inventory(self):
        with self.assertRaises(HTTPError) as error:
            self.request("/api/modules", authenticated=False)
        self.assertEqual(error.exception.code, 401)
        self.assertEqual(error.exception.headers["WWW-Authenticate"], 'Basic realm="Cozy Modules Emergency"')
        error.exception.close()
        with patch("ui.server.kubectl_status", return_value={"modules": {}}):
            with self.request("/api/modules") as response:
                self.assertEqual(json.load(response)[0]["id"], "vast-ai")

    def test_external_activation_cannot_execute(self):
        payload = {"module": "vast-ai", "operation": "enable"}
        with self.assertRaises(HTTPError) as error:
            self.request("/api/plan", data=payload, action=False)
        self.assertEqual(error.exception.code, 403)
        error.exception.close()
        with self.request("/api/plan", data=payload) as response:
            self.assertFalse(json.load(response)["change"]["runnable"])
        with self.assertRaises(HTTPError) as error:
            self.request("/api/apply", data=dict(payload, revision="invented"))
        self.assertEqual(error.exception.code, 400)
        error.exception.close()

    def test_identity_and_configuration_require_authentication(self):
        with self.request("/api/identity") as response:
            self.assertEqual(json.load(response)["principal"], "emergency-admin")
        self.server.profile = {"id": "laboratory", "modules": {"vast-ai": {"desired": "enabled"}}}
        with self.assertRaises(HTTPError) as error:
            self.request("/api/configuration?module=vast-ai", authenticated=False)
        self.assertEqual(error.exception.code, 401)
        error.exception.close()
        with patch("ui.server.plan_recipe_drift", return_value={"state": "manual", "differences": []}) as compare:
            with self.request("/api/configuration?module=vast-ai") as response:
                self.assertEqual(json.load(response)["state"], "manual")
            compare.assert_called_once()


class InClusterClientTests(unittest.TestCase):
    def test_config_uses_rotating_mounted_token_file(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"KUBERNETES_SERVICE_HOST": "10.96.0.1", "KUBERNETES_SERVICE_PORT_HTTPS": "443"}, clear=True):
            destination = Path(directory) / "config"
            configure_in_cluster_client(destination)
            config = json.loads(destination.read_text())
            self.assertEqual(config["clusters"][0]["cluster"]["server"], "https://10.96.0.1:443")
            self.assertEqual(config["users"][0]["user"], {"tokenFile": "/var/run/secrets/kubernetes.io/serviceaccount/token"})
            self.assertEqual(os.environ["KUBECONFIG"], str(destination))


if __name__ == "__main__":
    unittest.main()
