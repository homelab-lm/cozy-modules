"""Build a fresh three-node cleanroom from its protected core-base snapshots."""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
from pathlib import Path
import re
import subprocess
import time
from vm_control import restart_unreachable_test_vm, set_boot_order, set_disk_limits


VM_HOSTS = {"pve-r630": (9201, 9203), "pve-r640": (9202,)}
EXPECTED = {1: ("02:91:02:00:01:01", 220), 2: ("02:91:02:00:01:02", 320), 3: ("02:91:02:00:01:03", 220)}
NODES = ("10.0.91.151", "10.0.91.152", "10.0.91.153")


def run(args: list[str], *, timeout: int = 30, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if check and result.returncode:
        detail = result.stderr.strip().splitlines()[0] if result.stderr.strip() else "no diagnostic"
        if "-----BEGIN" in detail:
            detail = "diagnostic redacted"
        detail = re.sub(r"(?i)\b(password|token|secret|authorization|private[-_ ]?key)(?:=|:|\s+)\S+",
                        r"\1=[redacted]", detail)[:240]
        raise RuntimeError(f"{args[0]} failed (exit {result.returncode}): {detail}")
    return result


def json_stream(raw: str) -> list[dict]:
    decoder = json.JSONDecoder()
    result = []
    raw = raw.lstrip()
    while raw:
        value, index = decoder.raw_decode(raw)
        result.append(value)
        raw = raw[index:].lstrip()
    return result


def wait_for(check, seconds: int, description: str):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            value = check()
            if value:
                return value
        except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired):
            pass
        time.sleep(8)
    raise RuntimeError(f"Timed out waiting for {description}")


def check_snapshots() -> None:
    for host, vmids in VM_HOSTS.items():
        for vmid in vmids:
            config = run(["ssh", "-o", "BatchMode=yes", host, f"qm config {vmid}"]).stdout
            expected_name = {9201: "clean-cp01", 9202: "clean-cp02", 9203: "clean-cp03"}[vmid]
            if f"name: {expected_name}" not in config:
                raise RuntimeError(f"VM {vmid} identity check failed; no VM will be changed")
            snapshots = run(["ssh", "-o", "BatchMode=yes", host, f"qm listsnapshot {vmid}"]).stdout
            if "core-base" not in snapshots:
                raise RuntimeError(f"VM {vmid} has no core-base rollback snapshot; no VM will be changed")
            status = run(["ssh", "-o", "BatchMode=yes", host, f"qm status {vmid}"]).stdout
            if "status: stopped" not in status:
                raise RuntimeError(f"VM {vmid} must be stopped before cleanroom rebuild; no VM will be changed")


def start_stopped_vms() -> None:
    for host, vmids in VM_HOSTS.items():
        for vmid in vmids:
            run(["ssh", "-o", "BatchMode=yes", host, f"qm start {vmid}"])


def reset_test_nodes(talosconfig: Path) -> None:
    # Preserve boot assets while clearing Talos/etcd state and the cleanroom data disk.
    run(["talosctl", "reset", "--talosconfig", str(talosconfig), "--endpoints", ",".join(NODES),
         "--nodes", ",".join(NODES), "--graceful=false", "--reboot", "--wait=false",
         "--system-labels-to-wipe", "STATE,EPHEMERAL,ETCD", "--user-disks-to-wipe", "/dev/sdb"], timeout=120)


def wait_existing_talos(talosconfig: Path) -> None:
    def node_ready(node: str) -> bool:
        result = run(["talosctl", "version", "--talosconfig", str(talosconfig),
                      "--endpoints", node, "--nodes", node], check=False, timeout=30)
        return result.returncode == 0

    missing = []
    for index, node in enumerate(NODES, start=1):
        try:
            wait_for(lambda n=node: node_ready(n), 120, f"Talos API at {node}")
        except RuntimeError:
            missing.append((index, node))
    for index, node in missing:
        vmid = {1: 9201, 2: 9202, 3: 9203}[index]
        host = next(name for name, vmids in VM_HOSTS.items() if vmid in vmids)
        print(f"Talos API at {node} stayed unreachable; restarting only test VM {vmid}.", flush=True)
        restart_unreachable_test_vm(talosconfig, host, vmid, node)
        print(f"Test VM {vmid} restarted; waiting for its Talos API.", flush=True)
    wait_for(lambda: all(node_ready(node) for node in NODES), 600, "Talos API on all three base nodes")


def find_lease(index: int, private: Path, edge_host: str):
    mac, data_size = EXPECTED[index]
    rows = run(["ssh", edge_host, "/ip dhcp-server lease print without-paging"]).stdout
    for row in rows.splitlines():
        if mac.lower() not in row.lower():
            continue
        match = re.search(r"10\.0\.91\.\d+", row)
        if not match:
            continue
        ip = match.group()
        links = run(["talosctl", "get", "links", "--insecure", "-n", ip, "-o", "json"], check=False)
        if links.returncode or not any(item.get("spec", {}).get("hardwareAddr", "").lower() == mac
                                       for item in json_stream(links.stdout)):
            continue
        disks = run(["talosctl", "get", "disks", "--insecure", "-n", ip, "-o", "json"], check=False)
        if disks.returncode:
            continue
        sizes = {item["metadata"]["id"]: item["spec"]["size"] for item in json_stream(disks.stdout)}
        if sizes.get("sda") == 60 * 1024**3 and sizes.get("sdb") == data_size * 1024**3:
            return ip
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--secrets-dir", type=Path, default=os.environ.get("COZY_CLEANROOM_SECRETS_DIR"),
                        required=not bool(os.environ.get("COZY_CLEANROOM_SECRETS_DIR")),
                        help="External directory containing private talos/ and pki/ inputs")
    parser.add_argument("--edge-host", default="edge-internet", help="SSH alias used read-only to find VM DHCP leases")
    parser.add_argument("--execute", action="store_true", help="Permit changes to cleanroom VMs 9201-9203")
    parser.add_argument("--reset-existing", action="store_true", help="Reset Talos state and wipe only test data disks")
    args = parser.parse_args()
    private = Path(args.secrets_dir).expanduser().resolve()
    talos = private / "talos"
    kubeconfig = talos / "kubeconfig"
    talosconfig = talos / "talosconfig"
    if not args.execute:
        print("Dry-run: would verify core-base snapshots, reset Talos state, wipe test data disks, and rebuild the Cozystack base.")
        print("Add --execute --reset-existing to permit this operation.")
        return
    if not args.reset_existing:
        raise RuntimeError("Fresh base rebuild requires the explicit --reset-existing flag")
    required = [talosconfig, *(talos / f"node{i}.private.yaml" for i in (1, 2, 3))]
    if any(not path.is_file() for path in required):
        raise RuntimeError("External Talos inputs are incomplete")
    check_snapshots()
    for host, vmids in VM_HOSTS.items():
        for vmid in vmids:
            set_boot_order(host, vmid)
            set_disk_limits(host, vmid)
    start_stopped_vms()
    wait_existing_talos(talosconfig)
    reset_test_nodes(talosconfig)

    fresh_ips = {index: wait_for(lambda i=index: find_lease(i, private, args.edge_host), 600,
                                 f"fresh VM {index} identity and disks") for index in EXPECTED}
    for host, vmids in VM_HOSTS.items():
        for vmid in vmids:
            run(["ssh", "-o", "BatchMode=yes", host, f"qm set {vmid} --boot 'order=scsi0;ide2'"])
    for index in EXPECTED:
        ip = fresh_ips[index]
        run(["talosctl", "wipe", "disk", "sdb", "--insecure", "--nodes", ip, "--endpoints", ip], timeout=300)

    def install(index: int) -> None:
        print(f"VM {index}: fresh disk identity verified", flush=True)
        run(["talosctl", "apply-config", "--insecure", "-n", fresh_ips[index], "-f",
             str(talos / f"node{index}.private.yaml")], timeout=60)

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(install, EXPECTED))

    def installed(index: int) -> bool:
        ip = NODES[index - 1]
        result = run(["talosctl", "--talosconfig", str(talosconfig), "-n", ip, "-e", ip,
                      "get", "volumestatus", "-o", "json"], check=False)
        if result.returncode:
            return False
        phases = {item["metadata"]["id"]: item["spec"]["phase"] for item in json_stream(result.stdout)}
        return all(phases.get(name) == "ready" for name in ("STATE", "EPHEMERAL", "ETCD"))

    wait_for(lambda: all(installed(index) for index in EXPECTED), 600, "fresh Talos system volumes")
    run(["talosctl", "--talosconfig", str(talosconfig), "-n", NODES[0], "-e", NODES[0], "bootstrap"], timeout=60)
    kubectl = ["kubectl", "--kubeconfig", str(kubeconfig), "--request-timeout=15s"]

    def api_ready() -> bool:
        result = run(["talosctl", "--talosconfig", str(talosconfig), "-n", NODES[0], "-e", NODES[0],
                      "kubeconfig", str(kubeconfig), "--force"], check=False)
        return result.returncode == 0 and run([*kubectl, "get", "--raw=/readyz"], check=False).returncode == 0

    wait_for(api_ready, 600, "new Kubernetes API")
    run(["helm", "--kubeconfig", str(kubeconfig), "upgrade", "--install", "cozystack",
         "oci://ghcr.io/cozystack/cozystack/cozy-installer", "--version", "1.8.0", "--namespace", "cozy-system",
         "--create-namespace"], timeout=600)
    for host, vmids in VM_HOSTS.items():
        for vmid in vmids:
            boot = run(["ssh", "-o", "BatchMode=yes", host, f"qm config {vmid}"]).stdout
            if "boot: order=scsi0;ide2" not in boot:
                raise RuntimeError(f"VM {vmid} boot order verification failed")
    wait_for(lambda: bool(run([*kubectl, "get", "crd", "packages.cozystack.io", "--ignore-not-found", "-o", "name"], check=False).stdout.strip()),
             180, "Cozystack package CRD")
    run([*kubectl, "apply", "-f", str(Path(__file__).with_name("platform.json"))])
    namespace = run([*kubectl, "get", "ns", "cozy-modules-system", "--ignore-not-found", "-o", "name"], check=False)
    if not namespace.stdout.strip():
        run([*kubectl, "create", "namespace", "cozy-modules-system"])
    print("Fresh Talos and Cozystack base installed; next run prepare-base.py and prepare-secrets.py.", flush=True)


if __name__ == "__main__":
    main()
