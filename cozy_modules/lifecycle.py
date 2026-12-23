"""Safely disable the small set of modules with reviewed reversible recipes."""
from __future__ import annotations

import copy
import json
import subprocess
import time
from pathlib import Path
from typing import Any, Mapping

from .apply import ApplyError, KubectlClient
from .catalog import Module, _read_probe, dependency_order, kubectl_status, load_catalog
from .reconcile import ReadError


DISABLEABLE = {"keda", "nfs-csi", "hubble", "gateway", "ingress", "opentelemetry"}
PROTECTED = {
    "etcd": "tenant key-value data and member state may be deleted",
    "seaweedfs": "object buckets and backing data volumes may be deleted",
    "monitoring": "metrics, logs, alert state, and persistent data may be deleted",
    "keycloak": "realms, users, and authentication state may be deleted",
}
PLATFORM_OWNED = {
    "velero": "Cozystack emits cozystack.velero with its system bundle on full variants and re-creates it on every "
              "platform upgrade, and backupstrategy-controller depends on it; removing it needs bundles.disabledPackages "
              "and a decision about the backup controllers",
}
WAIT_SECONDS = 300
PLATFORM_WAIT_SECONDS = 720
REVIVAL_ROUNDS = 3
PACKAGE_RESOURCES = {
    "keda": "cozystack.keda",
    "nfs-csi": "cozystack.nfs-driver",
}


class LifecycleError(RuntimeError):
    """The requested module shutdown cannot be proven safe."""


def _nested(mapping: Mapping[str, Any], path: str) -> Any:
    value: Any = mapping
    for segment in path.split("."):
        if not isinstance(value, Mapping) or segment not in value:
            raise LifecycleError(f"Missing configured path {path}")
        value = value[segment]
    return value


def _target(module_id: str, profile: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    configuration = profile.get("configuration", {})
    if module_id in {"ingress", "gateway"}:
        tenant = _nested(configuration, f"{module_id}.tenant")
        return ({"apiVersion": "apps.cozystack.io/v1alpha1", "kind": "Tenant",
                 "namespace": tenant["namespace"], "name": tenant["name"]},
                {"spec": {module_id: False}})
    if module_id in PACKAGE_RESOURCES:
        return ({"apiVersion": "cozystack.io/v1alpha1", "kind": "Package", "name": "cozystack.cozystack-platform"}, {})
    if module_id == "hubble":
        return ({"apiVersion": "cozystack.io/v1alpha1", "kind": "Package", "name": "cozystack.networking"},
                {"spec": {"components": {"cilium": {"values": {"cilium": {"hubble": {
                    "enabled": False, "relay": {"enabled": False}, "ui": {"enabled": False},
                    "metrics": {"enabled": []}, "peerService": {"clusterDomain": ""},
                }}}}}}})
    if module_id == "opentelemetry":
        monitoring = _nested(configuration, "opentelemetry.rootMonitoring")
        return ({"apiVersion": "apps.cozystack.io/v1alpha1", "kind": "Monitoring",
                 "namespace": monitoring["namespace"], "name": monitoring["name"]},
                {"spec": {"tracingCentralHost": False, "tracingStorages": [],
                           "tracingCollector": {"enabled": False}}})
    raise LifecycleError(f"Module {module_id} has no reviewed shutdown recipe")


def _absent_probes(module: Module) -> list[dict[str, Any]]:
    probes: list[dict[str, Any]] = []
    raw = module.data.get("statusProbe", {})
    candidates = raw.get("resources", []) if isinstance(raw, Mapping) else []
    if isinstance(raw, Mapping) and raw.get("kind"):
        candidates = [raw]
    for probe in candidates:
        if probe.get("kind") in {"helm-release", "deployment", "stateful-set", "daemon-set", "tenant-module"}:
            probes.append(dict(probe))
    # The Monitoring release is shared by core monitoring and OpenTelemetry.
    if module.id == "opentelemetry":
        probes = [probe for probe in probes if probe.get("name") != "monitoring"]
    if module.id == "hubble":
        probes = [probe for probe in probes if not (probe.get("kind") == "helm-release" and probe.get("name") == "cilium")]
    if module.id == "ingress":
        probes.extend([
            {"kind": "tenant-module", "namespace": "tenant-root", "name": "ingress"},
            {"kind": "helm-release", "namespace": "tenant-root", "name": "ingress"},
            {"kind": "helm-release", "namespace": "tenant-root", "name": "ingress-nginx-system"},
        ])
    return probes


def _resource_target(probe: Mapping[str, Any]) -> dict[str, Any]:
    api_kinds = {"helm-release": ("helm.toolkit.fluxcd.io/v2", "HelmRelease"),
                 "deployment": ("apps/v1", "Deployment"), "stateful-set": ("apps/v1", "StatefulSet"),
                 "daemon-set": ("apps/v1", "DaemonSet"),
                 "tenant-module": ("core.cozystack.io/v1alpha1", "TenantModule")}
    api, kind = api_kinds[probe["kind"]]
    return {"apiVersion": api, "kind": kind, "name": probe["name"], "namespace": probe["namespace"]}


def _read_activation_target(client: KubectlClient, target: Mapping[str, Any], module_id: str) -> dict[str, Any] | None:
    last_error = None
    for attempt in range(3):
        try:
            return client.read(target)
        except ReadError as error:
            last_error = error
            if attempt < 2:
                time.sleep(1)
    raise LifecycleError(f"Cannot read {module_id} activation target after retries") from last_error


def _package_target(module_id: str) -> dict[str, Any]:
    return {"apiVersion": "cozystack.io/v1alpha1", "kind": "Package", "name": PACKAGE_RESOURCES[module_id]}


def _present_packages(client: KubectlClient, module_ids: list[str]) -> list[str]:
    """Return the modules whose owned Package still exists; an unreadable Package counts as present."""
    present = []
    for module_id in module_ids:
        try:
            if client.read(_package_target(module_id)) is not None:
                present.append(module_id)
        except ReadError:
            present.append(module_id)
    return present


def _delete_owned_packages(client: KubectlClient, kubeconfig: Path, module_ids: list[str]) -> None:
    names = [PACKAGE_RESOURCES[module_id] for module_id in module_ids]
    result = subprocess.run(
        ["kubectl", "--kubeconfig", str(kubeconfig), "delete", "packages.cozystack.io", *names,
         "--ignore-not-found", "--wait=false"],
        capture_output=True, text=True, timeout=30,
    )
    if result.returncode:
        raise LifecycleError("Cannot remove module-owned Packages: " + ", ".join(names))
    deadline = time.monotonic() + WAIT_SECONDS * len(module_ids)
    remaining = module_ids
    while time.monotonic() < deadline:
        remaining = _present_packages(client, module_ids)
        if not remaining:
            return
        time.sleep(5)
    raise LifecycleError("Module-owned Packages did not disappear: "
                         + ", ".join(PACKAGE_RESOURCES[module_id] for module_id in remaining))


def _platform_release(kubeconfig: Path) -> dict[str, Any] | None:
    try:
        result = subprocess.run(
            ["kubectl", "--kubeconfig", str(kubeconfig), "get", "helmrelease", "cozystack-platform",
             "-n", "cozy-system", "-o", "json"],
            capture_output=True, text=True, timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode:
        return None
    try:
        release = json.loads(result.stdout)
    except json.JSONDecodeError:
        return None
    return release if isinstance(release, dict) else None


def _platform_generation(kubeconfig: Path) -> int:
    generation = (_platform_release(kubeconfig) or {}).get("metadata", {}).get("generation")
    if not isinstance(generation, int):
        raise LifecycleError("Cannot read the platform HelmRelease generation")
    return generation


def _wait_platform_release(kubeconfig: Path, after_generation: int | None = None) -> None:
    """Wait until cozystack-platform is Ready on a generation newer than after_generation, when one is given."""
    deadline = time.monotonic() + PLATFORM_WAIT_SECONDS
    while time.monotonic() < deadline:
        release = _platform_release(kubeconfig) or {}
        generation = release.get("metadata", {}).get("generation")
        observed = release.get("status", {}).get("observedGeneration")
        ready = any(condition.get("type") == "Ready" and condition.get("status") == "True"
                    for condition in release.get("status", {}).get("conditions", []))
        if (isinstance(generation, int) and isinstance(observed, int) and observed >= generation and ready
                and (after_generation is None or generation > after_generation)):
            return
        time.sleep(5)
    raise LifecycleError("Platform HelmRelease did not reconcile the removed bundle entries")


def _cleanup_cleanroom_otel_pvcs(kubeconfig: Path, profile: Mapping[str, Any]) -> None:
    if profile.get("id") != "cleanroom":
        return
    monitoring = _nested(profile.get("configuration", {}), "opentelemetry.rootMonitoring")
    namespace = monitoring.get("namespace")
    if not isinstance(namespace, str):
        raise LifecycleError("Cleanroom OpenTelemetry namespace is invalid")

    def matching_pvcs() -> list[str]:
        result = subprocess.run(["kubectl", "--kubeconfig", str(kubeconfig), "get", "pvc", "-n", namespace, "-o", "json"],
                                capture_output=True, text=True, timeout=30)
        if result.returncode:
            raise LifecycleError("Cannot inspect cleanroom OpenTelemetry PVCs")
        items = json.loads(result.stdout).get("items", [])
        return [item.get("metadata", {}).get("name", "") for item in items
                if item.get("metadata", {}).get("name", "").startswith("vtstorage-db-vtstorage-generic-")]

    for name in matching_pvcs():
        result = subprocess.run(["kubectl", "--kubeconfig", str(kubeconfig), "delete", "pvc", name,
                                 "-n", namespace, "--ignore-not-found", "--wait=false"],
                                capture_output=True, text=True, timeout=30)
        if result.returncode:
            raise LifecycleError("Cannot remove cleanroom OpenTelemetry trace PVC")
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        if not matching_pvcs():
            return
        time.sleep(5)
    raise LifecycleError("Cleanroom OpenTelemetry trace PVCs did not disappear")


def _active_reverse_dependencies(modules: Mapping[str, Module], selected: set[str], observed: Mapping[str, Any]) -> list[str]:
    active = {module_id for module_id, item in observed.get("modules", {}).items() if item.get("healthy") is True}
    blockers = []
    for dependent in sorted(active - selected):
        for dependency in modules[dependent].dependencies:
            if dependency in selected:
                blockers.append(f"{dependency} is required by active module {dependent}")
    return blockers


def _dependent_releases(kubeconfig: Path, modules: Mapping[str, Module], selected: set[str]) -> list[str]:
    """Name live HelmReleases outside the selection that depend on a HelmRelease this shutdown removes."""
    owned: dict[tuple[str, str], str] = {}
    for module_id in sorted(selected):
        for probe in _absent_probes(modules[module_id]):
            if probe.get("kind") == "helm-release":
                owned[(probe["namespace"], probe["name"])] = module_id
    if not owned:
        return []
    try:
        result = subprocess.run(
            ["kubectl", "--kubeconfig", str(kubeconfig), "get", "helmreleases.helm.toolkit.fluxcd.io", "-A", "-o", "json"],
            capture_output=True, text=True, timeout=30,
        )
        items = json.loads(result.stdout).get("items", []) if result.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        items = None
    if items is None:
        raise LifecycleError("Cannot verify HelmRelease dependents")
    findings = []
    for item in items:
        metadata = item.get("metadata", {})
        identity = (metadata.get("namespace"), metadata.get("name"))
        if identity in owned:
            continue
        for dependency in item.get("spec", {}).get("dependsOn") or []:
            key = (dependency.get("namespace", identity[0]), dependency.get("name"))
            if key in owned:
                findings.append(f"{owned[key]} is required by HelmRelease {identity[0]}/{identity[1]}")
    return sorted(findings)


def _wait_absent(label: str, probes: list[dict[str, Any]], kubeconfig: Path, seconds: int = WAIT_SECONDS) -> None:
    deadline = time.monotonic() + seconds
    remaining = probes
    failed_reads = 0
    while time.monotonic() < deadline:
        observations = [_read_probe(probe, kubeconfig) for probe in probes]
        errors = [probe for probe, observation in zip(probes, observations) if observation.get("state") == "error"]
        failed_reads = failed_reads + 1 if errors else 0
        if failed_reads >= 3:
            names = ", ".join(f"{p['kind']} {p['namespace']}/{p['name']}" for p in errors)
            raise LifecycleError(f"Cannot verify {label} resource cleanup: {names}")
        remaining = [probe for probe, observation in zip(probes, observations)
                     if observation.get("state") != "not-found"]
        if not remaining:
            return
        time.sleep(5)
    names = ", ".join(f"{p['kind']} {p['namespace']}/{p['name']}" for p in remaining)
    raise LifecycleError(f"{label} shutdown timed out; resources remain: {names}")


def _shutdown_steps(order: list[str]) -> list[list[str]]:
    """Group consecutive package-owned modules so their bundle entries leave in one platform change."""
    steps: list[list[str]] = []
    for module_id in order:
        if module_id in PACKAGE_RESOURCES and steps and steps[-1][0] in PACKAGE_RESOURCES:
            steps[-1].append(module_id)
        else:
            steps.append([module_id])
    return steps


def _disable_packages(client: KubectlClient, kubeconfig: Path, modules: Mapping[str, Module],
                      module_ids: list[str], profile: Mapping[str, Any]) -> int | None:
    """Remove the bundle entries in one patch and delete the owned Packages without waiting for the platform.

    Returns the platform HelmRelease generation read before the patch when the bundle list changed.
    """
    label = ", ".join(module_ids)
    target, _ = _target(module_ids[0], profile)
    current = _read_activation_target(client, target, label)
    if current is None:
        raise LifecycleError(f"Cannot disable {label}: activation target is absent")
    enabled = current.get("spec", {}).get("components", {}).get("platform", {}).get("values", {}).get("bundles", {}).get("enabledPackages", [])
    removals = {PACKAGE_RESOURCES[module_id] for module_id in module_ids}
    kept = [item for item in enabled if item not in removals]
    generation = None
    if kept != enabled:
        generation = _platform_generation(kubeconfig)
        client.merge_patch(target, {
            "metadata": {"resourceVersion": current.get("metadata", {}).get("resourceVersion")},
            "spec": {"components": {"platform": {"values": {"bundles": {"enabledPackages": kept}}}}},
        })
    _delete_owned_packages(client, kubeconfig, module_ids)
    probes = [probe for module_id in module_ids for probe in _absent_probes(modules[module_id])]
    _wait_absent(label, probes, kubeconfig, WAIT_SECONDS * len(module_ids))
    return generation


def _confirm_packages_absent(client: KubectlClient, kubeconfig: Path, modules: Mapping[str, Module],
                             module_ids: list[str], after_generation: int | None) -> list[str]:
    """After cozystack-platform reconciles, delete again any owned Package it re-created; return their names."""
    removed_again: list[str] = []
    revived: list[str] = []
    for _ in range(REVIVAL_ROUNDS):
        _wait_platform_release(kubeconfig, after_generation)
        revived = _present_packages(client, module_ids)
        if not revived:
            return removed_again
        removed_again.extend(PACKAGE_RESOURCES[module_id] for module_id in revived
                             if PACKAGE_RESOURCES[module_id] not in removed_again)
        _delete_owned_packages(client, kubeconfig, revived)
        probes = [probe for module_id in revived for probe in _absent_probes(modules[module_id])]
        _wait_absent(", ".join(revived), probes, kubeconfig, WAIT_SECONDS * len(revived))
    raise LifecycleError("Module-owned Packages kept being re-created: "
                         + ", ".join(PACKAGE_RESOURCES[module_id] for module_id in revived))


def disable_modules(root: Path, profile: Mapping[str, Any], kubeconfig: Path, module_ids: list[str], *,
                    execute: bool = False, allow_platform_dependents: bool = False) -> dict[str, Any]:
    requested = set(module_ids)
    if not requested:
        raise LifecycleError("Select at least one module with --module")
    refusals = {**PROTECTED, **PLATFORM_OWNED}
    denied = {module_id: refusals[module_id] for module_id in requested if module_id in refusals}
    unknown = requested - DISABLEABLE - set(refusals)
    if denied or unknown:
        details = [f"{name}: {reason}" for name, reason in sorted(denied.items())]
        details.extend(f"{name}: no reviewed shutdown recipe" for name in sorted(unknown))
        raise LifecycleError("Shutdown refused: " + "; ".join(details))
    modules = load_catalog(root)
    # Visiting package-owned modules last keeps them adjacent after the reversal below.
    dependency_sequence = dependency_order(modules, sorted(requested, key=lambda item: (item in PACKAGE_RESOURCES, item)))
    order = [module_id for module_id in reversed(dependency_sequence) if module_id in requested]
    observed = kubectl_status(modules, kubeconfig)
    blockers = _active_reverse_dependencies(modules, requested, observed)
    if blockers:
        raise LifecycleError("Shutdown refused by reverse dependencies: " + "; ".join(blockers))
    dependents = _dependent_releases(kubeconfig, modules, requested)
    if dependents and not allow_platform_dependents:
        raise LifecycleError("Shutdown refused by platform dependents: " + "; ".join(dependents)
                             + "; pass --allow-platform-dependents to accept that they stop reconciling")
    actions = [{"module": module_id, "action": (
        "remove bundle entries in one patch, delete the owned Packages, wait for their HelmReleases, "
        "and confirm after cozystack-platform reconciles that none was re-created"
        if module_id in PACKAGE_RESOURCES else
        "disable root tracing and remove only cleanroom trace PVCs"
        if module_id == "opentelemetry" and profile.get("id") == "cleanroom" else
        "disable reviewed activation and wait for owned resources to disappear"
    )}
               for module_id in order]
    result: dict[str, Any] = {"success": True, "mode": "execute" if execute else "dry-run", "actions": actions,
                              "verification": ["owned HelmReleases and workloads absent", "no module PVCs or retained volumes"]}
    if dependents:
        result["platformDependents"] = dependents
    if not execute:
        return result

    client = KubectlClient(kubeconfig, execute=True)
    package_modules: list[str] = []
    generations: list[int] = []
    for step in _shutdown_steps(order):
        if step[0] in PACKAGE_RESOURCES:
            generation = _disable_packages(client, kubeconfig, modules, step, profile)
            package_modules.extend(step)
            if generation is not None:
                generations.append(generation)
            continue
        module_id = step[0]
        target, patch = _target(module_id, profile)
        current = _read_activation_target(client, target, module_id)
        if current is None:
            raise LifecycleError(f"Cannot disable {module_id}: activation target is absent")
        patch = copy.deepcopy(patch)
        patch["metadata"] = {"resourceVersion": current.get("metadata", {}).get("resourceVersion")}
        client.merge_patch(target, patch)
        _wait_absent(module_id, _absent_probes(modules[module_id]), kubeconfig)
        if module_id == "opentelemetry":
            _cleanup_cleanroom_otel_pvcs(kubeconfig, profile)
    if package_modules:
        removed_again = _confirm_packages_absent(client, kubeconfig, modules, package_modules,
                                                 max(generations) if generations else None)
        result["packages"] = {"removed": [PACKAGE_RESOURCES[module_id] for module_id in package_modules],
                              "recreatedAndRemovedAgain": removed_again}
    volume_deadline = time.monotonic() + WAIT_SECONDS
    volumes = _orphan_pvcs(kubeconfig, requested)
    while volumes and time.monotonic() < volume_deadline:
        time.sleep(5)
        volumes = _orphan_pvcs(kubeconfig, requested)
    if volumes:
        raise LifecycleError("Shutdown left possible module volumes: " + ", ".join(volumes))
    return result


def _orphan_pvcs(kubeconfig: Path, module_ids: set[str]) -> list[str]:
    def get(resource: str) -> list[dict[str, Any]]:
        arguments = ["kubectl", "--kubeconfig", str(kubeconfig), "get", resource]
        if resource == "pvc":
            arguments.append("-A")
        arguments.extend(["-o", "json"])
        result = subprocess.run(arguments,
                                capture_output=True, text=True, timeout=30)
        if result.returncode:
            raise LifecycleError(f"Cannot verify {resource} cleanup")
        return json.loads(result.stdout).get("items", [])

    related_by_module = {
        "opentelemetry": ("vtstorage-generic",),
        "keda": ("keda",),
        "velero": ("velero",),
        "nfs-csi": ("nfs-driver",),
    }
    related_names = tuple(name for module_id in module_ids for name in related_by_module.get(module_id, ()))
    findings = []
    pvcs = get("pvc")
    for item in pvcs:
        metadata = item.get("metadata", {})
        name = metadata.get("name", "")
        storage_class = item.get("spec", {}).get("storageClassName", "")
        if any(part in name for part in related_names) or (
            "nfs-csi" in module_ids and storage_class == "cleanroom-nfs-external"
        ):
            findings.append(f"PVC {metadata.get('namespace')}/{name}")
    claims = {(item.get("metadata", {}).get("namespace"), item.get("metadata", {}).get("name")) for item in pvcs}
    for item in get("pv"):
        metadata = item.get("metadata", {})
        claim = item.get("spec", {}).get("claimRef", {})
        identity = (claim.get("namespace"), claim.get("name"))
        related = any(part in str(claim.get("name", "")) for part in related_names)
        if related and identity not in claims:
            findings.append(f"PV {metadata.get('name')} (released claim {identity[0]}/{identity[1]})")
    return findings
