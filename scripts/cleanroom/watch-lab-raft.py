"""Read-only Raft monitor that stops only cleanroom VMs if the lab term jumps."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import os
import re
import subprocess
import time
from pathlib import Path


TEST_VMS = {"pve-r630": (9201, 9203), "pve-r640": (9202,)}
LAB_NODES = ("10.0.91.171", "10.0.91.172", "10.0.91.173")


def stamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def run(args: list[str], timeout: int = 30) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)


def read_term(talosconfig: Path) -> int:
    result = run(["talosctl", "etcd", "status", "--talosconfig", str(talosconfig),
                  "--endpoints", ",".join(LAB_NODES), "--nodes", ",".join(LAB_NODES)])
    if result.returncode:
        raise RuntimeError("Talos etcd status read failed")
    lines = result.stdout.splitlines()
    header = next((re.split(r"\s{2,}", line.strip()) for line in lines if "RAFT TERM" in line), None)
    if not header:
        raise RuntimeError("Raft term column missing from Talos status")
    index = header.index("RAFT TERM")
    rows = [re.split(r"\s{2,}", line.strip()) for line in lines
            if line.strip() and line.split()[0] in LAB_NODES]
    try:
        terms = [int(row[index]) for row in rows]
    except (IndexError, ValueError) as error:
        raise RuntimeError("Raft term missing for one or more lab members") from error
    if len(terms) != len(LAB_NODES):
        raise RuntimeError("Raft term missing for one or more lab members")
    if len(set(terms)) != 1:
        raise RuntimeError("Lab members reported different Raft terms")
    return terms[0]


def stop_test_vms() -> None:
    for host, vmids in TEST_VMS.items():
        for vmid in vmids:
            result = run(["ssh", "-o", "BatchMode=yes", host, f"qm shutdown {vmid} --timeout 60"], timeout=75)
            if result.returncode:
                run(["ssh", "-o", "BatchMode=yes", host, f"qm stop {vmid}"], timeout=30)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--talosconfig", required=True, type=Path)
    parser.add_argument("--start-term", required=True, type=int)
    parser.add_argument("--interval", type=int, default=420)
    parser.add_argument("--max-increase", type=int, default=3)
    parser.add_argument("--pid-file", type=Path, help="Optional file to record this watcher process ID")
    args = parser.parse_args()
    if args.pid_file:
        args.pid_file.write_text(f"{os.getpid()}\n")
        args.pid_file.chmod(0o600)
    failures = 0
    print(f"{stamp()} start term={args.start_term} interval={args.interval}s threshold=+{args.max_increase}", flush=True)
    while True:
        try:
            term = read_term(args.talosconfig)
            failures = 0
            delta = term - args.start_term
            print(f"{stamp()} lab term={term} delta={delta}", flush=True)
            if delta > args.max_increase:
                print(f"{stamp()} threshold exceeded; shutting down test VMs only", flush=True)
                stop_test_vms()
                print(f"{stamp()} cleanroom shutdown requested", flush=True)
                return
        except (RuntimeError, OSError, subprocess.TimeoutExpired):
            failures += 1
            print(f"{stamp()} lab read failed ({failures}/2); details suppressed", flush=True)
            if failures >= 2:
                print(f"{stamp()} repeated read failure; shutting down test VMs only", flush=True)
                stop_test_vms()
                return
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
