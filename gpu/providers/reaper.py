"""Bounded external GPU lease reaper. Dry-run is the default."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import argparse
import json
from pathlib import Path
from typing import Any, Callable

from .lifecycle import (
    JsonTransport,
    ProviderError,
    RUNPOD_ORIGIN,
    RunPodAdapter,
    VAST_ORIGIN,
    VastAdapter,
    read_secret,
)


@dataclass(frozen=True)
class Lease:
    provider: str
    resource_id: int | str
    label: str
    deadline: datetime


def load_leases(path: Path) -> list[Lease]:
    leases: list[Lease] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
            deadline = datetime.fromisoformat(item["deadline"].replace("Z", "+00:00"))
            lease = Lease(item["provider"], item["resource_id"], item["label"], deadline)
        except (KeyError, TypeError, ValueError) as error:
            raise ProviderError(f"Invalid lease entry at line {number}.") from error
        if lease.provider not in {"vast", "runpod"} or not lease.label.startswith("cozy-modules-"):
            raise ProviderError(f"Unsafe lease entry at line {number}.")
        if lease.deadline.tzinfo is None:
            raise ProviderError(f"Lease deadline needs a timezone at line {number}.")
        leases.append(lease)
    return leases


def due(leases: list[Lease], now: datetime) -> list[Lease]:
    return [lease for lease in leases if lease.deadline <= now]


def match_resource(lease: Lease, resource: dict[str, Any]) -> bool:
    label = resource.get("label") if lease.provider == "vast" else resource.get("name")
    return resource.get("id") == lease.resource_id and label == lease.label


def execute_due(
    leases: list[Lease],
    now: datetime,
    lookup: Callable[[Lease], dict[str, Any] | None],
    destroy: Callable[[Lease], None],
    execute: bool,
) -> list[dict[str, str]]:
    results: list[dict[str, str]] = []
    for lease in due(leases, now):
        resource = lookup(lease)
        if resource is None:
            results.append({"provider": lease.provider, "id": str(lease.resource_id), "status": "absent"})
        elif not match_resource(lease, resource):
            results.append({"provider": lease.provider, "id": str(lease.resource_id), "status": "label-mismatch"})
        elif execute:
            destroy(lease)
            results.append({"provider": lease.provider, "id": str(lease.resource_id), "status": "destroyed"})
        else:
            results.append({"provider": lease.provider, "id": str(lease.resource_id), "status": "would-destroy"})
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--journal", type=Path, required=True)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--vast-credential")
    parser.add_argument("--runpod-credential")
    args = parser.parse_args(argv)
    leases = load_leases(args.journal)
    now = datetime.now(timezone.utc)
    adapters: dict[str, Any] = {}
    if args.execute:
        if any(lease.provider == "vast" for lease in leases):
            if not args.vast_credential:
                raise ProviderError("Vast credential is required for execution.")
            adapters["vast"] = VastAdapter(JsonTransport(VAST_ORIGIN, read_secret(args.vast_credential)))
        if any(lease.provider == "runpod" for lease in leases):
            if not args.runpod_credential:
                raise ProviderError("RunPod credential is required for execution.")
            adapters["runpod"] = RunPodAdapter(JsonTransport(RUNPOD_ORIGIN, read_secret(args.runpod_credential)))

    inventories: dict[str, list[dict[str, Any]]] = {}
    if args.execute:
        inventories = {
            provider: adapter.list_instances() if provider == "vast" else adapter.list_pods()
            for provider, adapter in adapters.items()
        }

    def lookup(lease: Lease) -> dict[str, Any] | None:
        if not args.execute:
            return {"id": lease.resource_id, "label": lease.label, "name": lease.label}
        return next((item for item in inventories[lease.provider] if item.get("id") == lease.resource_id), None)

    def destroy(lease: Lease) -> None:
        adapter = adapters[lease.provider]
        adapter.destroy(lease.resource_id)

    print(json.dumps(execute_due(leases, now, lookup, destroy, args.execute), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
