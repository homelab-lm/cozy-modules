"""Recovery and cleanup paths that never create a paid rental."""

from datetime import datetime, timezone
from typing import Protocol

from .ledger import BudgetLedger, Lease


class Inventory(Protocol):
    def list_resources(self) -> list[dict]: ...
    def destroy(self, resource_id: str) -> None: ...


def recover_submitted(ledger: BudgetLedger, provider: str, inventory: Inventory, execute: bool) -> list[str]:
    resources = inventory.list_resources()
    actions: list[str] = []
    for lease in (item for item in ledger.leases(("submitted",)) if item.provider == provider):
        matches = [item for item in resources if _matches(lease, item)]
        if len(matches) == 1:
            if execute:
                ledger.bind(lease.key, str(matches[0]["id"]))
                actions.append(f"bound:{lease.key}")
            else:
                actions.append(f"would-bind:{lease.key}")
        elif len(matches) > 1:
            if execute:
                ledger.error(lease.key, "multiple exact ownership labels")
            actions.append(f"error:{lease.key}")
        else:
            actions.append(f"awaiting:{lease.key}")
    return actions


def cleanup(ledger: BudgetLedger, provider: str, inventory: Inventory, execute: bool) -> list[str]:
    resources = inventory.list_resources()
    now = datetime.now(timezone.utc).isoformat()
    actions: list[str] = []
    for lease in (item for item in ledger.leases(("reserved", "submitted", "active", "cleanup-pending")) if item.provider == provider and item.deadline <= now):
        matches = [item for item in resources if _matches(lease, item)]
        same_id = [item for item in resources if lease.resource_id is not None and str(item.get("id")) == lease.resource_id]
        if same_id and not matches:
            if execute:
                ledger.error(lease.key, "resource ID exists with different ownership label")
            actions.append(f"error:{lease.key}")
        elif not matches:
            if lease.resource_id is None:
                actions.append(f"awaiting:{lease.key}")
            elif execute:
                ledger.close(lease.key)
                actions.append(f"closed-absent:{lease.key}")
            else:
                actions.append(f"would-close-absent:{lease.key}")
        elif len(matches) != 1:
            if execute:
                ledger.error(lease.key, "cleanup ownership mismatch")
            actions.append(f"error:{lease.key}")
        elif lease.resource_id is None:
            actions.append(f"awaiting-bind:{lease.key}")
        elif execute:
            try:
                inventory.destroy(lease.resource_id)
                remaining = [item for item in inventory.list_resources() if str(item.get("id")) == lease.resource_id]
                if remaining:
                    ledger.cleanup_pending(lease.key, "provider still lists the resource after destroy")
                    actions.append(f"retry:{lease.key}")
                    continue
            except Exception:
                ledger.cleanup_pending(lease.key, "Provider cleanup could not be confirmed.")
                actions.append(f"retry:{lease.key}")
            else:
                ledger.close(lease.key)
                actions.append(f"destroyed:{lease.key}")
        else:
            actions.append(f"would-destroy:{lease.key}")
    return actions


def _matches(lease: Lease, resource: dict) -> bool:
    label = resource.get("label") if lease.provider == "vast" else resource.get("name")
    return label == lease.label and (lease.resource_id is None or str(resource.get("id")) == lease.resource_id)
