"""Read-only configuration comparison for resolved native recipes."""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
from typing import Any, Callable, Mapping

from .recipes import render_recipe


RESOURCES = {
    ("apps.cozystack.io/v1alpha1", "Tenant"): "tenants.apps.cozystack.io",
    ("apps.cozystack.io/v1alpha1", "Monitoring"): "monitorings.apps.cozystack.io",
    ("cozystack.io/v1alpha1", "Package"): "packages.cozystack.io",
    ("velero.io/v1", "BackupStorageLocation"): "backupstoragelocations.velero.io",
    ("storage.k8s.io/v1", "StorageClass"): "storageclasses.storage.k8s.io",
}
NAME = re.compile(r"^[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?$")
MISSING = object()


class ReadError(RuntimeError):
    """A declared configuration target could not be read."""


def read_target(target: Mapping[str, Any], kubeconfig: Path | None = None) -> dict[str, Any] | None:
    resource = RESOURCES.get((target.get("apiVersion"), target.get("kind")))
    name, namespace = target.get("name"), target.get("namespace")
    if not resource or not isinstance(name, str) or not NAME.fullmatch(name):
        raise ReadError("Configuration target is not an allowed native resource.")
    if namespace is not None and (not isinstance(namespace, str) or not NAME.fullmatch(namespace)):
        raise ReadError("Invalid target namespace.")
    args = ["kubectl"]
    if kubeconfig:
        args.extend(["--kubeconfig", str(kubeconfig)])
    args.extend(["get", f"{resource}/{name}", "--ignore-not-found", "-o", "json"])
    if namespace:
        args.extend(["-n", namespace])
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=15)
        if result.returncode:
            raise ReadError("Kubernetes rejected the configuration read.")
        if not result.stdout.strip():
            return None
        value = json.loads(result.stdout)
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as error:
        raise ReadError("Configuration read failed or timed out.") from error
    if not isinstance(value, dict):
        raise ReadError("Unexpected Kubernetes response.")
    return value


def _lookup(value: Any, path: str) -> Any:
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            return MISSING
        value = value[part]
    return value


def _display(path: str, value: Any) -> Any:
    if value is MISSING:
        return None
    if any(part.lower() in {"password", "token", "secret", "clientsecret", "apikey"} for part in path.split(".")):
        return "[redacted]"
    return value


def _differences(current: Any, desired: Mapping[str, Any], prefix: str = "") -> list[dict[str, Any]]:
    differences = []
    for key, value in desired.items():
        path = f"{prefix}.{key}" if prefix else key
        actual = current.get(key, MISSING) if isinstance(current, dict) else MISSING
        if isinstance(value, dict) and value:
            differences.extend(_differences(actual, value, path))
        elif actual is MISSING or actual != value:
            differences.append({"path": path, "current": _display(path, actual), "desired": _display(path, value)})
    return differences


def _compare(operation: Mapping[str, Any], client: Callable[[Mapping[str, Any]], dict | None]) -> dict[str, Any]:
    manifest = operation.get("manifest")
    target = operation.get("target")
    if isinstance(manifest, dict):
        metadata = manifest.get("metadata", {})
        target = {"apiVersion": manifest.get("apiVersion"), "kind": manifest.get("kind"), "name": metadata.get("name")}
        if metadata.get("namespace"):
            target["namespace"] = metadata["namespace"]
    if not isinstance(target, dict) or (target.get("apiVersion"), target.get("kind")) not in RESOURCES:
        return {"kind": operation["kind"], "state": "manual", "reason": operation.get("reason", "Requires a separate procedure.")}
    summary: dict[str, Any] = {"kind": operation["kind"], "target": target}
    try:
        current = client(target)
    except ReadError as error:
        return dict(summary, state="unknown", reason=str(error))
    if current is None:
        return dict(summary, state="drift", differences=[{"path": "resource", "current": "absent", "desired": "present"}])
    summary["resourceVersion"] = current.get("metadata", {}).get("resourceVersion")
    if operation.get("ensureListContains"):
        policy = operation["ensureListContains"]
        path = policy["path"]
        existing = _lookup(current, path)
        if existing is MISSING:
            existing = []
        if not isinstance(existing, list):
            return dict(summary, state="unknown", reason="Existing package list has unexpected type.")
        missing = [value for value in policy["values"] if value not in existing]
        diff = []
        if missing:
            independently_present = []
            for name in missing:
                try:
                    package = client({"apiVersion": "cozystack.io/v1alpha1", "kind": "Package", "name": name})
                except ReadError:
                    continue
                if package and package.get("metadata", {}).get("name") == name:
                    independently_present.append(name)
            diff = [{"path": path, "missingItems": missing, "alreadyPresentPackages": independently_present}]
    elif isinstance(operation.get("mergePatch"), dict):
        diff = _differences(current, operation["mergePatch"])
    elif isinstance(manifest, dict):
        desired = {k: v for k, v in manifest.items() if k not in {"apiVersion", "kind", "metadata"}}
        diff = _differences(current, desired)
    else:
        return dict(summary, state="manual", reason=operation.get("reason", "No comparable native configuration."))
    return dict(summary, state="drift" if diff else "in-sync", differences=diff, manual=bool(operation.get("manual")))


def plan_recipe_drift(root: Path, module_id: str, profile: Mapping[str, Any],
                      kubeconfig: Path | None = None, client: Callable | None = None) -> dict[str, Any]:
    recipe = render_recipe(root, module_id, profile)
    if recipe["state"] in {"blocked", "disabled"}:
        return {"state": recipe["state"], "blockers": recipe["blockers"], "differences": [], "operations": []}
    if recipe["state"] in {"manual", "adopted"}:
        operations = [{"kind": item["kind"], "state": "manual", "reason": item.get("reason")}
                      for item in recipe["operations"]]
        return {"state": "manual", "differences": [], "operations": operations}
    reader = client or (lambda target: read_target(target, kubeconfig))
    operations = [_compare(item, reader) for item in recipe["operations"]]
    differences = [dict(diff, target=operation.get("target")) for operation in operations for diff in operation.get("differences", [])]
    states = {item["state"] for item in operations}
    state = "in-sync"
    if "manual" in states or any(item.get("manual") for item in operations):
        state = "manual"
    if "drift" in states:
        state = "drift"
    if "unknown" in states:
        state = "unknown"
    return {"state": state, "differences": differences, "operations": operations}
