#!/usr/bin/env python3
"""Install or update DevBridge workflows and Drive API helper into any target Git repository."""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

DEVBRIDGE_ROOT = Path(__file__).resolve().parent.parent

FILES_TO_INSTALL: list[tuple[Path, Path]] = [
    (DEVBRIDGE_ROOT / "templates" / "workflows" / "sync-drive-snapshot.yml", Path(".github/workflows/sync-drive-snapshot.yml")),
    (DEVBRIDGE_ROOT / "templates" / "workflows" / "apply-drive-patch.yml", Path(".github/workflows/apply-drive-patch.yml")),
    (DEVBRIDGE_ROOT / "scripts" / "drive_api.py", Path("tools/drive-bridge/drive_api.py")),
]


def install_to_repo(target_repo: Path, *, dry_run: bool = False) -> list[Path]:
    target_repo = target_repo.resolve()
    if not (target_repo / ".git").exists():
        raise ValueError(f"Not a Git repository: {target_repo}")

    installed: list[Path] = []
    for src, rel_dst in FILES_TO_INSTALL:
        dst = target_repo / rel_dst
        if not dry_run:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        installed.append(dst)
        print(f"{'[dry-run] ' if dry_run else ''}installed {rel_dst}")
    return installed


def main() -> int:
    parser = argparse.ArgumentParser(description="Install DevBridge files into a target Git repository.")
    parser.add_argument("target_repo", type=Path, help="Path to target Git repository")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be installed without writing")
    args = parser.parse_args()

    try:
        install_to_repo(args.target_repo, dry_run=args.dry_run)
    except Exception as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
