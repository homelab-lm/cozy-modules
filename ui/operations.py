"""Prepare and apply a narrow set of native administrative changes."""

import hashlib
import json
import subprocess


TENANT_ENABLE = {"etcd", "seaweedfs", "computeplane"}
PACKAGE_ENABLE = {"keda": "cozystack.keda", "nfs-csi": "cozystack.nfs-driver", "velero": "cozystack.velero"}


def kubectl(*args):
    try:
        result = subprocess.run(["kubectl", *args], capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError("Kubernetes operation timed out") from error
    if result.returncode:
        raise RuntimeError("Kubernetes rejected the requested operation")
    return json.loads(result.stdout) if result.stdout.strip() else None


def prepare_change(module, operation, client=kubectl):
    """Return a preview bound to the observed resource version."""
    if operation not in {"enable", "disable"}:
        raise ValueError("Invalid operation")
    action = {"module": module.id, "operation": operation, "runnable": False}
    if operation == "disable":
        action["reason"] = "Review dependents and retained data before disabling this module."
        return action

    if module.id in TENANT_ENABLE:
        args = ["-n", "tenant-root", "tenant.apps.cozystack.io/root"]
        resource = client("get", *args, "-o", "json")
        field = module.id
        if resource["spec"].get(field) is True:
            action["reason"] = "Already enabled."
            return action
        patch = {"spec": {field: True}}
    elif module.id in PACKAGE_ENABLE:
        requested = [PACKAGE_ENABLE[module.id]]
        installed = client("get", f"package.cozystack.io/{requested[0]}", "--ignore-not-found", "-o", "json")
        if installed is not None:
            action["reason"] = "Native Package already exists; check its reconciliation status."
            return action
        args = ["package.cozystack.io/cozystack.cozystack-platform"]
        resource = client("get", *args, "-o", "json")
        values = resource["spec"]["components"]["platform"].get("values", {})
        bundles = values.get("bundles", {})
        current = bundles.get("enabledPackages", [])
        disabled = set(bundles.get("disabledPackages", []))
        if disabled.intersection(requested):
            action["reason"] = "A requested package was explicitly excluded. Review the platform profile."
            return action
        new = current + [name for name in requested if name not in current]
        if new == current:
            action["reason"] = "Already enabled in the platform profile."
            return action
        patch = {"spec": {"components": {"platform": {"values": {"bundles": {"enabledPackages": new}}}}}}
    else:
        action["reason"] = "Requires the module-specific configuration and verification procedure."
        return action

    patch["metadata"] = {"resourceVersion": resource["metadata"]["resourceVersion"]}
    action.update(runnable=True, target=args, patch=patch)
    action["revision"] = hashlib.sha256(json.dumps(action, sort_keys=True).encode()).hexdigest()
    return action


def apply_change(module, operation, revision, client=kubectl):
    change = prepare_change(module, operation, client)
    if not change["runnable"] or change.get("revision") != revision:
        raise ValueError("The preview is stale or requires manual review")
    response = client("patch", *change["target"], "--type=merge", "-p", json.dumps(change["patch"]), "-o", "json")
    return {"accepted": True, "resourceVersion": response.get("metadata", {}).get("resourceVersion"), "module": module.id}
