"""Validate selected module inputs and referenced Secret metadata before apply."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from .catalog import CatalogError, load_catalog, load_profile
from .recipes import load_recipes, render_recipe


class PreflightError(ValueError):
    """A requested apply lacks a required value or Secret."""


def preflight(
    catalog_root: Path,
    profile_path: Path,
    delivery_profile_path: Path | None = None,
    *,
    kubeconfig: Path | None = None,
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
    errors: list[str] = []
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
    if errors:
        raise PreflightError("\n".join(sorted(set(errors))))
    return {
        "ready": True,
        "profile": profile.get("id"),
        "deliveryProfile": str(delivery_profile_path) if delivery_profile_path else "embedded",
        "selectedModules": selected,
        "secretReferences": references,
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
    result = subprocess.run(command, capture_output=True, text=True, check=False)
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
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    return result.returncode == 0 and result.stdout.strip() == "present"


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
        return "cozy-modules-system"
    namespace = manager.get("namespace", "cozy-modules-system")
    return namespace if isinstance(namespace, str) and namespace else "cozy-modules-system"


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
    unique = {(item["namespace"], item["name"]): item for item in references}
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
        {"namespace": namespace, "name": item["name"]}
        for item in image_secrets
        if isinstance(item, Mapping) and isinstance(item.get("name"), str) and item["name"]
    ]
    proxy = auth.get("proxy", {}) if isinstance(auth, Mapping) else {}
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
    emergency = auth.get("emergency", {}) if isinstance(auth, Mapping) else {}
    if isinstance(emergency, Mapping) and emergency.get("enabled", True):
        name = emergency.get("existingSecret")
        if isinstance(name, str) and name:
            result.append({"namespace": namespace, "name": name, "key": emergency.get("passwordKey", "password")})
    ingress = delivery.get("ingress", {})
    if isinstance(ingress, Mapping):
        name = ingress.get("tlsSecretName")
        if isinstance(name, str) and name:
            result.append({"namespace": namespace, "name": name})
    return result


def _missing_secret_keys(references: Iterable[Mapping[str, str]], kubeconfig: Path | None) -> list[str]:
    return [
        f"missing Secret key {reference['namespace']}/{reference['name']}:{reference['key']}"
        for reference in references
        if reference.get("key") and secret_exists(reference, kubeconfig) and not secret_key_exists(reference, kubeconfig)
    ]


def _lookup(value: Mapping[str, Any], path: str) -> Any:
    current: Any = value
    for part in path.split("."):
        if not isinstance(current, Mapping):
            return None
        current = current.get(part)
    return current
