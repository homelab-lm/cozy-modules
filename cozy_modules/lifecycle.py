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


DISABLEABLE = {"keda", "nfs-csi", "velero", "hubble", "gateway", "ingress", "opentelemetry"}
PROTECTED = {
    "etcd": "tenant key-value data and member state may be deleted",
    "seaweedfs": "object buckets and backing data volumes may be deleted",
    "monitoring": "metrics, logs, alert state, and persistent data may be deleted",
    "keycloak": "realms, users, and authentication state may be deleted",
}
WAIT_SECONDS = 300
PLATFORM_WAIT_SECONDS = 720
PACKAGE_RESOURCES = {
    "keda": "cozystack.keda",
    "nfs-csi": "cozystack.nfs-driver",
    "velero": "cozystack.velero",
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
    if module_id in {"keda", "nfs-csi", "velero"}:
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


def _delete_owned_package(client: KubectlClient, kubeconfig: Path, module_id: str) -> None:
    package_name = PACKAGE_RESOURCES[module_id]
    target = {"apiVersion": "cozystack.io/v1alpha1", "kind": "Package", "name": package_name}
    result = subprocess.run(
        ["kubectl", "--kubeconfig", str(kubeconfig), "delete", "packages.cozystack.io", package_name,
         "--ignore-not-found", "--wait=false"],
        capture_output=True, text=True, timeout=30,
    )
    if result.returncode:
        raise LifecycleError(f"Cannot remove module-owned Package {package_name}")
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        try:
            if client.read(target) is None:
                return
        except ReadError:
            pass
        time.sleep(5)
    raise LifecycleError(f"Module-owned Package {package_name} did not disappear")


def _wait_platform_release(kubeconfig: Path) -> None:
    deadline = time.monotonic() + PLATFORM_WAIT_SECONDS
    while time.monotonic() < deadline:
        result = subprocess.run(
            ["kubectl", "--kubeconfig", str(kubeconfig), "get", "helmrelease", "cozystack-platform",
             "-n", "cozy-system", "-o", "json"],
            capture_output=True, text=True, timeout=30,
        )
        if result.returncode == 0:
            try:
                release = json.loads(result.stdout)
                generation = release.get("metadata", {}).get("generation")
                observed = release.get("status", {}).get("observedGeneration")
                ready = any(condition.get("type") == "Ready" and condition.get("status") == "True"
                            for condition in release.get("status", {}).get("conditions", []))
                if isinstance(generation, int) and isinstance(observed, int) and observed >= generation and ready:
                    return
            except json.JSONDecodeError:
                pass
        time.sleep(5)
    raise LifecycleError("Platform HelmRelease did not reconcile the removed bundle entry")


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


def disable_modules(root: Path, profile: Mapping[str, Any], kubeconfig: Path, module_ids: list[str], *, execute: bool = False) -> dict[str, Any]:
    requested = set(module_ids)
    if not requested:
        raise LifecycleError("Select at least one module with --module")
    denied = {module_id: PROTECTED[module_id] for module_id in requested if module_id in PROTECTED}
    unknown = requested - DISABLEABLE - set(PROTECTED)
    if denied or unknown:
        details = [f"{name}: {reason}" for name, reason in sorted(denied.items())]
        details.extend(f"{name}: no reviewed shutdown recipe" for name in sorted(unknown))
        raise LifecycleError("Shutdown refused: " + "; ".join(details))
    modules = load_catalog(root)
    dependency_sequence = dependency_order(modules, sorted(requested))
    order = [module_id for module_id in reversed(dependency_sequence) if module_id in requested]
    observed = kubectl_status(modules, kubeconfig)
    blockers = _active_reverse_dependencies(modules, requested, observed)
    if blockers:
        raise LifecycleError("Shutdown refused by reverse dependencies: " + "; ".join(blockers))
    actions = [{"module": module_id, "action": (
        "remove bundle entry, wait for cozystack-platform, delete the owned Package, and wait for its HelmRelease"
        if module_id in PACKAGE_RESOURCES else
        "disable root tracing and remove only cleanroom trace PVCs"
        if module_id == "opentelemetry" and profile.get("id") == "cleanroom" else
        "disable reviewed activation and wait for owned resources to disappear"
    )}
               for module_id in order]
    if not execute:
        return {"success": True, "mode": "dry-run", "actions": actions,
                "verification": ["owned HelmReleases and workloads absent", "no module PVCs or retained volumes"]}

    client = KubectlClient(kubeconfig, execute=True)
    for module_id in order:
        target, patch = _target(module_id, profile)
        current = _read_activation_target(client, target, module_id)
        if current is None:
            raise LifecycleError(f"Cannot disable {module_id}: activation target is absent")
        if module_id in {"keda", "nfs-csi", "velero"}:
            enabled = current.get("spec", {}).get("components", {}).get("platform", {}).get("values", {}).get("bundles", {}).get("enabledPackages", [])
            removals = {"keda": {"cozystack.keda"}, "nfs-csi": {"cozystack.nfs-driver"},
                        "velero": {"cozystack.velero"}}[module_id]
            patch = {"spec": {"components": {"platform": {"values": {"bundles": {
                "enabledPackages": [item for item in enabled if item not in removals]}}}}}}
        patch = copy.deepcopy(patch)
        patch["metadata"] = {"resourceVersion": current.get("metadata", {}).get("resourceVersion")}
        client.merge_patch(target, patch)
        probes = _absent_probes(modules[module_id])
        if module_id in PACKAGE_RESOURCES:
            _wait_platform_release(kubeconfig)
            _delete_owned_package(client, kubeconfig, module_id)
        deadline = time.monotonic() + WAIT_SECONDS
        remaining = probes
        while time.monotonic() < deadline:
            observations = [_read_probe(probe, kubeconfig) for probe in probes]
            errors = [probe for probe, observation in zip(probes, observations) if observation.get("state") == "error"]
            if errors:
                names = ", ".join(f"{p['kind']} {p['namespace']}/{p['name']}" for p in errors)
                raise LifecycleError(f"Cannot verify {module_id} resource cleanup: {names}")
            remaining = [probe for probe, observation in zip(probes, observations)
                         if observation.get("state") != "not-found"]
            if not remaining:
                break
            time.sleep(5)
        if remaining:
            names = ", ".join(f"{p['kind']} {p['namespace']}/{p['name']}" for p in remaining)
            raise LifecycleError(f"{module_id} shutdown timed out; resources remain: {names}")
        if module_id == "opentelemetry":
            _cleanup_cleanroom_otel_pvcs(kubeconfig, profile)
    volume_deadline = time.monotonic() + WAIT_SECONDS
    volumes = _orphan_pvcs(kubeconfig, requested)
    while volumes and time.monotonic() < volume_deadline:
        time.sleep(5)
        volumes = _orphan_pvcs(kubeconfig, requested)
    if volumes:
        raise LifecycleError("Shutdown left possible module volumes: " + ", ".join(volumes))
    return {"success": True, "mode": "execute", "actions": actions,
            "verification": ["owned HelmReleases and workloads absent", "no module PVCs or retained volumes"]}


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
