#!/usr/bin/env python3
"""Install, check, update, or uninstall DevBridge workflows and Drive API helper in a Git repository."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path

DEVBRIDGE_VERSION = "0.3.0"
DEVBRIDGE_ROOT = Path(__file__).resolve().parent.parent
META_REL_PATH = Path("tools/drive-bridge/devbridge.json")

FILES_TO_INSTALL: list[tuple[Path, Path]] = [
    (DEVBRIDGE_ROOT / "templates" / "workflows" / "sync-drive-snapshot.yml", Path(".github/workflows/sync-drive-snapshot.yml")),
    (DEVBRIDGE_ROOT / "templates" / "workflows" / "apply-drive-patch.yml", Path(".github/workflows/apply-drive-patch.yml")),
    (DEVBRIDGE_ROOT / "scripts" / "drive_api.py", Path("tools/drive-bridge/drive_api.py")),
]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _validate_repo(target_repo: Path) -> Path:
    resolved = target_repo.resolve()
    if not (resolved / ".git").exists():
        raise ValueError(f"Not a Git repository: {resolved}")
    return resolved


def install_to_repo(target_repo: Path, *, dry_run: bool = False) -> list[Path]:
    repo = _validate_repo(target_repo)
    installed: list[Path] = []
    hashes: dict[str, str] = {}

    for src, rel_dst in FILES_TO_INSTALL:
        dst = repo / rel_dst
        hashes[rel_dst.as_posix()] = _sha256(src)
        if not dry_run:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        installed.append(dst)
        print(f"{'[dry-run] ' if dry_run else ''}installed {rel_dst}")

    meta_dst = repo / META_REL_PATH
    if not dry_run:
        meta = {
            "version": DEVBRIDGE_VERSION,
            "installed_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "files": hashes,
        }
        meta_dst.parent.mkdir(parents=True, exist_ok=True)
        meta_dst.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8", newline="\n")
    installed.append(meta_dst)
    print(f"{'[dry-run] ' if dry_run else ''}wrote {META_REL_PATH} (v{DEVBRIDGE_VERSION})")
    return installed


def check_repo(target_repo: Path) -> tuple[bool, dict[str, str]]:
    repo = _validate_repo(target_repo)
    statuses: dict[str, str] = {}
    all_ok = True

    meta_path = repo / META_REL_PATH
    installed_ver = None
    if meta_path.is_file():
        try:
            installed_ver = json.loads(meta_path.read_text(encoding="utf-8")).get("version")
        except (OSError, ValueError):
            installed_ver = "invalid"

    for src, rel_dst in FILES_TO_INSTALL:
        dst = repo / rel_dst
        if not dst.is_file():
            status = "missing"
            all_ok = False
        elif _sha256(dst) == _sha256(src):
            status = "up-to-date"
        else:
            status = "outdated"
            all_ok = False
        statuses[rel_dst.as_posix()] = status
        print(f"{status:10s} {rel_dst}")

    ver_status = f"v{installed_ver}" if installed_ver else "missing"
    if installed_ver != DEVBRIDGE_VERSION:
        all_ok = False
    print(f"metadata   {META_REL_PATH} ({ver_status}; current v{DEVBRIDGE_VERSION})")
    return all_ok, statuses


def uninstall_from_repo(target_repo: Path, *, dry_run: bool = False) -> list[Path]:
    repo = _validate_repo(target_repo)
    removed: list[Path] = []
    targets = [rel for _, rel in FILES_TO_INSTALL] + [META_REL_PATH]

    for rel_dst in targets:
        dst = repo / rel_dst
        if dst.is_file():
            if not dry_run:
                dst.unlink()
            removed.append(dst)
            print(f"{'[dry-run] ' if dry_run else ''}removed {rel_dst}")

    helper_dir = repo / "tools" / "drive-bridge"
    if not dry_run and helper_dir.is_dir() and not any(helper_dir.iterdir()):
        helper_dir.rmdir()
    return removed


def main() -> int:
    parser = argparse.ArgumentParser(description="Install, check, or uninstall DevBridge in a target Git repository.")
    parser.add_argument("target_repo", type=Path, help="Path to target Git repository")
    parser.add_argument("--dry-run", action="store_true", help="Show planned actions without modifying files")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Check whether installed files match current DevBridge")
    mode.add_argument("--uninstall", action="store_true", help="Remove installed DevBridge files from target repo")
    args = parser.parse_args()

    try:
        if args.check:
            ok, _ = check_repo(args.target_repo)
            return 0 if ok else 2
        if args.uninstall:
            uninstall_from_repo(args.target_repo, dry_run=args.dry_run)
            return 0
        install_to_repo(args.target_repo, dry_run=args.dry_run)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
