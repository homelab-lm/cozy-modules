"""Leave an apply running on this machine after the command returns."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
from typing import Any, Callable

from .apply import ApplyError, start_order
from .catalog import dependency_order, load_catalog, load_profile
from .deployment import assert_cluster
from .preflight import preflight


def runs_directory() -> Path:
    return Path(os.environ.get("COZY_MODULES_RUNS_DIR") or Path(tempfile.gettempdir()) / "cozy-modules-runs")


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _private_file(path: Path):
    return os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w")


def start_apply(root: Path, profile_path: Path, kubeconfig: Path, *, max_parallel: int,
                runs: Path | None = None, spawn: Callable[..., Any] = subprocess.Popen,
                alive: Callable[[int], bool] = _alive) -> dict[str, Any]:
    """Check the request now, then leave the complete apply running in a detached process.

    The detached process is the ordinary apply: it waits for every module, applies
    dependents in order, installs the manager, verifies login, and records the
    result in verification.json. It runs on this machine, so it stops if this
    machine does; running apply again resumes from what the cluster already has.
    """
    profile = load_profile(profile_path)
    assert_cluster(profile, kubeconfig)
    report = preflight(root, profile_path, kubeconfig=kubeconfig)
    modules = load_catalog(root)
    enabled = [module_id for module_id, settings in profile["modules"].items()
               if isinstance(settings, dict) and settings.get("desired") == "enabled"]
    ordered = dependency_order(modules, enabled)
    waits = {module_id: [dependency for dependency in modules[module_id].dependencies if dependency in ordered]
             for module_id in ordered}
    first = [module_id for module_id in start_order(modules, ordered) if not waits[module_id]]

    directory = runs if runs is not None else runs_directory()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    cluster = hashlib.sha256(str(profile.get("clusterApiServer")).encode()).hexdigest()[:12]
    lock = directory / f"{cluster}.json"
    try:
        previous = json.loads(lock.read_text())
    except (OSError, ValueError):
        previous = {}
    if isinstance(previous.get("pid"), int) and alive(previous["pid"]):
        raise ApplyError(f"An apply started at {previous.get('startedAt')} is still running for this cluster "
                         f"(pid {previous['pid']}); follow it in {previous.get('logFile')}")

    started = datetime.now(timezone.utc)
    name = f"{started.strftime('%Y%m%dT%H%M%SZ')}-{re.sub(r'[^A-Za-z0-9._-]', '-', profile['id'])}"
    result_file, log_file = directory / f"{name}.json", directory / f"{name}.log"
    command = [sys.executable, "-m", "cozy_modules", "apply", "--catalog", str(root.resolve()),
               "--profile", str(profile_path.resolve()), "--kubeconfig", str(kubeconfig.resolve()),
               "--execute", "--max-parallel", str(max_parallel)]
    script = " ".join(shlex.quote(part) for part in command)
    environment = dict(os.environ)
    runtime = environment.pop("COZY_MODULES_RUNTIME", None)
    if runtime:
        # scripts/apply built this throwaway environment and leaves its removal to the detached run.
        script += "; status=$?; rm -rf -- " + shlex.quote(runtime) + "; exit $status"
    with _private_file(result_file) as output, _private_file(log_file) as log:
        process = spawn(["/bin/sh", "-c", script], cwd=str(root.resolve()), env=environment,
                        stdin=subprocess.DEVNULL, stdout=output, stderr=log, start_new_session=True)
    record = {"pid": process.pid, "startedAt": started.isoformat(), "profile": profile["id"],
              "resultFile": str(result_file), "logFile": str(log_file)}
    with _private_file(lock) as handle:
        handle.write(json.dumps(record, indent=2) + "\n")
    return dict(record, mode="no-wait", success=True, state="started",
                clusterApiServer=profile.get("clusterApiServer"), maxParallel=max_parallel,
                selectedModules=report.get("selectedModules", sorted(enabled)),
                startsFirst=first,
                waitsForDependencies={module_id: needed for module_id, needed in waits.items() if needed},
                manager="installed after ingress and keycloak are ready",
                note="The apply keeps running on this machine. If it stops, run apply again: modules already installed are skipped.")
