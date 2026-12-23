"""Roll back only cleanroom VMs 9201-9203 to a named base snapshot."""
from __future__ import annotations

import argparse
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
    parser.add_argument("--name", required=True, help="Snapshot created with snapshot-base.py")
    parser.add_argument("--execute", action="store_true", help="Permit rollback of VMs 9201-9203")
    args = parser.parse_args()
    if not args.execute:
        print(f"Dry-run: would stop and roll back only cleanroom VMs 9201-9203 to {args.name}.")
        print("Add --execute to permit the rollback.")
        return
    for host, vmids in VM_HOSTS.items():
        for vmid in vmids:
            config = run(["ssh", "-o", "BatchMode=yes", host, f"qm config {vmid}"])
            snapshots = run(["ssh", "-o", "BatchMode=yes", host, f"qm listsnapshot {vmid}"])
            if f"name: {EXPECTED_NAMES[vmid]}" not in config or args.name not in snapshots:
                raise RuntimeError(f"Identity or snapshot check failed for VM {vmid}; no rollback started")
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
                raise RuntimeError(f"VM {vmid} did not stop; rollback was not started")
    for host, vmids in VM_HOSTS.items():
        for vmid in vmids:
            run(["ssh", "-o", "BatchMode=yes", host, f"qm rollback {vmid} {args.name}"])
            print(f"Rolled cleanroom VM {vmid} back to {args.name}", flush=True)


if __name__ == "__main__":
    main()
