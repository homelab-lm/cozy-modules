"""Private administrator UI, backed by the validated module inventory."""

import base64
import hmac
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from cozy_modules.catalog import CatalogError, kubectl_status, profile_plan, status_report, validate_catalog
from ui.operations import apply_change, prepare_change


ROOT = Path(os.environ.get("COZY_MODULES_ROOT", Path(__file__).resolve().parents[1]))


def configure_in_cluster_client(destination=Path("/tmp/cozy-modules-kubeconfig")):
    host = os.environ.get("KUBERNETES_SERVICE_HOST")
    if not host or os.environ.get("KUBECONFIG"):
        return
    port = os.environ.get("KUBERNETES_SERVICE_PORT_HTTPS", "443")
    address = f"[{host}]" if ":" in host else host
    mounted = "/var/run/secrets/kubernetes.io/serviceaccount"
    config = {
        "apiVersion": "v1", "kind": "Config", "current-context": "in-cluster",
        "clusters": [{"name": "cluster", "cluster": {"server": f"https://{address}:{port}", "certificate-authority": f"{mounted}/ca.crt"}}],
        "users": [{"name": "manager", "user": {"tokenFile": f"{mounted}/token"}}],
        "contexts": [{"name": "in-cluster", "context": {"cluster": "cluster", "user": "manager"}}],
    }
    destination.write_text(json.dumps(config))
    destination.chmod(0o600)
    os.environ["KUBECONFIG"] = str(destination)


class Handler(BaseHTTPRequestHandler):
    def _auth(self):
        expected = "Basic " + base64.b64encode(("admin:" + self.server.password).encode()).decode()
        if hmac.compare_digest(self.headers.get("Authorization", "").encode(), expected.encode()):
            return True
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="Cozy Modules"')
        self.send_header("Content-Length", "0")
        self.end_headers()
        return False

    def _send(self, payload, status=200, content_type="application/json"):
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            self._send({"status": "ok"})
            return
        if not self._auth():
            return
        try:
            if self.path == "/":
                self._send((ROOT / "ui" / "index.html").read_bytes(), content_type="text/html; charset=utf-8")
            elif self.path == "/api/modules":
                modules = self.server.modules
                observed = {m["id"]: m for m in status_report(modules, kubectl_status(modules))}
                evidence = getattr(self.server, "evidence", {})
                self._send([dict(m.data, observed=observed[m.id], testResult=evidence.get(m.id)) for m in modules.values()])
            else:
                self._send({"error": "Not found"}, 404)
        except (CatalogError, RuntimeError, OSError):
            self._send({"error": "Unable to read module status"}, 503)

    def do_POST(self):
        if not self._auth():
            return
        if self.headers.get("X-Cozy-Action") != "admin" or self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            self._send({"error": "Invalid administrative request"}, 403)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 4096:
                raise ValueError("Invalid request size")
            data = json.loads(self.rfile.read(size))
            module = self.server.modules[data["module"]]
            operation = data["operation"]
            profile = {"id": "admin", "modules": {module.id: {"desired": "enabled" if operation == "enable" else "disabled"}}}
            plan = profile_plan(self.server.modules, profile, operation)
            if operation == "enable":
                dependencies = {item["id"] for item in plan["changes"]} - {module.id}
                if dependencies:
                    records = {key: self.server.modules[key] for key in dependencies}
                    observed = kubectl_status(records)["modules"]
                    waiting = sorted(key for key in dependencies if observed.get(key, {}).get("healthy") is not True)
                    if waiting:
                        plan["blockers"].append("Dependencies not confirmed ready: " + ", ".join(waiting))
                        plan["safeToApply"] = False
            if self.path == "/api/plan":
                self._send({"plan": plan, "change": prepare_change(module, operation)})
            elif self.path == "/api/apply":
                if not plan["safeToApply"]:
                    raise ValueError("Module dependencies are not ready")
                result = apply_change(module, operation, data["revision"])
                self.log_message("Accepted module action: %s %s", operation, module.id)
                self._send(result)
            else:
                self._send({"error": "Not found"}, 404)
        except (KeyError, TypeError, ValueError, CatalogError) as error:
            self._send({"error": str(error)}, 400)
        except (RuntimeError, OSError):
            self._send({"error": "The requested change could not be completed"}, 503)


def main():
    password = os.environ.get("COZY_MODULES_PASSWORD", "")
    if len(password) < 24:
        raise SystemExit("COZY_MODULES_PASSWORD must contain at least 24 characters")
    configure_in_cluster_client()
    address = os.environ.get("COZY_MODULES_BIND", "0.0.0.0")
    port = int(os.environ.get("COZY_MODULES_PORT", "8080"))
    server = ThreadingHTTPServer((address, port), Handler)
    server.password = password
    server.modules = validate_catalog(ROOT)
    evidence_file = ROOT / "verification.json"
    server.evidence = json.loads(evidence_file.read_text()).get("modules", {}) if evidence_file.is_file() else {}
    server.serve_forever()


if __name__ == "__main__":
    main()
