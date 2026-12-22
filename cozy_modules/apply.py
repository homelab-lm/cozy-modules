"""Execute reviewed native module recipe operations with optimistic concurrency."""

from __future__ import annotations

import copy
import json
import subprocess
import time
from pathlib import Path
from typing import Any, Mapping, Protocol

from .catalog import CatalogError, Module, dependency_order, kubectl_status, load_catalog
from .reconcile import RESOURCES, ReadError, read_target
from .recipes import render_recipe


class ApplyError(RuntimeError):
    """A native recipe operation cannot be safely applied."""


class KubernetesClient(Protocol):
    def read(self, target: Mapping[str, Any]) -> dict[str, Any] | None: ...

    def merge_patch(self, target: Mapping[str, Any], patch: Mapping[str, Any]) -> dict[str, Any] | None: ...

    def create(self, manifest: Mapping[str, Any]) -> dict[str, Any] | None: ...

    def wait_target(self, target: Mapping[str, Any]) -> dict[str, Any]: ...

    def wait_module(self, module: Module) -> Mapping[str, Any]: ...


class KubectlClient:
    """Small allowlisted Kubernetes client with server dry-run by default."""

    def __init__(self, kubeconfig: Path | None = None, *, execute: bool = False, timeout_seconds: int = 1200):
        self.kubeconfig = kubeconfig
        self.execute = execute
        self.timeout_seconds = timeout_seconds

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
            if "conflict" in result.stderr.lower():
                raise ApplyError("Kubernetes rejected the resource-version guarded patch due to a conflict.")
            raise ApplyError("Kubernetes rejected the resource-version guarded patch.")
        try:
            response = json.loads(result.stdout)
        except json.JSONDecodeError as error:
            raise ApplyError("Kubernetes returned an invalid patch response.") from error
        if not isinstance(response, dict):
            raise ApplyError("Kubernetes returned an unexpected patch response.")
        return response

    def create(self, manifest: Mapping[str, Any]) -> dict[str, Any] | None:
        target = _target_from_manifest(manifest)
        resource = _resource(target)
        arguments = ["kubectl"]
        if self.kubeconfig:
            arguments.extend(["--kubeconfig", str(self.kubeconfig)])
        arguments.extend(["create", "-f", "-", "-o", "json"])
        if target.get("namespace"):
            arguments.extend(["-n", target["namespace"]])
        if not self.execute:
            arguments.append("--dry-run=server")
        try:
            result = subprocess.run(arguments, input=json.dumps(manifest), capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ApplyError("Kubernetes create failed or timed out.") from error
        if result.returncode:
            raise ApplyError(f"Kubernetes rejected Tenant creation for {resource}.")
        try:
            response = json.loads(result.stdout)
        except json.JSONDecodeError as error:
            raise ApplyError("Kubernetes returned an invalid create response.") from error
        if not isinstance(response, dict):
            raise ApplyError("Kubernetes returned an unexpected create response.")
        return response

    def wait_target(self, target: Mapping[str, Any]) -> dict[str, Any]:
        deadline = time.monotonic() + self.timeout_seconds
        while time.monotonic() < deadline:
            current = self.read(target)
            if current is not None:
                return current
            time.sleep(2)
        raise ApplyError("Dependent native target did not appear.")

    def wait_module(self, module: Module) -> Mapping[str, Any]:
        deadline = time.monotonic() + self.timeout_seconds
        last: Mapping[str, Any] | None = None
        while time.monotonic() < deadline:
            observation = kubectl_status({module.id: module}, self.kubeconfig)["modules"][module.id]
            last = observation
            if observation.get("healthy") is True:
                return observation
            time.sleep(2)
        raise ApplyError(f"Module {module.id} did not reach the declared readiness probes: {last}")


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
    _preflight(root, profile, modules, enabled)
    kubernetes = client or KubectlClient(kubeconfig, execute=execute)
    applied: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for module_id in ordered:
        recipe = render_recipe(root, module_id, profile)
        if recipe["state"] in {"manual", "adopted"}:
            skipped.extend(_skipped(module_id, operation) for operation in recipe["operations"])
            continue
        if recipe["state"] != "ready":
            skipped.append({"module": module_id, "reason": recipe["state"], "blockers": recipe["blockers"]})
            continue
        module_applied: list[dict[str, Any]] = []
        for operation in recipe["operations"]:
            if operation.get("apply") != "coordinator-window":
                skipped.append(_skipped(module_id, operation))
                continue
            try:
                created_target = any(
                    item.get("kind") == "tenant-create-if-requested"
                    and item.get("state") in {"created", "dry-run"}
                    and item.get("target") == operation.get("target")
                    for item in module_applied
                )
                result = _apply_operation(kubernetes, modules[module_id], operation, execute, created_target=created_target)
            except (ApplyError, RuntimeError) as error:
                errors.append({"module": module_id, "kind": operation.get("kind"), "error": str(error)})
                return _result(profile, execute, applied, skipped, errors, modules)
            result["module"] = module_id
            applied.append(result)
            module_applied.append(result)
        ready_states = {"applied", "created", "in-sync"}
        if execute and any(item["state"] in ready_states for item in module_applied):
            try:
                readiness = kubernetes.wait_module(modules[module_id])
            except (ApplyError, RuntimeError) as error:
                errors.append({"module": module_id, "kind": "module-readiness", "error": str(error)})
                return _result(profile, execute, applied, skipped, errors, modules)
            for item in module_applied:
                if item["state"] in ready_states:
                    item["readiness"] = readiness
    return _result(profile, execute, applied, skipped, errors, modules)


def _apply_operation(
    client: KubernetesClient, module: Module, operation: Mapping[str, Any], execute: bool, *, created_target: bool = False
) -> dict[str, Any]:
    target = operation.get("target")
    if operation.get("kind") == "tenant-create-if-requested":
        return _create_tenant_if_requested(client, operation, execute)
    if not isinstance(target, Mapping):
        raise ApplyError("Native operation has no target.")
    target = dict(target)
    _resource(target)
    try:
        current = client.read(target)
    except ReadError as error:
        raise ApplyError(str(error)) from error
    if current is None and operation.get("requireExisting") and not created_target:
        raise ApplyError("Profile requires an existing target Tenant unless childTenant.create is true.")
    if current is None and not execute:
        return {
            "kind": operation["kind"],
            "target": target,
            "state": "deferred",
            "reason": "Target is generated by an earlier native module and is unavailable during server dry-run.",
        }
    if current is None:
        current = client.wait_target(target)
    if not isinstance(current, dict):
        raise ApplyError("Native operation target is absent.")
    patch = _patch_for(operation, current)
    if patch is None:
        return {"kind": operation["kind"], "target": target, "state": "in-sync"}
    response = client.merge_patch(target, patch)
    if response is None:
        raise ApplyError("Kubernetes did not return the patched resource.")
    return {
        "kind": operation["kind"],
        "target": target,
        "state": "applied" if execute else "dry-run",
        "resourceVersion": current["metadata"]["resourceVersion"],
        "resultResourceVersion": response.get("metadata", {}).get("resourceVersion"),
    }


def _create_tenant_if_requested(
    client: KubernetesClient, operation: Mapping[str, Any], execute: bool
) -> dict[str, Any]:
    if operation.get("when") is not True:
        return {"kind": operation["kind"], "state": "not-requested"}
    manifest = operation.get("manifest")
    if not isinstance(manifest, Mapping):
        raise ApplyError("Tenant creation operation has no manifest.")
    target = _target_from_manifest(manifest)
    try:
        existing = client.read(target)
    except ReadError as error:
        raise ApplyError(str(error)) from error
    if existing is not None:
        return {"kind": operation["kind"], "target": target, "state": "in-sync"}
    response = client.create(manifest)
    if response is None:
        raise ApplyError("Kubernetes did not return the created Tenant.")
    return {
        "kind": operation["kind"],
        "target": target,
        "state": "created" if execute else "dry-run",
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


def _target_from_manifest(manifest: Mapping[str, Any]) -> dict[str, Any]:
    metadata = manifest.get("metadata")
    if not isinstance(metadata, Mapping):
        raise ApplyError("Manifest metadata is required.")
    target = {
        "apiVersion": manifest.get("apiVersion"),
        "kind": manifest.get("kind"),
        "name": metadata.get("name"),
    }
    if metadata.get("namespace"):
        target["namespace"] = metadata["namespace"]
    _resource(target)
    return target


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


def _preflight(
    root: Path, profile: Mapping[str, Any], modules: Mapping[str, Module], enabled: list[str]
) -> None:
    selected = profile["modules"]
    errors: list[str] = []
    for module_id in enabled:
        for dependency in modules[module_id].dependencies:
            dependency_setting = selected.get(dependency)
            if not isinstance(dependency_setting, Mapping) or dependency_setting.get("desired") != "enabled":
                errors.append(f"{module_id} requires enabled dependency {dependency}")
        rendered = render_recipe(root, module_id, profile)
        if rendered["state"] == "blocked":
            errors.extend(f"{module_id}: {blocker}" for blocker in rendered["blockers"])
    if errors:
        raise ApplyError("Preflight failed: " + "; ".join(sorted(set(errors))))


def _result(
    profile: Mapping[str, Any],
    execute: bool,
    applied: list[dict[str, Any]],
    skipped: list[dict[str, Any]],
    errors: list[dict[str, Any]],
    modules: Mapping[str, Module],
) -> dict[str, Any]:
    disabled_external_runbooks = []
    selected = profile.get("modules", {})
    if isinstance(selected, Mapping):
        for module_id, settings in selected.items():
            if not isinstance(settings, Mapping) or settings.get("desired") == "enabled":
                continue
            module = modules.get(module_id)
            if module and module.data["activation"]["kind"] == "external":
                disabled_external_runbooks.append(module_id)
    return {
        "profile": profile.get("id"),
        "execute": execute,
        "mode": "execute" if execute else "server-dry-run",
        "success": not errors,
        "applied": applied,
        "skipped": skipped,
        "disabledExternalRunbooks": sorted(disabled_external_runbooks),
        "errors": errors,
    }
