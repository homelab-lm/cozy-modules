"""Canonical module catalog validation, drift-aware planning, and safe status reads."""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from jsonschema import Draft202012Validator


ACTIVATION_KINDS = {
    "tenant-flag", "platform-package", "platform-value", "monitoring-value",
    "tenant-addon", "adopted", "external",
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
    "core", "storage", "networking", "security", "observability",
    "serverless", "hardware", "gpu",
}
REPOSITORY_ROOT = Path(__file__).resolve().parents[1]


class CatalogError(ValueError):
    """A catalog, profile, recipe, or observed status is invalid."""


@dataclass(frozen=True)
class Module:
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


def _schema_path(root: Path | None = None) -> Path:
    candidate = root / "schemas" / "module.schema.json" if root else REPOSITORY_ROOT / "schemas" / "module.schema.json"
    return candidate if candidate.is_file() else REPOSITORY_ROOT / "schemas" / "module.schema.json"


def load_module_schema(root: Path | None = None) -> dict[str, Any]:
    schema = read_json(_schema_path(root))
    if schema.get("$schema") != "https://json-schema.org/draft/2020-12/schema":
        raise CatalogError(f"{_schema_path(root)} must declare Draft 2020-12")
    return schema


def validate_module(data: dict[str, Any], path: Path, schema: dict[str, Any] | None = None) -> list[str]:
    validator = Draft202012Validator(schema or load_module_schema())
    errors = [
        f"{path}: schema {'.'.join(str(part) for part in error.absolute_path) or '$'}: {error.message}"
        for error in sorted(validator.iter_errors(data), key=lambda item: list(item.absolute_path))
    ]
    return errors + _validate_status_probe(data.get("statusProbe"), path)


def load_catalog(root: Path) -> dict[str, Module]:
    modules: dict[str, Module] = {}
    errors: list[str] = []
    schema = load_module_schema(root)
    for directory in sorted(MODULE_DIRECTORIES):
        module_root = root / directory
        if not module_root.is_dir():
            continue
        for path in sorted(module_root.rglob("module.json")):
            try:
                data = read_json(path)
            except CatalogError as error:
                errors.append(str(error))
                continue
            errors.extend(validate_module(data, path, schema))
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
    configuration = profile.get("configuration", {})
    if not isinstance(profile.get("id"), str) or not isinstance(modules, dict):
        raise CatalogError(f"{path}: profile requires id and modules object")
    if not isinstance(configuration, dict) or any(
        not isinstance(module_id, str) or not isinstance(values, dict)
        for module_id, values in configuration.items()
    ):
        raise CatalogError(f"{path}: configuration must map module IDs to objects")
    for module_id, settings in modules.items():
        if not isinstance(module_id, str) or not isinstance(settings, dict):
            raise CatalogError(f"{path}: profile module entries must be objects")
        if settings.get("desired") not in {"enabled", "disabled"}:
            raise CatalogError(f"{path}: {module_id} requires desired enabled or disabled")
    return profile


def _dependency_errors(modules: Mapping[str, Module]) -> list[str]:
    errors = [
        f"{module.path}: unknown dependency {dependency}"
        for module in modules.values()
        for dependency in module.dependencies
        if dependency not in modules
    ]
    if errors:
        return errors
    states: dict[str, int] = {}
    stack: list[str] = []

    def visit(module_id: str) -> None:
        if states.get(module_id) == 1:
            start = stack.index(module_id)
            errors.append(f"Dependency cycle: {' -> '.join(stack[start:] + [module_id])}")
            return
        if states.get(module_id) == 2:
            return
        states[module_id] = 1
        stack.append(module_id)
        for dependency in modules[module_id].dependencies:
            visit(dependency)
        stack.pop()
        states[module_id] = 2

    for module_id in sorted(modules):
        visit(module_id)
    return sorted(set(errors))


def _verification_errors(root: Path, modules: Mapping[str, Module]) -> list[str]:
    matrix = root / "verification.json"
    if not matrix.is_file():
        return []
    try:
        data = read_json(matrix)
    except CatalogError as error:
        return [str(error)]
    entries = data.get("modules")
    if not isinstance(data.get("asOf"), str) or not data["asOf"]:
        return [f"{matrix}: asOf must be a non-empty string"]
    if not isinstance(entries, dict):
        return [f"{matrix}: modules must be an object"]
    errors: list[str] = []
    missing, extra = sorted(set(modules) - set(entries)), sorted(set(entries) - set(modules))
    if missing:
        errors.append(f"{matrix}: missing module evidence: {', '.join(missing)}")
    if extra:
        errors.append(f"{matrix}: evidence for unknown modules: {', '.join(extra)}")
    for module_id, evidence_entries in entries.items():
        if not isinstance(evidence_entries, list) or not evidence_entries:
            errors.append(f"{matrix}: {module_id} evidence must be a non-empty array")
            continue
        for index, entry in enumerate(evidence_entries):
            prefix = f"{matrix}: {module_id}[{index}]"
            if not isinstance(entry, dict):
                errors.append(f"{prefix} must be an object")
                continue
            for field in ("result", "summary"):
                if not isinstance(entry.get(field), str) or not entry[field].strip():
                    errors.append(f"{prefix} requires a non-empty {field}")
            sources = entry.get("sources")
            if not isinstance(sources, list) or not sources or not all(isinstance(item, str) and item.strip() for item in sources):
                errors.append(f"{prefix} sources must be a non-empty string array")
    return errors


def _recipe_errors(root: Path, modules: Mapping[str, Module], profile: Mapping[str, Any] | None) -> list[str]:
    if not (root / "recipes").is_dir():
        return []
    try:
        from .recipes import validate_recipes
    except ModuleNotFoundError as error:
        if error.name == "cozy_modules.recipes":
            return []
        raise
    return validate_recipes(root, {module_id: module.data for module_id, module in modules.items()}, profile)


def validate_catalog(root: Path, profile_path: Path | None = None) -> dict[str, Module]:
    modules = load_catalog(root)
    errors = _dependency_errors(modules) + _verification_errors(root, modules)
    paths = sorted((root / "profiles").glob("*.json")) if (root / "profiles").is_dir() else []
    if profile_path and profile_path not in paths:
        paths.append(profile_path)
    profiles: list[dict[str, Any]] = []
    for path in paths:
        try:
            profile = load_profile(path)
        except CatalogError as error:
            errors.append(str(error))
            continue
        profiles.append(profile)
        unknown = set(profile["modules"]) - set(modules)
        unknown_configuration = set(profile.get("configuration", {})) - set(modules)
        if unknown:
            errors.append(f"{path}: unknown modules: {', '.join(sorted(unknown))}")
        if unknown_configuration:
            errors.append(f"{path}: configuration for unknown modules: {', '.join(sorted(unknown_configuration))}")
        errors.extend(_recipe_errors(root, modules, profile))
    if not profiles:
        errors.extend(_recipe_errors(root, modules, None))
    if errors:
        raise CatalogError("\n".join(sorted(set(errors))))
    return modules


def dependency_order(modules: Mapping[str, Module], requested: list[str]) -> list[str]:
    order: list[str] = []
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(module_id: str) -> None:
        if module_id in visited:
            return
        if module_id in visiting:
            raise CatalogError(f"Dependency cycle includes {module_id}")
        if module_id not in modules:
            raise CatalogError(f"Unknown module {module_id}")
        visiting.add(module_id)
        for dependency in modules[module_id].dependencies:
            visit(dependency)
        visiting.remove(module_id)
        visited.add(module_id)
        order.append(module_id)

    for module_id in requested:
        visit(module_id)
    return order


def profile_plan(
    modules: Mapping[str, Module],
    profile: Mapping[str, Any],
    operation: str,
    observed: Mapping[str, Any] | None = None,
    *,
    live: bool = False,
) -> dict[str, Any]:
    """Build a reviewable proposal; callers provide observations explicitly."""
    if operation not in {"enable", "disable"}:
        raise CatalogError("operation must be enable or disable")
    selected = profile["modules"]
    enabled = {module_id for module_id, settings in selected.items() if settings["desired"] == "enabled"}
    targets = sorted(enabled if operation == "enable" else set(selected) - enabled)
    if operation == "enable":
        changes = dependency_order(modules, targets)
        blockers = _enable_blockers(modules, targets, set(selected) - enabled)
    else:
        changes = targets
        blockers = _disable_blockers(modules, targets, enabled)
    observed_modules = observed.get("modules", {}) if isinstance(observed, Mapping) else {}
    blocker_ids = {target for blocker in blockers for target in changes if target in blocker}
    items = []
    for module_id in changes:
        module = modules[module_id]
        current = observed_modules.get(module_id) if isinstance(observed_modules, Mapping) else None
        items.append(
            {
                "id": module_id,
                "activation": module.data["activation"],
                "requiresApproval": module.data["activation"].get("requiresApproval", True),
                "verification": module.data["verification"],
                **_plan_target(operation, current, module_id in blocker_ids),
            }
        )
    return {
        "profile": profile["id"],
        "operation": operation,
        "live": live,
        "mode": "live-observation" if live else ("snapshot-observation" if observed is not None else "offline-proposal"),
        "changes": items,
        "targets": items,
        "blockers": blockers,
        "safeToApply": not blockers,
        "note": (
            "This compares current live observations and does not execute Kubernetes or provider changes."
            if live
            else "This is a proposal, not live state. It does not execute Kubernetes or provider changes."
        ),
    }


def _plan_target(operation: str, observed: Any, blocked: bool) -> dict[str, Any]:
    if blocked:
        return {"observation": "blocked", "decision": "blocked", "observed": observed}
    if not isinstance(observed, Mapping):
        return {"observation": "unobserved", "decision": "actionable", "observed": None}
    state, healthy = observed.get("state", "unknown"), observed.get("healthy")
    if state == "error":
        return {"observation": "error", "decision": "blocked", "observed": dict(observed)}
    if state in {"unknown", "invalid-probe"}:
        return {"observation": "unknown", "decision": "blocked", "observed": dict(observed)}
    if operation == "enable":
        if state in {"enabled", "present"} and healthy is True:
            return {"observation": "in-sync", "decision": "no-op", "observed": dict(observed)}
        if state == "enabling":
            return {"observation": "drift", "decision": "no-op", "observed": dict(observed)}
    elif state in {"disabled", "unconfigured"}:
        return {"observation": "in-sync", "decision": "no-op", "observed": dict(observed)}
    return {"observation": "drift", "decision": "actionable", "observed": dict(observed)}


def _disable_blockers(modules: Mapping[str, Module], targets: list[str], enabled: set[str]) -> list[str]:
    targets_set = set(targets)
    return [
        f"{target} is required by enabled modules: {', '.join(active)}"
        for target in targets
        if (active := sorted(_transitive_dependents(modules, target) & enabled - targets_set))
    ]


def _enable_blockers(modules: Mapping[str, Module], targets: list[str], disabled: set[str]) -> list[str]:
    return [
        f"{target} depends on modules explicitly disabled by this profile: {', '.join(blocked)}"
        for target in targets
        if (blocked := sorted(set(dependency_order(modules, [target])) & disabled))
    ]


def _transitive_dependents(modules: Mapping[str, Module], target: str) -> set[str]:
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


def status_report(modules: Mapping[str, Module], snapshot: Mapping[str, Any]) -> list[dict[str, Any]]:
    report = []
    for module_id, module in sorted(modules.items()):
        observed = snapshot["modules"].get(module_id, {"state": "unknown", "healthy": None})
        if not isinstance(observed, Mapping):
            observed = {"state": "unknown", "healthy": None, "evidence": "Invalid observed module status"}
        report.append(
            {
                "id": module_id,
                "scope": module.data["scope"],
                "activation": module.data["activation"]["kind"],
                "state": observed.get("state", "unknown"),
                "healthy": observed.get("healthy"),
                "evidence": observed.get("evidence"),
                "version": observed.get("version"),
                "revision": observed.get("revision"),
            }
        )
    return report


def kubectl_status(modules: Mapping[str, Module], kubeconfig: Path | None = None) -> dict[str, Any]:
    """Collect only declared Kubernetes objects and never read Secrets."""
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
        activation_probe = next((probe for probe in probes if probe.get("field")), None)
        if activation_probe:
            activation = _read_probe(activation_probe, kubeconfig)
            if activation["state"] != "enabled":
                observations["modules"][module_id] = _tenant_flag_status(activation, [activation])
                continue
            results = [activation] + [
                _read_probe(probe, kubeconfig)
                for probe in probes
                if probe is not activation_probe
            ]
            observations["modules"][module_id] = _tenant_flag_status(activation, results)
            continue
        observations["modules"][module_id] = _resource_status([_read_probe(probe, kubeconfig) for probe in probes])
    return observations


def _tenant_flag_status(activation: dict[str, Any], results: list[dict[str, Any]]) -> dict[str, Any]:
    if activation["state"] == "disabled":
        return {"state": "disabled", "healthy": None, "evidence": [activation]}
    if activation["state"] == "error":
        return {"state": "error", "healthy": None, "evidence": results}
    if activation["state"] == "not-found":
        return {"state": "unknown", "healthy": None, "evidence": results}
    readiness = [result for result in results if result is not activation]
    if any(result["state"] == "error" for result in readiness):
        return {"state": "error", "healthy": None, "evidence": results}
    if any(result["state"] == "not-found" for result in readiness):
        return {"state": "enabling", "healthy": None, "evidence": results}
    if any(result["healthy"] is False for result in readiness):
        return {"state": "enabled", "healthy": False, "evidence": results}
    if readiness and all(result["healthy"] is True for result in readiness):
        return {"state": "enabled", "healthy": True, "evidence": results}
    return {"state": "enabled", "healthy": None, "evidence": results}


def _resource_status(results: list[dict[str, Any]]) -> dict[str, Any]:
    if any(result["state"] == "error" for result in results):
        return {"state": "error", "healthy": None, "evidence": results}
    if any(result["state"] == "not-found" for result in results):
        return {"state": "unknown", "healthy": None, "evidence": results}
    if any(result["healthy"] is False for result in results):
        return {"state": "present", "healthy": False, "evidence": results}
    if results and all(result["healthy"] is True for result in results):
        return {"state": "present", "healthy": True, "evidence": results}
    return {"state": "present", "healthy": None, "evidence": results}


def _status_probes(module: Module) -> list[dict[str, Any]] | None:
    probe = module.data.get("statusProbe")
    if isinstance(probe, dict):
        if isinstance(probe.get("resources"), list):
            return [] if all(isinstance(item, str) and item for item in probe["resources"]) else probe["resources"]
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
        if "(NotFound)" in result.stderr or "not found" in result.stderr.lower():
            return {"state": "not-found", "healthy": None, "probe": probe}
        return {"state": "error", "healthy": None, "evidence": "Kubernetes read failed", "probe": probe}
    try:
        resource_data = json.loads(result.stdout)
    except json.JSONDecodeError:
        return {"state": "error", "healthy": None, "evidence": "Kubernetes returned invalid JSON", "probe": probe}
    if field := probe.get("field"):
        value = _field_value(resource_data.get("spec", {}), field)
        return {"state": "enabled" if value is True else "disabled", "healthy": True if value is True else None, "probe": probe}
    ready = _resource_ready(probe, resource_data)
    return {
        "state": "ready" if ready is True else ("unready" if ready is False else "present"),
        "healthy": ready,
        "probe": probe,
    }


def _field_value(data: Mapping[str, Any], field: str) -> Any:
    value: Any = data
    for part in field.split("."):
        if not isinstance(value, Mapping):
            return None
        value = value.get(part)
    return value


def _resource_ready(probe: Mapping[str, Any], resource: Mapping[str, Any]) -> bool | None:
    condition = probe.get("condition", "Ready")
    kind = probe["kind"]
    status, spec = resource.get("status", {}), resource.get("spec", {})
    if kind == "service" and condition == "LoadBalancer":
        return bool(status.get("loadBalancer", {}).get("ingress"))
    if kind == "deployment" and condition in {"Ready", "Available"}:
        desired = spec.get("replicas", 1)
        available = status.get("availableReplicas")
        return isinstance(desired, int) and desired > 0 and available == desired
    if kind == "stateful-set" and condition == "Ready":
        return spec.get("replicas", 1) > 0 and status.get("readyReplicas") == spec.get("replicas", 1)
    if kind == "daemon-set" and condition == "Ready":
        return status.get("desiredNumberScheduled", 0) > 0 and status.get("numberReady") == status.get("desiredNumberScheduled")
    for item in status.get("conditions", []):
        if item.get("type") == condition:
            return item.get("status") == "True"
    return None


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
            if isinstance(conditions, list) and all(isinstance(item, str) and item for item in conditions):
                return []
            return [f"{path}: descriptive statusProbe requires string readyConditions"]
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
    return isinstance(value, str) and len(value) <= 253 and all(_is_dns_label(label) for label in value.split("."))
