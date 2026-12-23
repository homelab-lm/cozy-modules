"""Single-command manager installation and native recipe evidence."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import time

from .apply import DEFAULT_MAX_PARALLEL, MANAGER_DEPENDENCIES, ApplyError, apply_profile
from .catalog import load_profile, read_json
from .deployment import assert_cluster, install_manager
from .preflight import preflight


def _record(path: Path, result: dict) -> None:
    document = read_json(path)
    document.setdefault("installations", []).append(result)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(document, indent=2) + "\n")
    temporary.replace(path)


def run_apply(root: Path, profile_path: Path, kubeconfig: Path, *, execute: bool,
              max_parallel: int = DEFAULT_MAX_PARALLEL) -> dict:
    started = time.monotonic()
    result = {"date": datetime.now(timezone.utc).isoformat(), "cozystackVersion": "1.8.0",
              "mode": "execute" if execute else "server-dry-run", "success": False}
    try:
        profile = load_profile(profile_path)
        result.update(profile=profile["id"], clusterApiServer=profile.get("clusterApiServer"))
        result["commit"] = subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()
        assert_cluster(profile, kubeconfig)
        result["preflight"] = preflight(root, profile_path, kubeconfig=kubeconfig)
        result["native"] = apply_profile(root, profile, kubeconfig=kubeconfig, execute=execute, max_parallel=max_parallel)
        native = result["native"]
        manager_dependencies_ready = MANAGER_DEPENDENCIES.issubset(native.get("readyModules", []))
        if (not execute and native["success"]) or (execute and manager_dependencies_ready):
            result["manager"] = install_manager(profile, kubeconfig, execute=execute)
            if execute:
                from .login import verify_login
                result["login"] = verify_login(profile, kubeconfig)
            result["success"] = native["success"] and (not execute or result.get("login", {}).get("success") is True)
        elif execute:
            result["manager"] = {"state": "blocked", "reason": "Required native ingress or Keycloak readiness was not reached"}
    except (ApplyError, ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
        result["error"] = str(exc)
    finally:
        result["durationSeconds"] = round(time.monotonic() - started, 3)
        if wrapper_started := os.environ.get("COZY_MODULES_START_EPOCH"):
            result["commandDurationSeconds"] = round(time.time() - float(wrapper_started), 3)
        if execute:
            _record(root / "verification.json", result)
    return result
