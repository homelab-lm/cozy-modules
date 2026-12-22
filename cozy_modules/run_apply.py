"""Single-command manager installation and native recipe evidence."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import time

from .apply import ApplyError, apply_profile
from .catalog import load_profile, read_json
from .deployment import assert_cluster, install_manager
from .preflight import preflight


def _record(path: Path, result: dict) -> None:
    document = read_json(path)
    document.setdefault("installations", []).append(result)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(document, indent=2) + "\n")
    temporary.replace(path)


def run_apply(root: Path, profile_path: Path, kubeconfig: Path, *, execute: bool, cozypkg: str) -> dict:
    profile = load_profile(profile_path)
    assert_cluster(profile, kubeconfig)
    started = time.monotonic()
    result = {"date": datetime.now(timezone.utc).isoformat(), "profile": profile["id"],
              "clusterApiServer": profile["clusterApiServer"], "cozystackVersion": "1.8.0",
              "commit": subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip(),
              "mode": "execute" if execute else "server-dry-run", "success": False}
    try:
        result["preflight"] = preflight(root, profile_path, kubeconfig=kubeconfig)
        result["native"] = apply_profile(root, profile, kubeconfig=kubeconfig, execute=execute)
        if result["native"]["success"]:
            result["manager"] = install_manager(profile, kubeconfig, cozypkg, execute=execute)
            if execute:
                from .login import verify_login
                result["login"] = verify_login(profile, kubeconfig)
            result["success"] = not execute or result.get("login", {}).get("success") is True
    except (ApplyError, ValueError, RuntimeError) as exc:
        result["error"] = str(exc)
    finally:
        result["durationSeconds"] = round(time.monotonic() - started, 3)
        if execute:
            _record(root / "verification.json", result)
    return result
