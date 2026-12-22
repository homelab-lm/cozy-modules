"""Private administrator UI with trusted-proxy identity and audit boundaries."""

from __future__ import annotations

import json
import logging
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from cozy_modules.catalog import CatalogError, dependency_order, kubectl_status, load_profile, profile_plan, status_report, validate_catalog
from cozy_modules.evidence import evaluate_evidence, load_evidence
from cozy_modules.reconcile import plan_recipe_drift
from ui.audit import AuditError, AuditLog
from ui.auth import AuthConfig, AuthenticationError, AuthorizationError, Identity, authenticate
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


def desired_state(profile: dict | None, module_id: str) -> dict[str, str]:
    if not profile:
        return {"state": "unconfigured", "profile": "none"}
    setting = profile["modules"].get(module_id, {})
    return {"state": setting.get("desired", "unconfigured"), "profile": profile["id"]}


def dashboard_modules_url() -> str | None:
    value = os.environ.get("COZY_MODULES_DASHBOARD_URL", "")
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        return None
    return value.rstrip("/") + "/admin/modules"


def validate_bind(auth_config: AuthConfig, address: str) -> None:
    if auth_config.mode == "trusted-proxy" and address not in {"127.0.0.1", "::1", "localhost"}:
        raise AuthenticationError("Trusted-proxy mode requires a loopback manager bind")


class Handler(BaseHTTPRequestHandler):
    def _identity(self) -> Identity | None:
        config = getattr(self.server, "auth_config", AuthConfig("basic-emergency", "cozystack-cluster-admin", self.server.password))
        try:
            return authenticate(self.headers, config, self.client_address[0])
        except AuthenticationError as error:
            self._send({"error": str(error)}, 401, basic_challenge=config.mode == "basic-emergency")
        except AuthorizationError as error:
            self._send({"error": str(error)}, 403)
        return None

    def _send(self, payload, status=200, content_type="application/json", basic_challenge=False):
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        if basic_challenge:
            self.send_header("WWW-Authenticate", 'Basic realm="Cozy Modules Emergency"')
        self.end_headers()
        self.wfile.write(body)

    def _record(self, identity: Identity, action: str, operation: str, outcome: str, module: str | None, resource_version: str | None) -> None:
        audit = getattr(self.server, "audit", AuditLog())
        audit.record(principal=identity.principal, auth_mode=identity.mode, action=action, operation=operation, outcome=outcome, module=module, resource_version=resource_version)

    def do_GET(self):
        if self.path == "/health":
            self._send({"status": "ok"})
            return
        identity = self._identity()
        if identity is None:
            return
        try:
            path = urlsplit(self.path)
            if path.path == "/":
                self._send((ROOT / "ui" / "index.html").read_bytes(), content_type="text/html; charset=utf-8")
            elif path.path == "/api/identity":
                self._send({"principal": identity.principal, "authMode": identity.mode, "cozystackModulesUrl": dashboard_modules_url()})
            elif path.path == "/api/modules":
                modules = self.server.modules
                observed = {item["id"]: item for item in status_report(modules, kubectl_status(modules))}
                evidence = load_evidence(ROOT)
                profile = getattr(self.server, "profile", None)
                self._send([
                    dict(
                        module.data,
                        desired=desired_state(profile, module.id),
                        observed=observed[module.id],
                        evidence=evaluate_evidence(evidence.get(module.id, []), observed[module.id]),
                        recipe={"activation": module.data["activation"], "dependencies": module.dependencies, "verification": module.data["verification"]},
                    )
                    for module in modules.values()
                ])
            elif path.path == "/api/configuration":
                module_id = parse_qs(path.query).get("module", [""])[0]
                if module_id not in self.server.modules:
                    self._send({"error": "Unknown module"}, 404)
                    return
                profile = getattr(self.server, "profile", None)
                if not profile:
                    self._send({"error": "No environment profile is configured"}, 409)
                    return
                self._send(plan_recipe_drift(ROOT, module_id, profile))
            elif path.path == "/api/audit":
                limit = int(parse_qs(path.query).get("limit", ["100"])[0])
                self._send({"records": self.server.audit.export(limit), "storage": "stdout-and-optional-file"})
            else:
                self._send({"error": "Not found"}, 404)
        except (AuditError, CatalogError, OSError, ValueError):
            self._send({"error": "Unable to read administrator data"}, 503)

    def do_POST(self):
        identity = self._identity()
        if identity is None:
            return
        if self.headers.get("X-Cozy-Action") != "admin" or self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            self._send({"error": "Invalid administrative request"}, 403)
            return
        module = None
        resource_version = None
        operation = "unknown"
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 4096:
                raise ValueError("Invalid request size")
            data = json.loads(self.rfile.read(size))
            module = self.server.modules[data["module"]]
            operation = data["operation"]
            profile = {"id": "admin", "modules": {module.id: {"desired": "enabled" if operation == "enable" else "disabled"}}}
            targets = dependency_order(self.server.modules, [module.id]) if operation == "enable" else [module.id]
            observations = kubectl_status({key: self.server.modules[key] for key in targets})
            plan = profile_plan(self.server.modules, profile, operation, observations, live=True)
            if operation == "enable":
                dependencies = set(targets) - {module.id}
                observed = observations["modules"]
                waiting = sorted(key for key in dependencies if observed.get(key, {}).get("healthy") is not True)
                if waiting:
                    plan["blockers"].append("Dependencies not confirmed ready: " + ", ".join(waiting))
                    plan["safeToApply"] = False
            change = prepare_change(module, operation)
            resource_version = change.get("patch", {}).get("metadata", {}).get("resourceVersion")
            if self.path == "/api/plan":
                outcome = "ready" if plan["safeToApply"] and change["runnable"] else "blocked"
                self._record(identity, "plan", operation, outcome, module.id, resource_version)
                self._send({"plan": plan, "change": change})
                return
            if self.path != "/api/apply":
                self._send({"error": "Not found"}, 404)
                return
            if not plan["safeToApply"] or not change["runnable"]:
                self._record(identity, "apply", operation, "blocked", module.id, resource_version)
                self._send({"error": "Module change requires further review"}, 400)
                return
            self._record(identity, "apply", operation, "requested", module.id, resource_version)
            result = apply_change(module, operation, data["revision"])
            try:
                self._record(identity, "apply", operation, "succeeded", module.id, result.get("resourceVersion"))
            except AuditError:
                result["auditWarning"] = "The change completed but success audit storage was unavailable"
            self._send(result)
        except AuditError:
            self._send({"error": "Audit recording is unavailable"}, 503)
        except (KeyError, TypeError, ValueError, CatalogError):
            if module is not None:
                try:
                    self._record(identity, "plan" if self.path == "/api/plan" else "apply", operation, "failed", module.id, resource_version)
                except AuditError:
                    pass
            self._send({"error": "The administrative action was rejected"}, 400)
        except (RuntimeError, OSError):
            try:
                self._record(identity, "apply", operation, "failed", module.id if module else None, resource_version)
            except AuditError:
                pass
            self._send({"error": "The requested change could not be completed"}, 503)


def main():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        auth_config = AuthConfig.from_environment()
    except AuthenticationError as error:
        raise SystemExit(str(error)) from None
    configure_in_cluster_client()
    address = os.environ.get("COZY_MODULES_BIND", "0.0.0.0")
    try:
        validate_bind(auth_config, address)
    except AuthenticationError as error:
        raise SystemExit(str(error)) from None
    port = int(os.environ.get("COZY_MODULES_PORT", "8080"))
    audit_path = os.environ.get("COZY_MODULES_AUDIT_PATH")
    server = ThreadingHTTPServer((address, port), Handler)
    server.auth_config = auth_config
    server.password = auth_config.basic_password
    server.audit = AuditLog(Path(audit_path)) if audit_path else AuditLog()
    profile_path = Path(os.environ.get("COZY_MODULES_PROFILE", ROOT / "profiles" / "laboratory.json"))
    server.profile = load_profile(profile_path)
    server.modules = validate_catalog(ROOT, profile_path)
    server.serve_forever()


if __name__ == "__main__":
    main()
