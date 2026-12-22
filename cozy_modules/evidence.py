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
DERIVED_STALE_STATES = {"revision-mismatch", "version-mismatch"}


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


def evidence_for(
    root: Path, module_id: str, observed: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """Return historical entries annotated against compatible live metadata.

    ``checkedRevision`` represents an artifact revision observed at test time.
    ``evidenceCommit`` only records the repository commit that documented a
    test, so it is deliberately excluded from live compatibility checks.
    """
    return evaluate_evidence(load_evidence(root).get(module_id, []), observed)


def evaluate_evidence(entries: list[dict[str, Any]], observed: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Evaluate a previously loaded history without mutating the source."""
    return [_with_staleness(deepcopy(entry), observed) for entry in entries]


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
    for field in ("platformRelease", "evidenceCommit"):
        if field in entry and entry[field] is not None and not isinstance(entry[field], str):
            raise CatalogError(f"verification.json: {module_id}.{field} must be a string or null")
    if "components" in entry:
        if not isinstance(entry["components"], list) or not all(
            isinstance(component, dict)
            and isinstance(component.get("name"), str)
            and isinstance(component.get("version"), str)
            for component in entry["components"]
        ):
            raise CatalogError(f"verification.json: {module_id}.components must contain name/version objects")
    return deepcopy(entry)


def _with_staleness(entry: dict[str, Any], observed: dict[str, Any] | None) -> dict[str, Any]:
    if entry["staleness"] == "historical-only" or not isinstance(observed, dict):
        return entry
    revision = _observed_value(observed, "revision", "observedRevision")
    version = _observed_value(observed, "version", "observedVersion")
    checked_revision = entry["checkedRevision"]
    checked_version = entry["checkedVersion"]
    if checked_revision and revision:
        entry["staleness"] = "current" if checked_revision == revision else "revision-mismatch"
    elif checked_version and version:
        entry["staleness"] = "current" if checked_version == version else "version-mismatch"
    else:
        entry["staleness"] = "unknown-until-live-revision-match"
    return entry


def _observed_value(observed: dict[str, Any], *names: str) -> str | None:
    for name in names:
        value = observed.get(name)
        if isinstance(value, str) and value:
            return value
    return None
