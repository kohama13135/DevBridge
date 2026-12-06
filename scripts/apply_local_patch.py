#!/usr/bin/env python3
"""Local fallback: apply a .patch file onto a new drive-patch/* branch in any Git repo."""

from __future__ import annotations

import argparse
import datetime
import re
import subprocess
import sys
from pathlib import Path


def _run(cmd: list[str], *, cwd: Path, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, text=True, check=check)


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply a Drive .patch locally on a new branch.")
    parser.add_argument("patch", type=Path, help="Path to .patch file")
    parser.add_argument("--repo", type=Path, default=Path("."), help="Target Git repository path (default: current dir)")
    parser.add_argument("--base", default="main", help="Base ref (default: main)")
    args = parser.parse_args()

    patch = args.patch.resolve()
    repo = args.repo.resolve()
    if not patch.is_file():
        print(f"error: patch not found: {patch}", file=sys.stderr)
        return 1

    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
    slug = re.sub(r"[^a-z0-9]+", "-", patch.stem.lower()).strip("-")[:40] or "patch"
    branch = f"drive-patch/{ts}-{slug}"

    _run(["git", "checkout", "-b", branch, args.base], cwd=repo)

    head_text = patch.read_text(encoding="utf-8", errors="replace")[:512]
    if re.search(r"^From [0-9a-f]{40} ", head_text, re.MULTILINE):
        res = _run(["git", "am", "--3way", str(patch)], cwd=repo, check=False)
        if res.returncode != 0:
            print("Conflict during git am. Resolve conflicts, then run `git am --continue` (or `git am --abort`).")
            return res.returncode
    else:
        res = _run(["git", "apply", "--3way", "--index", str(patch)], cwd=repo, check=False)
        if res.returncode != 0:
            print("Conflict during git apply. Resolve conflicts, stage changes, and commit.")
            return res.returncode
        _run(["git", "commit", "-m", f"chore(drive-bridge): apply {patch.name}"], cwd=repo)

    print(f"Applied {patch.name} on branch {branch} in {repo}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
