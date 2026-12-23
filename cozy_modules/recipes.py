"""Render reviewed module recipes without applying infrastructure changes."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping


RECIPE_FILE = Path("recipes") / "v1alpha1.json"
RECIPE_VERSION = "v1alpha1"
OPERATION_KINDS = {
    "adopted-inventory",
    "external-runbook",
    "manifest-template",
    "monitoring-merge-patch",
    "package-enable",
    "platform-package-merge-patch",
    "tenant-addon-config",
    "tenant-create-if-requested",
    "tenant-merge-patch",
}


class RecipeError(ValueError):
    """A declarative recipe or its requested rendering is invalid."""


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text())
    except OSError as error:
        raise RecipeError(f"Cannot read {path}: {error}") from error
    except json.JSONDecodeError as error:
        raise RecipeError(f"Invalid JSON in {path}: {error.msg}") from error
    if not isinstance(value, dict):
        raise RecipeError(f"{path} must contain a JSON object")
    return value


def load_recipes(root: Path) -> dict[str, dict[str, Any]]:
    """Load the versioned recipe catalog without resolving environment values."""
    path = root / RECIPE_FILE
    document = _read_json(path)
    if document.get("schemaVersion") != RECIPE_VERSION:
        raise RecipeError(f"{path}: schemaVersion must be {RECIPE_VERSION}")
    recipes = document.get("recipes")
    if not isinstance(recipes, list):
        raise RecipeError(f"{path}: recipes must be an array")
    result: dict[str, dict[str, Any]] = {}
    for recipe in recipes:
        if not isinstance(recipe, dict) or not isinstance(recipe.get("id"), str):
            raise RecipeError(f"{path}: each recipe requires an id")
        if recipe["id"] in result:
            raise RecipeError(f"{path}: duplicate recipe ID {recipe['id']}")
        result[recipe["id"]] = recipe
    return result


def validate_recipes(
    root: Path,
    modules: Mapping[str, Any],
    profile: Mapping[str, Any] | None = None,
) -> list[str]:
    """Return deterministic catalog errors; environment gaps are render blockers."""
    try:
        recipes = load_recipes(root)
    except RecipeError as error:
        return [str(error)]
    errors: list[str] = []
    module_ids = set(modules)
    missing = sorted(module_ids.difference(recipes))
    extra = sorted(set(recipes).difference(module_ids))
    if missing:
        errors.append(f"recipes: missing module recipes: {', '.join(missing)}")
    if extra:
        errors.append(f"recipes: unknown module recipes: {', '.join(extra)}")
    for module_id, recipe in sorted(recipes.items()):
        prefix = f"recipes/{module_id}"
        if recipe.get("schemaVersion") != RECIPE_VERSION:
            errors.append(f"{prefix}: schemaVersion must be {RECIPE_VERSION}")
        if not isinstance(recipe.get("version"), str) or not recipe["version"]:
            errors.append(f"{prefix}: version must be a non-empty string")
        if recipe.get("lifecycle") not in {"native", "adopted", "external", "manual"}:
            errors.append(f"{prefix}: lifecycle must be native, adopted, external, or manual")
        if not isinstance(recipe.get("configuration"), dict):
            errors.append(f"{prefix}: configuration must be an object")
        operations = recipe.get("operations")
        if not isinstance(operations, list) or not operations:
            errors.append(f"{prefix}: operations must be a non-empty array")
            continue
        for index, operation in enumerate(operations):
            if not isinstance(operation, dict) or operation.get("kind") not in OPERATION_KINDS:
                errors.append(f"{prefix}: operations[{index}] has an unsupported kind")
        if profile is not None:
            configured = profile.get("configuration", {})
            if not isinstance(configured, dict):
                errors.append("profile: configuration must be an object")
                continue
            errors.extend(_validate_profile_configuration(recipe, configured.get(module_id), module_id))
    if profile is not None:
        configured = profile.get("configuration", {})
        if isinstance(configured, dict):
            unknown = sorted(set(configured).difference(recipes))
            if unknown:
                errors.append(f"profile: unknown configuration modules: {', '.join(unknown)}")
            errors.extend(_gpu_ownership_conflicts(profile, configured))
    return errors


def render_recipe(root: Path, module_id: str, profile: Mapping[str, Any]) -> dict[str, Any]:
    """Render one recipe and explain blockers; this function never mutates a cluster."""
    recipes = load_recipes(root)
    try:
        recipe = recipes[module_id]
    except KeyError as error:
        raise RecipeError(f"Unknown recipe {module_id}") from error
    modules = profile.get("modules", {})
    settings = modules.get(module_id, {}) if isinstance(modules, dict) else {}
    desired = settings.get("desired") if isinstance(settings, dict) else None
    configuration = profile.get("configuration", {})
    config = configuration.get(module_id, {}) if isinstance(configuration, dict) else {}
    blockers = _validate_profile_configuration(recipe, config, module_id)
    blockers.extend(_configuration_blockers(recipe, config, desired))
    if isinstance(configuration, dict):
        blockers.extend(_gpu_ownership_conflicts(profile, configuration))
    state = _render_state(recipe, desired, blockers)
    operations = []
    if desired == "enabled" and not blockers:
        for operation in recipe["operations"]:
            if (
                module_id == "opentelemetry"
                and config.get("childTenant") is None
                and operation.get("kind") in {"tenant-create-if-requested", "tenant-merge-patch"}
            ):
                continue
            operations.append(_resolve_operation(operation, config))
    return {
        "schemaVersion": RECIPE_VERSION,
        "id": module_id,
        "version": recipe["version"],
        "profile": profile.get("id"),
        "desired": desired,
        "state": state,
        "operations": operations,
        "blockers": blockers,
        "verification": recipe.get("verification", []),
    }


def _render_state(recipe: Mapping[str, Any], desired: Any, blockers: list[str]) -> str:
    if desired == "disabled":
        return "disabled"
    if blockers:
        return "blocked"
    lifecycle = recipe["lifecycle"]
    if lifecycle == "adopted":
        return "adopted"
    if lifecycle in {"external", "manual"}:
        return "manual"
    return "ready"


def _configuration_blockers(
    recipe: Mapping[str, Any], config: Any, desired: Any) -> list[str]:
    if desired != "enabled":
        return []
    if not isinstance(config, dict):
        return ["profile configuration must be an object"]
    blockers: list[str] = []
    for path in recipe.get("requiredConfiguration", []):
        value = _lookup(config, path)
        if value is None or (isinstance(value, str) and value.startswith("<required:")):
            blockers.append(f"set configuration.{recipe['id']}.{path}")
    if recipe.get("id") == "opentelemetry" and isinstance(config.get("childTenant"), dict):
        child = config["childTenant"]
        for field in ("namespace", "name"):
            value = child.get(field)
            if value is None or (isinstance(value, str) and value.startswith("<required:")):
                blockers.append(f"set configuration.opentelemetry.childTenant.{field}")
    exclusive = recipe.get("exclusiveConfiguration")
    if isinstance(exclusive, dict):
        path = exclusive.get("path")
        values = exclusive.get("values")
        if isinstance(path, str) and isinstance(values, list) and _lookup(config, path) not in values:
            blockers.append(
                f"configuration.{recipe['id']}.{path} must be one of {', '.join(values)}"
            )
    return blockers


def _lookup(value: Mapping[str, Any], path: str) -> Any:
    current: Any = value
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            return None
        current = current[part]
    return current


def _resolve_operation(operation: Mapping[str, Any], config: Mapping[str, Any]) -> dict[str, Any]:
    """Replace declarative *From values and convert a template into an operation."""
    resolved = _resolve_value(operation, config)
    if "mergePatchTemplate" in resolved:
        resolved["mergePatch"] = resolved.pop("mergePatchTemplate")
    if "manifestTemplate" in resolved:
        resolved["manifest"] = resolved.pop("manifestTemplate")
    return resolved


def _resolve_value(value: Any, config: Mapping[str, Any]) -> Any:
    if isinstance(value, list):
        return [_resolve_value(item, config) for item in value]
    if not isinstance(value, dict):
        return value
    result: dict[str, Any] = {}
    for key, item in value.items():
        if key.endswith("From"):
            result[key[:-4]] = _lookup(config, item) if isinstance(item, str) else None
        else:
            result[key] = _resolve_value(item, config)
    return result


def _validate_profile_configuration(recipe: Mapping[str, Any], config: Any, module_id: str) -> list[str]:
    if not isinstance(config, dict):
        return [f"profile: configuration.{module_id} must be an object"]
    schema = recipe["configuration"]
    errors: list[str] = []
    errors.extend(_unknown_fields(config, schema, f"profile: configuration.{module_id}"))
    errors.extend(_wrong_types(config, schema, f"profile: configuration.{module_id}"))
    if module_id == "opentelemetry" and config.get("childTenant") is not None:
        child = config["childTenant"]
        if isinstance(child, dict):
            for field in ("namespace", "name"):
                if field not in child:
                    errors.append(
                        f"profile: configuration.opentelemetry.childTenant.{field} is required when childTenant is configured"
                    )
                elif not isinstance(child[field], str) or not child[field]:
                    errors.append(
                        f"profile: configuration.opentelemetry.childTenant.{field} must be a non-empty string"
                    )
    return errors


def _unknown_fields(value: Mapping[str, Any], schema: Mapping[str, Any], prefix: str) -> list[str]:
    errors: list[str] = []
    for key, item in value.items():
        if key not in schema:
            errors.append(f"{prefix}.{key} is not declared by the recipe")
        elif isinstance(item, dict) and isinstance(schema[key], dict):
            errors.extend(_unknown_fields(item, schema[key], f"{prefix}.{key}"))
    return errors


def _wrong_types(value: Mapping[str, Any], schema: Mapping[str, Any], prefix: str) -> list[str]:
    errors: list[str] = []
    for key, descriptor in schema.items():
        if key not in value or value[key] is None:
            continue
        item = value[key]
        path = f"{prefix}.{key}"
        if isinstance(descriptor, dict):
            if not isinstance(item, dict):
                errors.append(f"{path} must be an object")
            else:
                errors.extend(_wrong_types(item, descriptor, path))
        elif descriptor == "integer" and (not isinstance(item, int) or isinstance(item, bool)):
            errors.append(f"{path} must be an integer")
        elif descriptor == "number" and (not isinstance(item, (int, float)) or isinstance(item, bool)):
            errors.append(f"{path} must be a number")
        elif descriptor == "boolean" and not isinstance(item, bool):
            errors.append(f"{path} must be a boolean")
        elif isinstance(descriptor, str) and descriptor.startswith("array"):
            if not isinstance(item, list):
                errors.append(f"{path} must be an array")
            elif not all(isinstance(entry, str) and entry for entry in item):
                errors.append(f"{path} must contain non-empty strings")
        elif isinstance(descriptor, str) and not descriptor.startswith(("integer", "number", "array", "boolean")) and not isinstance(item, str):
            errors.append(f"{path} must be a string")
    return errors


def _gpu_ownership_conflicts(profile: Mapping[str, Any], configuration: Mapping[str, Any]) -> list[str]:
    """Reject only conflicting ownership modes pointed at the same host."""
    selected: dict[str, list[str]] = {}
    paths = {
        "cozystack-baremetal": ("gpuHostInventoryRef", "ownershipMode"),
        "ubuntu": ("hostInventoryRef", "mode"),
        "proxmox": ("hostInventoryRef", "mode"),
    }
    modules = profile.get("modules", {})
    for module_id, (host_path, mode_path) in paths.items():
        settings = modules.get(module_id, {}) if isinstance(modules, dict) else {}
        config = configuration.get(module_id, {})
        host = _lookup(config, host_path) if isinstance(config, dict) else None
        mode = _lookup(config, mode_path) if isinstance(config, dict) else None
        if (
            isinstance(settings, dict)
            and settings.get("desired") == "enabled"
            and isinstance(host, str)
            and not host.startswith("<required:")
            and isinstance(mode, str)
            and not mode.startswith("<required:")
        ):
            selected.setdefault(host, []).append(f"{module_id}={mode}")
    errors = [
        f"profile: conflicting local GPU ownership for {host}: {', '.join(modes)}"
        for host, modes in sorted(selected.items())
        if len(modes) > 1
    ]
    hami_settings = modules.get("hami", {}) if isinstance(modules, dict) else {}
    hami = configuration.get("hami", {})
    nvidia = configuration.get("nvidia-gpu-operator", {})
    hami_variant = _lookup(hami, "gpuOperatorVariant") if isinstance(hami, dict) else None
    nvidia_variant = _lookup(nvidia, "variant") if isinstance(nvidia, dict) else None
    if (
        isinstance(hami_settings, dict)
        and hami_settings.get("desired") == "enabled"
        and hami_variant == "default"
        and isinstance(nvidia_variant, str)
        and not nvidia_variant.startswith("<required:")
        and nvidia_variant != "default"
    ):
        errors.append("profile: HAMi requires nvidia-gpu-operator variant default")
    return errors
