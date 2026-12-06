#!/usr/bin/env python3
"""Health-check CLI for DevBridge: verifies local install drift, required CLIs, GitHub Secrets, and recent runs."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

REQUIRED_SECRETS = (
    "GDRIVE_CLIENT_ID",
    "GDRIVE_CLIENT_SECRET",
    "GDRIVE_REFRESH_TOKEN",
    "GDRIVE_SNAPSHOT_FOLDER_ID",
    "DRIVE_BRIDGE_GITHUB_TOKEN",
)
REQUIRED_CLIS = ("git", "gh", "gdrive", "clasp")
INSTALLER_PATH = Path(__file__).resolve().parent / "install_to_repo.py"


def _run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, text=True, capture_output=True, check=False)


def parse_github_repo(remote_url: str) -> str | None:
    match = re.search(r"github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?$", remote_url.strip())
    return match.group(1) if match else None


def detect_github_repo(target_repo: Path) -> str | None:
    proc = _run(["git", "-C", str(target_repo), "remote", "get-url", "origin"])
    return parse_github_repo(proc.stdout) if proc.returncode == 0 else None


def check_clis() -> list[tuple[str, bool, str]]:
    results: list[tuple[str, bool, str]] = []
    for name in REQUIRED_CLIS:
        path = shutil.which(name)
        results.append((f"cli:{name}", path is not None, path or "not found in PATH"))
    return results


def check_local_install(target_repo: Path) -> tuple[str, bool, str]:
    proc = _run([sys.executable, str(INSTALLER_PATH), str(target_repo), "--check"])
    summary = "up-to-date" if proc.returncode == 0 else (proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else proc.stderr.strip())
    return ("install:check", proc.returncode == 0, summary)


def check_github_secrets(repo: str) -> tuple[str, bool, str]:
    proc = _run(["gh", "secret", "list", "--repo", repo, "--json", "name"])
    if proc.returncode != 0:
        return ("github:secrets", False, proc.stderr.strip() or f"gh exited {proc.returncode}")
    present = {item["name"] for item in json.loads(proc.stdout or "[]")}
    missing = [s for s in REQUIRED_SECRETS if s not in present]
    if missing:
        return ("github:secrets", False, f"missing: {', '.join(missing)}")
    return ("github:secrets", True, f"all {len(REQUIRED_SECRETS)} required secrets present")


def check_recent_runs(repo: str) -> tuple[str, bool, str]:
    proc = _run(["gh", "run", "list", "--repo", repo, "--limit", "5", "--json", "workflowName,status,conclusion"])
    if proc.returncode != 0:
        return ("github:runs", False, proc.stderr.strip() or f"gh exited {proc.returncode}")
    runs = json.loads(proc.stdout or "[]")
    if not runs:
        return ("github:runs", True, "no workflow runs yet")
    latest = [f"{r['workflowName']}={r.get('conclusion') or r.get('status')}" for r in runs[:3]]
    has_failure = any(r.get("conclusion") == "failure" for r in runs[:2])
    return ("github:runs", not has_failure, "; ".join(latest))


def run_doctor(target_repo: Path | None, github_repo: str | None) -> tuple[bool, list[tuple[str, bool, str]]]:
    checks = check_clis()
    if target_repo is not None:
        checks.append(check_local_install(target_repo))
    if github_repo:
        checks.append(check_github_secrets(github_repo))
        checks.append(check_recent_runs(github_repo))
    all_ok = all(ok for _, ok, _ in checks)
    return all_ok, checks


def main() -> int:
    parser = argparse.ArgumentParser(description="Run DevBridge health checks.")
    parser.add_argument("--path", type=Path, default=Path("."), help="Local Git repo path to check install drift (default: .)")
    parser.add_argument("--no-local", action="store_true", help="Skip local install drift check")
    parser.add_argument("--repo", help="GitHub repo (owner/name); auto-detected from git origin if omitted")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit results as JSON")
    args = parser.parse_args()

    target_repo = None if args.no_local else args.path
    github_repo = args.repo or (detect_github_repo(args.path) if target_repo is not None else None)
    all_ok, checks = run_doctor(target_repo, github_repo)
    if args.as_json:
        print(json.dumps({"ok": all_ok, "repo": github_repo, "checks": [{"name": n, "ok": ok, "detail": d} for n, ok, d in checks]}, indent=2))
    else:
        for name, ok, detail in checks:
            print(f"[{'OK' if ok else 'NG'}] {name:16s} {detail}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
