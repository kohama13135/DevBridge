#!/usr/bin/env python3
"""Onboard a GitHub repository to DevBridge: ensure Drive folders, build REPO_MAP_JSON, and optionally set secrets."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys

SUBFOLDERS = ("snapshot", "outbox", "processed", "failed")


def _run_cmd(cmd: list[str]) -> str:
    if cmd and cmd[0] == "gdrive":
        cmd = [shutil.which("gdrive") or "gdrive", *cmd[1:]]
    proc = subprocess.run(cmd, text=True, capture_output=True, check=True)
    return proc.stdout


def parse_folders_from_ls(output: str) -> dict[str, str]:
    folders: dict[str, str] = {}
    for line in output.splitlines():
        parts = re.split(r"\s{2,}", line.strip())
        if len(parts) >= 2 and parts[0] not in ("ID", "-" * len(parts[0])):
            folders[parts[1]] = parts[0]
    return folders


def parse_created_folder_id(output: str) -> str:
    match = re.search(r"ID:\s*([A-Za-z0-9_-]+)", output)
    if not match:
        raise ValueError(f"Could not parse folder ID from output: {output!r}")
    return match.group(1)


def _ensure_folder(parent_id: str, name: str, existing: dict[str, str], *, dry_run: bool = False) -> str:
    if dry_run:
        print(f"[dry-run] ensure Drive folder '{name}' under {parent_id}")
        return f"<folder-id:{name}>"
    if name in existing:
        return existing[name]
    out = _run_cmd(["gdrive", "mutate", "mkdir", "--parent", parent_id, name])
    return parse_created_folder_id(out)


def ensure_repo_folders(root_folder_id: str, drive_name: str, *, dry_run: bool = False) -> dict[str, str]:
    root_existing = {} if dry_run else parse_folders_from_ls(_run_cmd(["gdrive", "readonly", "ls", root_folder_id]))
    repo_folder_id = _ensure_folder(root_folder_id, drive_name, root_existing, dry_run=dry_run)
    sub_existing = {} if dry_run else parse_folders_from_ls(_run_cmd(["gdrive", "readonly", "ls", repo_folder_id]))
    ids = {"repo": repo_folder_id}
    for sub in SUBFOLDERS:
        ids[sub] = _ensure_folder(repo_folder_id, sub, sub_existing, dry_run=dry_run)
    return ids


def build_repo_map(existing_json: str | None, drive_name: str, github_repo: str) -> dict[str, str]:
    data = json.loads(existing_json) if existing_json else {}
    if not isinstance(data, dict):
        raise TypeError("REPO_MAP_JSON must be a JSON object")
    data[drive_name] = github_repo
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description="Onboard a GitHub repo to DevBridge.")
    parser.add_argument("--repo", required=True, help="GitHub repo in owner/name format")
    parser.add_argument("--root-folder-id", required=True, help="Google Drive DevBridge root folder ID")
    parser.add_argument("--drive-name", help="Folder name under DevBridge/ (default: repo name)")
    parser.add_argument("--repo-map", help="Existing REPO_MAP_JSON string to merge into")
    parser.add_argument("--apply-snapshot-secret", action="store_true", help="Run gh secret set GDRIVE_SNAPSHOT_FOLDER_ID")
    parser.add_argument("--dry-run", action="store_true", help="Preview actions without creating Drive folders or secrets")
    args = parser.parse_args()

    if not re.fullmatch(r"[^/\s]+/[^/\s]+", args.repo):
        print("error: --repo must be in owner/name format", file=sys.stderr)
        return 1

    drive_name = args.drive_name or args.repo.split("/", 1)[1]
    try:
        folder_ids = ensure_repo_folders(args.root_folder_id, drive_name, dry_run=args.dry_run)
        repo_map = build_repo_map(args.repo_map, drive_name, args.repo)
        if args.apply_snapshot_secret and not args.dry_run:
            subprocess.run(
                ["gh", "secret", "set", "GDRIVE_SNAPSHOT_FOLDER_ID", "--repo", args.repo, "--body", folder_ids["snapshot"]],
                check=True,
            )
    except (OSError, ValueError, TypeError, subprocess.CalledProcessError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(json.dumps({"drive_name": drive_name, "github_repo": args.repo, "folders": folder_ids, "repo_map": repo_map}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
