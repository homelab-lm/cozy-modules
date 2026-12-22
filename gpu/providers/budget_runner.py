"""Scheduled, report-first lease runner. It never creates paid resources."""

from __future__ import annotations

import argparse
import json
import os

from .controller import cleanup, recover_submitted
from .ledger import BudgetLedger
from .lifecycle import JsonTransport, RUNPOD_ORIGIN, RunPodAdapter, VAST_ORIGIN, VastAdapter


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    reconcile = sub.add_parser("reconcile")
    reconcile.add_argument("--database", required=True)
    reconcile.add_argument("--campaign", required=True)
    reconcile.add_argument("--mode", choices=("dry-run", "execute"), default="dry-run")
    reconcile.add_argument("--provider", choices=("vast", "runpod"), required=True)
    args = parser.parse_args(argv)
    ledger = BudgetLedger.open_existing(args.database, args.campaign)
    token = os.environ.get("COZY_VAST_TOKEN" if args.provider == "vast" else "COZY_RUNPOD_TOKEN")
    if not token:
        raise SystemExit("Provider token environment variable is required.")
    adapter = VastAdapter(JsonTransport(VAST_ORIGIN, token)) if args.provider == "vast" else RunPodAdapter(JsonTransport(RUNPOD_ORIGIN, token))
    inventory = _inventory(args.provider, adapter)
    actions = recover_submitted(ledger, args.provider, inventory, args.mode == "execute")
    cleanup_actions = cleanup(ledger, args.provider, inventory, args.mode == "execute")
    alerts = [action for action in actions if action.startswith("error:")]
    alerts.extend(action for action in cleanup_actions if action.startswith(("error:", "retry:", "awaiting:", "awaiting-bind:")))
    print(json.dumps({"mode": args.mode, "provider": args.provider, "actions": actions + cleanup_actions, "alerts": alerts}, sort_keys=True))
    return 1 if alerts and args.mode == "execute" else 0


def _inventory(provider, adapter):
    class Inventory:
        def list_resources(self):
            return adapter.list_instances() if provider == "vast" else adapter.list_pods()

        def destroy(self, resource_id):
            return adapter.destroy(int(resource_id) if provider == "vast" else resource_id)

    return Inventory()


if __name__ == "__main__":
    raise SystemExit(main())
