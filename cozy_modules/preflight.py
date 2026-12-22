"""Validate selected module inputs and referenced Secret metadata before apply."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .catalog import CatalogError, dependency_order, load_catalog, load_profile
from .recipes import load_recipes, render_recipe


class PreflightError(ValueError):
    """A requested apply lacks a required value or Secret."""


KUBECTL_TIMEOUT_SECONDS = 10
MANAGER_NAMESPACE = "cozy-modules-system"
COZYSTACK_SYSTEM_NAMESPACE = "cozy-system"
DEFAULT_AUTH = {
    "proxy": {
        "enabled": True,
        "clientSecretName": "cozy-modules-oidc-client",
        "clientSecretKey": "client-secret-key",
        "cookieSecretName": "cozy-modules-oauth2-proxy",
        "cookieSecretKey": "cookie-secret",
    },
    "emergency": {
        "enabled": True,
        "existingSecret": "cozy-modules-emergency",
        "passwordKey": "password",
    },
    "bootstrapUser": {"enabled": False, "passwordSecretKey": "password"},
}


def preflight(
    catalog_root: Path,
    profile_path: Path,
    delivery_profile_path: Path | None = None,
    *,
    kubeconfig: Path | None = None,
    verify_foundation: bool = True,
) -> dict[str, Any]:
    """Return a safe apply preflight report without reading Secret data."""
    try:
        modules = load_catalog(catalog_root)
        profile = load_profile(profile_path)
        delivery = _delivery_profile(profile, delivery_profile_path)
        recipes = load_recipes(catalog_root)
    except (CatalogError, ValueError) as error:
        raise PreflightError(str(error)) from error

    selected = sorted(
        module_id
        for module_id, settings in profile.get("modules", {}).items()
        if isinstance(settings, dict) and settings.get("desired") == "enabled"
    )
    errors: list[str] = _manager_delivery_errors(delivery)
    errors.extend(_verification_errors(profile, delivery))
    errors.extend(_dependency_errors(modules, profile, selected))
    for module_id in selected:
        if module_id not in modules or module_id not in recipes:
            errors.append(f"selected module {module_id} has no catalog recipe")
            continue
        rendered = render_recipe(catalog_root, module_id, profile)
        errors.extend(f"{module_id}: {blocker}" for blocker in rendered["blockers"])
        errors.extend(_required_markers(profile.get("configuration", {}).get(module_id), f"configuration.{module_id}"))
    errors.extend(_required_markers(delivery, "delivery"))

    namespace = _delivery_namespace(delivery)
    references = _secret_references(profile, delivery, selected, recipes, namespace)
    missing: list[str] = []
    if not errors:
        missing = [reference for reference in references if not secret_exists(reference, kubeconfig)]
        errors.extend(f"missing Secret {reference['namespace']}/{reference['name']}" for reference in missing)
        errors.extend(_missing_secret_keys(references, kubeconfig))
        errors.extend(_secret_type_errors(references, kubeconfig))
    foundation: dict[str, Any] | None = None
    if not errors and verify_foundation:
        try:
            foundation = verify_foundation_state(profile, kubeconfig)
        except PreflightError as error:
            errors.append(str(error))
    if errors:
        raise PreflightError("\n".join(sorted(set(errors))))
    return {
        "ready": True,
        "profile": profile.get("id"),
        "deliveryProfile": str(delivery_profile_path) if delivery_profile_path else "embedded",
        "selectedModules": selected,
        "secretReferences": references,
        "foundation": foundation,
    }


def secret_exists(reference: Mapping[str, str], kubeconfig: Path | None) -> bool:
    """Read only Secret metadata, never values or data keys."""
    command = ["kubectl"]
    if kubeconfig:
        command.extend(["--kubeconfig", str(kubeconfig)])
    command.extend([
        "get", "secret", reference["name"], "--namespace", reference["namespace"],
        "--output", "jsonpath={.metadata.name}",
    ])
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False, timeout=KUBECTL_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        return False
    return result.returncode == 0 and result.stdout.strip() == reference["name"]


def secret_key_exists(reference: Mapping[str, str], kubeconfig: Path | None) -> bool:
    """Ask the API only whether a referenced Secret key exists."""
    key = reference.get("key")
    if not key:
        return True
    command = ["kubectl"]
    if kubeconfig:
        command.extend(["--kubeconfig", str(kubeconfig)])
    template = "{{if index .data %s}}present{{end}}" % json.dumps(key)
    command.extend([
        "get", "secret", reference["name"], "--namespace", reference["namespace"],
        "--output", f"go-template={template}",
    ])
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False, timeout=KUBECTL_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        return False
    return result.returncode == 0 and result.stdout.strip() == "present"


def secret_type_matches(reference: Mapping[str, str], kubeconfig: Path | None) -> bool:
    """Read only Secret type metadata when a recipe requires a specific type."""
    expected = reference.get("type")
    if not expected:
        return True
    command = ["kubectl"]
    if kubeconfig:
        command.extend(["--kubeconfig", str(kubeconfig)])
    command.extend([
        "get", "secret", reference["name"], "--namespace", reference["namespace"],
        "--output", "jsonpath={.type}",
    ])
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False, timeout=KUBECTL_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        return False
    return result.returncode == 0 and result.stdout.strip() == expected


def verify_foundation_state(profile: Mapping[str, Any], kubeconfig: Path | None) -> dict[str, Any]:
    """Confirm the read-only Cozystack 1.8 foundation required by native recipes."""
    if kubeconfig is None:
        raise PreflightError("kubeconfig is required for live foundation verification")
    resources = {
        "tenant": _kubectl_json(kubeconfig, "tenant", "root", "tenant-root"),
        "platformPackage": _kubectl_json(kubeconfig, "package", "cozystack.cozystack-platform", "cozy-system"),
        "networkingPackage": _kubectl_json(kubeconfig, "package", "cozystack.networking", "cozy-system"),
        "platformHelmRelease": _kubectl_json(kubeconfig, "helmrelease", "cozystack-platform", "cozy-system"),
        "packagesRepository": _kubectl_json(kubeconfig, "ocirepository", "cozystack-packages", "cozy-system"),
        "ciliumNetworkPolicyCRD": _kubectl_json(kubeconfig, "crd", "ciliumnetworkpolicies.cilium.io"),
        "ciliumClusterwideNetworkPolicyCRD": _kubectl_json(kubeconfig, "crd", "ciliumclusterwidenetworkpolicies.cilium.io"),
    }
    storage_class = _monitoring_storage_class(profile)
    if storage_class:
        resources["monitoringStorageClass"] = _kubectl_json(kubeconfig, "storageclass", storage_class)
    if not _condition_true(resources["platformHelmRelease"], "Ready"):
        raise PreflightError("foundation HelmRelease cozy-system/cozystack-platform is not Ready")
    tag = _nested(resources["packagesRepository"], "spec", "ref", "tag")
    if tag is not None and tag != "1.8.0":
        raise PreflightError("foundation OCIRepository cozy-system/cozystack-packages is not tagged 1.8.0")
    return {
        "ready": True,
        "cozystackVersion": "1.8.0",
        "checked": sorted(resources),
        "monitoringStorageClass": storage_class,
    }


def _kubectl_json(kubeconfig: Path, resource: str, name: str, namespace: str | None = None) -> dict[str, Any]:
    command = ["kubectl", "--kubeconfig", str(kubeconfig), "get", resource, name]
    if namespace:
        command.extend(["--namespace", namespace])
    command.extend(["--output", "json"])
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False, timeout=KUBECTL_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired as error:
        raise PreflightError(f"foundation read timed out for {resource}/{name}") from error
    if result.returncode != 0:
        raise PreflightError(f"foundation resource is unavailable: {resource}/{name}")
    try:
        document = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise PreflightError(f"foundation resource returned invalid JSON: {resource}/{name}") from error
    if not isinstance(document, dict):
        raise PreflightError(f"foundation resource returned invalid data: {resource}/{name}")
    return document


def _condition_true(document: Mapping[str, Any], condition_type: str) -> bool:
    conditions = _nested(document, "status", "conditions")
    return isinstance(conditions, list) and any(
        isinstance(condition, Mapping)
        and condition.get("type") == condition_type
        and condition.get("status") == "True"
        for condition in conditions
    )


def _nested(value: Mapping[str, Any], *parts: str) -> Any:
    current: Any = value
    for part in parts:
        if not isinstance(current, Mapping):
            return None
        current = current.get(part)
    return current


def _monitoring_storage_class(profile: Mapping[str, Any]) -> str | None:
    settings = profile.get("modules", {})
    configuration = profile.get("configuration", {})
    if not isinstance(settings, Mapping) or not isinstance(configuration, Mapping):
        return None
    monitoring = settings.get("monitoring")
    values = configuration.get("monitoring")
    if not isinstance(monitoring, Mapping) or monitoring.get("desired") != "enabled" or not isinstance(values, Mapping):
        return None
    storage_class = values.get("storageClass")
    return storage_class if isinstance(storage_class, str) and storage_class else None


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text())
    except OSError as error:
        raise PreflightError(f"cannot read delivery profile {path}: {error}") from error
    except json.JSONDecodeError as error:
        raise PreflightError(f"invalid delivery profile {path}: {error.msg}") from error
    if not isinstance(value, dict):
        raise PreflightError(f"delivery profile {path} must contain an object")
    return value


def _delivery_profile(profile: Mapping[str, Any], path: Path | None) -> dict[str, Any]:
    embedded = profile.get("delivery")
    if isinstance(embedded, dict):
        return embedded
    if path is None:
        raise PreflightError("profile must include delivery or provide a delivery profile path")
    return _read_json(path)


def _required_markers(value: Any, path: str) -> list[str]:
    if isinstance(value, str):
        return [f"set {path}" ] if value.startswith("<required:") else []
    if isinstance(value, Mapping):
        return [
            error
            for key, item in value.items()
            for error in _required_markers(item, f"{path}.{key}")
        ]
    if isinstance(value, list):
        return [
            error
            for index, item in enumerate(value)
            for error in _required_markers(item, f"{path}[{index}]")
        ]
    return []


def _delivery_namespace(delivery: Mapping[str, Any]) -> str:
    manager = delivery.get("manager")
    if not isinstance(manager, Mapping):
        return MANAGER_NAMESPACE
    namespace = manager.get("namespace", MANAGER_NAMESPACE)
    return namespace if isinstance(namespace, str) and namespace else MANAGER_NAMESPACE


def _secret_references(
    profile: Mapping[str, Any],
    delivery: Mapping[str, Any],
    selected: Iterable[str],
    recipes: Mapping[str, Mapping[str, Any]],
    manager_namespace: str,
) -> list[dict[str, str]]:
    references: list[dict[str, str]] = []
    configuration = profile.get("configuration", {})
    if isinstance(configuration, Mapping):
        for module_id in selected:
            recipe = recipes.get(module_id, {})
            config = configuration.get(module_id)
            if isinstance(config, Mapping):
                references.extend(_recipe_secret_references(recipe, config))
    references.extend(_manager_secret_references(delivery, manager_namespace))
    references.extend(_package_secret_references(delivery))
    references.extend(_verification_secret_references(profile, delivery))
    unique = {(item["namespace"], item["name"], item.get("key", ""), item.get("type", "")): item for item in references}
    return [unique[key] for key in sorted(unique)]


def _recipe_secret_references(recipe: Mapping[str, Any], config: Mapping[str, Any]) -> list[dict[str, str]]:
    result: list[dict[str, str]] = []
    for operation in recipe.get("operations", []):
        if not isinstance(operation, Mapping):
            continue
        namespace = _manifest_namespace(operation) or "default"
        for path in _secret_paths(operation):
            value = _lookup(config, path)
            if isinstance(value, str) and value and not value.startswith("<required:"):
                result.append({"namespace": namespace, "name": value, "key": "cloud"})
    return result


def _manifest_namespace(operation: Mapping[str, Any]) -> str | None:
    manifest = operation.get("manifestTemplate")
    if not isinstance(manifest, Mapping):
        return None
    metadata = manifest.get("metadata")
    if isinstance(metadata, Mapping) and isinstance(metadata.get("namespace"), str):
        return metadata["namespace"]
    return None


def _secret_paths(value: Any) -> list[str]:
    paths: list[str] = []
    if isinstance(value, Mapping):
        for key, item in value.items():
            if key.endswith("SecretRef") and isinstance(item, str):
                paths.append(item)
            if key == "nameFrom" and isinstance(item, str) and item.endswith("SecretRef"):
                paths.append(item)
            paths.extend(_secret_paths(item))
    elif isinstance(value, list):
        for item in value:
            paths.extend(_secret_paths(item))
    return paths


def _manager_secret_references(delivery: Mapping[str, Any], namespace: str) -> list[dict[str, str]]:
    manager = delivery.get("manager", {})
    auth = delivery.get("auth", {})
    image_secrets = manager.get("imagePullSecrets", []) if isinstance(manager, Mapping) else []
    result = [
        {"namespace": namespace, "name": item["name"], "type": "kubernetes.io/dockerconfigjson", "key": ".dockerconfigjson"}
        for item in image_secrets
        if isinstance(item, Mapping) and isinstance(item.get("name"), str) and item["name"]
    ]
    effective_auth = _merge_defaults(DEFAULT_AUTH, auth if isinstance(auth, Mapping) else {})
    proxy = effective_auth["proxy"]
    if isinstance(proxy, Mapping) and proxy.get("enabled", True):
        for name_key, default_key in (
            ("clientSecretName", "client-secret-key"),
            ("cookieSecretName", "cookie-secret"),
        ):
            name = proxy.get(name_key)
            if isinstance(name, str) and name:
                key_name = name_key.replace("Name", "Key")
                secret_key = proxy.get(key_name, default_key)
                if isinstance(secret_key, str) and secret_key:
                    result.append({"namespace": namespace, "name": name, "key": secret_key})
    emergency = effective_auth["emergency"]
    if isinstance(emergency, Mapping) and emergency.get("enabled", True):
        name = emergency.get("existingSecret")
        if isinstance(name, str) and name:
            result.append({"namespace": namespace, "name": name, "key": emergency.get("passwordKey", "password")})
    bootstrap = effective_auth["bootstrapUser"]
    if isinstance(bootstrap, Mapping) and bootstrap.get("enabled", False):
        name = bootstrap.get("passwordSecretName")
        key = bootstrap.get("passwordSecretKey")
        if isinstance(name, str) and name and isinstance(key, str) and key:
            result.append({"namespace": namespace, "name": name, "key": key})
    ingress = delivery.get("ingress", {})
    if isinstance(ingress, Mapping):
        name = ingress.get("tlsSecretName")
        if isinstance(name, str) and name:
            result.append({"namespace": namespace, "name": name, "key": "tls.crt"})
    return result


def _package_secret_references(delivery: Mapping[str, Any]) -> list[dict[str, str]]:
    package = delivery.get("package")
    if not isinstance(package, Mapping):
        return []
    name = package.get("pullSecretName")
    if not isinstance(name, str) or not name:
        return []
    return [{
        "namespace": COZYSTACK_SYSTEM_NAMESPACE,
        "name": name,
        "type": "kubernetes.io/dockerconfigjson",
        "key": ".dockerconfigjson",
    }]


def _verification_secret_references(profile: Mapping[str, Any], delivery: Mapping[str, Any]) -> list[dict[str, str]]:
    verification = profile.get("verification")
    if not isinstance(verification, Mapping):
        return []
    ca_secret = verification.get("caSecret")
    if not isinstance(ca_secret, Mapping):
        return []
    namespace = ca_secret.get("namespace")
    name = ca_secret.get("name")
    key = ca_secret.get("key")
    if all(isinstance(value, str) and value for value in (namespace, name, key)):
        return [{"namespace": namespace, "name": name, "key": key}]
    return []


def _missing_secret_keys(references: Iterable[Mapping[str, str]], kubeconfig: Path | None) -> list[str]:
    return [
        f"missing Secret key {reference['namespace']}/{reference['name']}:{reference['key']}"
        for reference in references
        if reference.get("key") and secret_exists(reference, kubeconfig) and not secret_key_exists(reference, kubeconfig)
    ]


def _secret_type_errors(references: Iterable[Mapping[str, str]], kubeconfig: Path | None) -> list[str]:
    return [
        f"wrong Secret type {reference['namespace']}/{reference['name']}: expected {reference['type']}"
        for reference in references
        if reference.get("type") and secret_exists(reference, kubeconfig) and not secret_type_matches(reference, kubeconfig)
    ]


def _dependency_errors(modules: Mapping[str, Any], profile: Mapping[str, Any], selected: list[str]) -> list[str]:
    try:
        ordered = dependency_order(modules, selected)
    except CatalogError as error:
        return [str(error)]
    settings = profile.get("modules", {})
    errors: list[str] = []
    for module_id in ordered:
        if module_id not in selected:
            errors.append(f"selected modules omit required dependency {module_id}")
        elif not isinstance(settings.get(module_id), Mapping) or settings[module_id].get("desired") != "enabled":
            errors.append(f"required dependency {module_id} is not enabled")
    return errors


def _manager_delivery_errors(delivery: Mapping[str, Any]) -> list[str]:
    manager = delivery.get("manager")
    ingress = delivery.get("ingress")
    auth = _merge_defaults(DEFAULT_AUTH, delivery.get("auth") if isinstance(delivery.get("auth"), Mapping) else {})
    if not isinstance(manager, Mapping):
        return ["delivery.manager must be an object"]
    if manager.get("namespace") != MANAGER_NAMESPACE:
        return [f"delivery.manager.namespace must be {MANAGER_NAMESPACE}"]
    errors: list[str] = []
    package = delivery.get("package")
    if not isinstance(package, Mapping):
        errors.append("delivery.package must be an object")
    else:
        reference = package.get("reference")
        if not isinstance(reference, str) or not reference.startswith("oci://") or not _immutable_image(reference):
            errors.append("delivery.package.reference must be an immutable OCI digest reference")
        if not isinstance(package.get("pullSecretName"), str) or not package["pullSecretName"]:
            errors.append("delivery.package.pullSecretName must be non-empty")
    image = manager.get("image")
    if not isinstance(image, str) or not _immutable_image(image):
        errors.append("delivery.manager.image must be an immutable digest reference")
    if not isinstance(ingress, Mapping) or not _valid_hostname(ingress.get("host")):
        errors.append("delivery.ingress.host must be a configured non-example hostname")
    proxy = auth["proxy"]
    if not isinstance(proxy, Mapping):
        return ["delivery.auth.proxy must be an object"]
    if proxy.get("enabled", True):
        if not _valid_endpoint(proxy.get("issuerURL")):
            errors.append("delivery.auth.proxy.issuerURL must be a configured HTTPS URL")
        if not _valid_endpoint(proxy.get("internalIssuerURL"), internal=True):
            errors.append("delivery.auth.proxy.internalIssuerURL must be HTTPS or an in-cluster HTTP service URL")
        for key in ("clientSecretName", "clientSecretKey", "cookieSecretName", "cookieSecretKey"):
            if not isinstance(proxy.get(key), str) or not proxy[key]:
                errors.append(f"delivery.auth.proxy.{key} must be non-empty")
    emergency = auth["emergency"]
    if not isinstance(emergency, Mapping):
        return ["delivery.auth.emergency must be an object"]
    if emergency.get("enabled", True):
        for key in ("existingSecret", "passwordKey"):
            if not isinstance(emergency.get(key), str) or not emergency[key]:
                errors.append(f"delivery.auth.emergency.{key} must be non-empty")
    bootstrap = auth["bootstrapUser"]
    if not isinstance(bootstrap, Mapping):
        return ["delivery.auth.bootstrapUser must be an object"]
    if bootstrap.get("enabled", False):
        for key in ("username", "firstName", "lastName", "email", "passwordSecretName", "passwordSecretKey"):
            if not isinstance(bootstrap.get(key), str) or not bootstrap[key]:
                errors.append(f"delivery.auth.bootstrapUser.{key} must be non-empty")
        realm = bootstrap.get("realmRef")
        if not isinstance(realm, Mapping) or not isinstance(realm.get("kind"), str) or not isinstance(realm.get("name"), str):
            errors.append("delivery.auth.bootstrapUser.realmRef must include kind and name")
        if not isinstance(bootstrap.get("emailVerified"), bool):
            errors.append("delivery.auth.bootstrapUser.emailVerified must be a boolean")
        groups = bootstrap.get("groups")
        if not isinstance(groups, list) or not groups or not all(isinstance(group, str) and group for group in groups):
            errors.append("delivery.auth.bootstrapUser.groups must be a list of non-empty strings")
        admin_group = manager.get("adminGroup", "cozystack-cluster-admin")
        if isinstance(groups, list) and isinstance(admin_group, str) and admin_group not in groups:
            errors.append("delivery.auth.bootstrapUser.groups must include manager.adminGroup")
    return errors


def _verification_errors(profile: Mapping[str, Any], delivery: Mapping[str, Any]) -> list[str]:
    verification = profile.get("verification", {})
    if not isinstance(verification, Mapping):
        return ["profile.verification must be an object"]
    ca_secret = verification.get("caSecret")
    if ca_secret is None:
        ingress = delivery.get("ingress")
        if isinstance(ingress, Mapping) and isinstance(ingress.get("tlsSecretName"), str) and ingress["tlsSecretName"]:
            return []
        return ["profile.verification.caSecret or delivery.ingress.tlsSecretName is required for login verification"]
    if not isinstance(ca_secret, Mapping):
        return ["profile.verification.caSecret must be an object"]
    errors = []
    for key in ("namespace", "name", "key"):
        value = ca_secret.get(key)
        if not isinstance(value, str) or not value or value.startswith("<required:"):
            errors.append(f"profile.verification.caSecret.{key} must be non-empty")
    return errors


def _merge_defaults(defaults: Mapping[str, Any], values: Mapping[str, Any]) -> dict[str, Any]:
    result = dict(defaults)
    for key, value in values.items():
        if isinstance(value, Mapping) and isinstance(result.get(key), Mapping):
            result[key] = _merge_defaults(result[key], value)
        else:
            result[key] = value
    return result


def _immutable_image(value: str) -> bool:
    _, marker, digest = value.partition("@sha256:")
    return bool(marker) and len(digest) == 64 and all(character in "0123456789abcdef" for character in digest)


def _valid_endpoint(value: Any, *, internal: bool = False) -> bool:
    if not isinstance(value, str) or value.startswith("<required:"):
        return False
    try:
        url = urlsplit(value)
        host = url.hostname or ""
    except ValueError:
        return False
    if not host or host.endswith(".invalid") or url.username or url.password:
        return False
    return url.scheme == "https" or (internal and url.scheme == "http" and (host.endswith(".svc") or ".svc." in host))


def _valid_hostname(value: Any) -> bool:
    return isinstance(value, str) and "." in value and ".invalid" not in value and not value.startswith("<required:")


def _lookup(value: Mapping[str, Any], path: str) -> Any:
    current: Any = value
    for part in path.split("."):
        if not isinstance(current, Mapping):
            return None
        current = current.get(part)
    return current
