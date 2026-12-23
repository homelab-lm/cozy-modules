"""Power off, snapshot, and restart only the three cleanroom VMs."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import time

VM_HOSTS = {"pve-r630": (9201, 9203), "pve-r640": (9202,)}
EXPECTED_NAMES = {9201: "clean-cp01", 9202: "clean-cp02", 9203: "clean-cp03"}


def run(args: list[str], timeout: int = 60, check: bool = True) -> str:
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if check and result.returncode:
        raise RuntimeError(f"{args[0]} failed (exit {result.returncode}); command output omitted")
    return result.stdout


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True, help="New snapshot name; use a unique name for each base build")
    parser.add_argument("--execute", action="store_true", help="Permit shutdown, snapshots, and restart of VMs 9201-9203")
    parser.add_argument("--leave-stopped", action="store_true", help="Keep the test VMs stopped after snapshots")
    args = parser.parse_args()
    if not args.execute:
        print(f"Dry-run: would verify identity, power off VMs 9201-9203, snapshot them as {args.name}, then restart them.")
        print("Add --execute to permit changes to the cleanroom VMs.")
        return

    for host, vmids in VM_HOSTS.items():
        for vmid in vmids:
            config = run(["ssh", "-o", "BatchMode=yes", host, f"qm config {vmid}"])
            if f"name: {EXPECTED_NAMES[vmid]}" not in config:
                raise RuntimeError(f"VM {vmid} identity mismatch; no VM was shut down")
            snapshots = run(["ssh", "-o", "BatchMode=yes", host, f"qm listsnapshot {vmid}"])
            if args.name in snapshots:
                raise RuntimeError(f"Snapshot {args.name} already exists for VM {vmid}")

    for host, vmids in VM_HOSTS.items():
        for vmid in vmids:
            status = run(["ssh", "-o", "BatchMode=yes", host, f"qm status {vmid}"])
            if "status: running" in status:
                run(["ssh", "-o", "BatchMode=yes", host, f"qm shutdown {vmid} --timeout 180"], timeout=210)
            deadline = time.monotonic() + 210
            while time.monotonic() < deadline:
                if "status: stopped" in run(["ssh", "-o", "BatchMode=yes", host, f"qm status {vmid}"]):
                    break
                time.sleep(5)
            else:
                raise RuntimeError(f"VM {vmid} did not stop; snapshots were not started")
    for host, vmids in VM_HOSTS.items():
        for vmid in vmids:
            run(["ssh", "-o", "BatchMode=yes", host,
                 f"qm snapshot {vmid} {args.name} --description 'Cozystack base before Cozy Modules acceptance'"])
            print(f"Created snapshot {args.name} for cleanroom VM {vmid}", flush=True)
    if not args.leave_stopped:
        for host, vmids in VM_HOSTS.items():
            for vmid in vmids:
                run(["ssh", "-o", "BatchMode=yes", host, f"qm start {vmid}"])
        print("Restarted only VMs 9201-9203", flush=True)


if __name__ == "__main__":
    main()
