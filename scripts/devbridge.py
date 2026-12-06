#!/usr/bin/env python3
"""Unified CLI entrypoint for DevBridge tools."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent

COMMANDS: dict[str, tuple[str, list[str]]] = {
    "install": ("install_to_repo.py", []),
    "check": ("install_to_repo.py", ["--check"]),
    "uninstall": ("install_to_repo.py", ["--uninstall"]),
    "onboard": ("onboard_repo.py", []),
    "doctor": ("doctor.py", []),
    "refresh-token": ("refresh_token.py", []),
    "apply-local": ("apply_local_patch.py", []),
    "env-pack": ("export_env_pack.py", []),
}


def build_command(subcmd: str, rest: list[str]) -> list[str]:
    if subcmd not in COMMANDS:
        raise ValueError(f"Unknown command: {subcmd}. Available: {', '.join(COMMANDS)}")
    script, extra = COMMANDS[subcmd]
    return [sys.executable, str(SCRIPTS_DIR / script), *extra, *rest]


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] in ("-h", "--help"):
        print("usage: devbridge.py <command> [args...]\n")
        print("commands:")
        for name, (script, extra) in COMMANDS.items():
            suffix = f" {' '.join(extra)}" if extra else ""
            print(f"  {name:14s} -> {script}{suffix}")
        return 0
    try:
        cmd = build_command(args[0], args[1:])
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return subprocess.run(cmd, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
