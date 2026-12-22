"""Read versioned historical verification evidence without live cluster access."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any

from cozy_modules.catalog import CatalogError, read_json


REQUIRED_FIELDS = {
    "date",
    "environment",
    "result",
    "summary",
    "scope",
    "sources",
    "checkedVersion",
    "checkedRevision",
    "limitations",
    "staleness",
}
STALE_STATES = {"current", "unknown-until-live-revision-match", "historical-only"}


def load_evidence(root: Path) -> dict[str, list[dict[str, Any]]]:
    """Load historical entries keyed by module ID from ``verification.json``.

    The file intentionally records executed checks, not current Kubernetes state.
    Callers must keep this result separate from live resource observations.
    """
    document = read_json(root / "verification.json")
    modules = document.get("modules")
    if not isinstance(modules, dict):
        raise CatalogError("verification.json requires a modules object")
    normalized: dict[str, list[dict[str, Any]]] = {}
    for module_id, entries in modules.items():
        if not isinstance(module_id, str) or not isinstance(entries, list) or not entries:
            raise CatalogError("verification.json module evidence must be a non-empty array")
        normalized[module_id] = [_normalize_entry(module_id, entry) for entry in entries]
    return normalized


def evidence_for(root: Path, module_id: str) -> list[dict[str, Any]]:
    """Return a copy of a module's historical entries, or an empty list."""
    return deepcopy(load_evidence(root).get(module_id, []))


def _normalize_entry(module_id: str, entry: Any) -> dict[str, Any]:
    if not isinstance(entry, dict):
        raise CatalogError(f"verification.json: {module_id} evidence entry must be an object")
    missing = REQUIRED_FIELDS.difference(entry)
    if missing:
        raise CatalogError(
            f"verification.json: {module_id} evidence missing fields: {', '.join(sorted(missing))}"
        )
    for field in REQUIRED_FIELDS.difference({"sources", "checkedVersion", "checkedRevision"}):
        if not isinstance(entry[field], str) or not entry[field].strip():
            raise CatalogError(f"verification.json: {module_id}.{field} must be a non-empty string")
    if not isinstance(entry["sources"], list) or not entry["sources"] or not all(
        isinstance(source, str) and source.strip() for source in entry["sources"]
    ):
        raise CatalogError(f"verification.json: {module_id}.sources must be a non-empty string array")
    for field in ("checkedVersion", "checkedRevision"):
        if entry[field] is not None and not isinstance(entry[field], str):
            raise CatalogError(f"verification.json: {module_id}.{field} must be a string or null")
    if entry["staleness"] not in STALE_STATES:
        raise CatalogError(f"verification.json: {module_id}.staleness is not supported")
    if "kind" in entry and entry["kind"] not in {"runtime", "planning"}:
        raise CatalogError(f"verification.json: {module_id}.kind must be runtime or planning")
    return deepcopy(entry)
