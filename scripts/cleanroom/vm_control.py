"""Bounded shutdown helper for cleanroom VMs only."""
from __future__ import annotations

from pathlib import Path
import re
import subprocess
import time

VM_HOSTS = {"pve-r630": (9201, 9203), "pve-r640": (9202,)}
VM_NODES = {9201: "10.0.91.151", 9202: "10.0.91.152", 9203: "10.0.91.153"}
BOOT_ORDER = "scsi0;ide2"
# Below the 4000 IOPS / 300 MB/s of the lab VMs that share the same NVMe pools.
DISK_LIMITS = "iops_rd=1500,iops_wr=1500,mbps_rd=100,mbps_wr=100"


def run(args: list[str], timeout: int = 30, check: bool = True) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        # A VM that is already off never answers talosctl; that must not abort a stop or rollback.
        if check:
            raise RuntimeError(f"{args[0]} timed out after {timeout} seconds; command output omitted") from None
        return subprocess.CompletedProcess(args, 124, "", "")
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


def set_boot_order(host: str, vmid: int) -> None:
    run(["ssh", "-o", "BatchMode=yes", host, f"qm set {vmid} --boot order='{BOOT_ORDER}'"], timeout=30)
    pending = run(["ssh", "-o", "BatchMode=yes", host, f"qm pending {vmid}"], timeout=30).stdout
    if any(line.lstrip().startswith(("new ", "delete ")) for line in pending.splitlines()):
        raise RuntimeError(f"VM {vmid} still has pending Proxmox configuration")


def set_disk_limits(host: str, vmid: int) -> None:
    """Throttle every cleanroom disk; a snapshot rollback restores the VM configuration without the limits."""
    config = run(["ssh", "-o", "BatchMode=yes", host, f"qm config {vmid}"], timeout=30).stdout
    for line in config.splitlines():
        device, _, spec = line.partition(": ")
        if not re.fullmatch(r"scsi\d+", device) or "media=cdrom" in spec or "iops_wr=" in spec:
            continue
        if not re.fullmatch(r"[A-Za-z0-9:,=._/-]+", spec):
            raise RuntimeError(f"VM {vmid} {device} has an unexpected disk specification")
        run(["ssh", "-o", "BatchMode=yes", host, f"qm set {vmid} --{device} '{spec},{DISK_LIMITS}'"], timeout=30)
