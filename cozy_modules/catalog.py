"""Module catalog loading, validation, planning, and status inspection."""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any


ACTIVATION_KINDS = {
    "tenant-flag",
    "platform-package",
    "platform-value",
    "monitoring-value",
    "tenant-addon",
    "adopted",
    "external",
}
SCOPES = {"platform", "tenant", "tenant-kubernetes", "external"}
DNS_LABEL = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$")
PROBE_KINDS = {
    "backup-storage-location": "backupstoragelocations.velero.io",
    "csi-driver": "csidrivers.storage.k8s.io",
    "daemon-set": "daemonsets.apps",
    "deployment": "deployments.apps",
    "gateway": "gateways.gateway.networking.k8s.io",
    "helm-release": "helmreleases.helm.toolkit.fluxcd.io",
    "package": "packages.cozystack.io",
    "service": "services",
    "stateful-set": "statefulsets.apps",
    "storage-class": "storageclasses.storage.k8s.io",
    "tenant": "tenants.apps.cozystack.io",
    "tenant-module": "tenantmodules.core.cozystack.io",
}
MODULE_DIRECTORIES = {
    "core",
    "storage",
    "networking",
    "security",
    "observability",
    "serverless",
    "hardware",
    "gpu",
}
REQUIRED_FIELDS = {
    "id",
    "category",
    "scope",
    "activation",
    "dependencies",
    "description",
    "source",
    "verification",
}


class CatalogError(ValueError):
    """A catalog or profile is invalid."""


@dataclass(frozen=True)
class Module:
    """A module declaration stored in a module.json file."""

    data: dict[str, Any]
    path: Path

    @property
    def id(self) -> str:
        return self.data["id"]

    @property
    def dependencies(self) -> list[str]:
        return self.data["dependencies"]


def read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text())
    except OSError as error:
        raise CatalogError(f"Cannot read {path}: {error}") from error
    except json.JSONDecodeError as error:
        raise CatalogError(f"Invalid JSON in {path}: {error.msg}") from error
    if not isinstance(value, dict):
        raise CatalogError(f"{path} must contain a JSON object")
    return value


def validate_module(data: dict[str, Any], path: Path) -> list[str]:
    errors: list[str] = []
    missing = REQUIRED_FIELDS.difference(data)
    if missing:
        errors.append(f"{path}: missing fields: {', '.join(sorted(missing))}")
    if not isinstance(data.get("id"), str) or not data.get("id"):
        errors.append(f"{path}: id must be a non-empty string")
    if data.get("scope") not in SCOPES:
        errors.append(f"{path}: scope must be one of {', '.join(sorted(SCOPES))}")
    activation = data.get("activation")
    if not isinstance(activation, dict) or activation.get("kind") not in ACTIVATION_KINDS:
        errors.append(f"{path}: activation.kind must be a supported activation kind")
    if not isinstance(data.get("dependencies"), list) or not all(
        isinstance(item, str) for item in data.get("dependencies", [])
    ):
        errors.append(f"{path}: dependencies must be an array of module IDs")
    if not isinstance(data.get("source"), dict):
        errors.append(f"{path}: source must be an object")
    errors.extend(_validate_status_probe(data.get("statusProbe"), path))
    verification = data.get("verification")
    if isinstance(verification, str) and verification:
        return errors
    if isinstance(verification, dict) and all(
        isinstance(verification.get(field), str) and verification[field]
        for field in ("readiness", "functional")
    ):
        return errors
    errors.append(f"{path}: verification must be a non-empty string or readiness/functional object")
    return errors


def load_catalog(root: Path) -> dict[str, Module]:
    modules: dict[str, Module] = {}
    errors: list[str] = []
    for directory in sorted(MODULE_DIRECTORIES):
        module_root = root / directory
        if not module_root.is_dir():
            continue
        for path in sorted(module_root.rglob("module.json")):
            data = read_json(path)
            errors.extend(validate_module(data, path))
            module_id = data.get("id")
            if isinstance(module_id, str):
                if module_id in modules:
                    errors.append(f"{path}: duplicate module ID {module_id}")
                else:
                    modules[module_id] = Module(data=data, path=path)
    if errors:
        raise CatalogError("\n".join(errors))
    return modules


def load_profile(path: Path) -> dict[str, Any]:
    profile = read_json(path)
    modules = profile.get("modules")
    if not isinstance(profile.get("id"), str) or not isinstance(modules, dict):
        raise CatalogError(f"{path}: profile requires id and modules object")
    for module_id, settings in modules.items():
        if not isinstance(module_id, str) or not isinstance(settings, dict):
            raise CatalogError(f"{path}: profile module entries must be objects")
        if settings.get("desired") not in {"enabled", "disabled"}:
            raise CatalogError(f"{path}: {module_id} requires desired enabled or disabled")
    return profile


def validate_catalog(root: Path, profile_path: Path | None = None) -> dict[str, Module]:
    modules = load_catalog(root)
    errors: list[str] = []
    for module in modules.values():
        for dependency in module.dependencies:
            if dependency not in modules:
                errors.append(f"{module.path}: unknown dependency {dependency}")
    if profile_path:
        profile = load_profile(profile_path)
        unknown = set(profile["modules"]).difference(modules)
        if unknown:
            errors.append(f"{profile_path}: unknown modules: {', '.join(sorted(unknown))}")
    if errors:
        raise CatalogError("\n".join(errors))
    return modules


def dependency_order(modules: dict[str, Module], requested: list[str]) -> list[str]:
    order: list[str] = []
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(module_id: str) -> None:
        if module_id in visited:
            return
        if module_id in visiting:
            raise CatalogError(f"Dependency cycle includes {module_id}")
        visiting.add(module_id)
        for dependency in modules[module_id].dependencies:
            visit(dependency)
        visiting.remove(module_id)
        visited.add(module_id)
        order.append(module_id)

    for module_id in requested:
        if module_id not in modules:
            raise CatalogError(f"Unknown module {module_id}")
        visit(module_id)
    return order


def profile_plan(
    modules: dict[str, Module], profile: dict[str, Any], operation: str
) -> dict[str, Any]:
    if operation not in {"enable", "disable"}:
        raise CatalogError("operation must be enable or disable")
    selected = profile["modules"]
    enabled = {
        module_id
        for module_id, settings in selected.items()
        if settings["desired"] == "enabled"
    }
    targets = sorted(enabled if operation == "enable" else set(selected).difference(enabled))
    if operation == "enable":
        changes = dependency_order(modules, targets)
        blockers = _enable_blockers(modules, targets, set(selected).difference(enabled))
    else:
        changes = targets
        blockers = _disable_blockers(modules, targets, enabled)
    items = []
    for module_id in changes:
        module = modules[module_id]
        items.append(
            {
                "id": module_id,
                "activation": module.data["activation"],
                "requiresApproval": module.data["activation"].get("requiresApproval", True),
                "verification": module.data["verification"],
            }
        )
    return {
        "profile": profile["id"],
        "operation": operation,
        "changes": items,
        "blockers": blockers,
        "safeToApply": not blockers,
        "note": "This is a proposal. It does not execute Kubernetes or provider changes.",
    }


def _disable_blockers(
    modules: dict[str, Module], targets: list[str], enabled: set[str]
) -> list[str]:
    """Return every enabled dependent, including a dependent of a dependent."""
    blockers: list[str] = []
    targets_set = set(targets)
    for target in targets:
        dependents = _transitive_dependents(modules, target)
        active = sorted(dependents.intersection(enabled).difference(targets_set))
        if active:
            blockers.append(f"{target} is required by enabled modules: {', '.join(active)}")
    return blockers


def _enable_blockers(
    modules: dict[str, Module], targets: list[str], disabled: set[str]
) -> list[str]:
    blockers: list[str] = []
    for target in targets:
        blocked = sorted(set(dependency_order(modules, [target])).intersection(disabled))
        if blocked:
            blockers.append(f"{target} depends on modules explicitly disabled by this profile: {', '.join(blocked)}")
    return blockers


def _transitive_dependents(modules: dict[str, Module], target: str) -> set[str]:
    found: set[str] = set()
    pending = [target]
    while pending:
        dependency = pending.pop()
        for module in modules.values():
            if dependency in module.dependencies and module.id not in found:
                found.add(module.id)
                pending.append(module.id)
    return found


def read_status_snapshot(path: Path) -> dict[str, Any]:
    snapshot = read_json(path)
    if not isinstance(snapshot.get("modules"), dict):
        raise CatalogError(f"{path}: status snapshot requires a modules object")
    return snapshot


def status_report(modules: dict[str, Module], snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    actual = snapshot["modules"]
    report = []
    for module_id, module in sorted(modules.items()):
        observed = actual.get(module_id, {"state": "unknown", "healthy": None})
        if not isinstance(observed, dict):
            observed = {"state": "unknown", "healthy": None}
        report.append(
            {
                "id": module_id,
                "scope": module.data["scope"],
                "activation": module.data["activation"]["kind"],
                "state": observed.get("state", "unknown"),
                "healthy": observed.get("healthy"),
                "evidence": observed.get("evidence"),
            }
        )
    return report


def kubectl_status(modules: dict[str, Module], kubeconfig: Path | None = None) -> dict[str, Any]:
    """Collect only explicitly declared Kubernetes objects and no Secrets."""
    observations: dict[str, Any] = {"modules": {}}
    for module_id, module in modules.items():
        errors = _validate_status_probe(module.data.get("statusProbe"), module.path)
        if errors:
            observations["modules"][module_id] = {"state": "invalid-probe", "healthy": None, "evidence": errors}
            continue
        probes = _status_probes(module)
        if probes is None:
            observations["modules"][module_id] = {"state": "unconfigured", "healthy": None}
            continue
        if not probes:
            observations["modules"][module_id] = {"state": "manual-probe", "healthy": None}
            continue
        results = []
        for probe in probes:
            result = _read_probe(probe, kubeconfig)
            results.append(result)
            if probe.get("field") and result["state"] == "disabled":
                break
        activation = next((result for result in results if result["probe"].get("field")), None)
        if activation and activation["state"] == "disabled":
            observations["modules"][module_id] = {
                "state": "disabled",
                "healthy": False,
                "evidence": [activation],
            }
            continue
        failures = [result for result in results if result["state"] in {"error", "not-found"}]
        if activation:
            readiness = [result for result in results if result is not activation]
            observations["modules"][module_id] = {
                "state": "enabling" if failures else "enabled",
                "healthy": all(result["healthy"] is True for result in readiness) if readiness else None,
                "evidence": results,
            }
            continue
        observations["modules"][module_id] = {
            "state": failures[0]["state"] if failures else "present",
            "healthy": all(result["healthy"] is True for result in results),
            "evidence": results,
        }
    return observations


def _status_probes(module: Module) -> list[dict[str, Any]] | None:
    probe = module.data.get("statusProbe")
    if isinstance(probe, dict):
        if isinstance(probe.get("resources"), list):
            resources = probe["resources"]
            if resources and all(isinstance(item, str) for item in resources):
                return []
            return resources
        if isinstance(probe.get("kind"), str):
            return [probe]
    activation = module.data["activation"]
    packages = activation.get("packages")
    if activation["kind"] == "platform-package" and isinstance(packages, list) and packages:
        return [{"kind": "package", "name": packages[0]}]
    package = activation.get("package")
    if activation["kind"] == "platform-package" and isinstance(package, str):
        return [{"kind": "package", "name": package}]
    if activation["kind"] == "tenant-flag" and isinstance(activation.get("field"), str):
        return [
            {"kind": "tenant", "namespace": "tenant-root", "name": "root", "field": activation["field"]},
            {"kind": "tenant-module", "namespace": "tenant-root", "name": module.id},
        ]
    return None


def _read_probe(probe: dict[str, Any], kubeconfig: Path | None) -> dict[str, Any]:
    command = ["kubectl"]
    if kubeconfig:
        command.extend(["--kubeconfig", str(kubeconfig)])
    command.extend(["get", f"{PROBE_KINDS[probe['kind']]}/{probe['name']}", "-o", "json"])
    if namespace := probe.get("namespace"):
        command.extend(["-n", namespace])
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False, timeout=15)
    except subprocess.TimeoutExpired:
        return {"state": "error", "healthy": None, "evidence": "Kubernetes read timed out", "probe": probe}
    if result.returncode:
        message = result.stderr.strip()
        if "(NotFound)" in message or "not found" in message.lower():
            return {"state": "not-found", "healthy": False, "probe": probe}
        return {"state": "error", "healthy": None, "evidence": "Kubernetes read failed", "probe": probe}
    resource_data = json.loads(result.stdout)
    if field := probe.get("field"):
        value = resource_data.get("spec", {}).get(field)
        return {"state": "enabled" if value is True else "disabled", "healthy": value is True, "probe": probe}
    condition = probe.get("condition", "Ready")
    ready = next(
        (item.get("status") == "True" for item in resource_data.get("status", {}).get("conditions", []) if item.get("type") == condition),
        None,
    )
    return {"state": "present", "healthy": ready, "probe": probe}


def _validate_status_probe(probe: Any, path: Path) -> list[str]:
    if probe is None:
        return []
    if not isinstance(probe, dict):
        return [f"{path}: statusProbe must be an object"]
    resources = probe.get("resources")
    if resources is not None:
        if not isinstance(resources, list) or not resources:
            return [f"{path}: statusProbe.resources must be a non-empty array"]
        if all(isinstance(item, str) and item for item in resources):
            conditions = probe.get("readyConditions")
            if not isinstance(conditions, list) or not all(isinstance(item, str) and item for item in conditions):
                return [f"{path}: descriptive statusProbe requires string readyConditions"]
            return []
        if not all(isinstance(item, dict) for item in resources):
            return [f"{path}: statusProbe.resources must contain only strings or typed resource objects"]
        return _validate_typed_probes(resources, path)
    return _validate_typed_probes([probe], path)


def _validate_typed_probes(probes: list[dict[str, Any]], path: Path) -> list[str]:
    errors: list[str] = []
    for probe in probes:
        kind, name, namespace = probe.get("kind"), probe.get("name"), probe.get("namespace")
        if kind not in PROBE_KINDS:
            errors.append(f"{path}: statusProbe kind must be one of {', '.join(sorted(PROBE_KINDS))}")
        if not _is_dns_subdomain(name):
            errors.append(f"{path}: statusProbe name must be a Kubernetes DNS subdomain")
        if namespace is not None and not _is_dns_label(namespace):
            errors.append(f"{path}: statusProbe namespace must be a Kubernetes DNS label")
    return errors


def _is_dns_label(value: Any) -> bool:
    return isinstance(value, str) and len(value) <= 63 and bool(DNS_LABEL.fullmatch(value))


def _is_dns_subdomain(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) <= 253
        and all(_is_dns_label(label) for label in value.split("."))
    )
