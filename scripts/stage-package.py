#!/usr/bin/env python3
"""Stage the chart and exact catalog metadata for OCI validation."""

import argparse
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
MODULE_DIRS = ("core", "storage", "networking", "security", "observability", "serverless", "hardware", "gpu")


def stage(destination):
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
    catalog = destination / "catalog"
    for source in metadata:
        target = catalog / source.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    for directory in ("recipes", "profiles", "schemas"):
        source = ROOT / directory
        if source.is_dir():
            shutil.copytree(source, catalog / directory, dirs_exist_ok=True)
    if (ROOT / "verification.json").is_file():
        shutil.copy2(ROOT / "verification.json", catalog / "verification.json")
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    print(stage(parser.parse_args().destination))
