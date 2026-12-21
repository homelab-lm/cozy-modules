#!/usr/bin/env python3
"""Stage the published chart with the exact repository module definitions and UI."""

import argparse
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
MODULE_DIRS = ("core", "storage", "networking", "security", "observability", "serverless", "hardware", "gpu")


def stage(destination):
    destination = destination.resolve()
    if destination.exists():
        raise SystemExit("Destination must not exist")
    for required in ("cozy_modules/catalog.py", "ui/server.py", "ui/index.html"):
        if not (ROOT / required).is_file():
            raise SystemExit(f"Missing manager source: {required}")
    metadata = [source for folder in MODULE_DIRS for source in sorted((ROOT / folder).rglob("module.json"))]
    if not metadata:
        raise SystemExit("Module inventory is empty")
    shutil.copytree(ROOT / "packages", destination / "packages")
    bundle = destination / "packages" / "manager" / "bundle"
    for folder in ("cozy_modules", "ui"):
        for source in (ROOT / folder).iterdir():
            if source.is_file() and source.suffix in {".py", ".html"}:
                target = bundle / folder / source.name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
    for source in metadata:
        target = bundle / source.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    if (ROOT / "verification.json").is_file():
        shutil.copy2(ROOT / "verification.json", bundle / "verification.json")
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    print(stage(parser.parse_args().destination))
