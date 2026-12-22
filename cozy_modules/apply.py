"""Execute reviewed native module recipe operations with optimistic concurrency."""

from __future__ import annotations

import copy
import json
import subprocess
from pathlib import Path
from typing import Any, Mapping, Protocol

from .catalog import CatalogError, dependency_order, load_catalog
from .reconcile import RESOURCES, ReadError, read_target
from .recipes import render_recipe


class ApplyError(RuntimeError):
    """A native recipe operation cannot be safely applied."""


class KubernetesClient(Protocol):
    def read(self, target: Mapping[str, Any]) -> dict[str, Any] | None: ...

    def merge_patch(self, target: Mapping[str, Any], patch: Mapping[str, Any]) -> dict[str, Any] | None: ...

    def wait(self, target: Mapping[str, Any]) -> None: ...


class KubectlClient:
    """Small allowlisted Kubernetes client with server dry-run by default."""

    def __init__(self, kubeconfig: Path | None = None, *, execute: bool = False):
        self.kubeconfig = kubeconfig
        self.execute = execute

    def read(self, target: Mapping[str, Any]) -> dict[str, Any] | None:
        return read_target(target, self.kubeconfig)

    def merge_patch(self, target: Mapping[str, Any], patch: Mapping[str, Any]) -> dict[str, Any] | None:
        resource = _resource(target)
        arguments = ["kubectl"]
        if self.kubeconfig:
            arguments.extend(["--kubeconfig", str(self.kubeconfig)])
        arguments.extend(["patch", f"{resource}/{target['name']}", "--type=merge", "-p", json.dumps(patch), "-o", "json"])
        if target.get("namespace"):
            arguments.extend(["-n", target["namespace"]])
        if not self.execute:
            arguments.append("--dry-run=server")
        try:
            result = subprocess.run(arguments, capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ApplyError("Kubernetes patch failed or timed out.") from error
        if result.returncode:
            raise ApplyError("Kubernetes rejected the resource-version guarded patch.")
        try:
            response = json.loads(result.stdout)
        except json.JSONDecodeError as error:
            raise ApplyError("Kubernetes returned an invalid patch response.") from error
        if not isinstance(response, dict):
            raise ApplyError("Kubernetes returned an unexpected patch response.")
        return response

    def wait(self, target: Mapping[str, Any]) -> None:
        if not self.execute:
            return
        resource = _resource(target)
        arguments = ["kubectl"]
        if self.kubeconfig:
            arguments.extend(["--kubeconfig", str(self.kubeconfig)])
        arguments.extend(["wait", "--for=condition=Ready", f"{resource}/{target['name']}", "--timeout=180s"])
        if target.get("namespace"):
            arguments.extend(["-n", target["namespace"]])
        try:
            result = subprocess.run(arguments, capture_output=True, text=True, timeout=190)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ApplyError("Kubernetes readiness wait failed or timed out.") from error
        if result.returncode:
            raise ApplyError("Patched resource did not become Ready.")


def apply_profile(
    root: Path,
    profile: Mapping[str, Any],
    *,
    kubeconfig: Path | None = None,
    execute: bool = False,
    client: KubernetesClient | None = None,
) -> dict[str, Any]:
    """Apply enabled native coordinator-window operations in dependency order.

    A caller must opt into execute. The default sends only server dry-run
    patches while retaining resource-version checks and the exact sequence.
    """
    modules = load_catalog(root)
    selected = profile.get("modules")
    if not isinstance(selected, dict):
        raise ApplyError("Profile modules must be an object.")
    enabled = [module_id for module_id, settings in selected.items()
               if isinstance(settings, dict) and settings.get("desired") == "enabled"]
    try:
        ordered = dependency_order(modules, enabled)
    except CatalogError as error:
        raise ApplyError(str(error)) from error
    kubernetes = client or KubectlClient(kubeconfig, execute=execute)
    applied: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for module_id in ordered:
        recipe = render_recipe(root, module_id, profile)
        if recipe["state"] != "ready":
            skipped.append({"module": module_id, "reason": recipe["state"], "blockers": recipe["blockers"]})
            continue
        for operation in recipe["operations"]:
            if operation.get("apply") != "coordinator-window":
                skipped.append(_skipped(module_id, operation))
                continue
            result = _apply_operation(kubernetes, operation, execute)
            result["module"] = module_id
            applied.append(result)
    return {
        "profile": profile.get("id"),
        "execute": execute,
        "mode": "execute" if execute else "server-dry-run",
        "applied": applied,
        "skipped": skipped,
    }


def _apply_operation(client: KubernetesClient, operation: Mapping[str, Any], execute: bool) -> dict[str, Any]:
    target = operation.get("target")
    if not isinstance(target, Mapping):
        raise ApplyError("Native operation has no target.")
    target = dict(target)
    _resource(target)
    current = _read_current(client, target)
    patch = _patch_for(operation, current)
    if patch is None:
        return {"kind": operation["kind"], "target": target, "state": "in-sync"}
    response = client.merge_patch(target, patch)
    if response is None:
        raise ApplyError("Kubernetes did not return the patched resource.")
    if execute:
        client.wait(target)
        _read_current(client, target)
    return {
        "kind": operation["kind"],
        "target": target,
        "state": "applied" if execute else "dry-run",
        "resourceVersion": current["metadata"]["resourceVersion"],
        "resultResourceVersion": response.get("metadata", {}).get("resourceVersion"),
    }


def _patch_for(operation: Mapping[str, Any], current: Mapping[str, Any]) -> dict[str, Any] | None:
    version = current.get("metadata", {}).get("resourceVersion")
    if not isinstance(version, str) or not version:
        raise ApplyError("Target has no resourceVersion for optimistic concurrency.")
    if isinstance(operation.get("ensureListContains"), Mapping):
        policy = operation["ensureListContains"]
        path = policy.get("path")
        values = policy.get("values")
        if not isinstance(path, str) or not isinstance(values, list):
            raise ApplyError("Package enable operation is malformed.")
        current_values = _lookup(current, path)
        if current_values is None:
            current_values = []
        if not isinstance(current_values, list):
            raise ApplyError("Package enable target has an unexpected list type.")
        merged = current_values + [value for value in values if value not in current_values]
        if merged == current_values:
            return None
        desired = _path_patch(path, merged)
    else:
        desired = operation.get("mergePatch")
        if not isinstance(desired, Mapping):
            raise ApplyError("Coordinator-window operation has no merge patch.")
        desired = copy.deepcopy(desired)
        if _matches(current, desired):
            return None
    if not isinstance(desired, dict):
        raise ApplyError("Native patch must be an object.")
    desired["metadata"] = {"resourceVersion": version}
    return desired


def _read_current(client: KubernetesClient, target: Mapping[str, Any]) -> dict[str, Any]:
    try:
        current = client.read(target)
    except ReadError as error:
        raise ApplyError(str(error)) from error
    if not isinstance(current, dict):
        raise ApplyError("Native operation target is absent.")
    return current


def _resource(target: Mapping[str, Any]) -> str:
    resource = RESOURCES.get((target.get("apiVersion"), target.get("kind")))
    if not resource or not isinstance(target.get("name"), str):
        raise ApplyError("Native operation target is not allowlisted.")
    return resource


def _lookup(value: Any, path: str) -> Any:
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


def _path_patch(path: str, value: Any) -> dict[str, Any]:
    patch: Any = value
    for part in reversed(path.split(".")):
        patch = {part: patch}
    return patch


def _matches(current: Any, desired: Any) -> bool:
    if isinstance(desired, Mapping):
        return isinstance(current, Mapping) and all(_matches(current.get(key), value) for key, value in desired.items())
    return current == desired


def _skipped(module_id: str, operation: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "module": module_id,
        "kind": operation.get("kind"),
        "state": "manual",
        "reason": operation.get("reason", "Operation is outside the native coordinator window."),
    }
