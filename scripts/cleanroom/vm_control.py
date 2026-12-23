"""Bounded shutdown helper for cleanroom VMs only."""
from __future__ import annotations

from pathlib import Path
import subprocess
import time

VM_HOSTS = {"pve-r630": (9201, 9203), "pve-r640": (9202,)}
VM_NODES = {9201: "10.0.91.151", 9202: "10.0.91.152", 9203: "10.0.91.153"}


def run(args: list[str], timeout: int = 30, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if check and result.returncode:
        raise RuntimeError(f"{args[0]} failed (exit {result.returncode}); command output omitted")
    return result


def stop_test_vms(talosconfig: Path) -> None:
    for host, vmids in VM_HOSTS.items():
        for vmid in vmids:
            node = VM_NODES[vmid]
            run(["talosctl", "shutdown", "--force", "--wait=false", "--talosconfig", str(talosconfig),
                 "--nodes", node, "--endpoints", node], timeout=20, check=False)
    for attempt in range(13):
        running = []
        for host, vmids in VM_HOSTS.items():
            for vmid in vmids:
                status = run(["ssh", "-o", "BatchMode=yes", host, f"qm status {vmid}"], timeout=20).stdout
                if "status: running" in status:
                    running.append((host, vmid))
        if not running:
            return
        if attempt < 12:
            time.sleep(10)
    for host, vmid in running:
        run(["ssh", "-o", "BatchMode=yes", host, f"qm stop {vmid}"], timeout=30)
    still_running = []
    for host, vmid in running:
        status = run(["ssh", "-o", "BatchMode=yes", host, f"qm status {vmid}"], timeout=20).stdout
        if "status: running" in status:
            still_running.append(str(vmid))
    if still_running:
        raise RuntimeError("Unable to stop cleanroom test VMs: " + ", ".join(still_running))


def restart_unreachable_test_vm(talosconfig: Path, host: str, vmid: int, node: str) -> None:
    run(["talosctl", "shutdown", "--force", "--wait=false", "--talosconfig", str(talosconfig),
         "--nodes", node, "--endpoints", node], timeout=20, check=False)
    stopped = False
    for attempt in range(13):
        status = run(["ssh", "-o", "BatchMode=yes", host, f"qm status {vmid}"], timeout=20).stdout
        if "status: stopped" in status:
            stopped = True
            break
        if attempt < 12:
            time.sleep(10)
    if not stopped:
        run(["ssh", "-o", "BatchMode=yes", host, f"qm stop {vmid}"], timeout=30)
    run(["ssh", "-o", "BatchMode=yes", host, f"qm start {vmid}"], timeout=30)
