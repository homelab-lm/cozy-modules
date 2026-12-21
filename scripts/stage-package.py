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
    shutil.copytree(ROOT / "packages", destination / "packages")
    bundle = destination / "packages" / "manager" / "bundle"
    for folder in ("cozy_modules", "ui"):
        for source in (ROOT / folder).iterdir():
            if source.is_file() and source.suffix in {".py", ".html"}:
                target = bundle / folder / source.name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
    for folder in MODULE_DIRS:
        for source in sorted((ROOT / folder).rglob("module.json")):
            target = bundle / source.relative_to(ROOT)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    print(stage(parser.parse_args().destination))
