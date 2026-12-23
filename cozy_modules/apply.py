"""Execute reviewed native module recipe operations with optimistic concurrency."""

from __future__ import annotations

import copy
import json
import subprocess
import threading
import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from pathlib import Path
from typing import Any, Mapping, Protocol

from .catalog import CatalogError, Module, _read_probe, dependency_order, kubectl_status, load_catalog
from .reconcile import RESOURCES, ReadError, read_target
from .recipes import render_recipe


class ApplyError(RuntimeError):
    """A native recipe operation cannot be safely applied."""

    def __init__(self, message: str, *, evidence: list[dict[str, Any]] | None = None):
        super().__init__(message)
        self.evidence = evidence or []


class ConflictError(ApplyError):
    """A resource-version guard rejected a patch."""


CONFLICT_RETRY_WINDOW_SECONDS = 60.0
CONFLICT_RETRY_INITIAL_BACKOFF_SECONDS = 0.25
CONFLICT_RETRY_MAX_BACKOFF_SECONDS = 5.0
DEFAULT_MAX_PARALLEL = 4
# Hubble changes Cilium on every node; other installs stall while the agents restart, so it runs alone.
EXCLUSIVE_MODULES = {"hubble"}
# The manager is installed as soon as these are ready, so they take a free slot before any other module.
MANAGER_DEPENDENCIES = {"ingress", "keycloak"}


class KubernetesClient(Protocol):
    def read(self, target: Mapping[str, Any]) -> dict[str, Any] | None: ...

    def merge_patch(self, target: Mapping[str, Any], patch: Mapping[str, Any]) -> dict[str, Any] | None: ...

    def create(self, manifest: Mapping[str, Any]) -> dict[str, Any] | None: ...

    def wait_target(self, target: Mapping[str, Any]) -> dict[str, Any]: ...

    def wait_module(self, module: Module, profile: Mapping[str, Any]) -> Mapping[str, Any]: ...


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
                raise ConflictError("Kubernetes rejected the resource-version guarded patch due to a conflict.")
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
        previous_version: str | None = None
        while time.monotonic() < deadline:
            current = self.read(target)
            if current is not None:
                conditions = current.get("status", {}).get("conditions", [])
                if any(item.get("type") == "Ready" and item.get("status") == "True" for item in conditions):
                    return current
                version = current.get("metadata", {}).get("resourceVersion")
                if target.get("kind") != "Tenant" and isinstance(version, str) and version == previous_version:
                    return current
                previous_version = version if isinstance(version, str) else None
            time.sleep(2)
        raise ApplyError("Dependent native target did not appear.")

    def wait_module(self, module: Module, profile: Mapping[str, Any]) -> Mapping[str, Any]:
        deadline = time.monotonic() + self.timeout_seconds
        last: Mapping[str, Any] | None = None
        while time.monotonic() < deadline:
            observation = kubectl_status({module.id: module}, self.kubeconfig)["modules"][module.id]
            last = observation
            if observation.get("healthy") is True:
                if module.id != "opentelemetry":
                    return observation
                configuration = profile.get("configuration", {})
                opentelemetry = configuration.get("opentelemetry", {}) if isinstance(configuration, Mapping) else {}
                child = opentelemetry.get("childTenant") if isinstance(opentelemetry, Mapping) else None
                if child is None:
                    return observation
                return dict(observation, child=self._wait_opentelemetry_child(profile))
            time.sleep(2)
        raise ApplyError(f"Module {module.id} did not reach the declared readiness probes: {last}")

    def _wait_opentelemetry_child(self, profile: Mapping[str, Any]) -> Mapping[str, Any]:
        configuration = profile.get("configuration", {})
        child = configuration.get("opentelemetry", {}).get("childTenant", {}) if isinstance(configuration, Mapping) else {}
        if not isinstance(child, Mapping) or not isinstance(child.get("name"), str) or not isinstance(child.get("namespace"), str):
            raise ApplyError("OpenTelemetry child Tenant configuration is invalid.")
        tenant = self.wait_target({
            "apiVersion": "apps.cozystack.io/v1alpha1",
            "kind": "Tenant",
            "name": child["name"],
            "namespace": child["namespace"],
        })
        namespace = tenant.get("status", {}).get("namespace")
        if not isinstance(namespace, str) or not namespace:
            namespace = f"tenant-{child['name']}"
        probes = [
            {"kind": "tenant-module", "name": "monitoring", "namespace": namespace, "condition": "Ready"},
            {"kind": "deployment", "name": "otel-traces", "namespace": namespace, "condition": "Available"},
        ]
        deadline = time.monotonic() + self.timeout_seconds
        last: list[dict[str, Any]] = []
        while time.monotonic() < deadline:
            last = [_read_probe(probe, self.kubeconfig) for probe in probes]
            if all(item.get("healthy") is True for item in last):
                return {"namespace": namespace, "evidence": last}
            time.sleep(2)
        raise ApplyError(f"OpenTelemetry child monitoring did not become Ready: {last}")


def start_order(modules: Mapping[str, Module], ordered: list[str]) -> list[str]:
    """Rank modules for a free slot: what the manager needs, then what the most modules wait for."""
    waiting: dict[str, set[str]] = {module_id: set() for module_id in ordered}
    for module_id in ordered:
        pending = list(modules[module_id].dependencies)
        while pending:
            dependency = pending.pop()
            if dependency in waiting and module_id not in waiting[dependency]:
                waiting[dependency].add(module_id)
                pending.extend(modules[dependency].dependencies)
    return sorted(ordered, key=lambda module_id: (
        module_id not in MANAGER_DEPENDENCIES, -len(waiting[module_id]), ordered.index(module_id)))


def apply_profile(
    root: Path,
    profile: Mapping[str, Any],
    *,
    kubeconfig: Path | None = None,
    execute: bool = False,
    client: KubernetesClient | None = None,
    max_parallel: int = DEFAULT_MAX_PARALLEL,
) -> dict[str, Any]:
    """Apply enabled native coordinator-window operations in dependency order.

    A caller must opt into execute. The default sends only server dry-run
    patches while retaining resource-version checks and the exact sequence.
    With execute, up to max_parallel modules whose dependencies have finished
    wait for readiness at the same time; writes are still made one at a time.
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
    started = time.monotonic()
    outcomes: dict[str, dict[str, Any]] = {}
    failed_modules: set[str] = set()
    # Native writes stay serialized; only the readiness waits of independent modules overlap.
    writes = threading.Lock()
    recipes = {module_id: render_recipe(root, module_id, profile) for module_id in ordered}
    # List entries that modules about to start will add to the same resource, so one write carries them all.
    queued_entries: dict[tuple[Any, ...], dict[str, list[Any]]] = {}

    def list_key(operation: Mapping[str, Any]) -> tuple[Any, ...] | None:
        policy, target = operation.get("ensureListContains"), operation.get("target")
        if (operation.get("apply") != "coordinator-window" or not isinstance(policy, Mapping)
                or not isinstance(target, Mapping) or not isinstance(policy.get("values"), list)):
            return None
        return (target.get("apiVersion"), target.get("kind"), target.get("name"), target.get("namespace"), policy.get("path"))

    def queue_entries(module_id: str) -> None:
        if recipes[module_id]["state"] != "ready":
            return
        for operation in recipes[module_id]["operations"]:
            key = list_key(operation)
            if key is not None:
                queued_entries.setdefault(key, {})[module_id] = list(operation["ensureListContains"]["values"])

    def with_queued_entries(module_id: str, operation: Mapping[str, Any]) -> Mapping[str, Any]:
        key = list_key(operation)
        if key is None:
            return operation
        values = list(operation["ensureListContains"]["values"])
        for other, entries in queued_entries.get(key, {}).items():
            if other != module_id:
                values.extend(entry for entry in entries if entry not in values)
        return dict(operation, ensureListContains=dict(operation["ensureListContains"], values=values))

    def elapsed() -> float:
        return round(time.monotonic() - started, 3)

    def run_module(module_id: str) -> None:
        outcome: dict[str, Any] = {"applied": [], "skipped": [], "errors": [], "ready": False,
                                   "timing": {"module": module_id, "startedAtSeconds": elapsed()}}
        outcomes[module_id] = outcome
        recipe = recipes[module_id]
        with writes:
            failed_dependencies = [dependency for dependency in modules[module_id].dependencies if dependency in failed_modules]
            if failed_dependencies:
                failed_modules.add(module_id)
                for entries in queued_entries.values():
                    entries.pop(module_id, None)
                outcome["skipped"].append({
                    "module": module_id,
                    "state": "blocked-by-failed-dependency",
                    "dependencies": failed_dependencies,
                })
                return
        if recipe["state"] in {"manual", "adopted"}:
            outcome["skipped"].extend(_skipped(module_id, operation) for operation in recipe["operations"])
            return
        if recipe["state"] != "ready":
            outcome["skipped"].append({"module": module_id, "reason": recipe["state"], "blockers": recipe["blockers"]})
            return
        module_applied: list[dict[str, Any]] = outcome["applied"]
        with writes:
            for operation in recipe["operations"]:
                if operation.get("apply") != "coordinator-window":
                    outcome["skipped"].append(_skipped(module_id, operation))
                    continue
                try:
                    created_target = any(
                        item.get("kind") == "tenant-create-if-requested"
                        and item.get("state") in {"created", "dry-run"}
                        and item.get("target") == operation.get("target")
                        for item in module_applied
                    )
                    result = _apply_operation(kubernetes, modules[module_id], with_queued_entries(module_id, operation),
                                              execute, created_target=created_target)
                except (ApplyError, RuntimeError) as error:
                    outcome["errors"].append({
                        "module": module_id,
                        "kind": operation.get("kind"),
                        "error": str(error),
                        "attempts": getattr(error, "evidence", []),
                    })
                    failed_modules.add(module_id)
                    for entries in queued_entries.values():
                        entries.pop(module_id, None)
                    return
                result["module"] = module_id
                module_applied.append(result)
        outcome["timing"]["operationsDoneAtSeconds"] = elapsed()
        ready_states = {"applied", "created", "in-sync"}
        if execute and any(item["state"] in ready_states for item in module_applied):
            try:
                readiness = kubernetes.wait_module(modules[module_id], profile)
            except (ApplyError, RuntimeError) as error:
                outcome["errors"].append({"module": module_id, "kind": "module-readiness", "error": str(error)})
                with writes:
                    failed_modules.add(module_id)
                return
            for item in module_applied:
                if item["state"] in ready_states:
                    item["readiness"] = readiness
            outcome["ready"] = True
            outcome["timing"]["readyAtSeconds"] = elapsed()

    if not execute or max_parallel <= 1:
        for module_id in ordered:
            run_module(module_id)
    else:
        # Long installs that others wait for must not be left for last when slots are scarce.
        remaining = start_order(modules, ordered)
        finished: set[str] = set()
        with ThreadPoolExecutor(max_workers=max_parallel) as pool:
            running: dict[Future[None], str] = {}
            while remaining or running:
                # A module can start once every enabled dependency has finished, ready or not.
                startable = [module_id for module_id in remaining if all(
                    dependency in finished or dependency not in ordered for dependency in modules[module_id].dependencies)]
                exclusive_running = any(module_id in EXCLUSIVE_MODULES for module_id in running.values())
                shared = [module_id for module_id in startable if module_id not in EXCLUSIVE_MODULES]
                if exclusive_running:
                    startable = []
                elif shared:
                    startable = shared
                elif running:
                    startable = []
                else:
                    startable = startable[:1]
                with writes:
                    for module_id in startable:
                        if not any(dependency in failed_modules for dependency in modules[module_id].dependencies):
                            queue_entries(module_id)
                for module_id in startable:
                    if len(running) < max_parallel:
                        remaining.remove(module_id)
                        running[pool.submit(run_module, module_id)] = module_id
                if not running:
                    raise ApplyError("No enabled module can start: " + ", ".join(remaining))
                done, _ = wait(running, return_when=FIRST_COMPLETED)
                for future in done:
                    finished.add(running.pop(future))
                    future.result()

    applied = [item for module_id in ordered for item in outcomes[module_id]["applied"]]
    skipped = [item for module_id in ordered for item in outcomes[module_id]["skipped"]]
    errors = [item for module_id in ordered for item in outcomes[module_id]["errors"]]
    ready_modules = [module_id for module_id in ordered if outcomes[module_id]["ready"]]
    result = _result(profile, execute, applied, skipped, errors, modules, ready_modules, failed_modules)
    if execute:
        result["maxParallel"] = max_parallel
        result["timings"] = [outcomes[module_id]["timing"] for module_id in ordered]
    return result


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
    original = copy.deepcopy(current)
    attempts: list[dict[str, Any]] = []
    retry_deadline = time.monotonic() + CONFLICT_RETRY_WINDOW_SECONDS
    attempt = 0
    while True:
        if attempts and time.monotonic() >= retry_deadline:
            raise ApplyError("Resource-version conflict retry window of 60 seconds elapsed.", evidence=attempts)
        attempt += 1
        patch = _patch_for(operation, current)
        if patch is None:
            return {
                "kind": operation["kind"],
                "target": target,
                "state": "in-sync",
                "attempts": attempts,
            }
        attempts.append({"attempt": attempt, "resourceVersion": current["metadata"]["resourceVersion"]})
        try:
            response = client.merge_patch(target, patch)
        except ConflictError as error:
            attempts[-1]["outcome"] = "conflict"
            try:
                current = _read_current(client, target)
            except ApplyError as read_error:
                raise ApplyError(str(read_error), evidence=attempts) from read_error
            divergent = _divergent_paths(original, current, operation)
            if divergent:
                raise ApplyError(
                    "Concurrent update changed a field managed by this operation: " + ", ".join(divergent),
                    evidence=attempts,
                ) from error
            remaining = retry_deadline - time.monotonic()
            if remaining <= 0:
                raise ApplyError("Resource-version conflict retry window of 60 seconds elapsed.", evidence=attempts) from error
            delay = min(
                CONFLICT_RETRY_INITIAL_BACKOFF_SECONDS * (2 ** min(attempt - 1, 5)),
                CONFLICT_RETRY_MAX_BACKOFF_SECONDS,
                remaining,
            )
            attempts[-1]["retryDelaySeconds"] = round(delay, 3)
            time.sleep(delay)
            continue
        if response is None:
            raise ApplyError("Kubernetes did not return the patched resource.", evidence=attempts)
        attempts[-1]["outcome"] = "patched"
        return {
            "kind": operation["kind"],
            "target": target,
            "state": "applied" if execute else "dry-run",
            "resourceVersion": current["metadata"]["resourceVersion"],
            "resultResourceVersion": response.get("metadata", {}).get("resourceVersion"),
            "attempts": attempts,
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
    if execute:
        client.wait_target(target)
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


_ABSENT = object()


def _value_at(value: Any, path: str) -> Any:
    current = value
    for part in path.split("."):
        if not isinstance(current, Mapping) or part not in current:
            return _ABSENT
        current = current[part]
    return current


def _desired_leaves(value: Any, prefix: str = "") -> list[tuple[str, Any]]:
    if isinstance(value, Mapping) and value:
        return [
            leaf
            for key, child in value.items()
            for leaf in _desired_leaves(child, f"{prefix}.{key}" if prefix else key)
        ]
    return [(prefix, value)]


def _divergent_paths(
    original: Mapping[str, Any], current: Mapping[str, Any], operation: Mapping[str, Any]
) -> list[str]:
    if operation.get("ensureListContains"):
        return []
    desired = operation.get("mergePatch")
    if not isinstance(desired, Mapping):
        return []
    return [
        path
        for path, desired_value in _desired_leaves(desired)
        if _value_at(current, path) != _value_at(original, path)
        and _value_at(current, path) != desired_value
    ]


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
    ready_modules: list[str] | None = None,
    failed_modules: set[str] | None = None,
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
        "readyModules": ready_modules or [],
        "failedModules": sorted(failed_modules or set()),
    }
