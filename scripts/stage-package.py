#!/usr/bin/env python3
"""Stage the chart and exact catalog metadata for OCI validation."""

import argparse
import json
from pathlib import Path
import re
import shutil


ROOT = Path(__file__).resolve().parents[1]
MODULE_DIRS = ("core", "storage", "networking", "security", "observability", "serverless", "hardware", "gpu")


def stage(destination, manager_image_digest=None):
    destination = destination.resolve()
    if destination.exists():
        raise SystemExit("Destination must not exist")
    for required in ("cozy_modules/catalog.py", "ui/server.py", "packages/manager/Chart.yaml"):
        if not (ROOT / required).is_file():
            raise SystemExit(f"Missing manager source: {required}")
    metadata = [source for folder in MODULE_DIRS for source in sorted((ROOT / folder).rglob("module.json"))]
    if not metadata:
        raise SystemExit("Module inventory is empty")
    shutil.copytree(ROOT / "packages", destination / "packages")
    if manager_image_digest is not None:
        if not re.fullmatch(r"sha256:[a-f0-9]{64}", manager_image_digest):
            raise SystemExit("Manager image digest must be sha256 followed by 64 lowercase hex characters")
        values = destination / "packages/manager/values.yaml"
        content, count = re.subn(
            r"(?m)^(  image: )ghcr\.io/homelab-lm/cozy-modules-manager@sha256:[a-f0-9]{64}$",
            rf"\g<1>ghcr.io/homelab-lm/cozy-modules-manager@{manager_image_digest}",
            values.read_text(),
            count=1,
        )
        if count != 1:
            raise SystemExit("Expected one digest-pinned manager.image value")
        values.write_text(content)
    catalog = destination / "catalog"
    for source in metadata:
        target = catalog / source.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    for directory in ("recipes", "profiles", "schemas"):
        source = ROOT / directory
        if source.is_dir():
            shutil.copytree(source, catalog / directory, dirs_exist_ok=True)
    if manager_image_digest is not None:
        for profile_path in sorted((catalog / "profiles/acceptance").glob("*.json")):
            profile = json.loads(profile_path.read_text())
            image = profile.get("delivery", {}).get("manager", {}).get("image")
            if image:
                profile["delivery"]["manager"]["image"] = (
                    f"ghcr.io/homelab-lm/cozy-modules-manager@{manager_image_digest}"
                )
                profile_path.write_text(json.dumps(profile, indent=2) + "\n")
    if (ROOT / "verification.json").is_file():
        shutil.copy2(ROOT / "verification.json", catalog / "verification.json")
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--manager-image-digest", help="Pin the release image digest in the staged chart")
    args = parser.parse_args()
    print(stage(args.destination, args.manager_image_digest))
