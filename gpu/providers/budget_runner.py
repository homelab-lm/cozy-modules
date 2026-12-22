"""Scheduled, report-first lease runner. It never creates paid resources."""

from __future__ import annotations

import argparse
import json

from .ledger import BudgetLedger


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    reconcile = sub.add_parser("reconcile")
    reconcile.add_argument("--database", required=True)
    reconcile.add_argument("--campaign", required=True)
    reconcile.add_argument("--mode", choices=("dry-run", "execute"), default="dry-run")
    args = parser.parse_args(argv)
    ledger = BudgetLedger.open_existing(args.database, args.campaign)
    report = [{"key": lease.key, "provider": lease.provider, "state": lease.state, "resource_id": lease.resource_id} for lease in ledger.leases(("reserved", "submitted", "active", "cleanup-pending"))]
    if args.mode == "execute":
        raise SystemExit("execute mode requires a provider-specific controller image; this generic runner is report-only")
    print(json.dumps({"mode": args.mode, "leases": report}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
