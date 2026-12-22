"""Install the pinned manager package after native recipe reconciliation."""
from __future__ import annotations

import copy
import json
import subprocess
import time
from pathlib import Path

from .apply import ApplyError

MANAGER = "homelab.cozy-modules"
NAMESPACE = "cozy-modules-system"
TAP_LABEL = "apps.cozystack.io/marketplace-tap"


def run_command(command: list[str], *, body: dict | None = None, timeout: int = 30) -> str:
    try:
        result = subprocess.run(command, input=json.dumps(body) if body is not None else None,
                                capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ApplyError(f"{command[0]} failed or timed out") from exc
    if result.returncode:
        raise ApplyError(f"{command[0]} operation failed (exit {result.returncode})")
    return result.stdout


def assert_cluster(profile: dict, kubeconfig: Path) -> None:
    actual = run_command(["kubectl", "--kubeconfig", str(kubeconfig), "config", "view", "--minify",
                          "-o", "jsonpath={.clusters[0].cluster.server}"]).strip()
    if not profile.get("clusterApiServer") or profile["clusterApiServer"] != actual:
        raise ApplyError("Profile clusterApiServer must match the explicit kubeconfig endpoint")


def manager_manifest(profile: dict) -> dict:
    values = copy.deepcopy(profile["delivery"])
    values.pop("package")
    values["manager"].pop("namespace", None)
    values["manager"]["profile"] = profile["id"]
    values["manager"]["profileData"] = profile
    return {"apiVersion": "cozystack.io/v1alpha1", "kind": "Package", "metadata": {"name": MANAGER},
            "spec": {"variant": "default", "components": {"manager": {"values": values}}}}


def install_manager(profile: dict, kubeconfig: Path, *, execute: bool) -> dict:
    manifest = manager_manifest(profile)
    artifact = profile["delivery"]["package"]
    evidence = {"state": "planned", "package": MANAGER, "reference": artifact["reference"],
                "image": profile["delivery"]["manager"]["image"], "namespace": NAMESPACE}
    if not execute:
        return evidence
    kubectl = ["kubectl", "--kubeconfig", str(kubeconfig)]
    # Cozystack 1.8's native Tap API materializes the package in-cluster, using
    # the pre-created pull Secret. No local registry login is needed.
    tap = {"apiVersion": "core.cozystack.io/v1alpha1", "kind": "Tap",
           "metadata": {"name": MANAGER}, "spec": {"url": artifact["reference"]}}
    if artifact.get("pullSecretName"):
        tap["spec"]["secretRef"] = artifact["pullSecretName"]
    source_json = run_command(kubectl + ["get", "packagesource", MANAGER, "--ignore-not-found", "-o", "json"]).strip()
    if not source_json:
        run_command(kubectl + ["create", "--dry-run=server", "-f", "-"], body=tap)
        run_command(kubectl + ["create", "-f", "-"], body=tap)
        deadline = time.monotonic() + 300
        while time.monotonic() < deadline:
            source_json = run_command(kubectl + ["get", "packagesource", MANAGER, "--ignore-not-found", "-o", "json"]).strip()
            if source_json:
                break
            time.sleep(5)
        else:
            raise ApplyError("Tap did not materialize the manager PackageSource")
    source = json.loads(source_json)
    source_ref = source["spec"]["sourceRef"]
    repository = json.loads(run_command(kubectl + ["-n", source_ref["namespace"], "get", "ocirepository",
                                                    source_ref["name"], "-o", "json"]))
    url, digest = artifact["reference"].rsplit("@", 1)
    if repository["spec"]["url"] != url or repository["spec"]["ref"].get("digest") != digest:
        raise ApplyError("Manager PackageSource is not pinned to the requested OCI digest")
    run_command(kubectl + ["-n", source_ref["namespace"], "wait", "--for=condition=Ready",
                           f"ocirepository/{source_ref['name']}", "--timeout=5m"], timeout=310)
    # Cozystack withholds privileged component artifacts until an administrator
    # creates or confirms the registration Package. Waiting for PackageSource
    # Ready before this explicit confirmation would deadlock the installation.
    current = run_command(kubectl + ["get", "package", MANAGER, "--ignore-not-found", "-o", "json"]).strip()
    if current:
        document = json.loads(current)
        unconfirmed = document.get("metadata", {}).get("labels", {}).get(TAP_LABEL) == "true"
        if document.get("spec") != manifest["spec"] or unconfirmed:
            patch = {"metadata": {"resourceVersion": document["metadata"]["resourceVersion"]}, "spec": manifest["spec"]}
            if unconfirmed:
                patch["metadata"]["labels"] = {TAP_LABEL: None}
            arguments = kubectl + ["patch", "package", MANAGER, "--type=merge", "-p", json.dumps(patch)]
            run_command(arguments + ["--dry-run=server"])
            run_command(arguments)
    else:
        run_command(kubectl + ["create", "--dry-run=server", "-f", "-"], body=manifest)
        run_command(kubectl + ["create", "-f", "-"], body=manifest)
    run_command(kubectl + ["wait", "--for=condition=Ready", f"packagesource/{MANAGER}", "--timeout=5m"], timeout=310)
    run_command(kubectl + ["wait", "--for=condition=Ready", f"package/{MANAGER}", "--timeout=10m"], timeout=610)
    deadline = time.monotonic() + 600
    while time.monotonic() < deadline:
        release = run_command(kubectl + ["-n", NAMESPACE, "get", "helmrelease", "manager",
                                         "--ignore-not-found", "-o", "json"]).strip()
        if release:
            break
        time.sleep(5)
    else:
        raise ApplyError("Manager HelmRelease was not created")
    run_command(kubectl + ["-n", NAMESPACE, "wait", "--for=condition=Ready", "helmrelease/manager",
                           "--timeout=10m"], timeout=610)
    run_command(kubectl + ["-n", NAMESPACE, "rollout", "status", "deployment/cozy-modules-manager",
                           "--timeout=5m"], timeout=310)
    identity_resources = {"keycloakclients.v1.edp.epam.com/cozy-modules-manager": "Ready"}
    if profile["delivery"]["auth"].get("bootstrapUser", {}).get("enabled"):
        identity_resources["keycloakrealmusers.v1.edp.epam.com/cozy-modules-bootstrap-user"] = "PasswordSynced"
    for identity_resource, condition in identity_resources.items():
        run_command(kubectl + ["-n", NAMESPACE, "wait", f"--for=condition={condition}", identity_resource,
                               "--timeout=5m"], timeout=310)
        if condition == "PasswordSynced":
            user = json.loads(run_command(kubectl + ["-n", NAMESPACE, "get", identity_resource, "-o", "json"]))
            if user.get("status", {}).get("value") != "OK":
                raise ApplyError("Keycloak bootstrap user reconciliation is not OK")
    release = json.loads(run_command(kubectl + ["-n", NAMESPACE, "get", "helmrelease", "manager", "-o", "json"]))
    deployment = json.loads(run_command(kubectl + ["-n", NAMESPACE, "get", "deployment",
                                                  "cozy-modules-manager", "-o", "json"]))
    image = next(container["image"] for container in deployment["spec"]["template"]["spec"]["containers"]
                 if container["name"] == "manager")
    if image != evidence["image"]:
        raise ApplyError("Running manager image does not match the pinned profile")
    return dict(evidence, state="ready", helmRelease="manager", identityResourcesReady=identity_resources,
                chartVersion=release.get("status", {}).get("lastAttemptedRevision"),
                readyReplicas=deployment.get("status", {}).get("readyReplicas", 0))
