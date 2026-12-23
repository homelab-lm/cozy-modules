"""Command line interface for safe Cozy Modules planning."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .catalog import CatalogError, kubectl_status, load_profile, profile_plan, read_status_snapshot, status_report, validate_catalog
from .reconcile import plan_recipe_drift


def parser() -> argparse.ArgumentParser:
    command = argparse.ArgumentParser(description="Plan or explicitly apply Cozy Modules changes.")
    command.add_argument("--catalog", default=".", type=Path, help="Catalog root")
    subcommands = command.add_subparsers(dest="command", required=True)
    validate = subcommands.add_parser("validate", help="Validate module metadata and an optional profile")
    validate.add_argument("--catalog", type=Path, default=argparse.SUPPRESS, help="Catalog root")
    validate.add_argument("--profile", type=Path)
    plan = subcommands.add_parser("plan", help="Render a dependency-aware change proposal")
    plan.add_argument("--catalog", type=Path, default=argparse.SUPPRESS, help="Catalog root")
    plan.add_argument("--profile", type=Path, required=True)
    plan.add_argument("--operation", choices=("enable", "disable"), required=True)
    source = plan.add_mutually_exclusive_group()
    source.add_argument("--snapshot", type=Path, help="Compare against a recorded status snapshot")
    source.add_argument("--live", action="store_true", help="Read declared non-secret Kubernetes probes")
    plan.add_argument("--kubeconfig", type=Path, help="Optional kubeconfig for --live")
    status = subcommands.add_parser("status", help="Render status from a safe JSON snapshot")
    status.add_argument("--catalog", type=Path, default=argparse.SUPPRESS, help="Catalog root")
    source = status.add_mutually_exclusive_group(required=True)
    source.add_argument("--snapshot", type=Path)
    source.add_argument("--live", action="store_true", help="Read declared non-secret Kubernetes probes")
    status.add_argument("--kubeconfig", type=Path, help="Optional kubeconfig for --live")
    for name in ("preflight", "apply"):
        action = subcommands.add_parser(name, help="Validate prerequisites" if name == "preflight" else "Apply native recipes and install the manager")
        action.add_argument("--catalog", type=Path, default=argparse.SUPPRESS)
        action.add_argument("--profile", type=Path, required=True)
        action.add_argument("--kubeconfig", type=Path, required=True)
        if name == "apply":
            action.add_argument("--execute", action="store_true", help="Explicitly permit writes; default is server dry-run")
            action.add_argument("--max-parallel", type=int, default=4,
                                help="Modules that may wait for readiness at the same time; 1 applies them one by one")
            action.add_argument("--no-wait", action="store_true",
                                help="With --execute: leave the apply running on this machine and return at once")
    shutdown = subcommands.add_parser("disable", help="Disable reviewed modules; dry-run unless --execute is specified")
    shutdown.add_argument("--catalog", type=Path, default=argparse.SUPPRESS)
    shutdown.add_argument("--profile", type=Path, required=True)
    shutdown.add_argument("--kubeconfig", type=Path, required=True)
    shutdown.add_argument("--module", action="append", required=True, help="Module ID; repeat for a group shutdown")
    shutdown.add_argument("--execute", action="store_true", help="Explicitly permit writes")
    shutdown.add_argument("--allow-platform-dependents", action="store_true",
                          help="Proceed although live HelmReleases outside the selection depend on a removed release")
    return command


def main() -> int:
    arguments = parser().parse_args()
    try:
        modules = validate_catalog(arguments.catalog, getattr(arguments, "profile", None))
        if arguments.command == "validate":
            output = {"valid": True, "modules": sorted(modules)}
        elif arguments.command in {"preflight", "apply"}:
            from .deployment import assert_cluster
            from .preflight import preflight
            from .run_apply import run_apply
            if arguments.command == "preflight":
                assert_cluster(load_profile(arguments.profile), arguments.kubeconfig)
                output = preflight(arguments.catalog, arguments.profile, kubeconfig=arguments.kubeconfig)
            elif arguments.no_wait:
                if not arguments.execute:
                    raise ValueError("--no-wait requires --execute; a dry run has nothing to leave running")
                from .background import start_apply
                output = start_apply(arguments.catalog, arguments.profile, arguments.kubeconfig,
                                     max_parallel=arguments.max_parallel)
            else:
                output = run_apply(arguments.catalog, arguments.profile, arguments.kubeconfig, execute=arguments.execute,
                                   max_parallel=arguments.max_parallel)
        elif arguments.command == "disable":
            from .lifecycle import disable_modules
            output = disable_modules(arguments.catalog, load_profile(arguments.profile), arguments.kubeconfig,
                                     arguments.module, execute=arguments.execute,
                                     allow_platform_dependents=arguments.allow_platform_dependents)
        elif arguments.command == "plan":
            profile = load_profile(arguments.profile)
            observed = (
                read_status_snapshot(arguments.snapshot)
                if arguments.snapshot
                else kubectl_status(modules, arguments.kubeconfig)
                if arguments.live
                else None
            )
            output = profile_plan(
                modules,
                profile,
                arguments.operation,
                observed,
                live=arguments.live,
            )
            if arguments.live:
                output["configuration"] = {
                    item["id"]: plan_recipe_drift(arguments.catalog, item["id"], profile, arguments.kubeconfig)
                    for item in output["targets"]
                }
                output["safeToApply"] = output["safeToApply"] and all(
                    result["state"] == "in-sync"
                    for result in output["configuration"].values()
                )
            else:
                output["configuration"] = {
                    item["id"]: {
                        "state": "unknown",
                        "reason": "Configuration drift requires a live allowlisted read.",
                    }
                    for item in output["targets"]
                }
        else:
            snapshot = (
                read_status_snapshot(arguments.snapshot)
                if arguments.snapshot
                else kubectl_status(modules, arguments.kubeconfig)
            )
            output = {"live": bool(arguments.live), "modules": status_report(modules, snapshot)}
    except (CatalogError, RuntimeError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 2
    print(json.dumps(output, indent=2, sort_keys=True))
    return 0 if output.get("success", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
