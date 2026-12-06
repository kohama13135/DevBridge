#!/usr/bin/env python3
"""Export a sanitized Antigravity Environment Pack (rules, agents, skills, CLI inventory) for sharing with other AIs."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"), "<redacted-github-token>"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"), "<redacted-github-pat>"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b"), "<redacted-google-api-key>"),
    (re.compile(r"\bGOCSPX-[0-9A-Za-z_-]{16,}\b"), "<redacted-google-secret>"),
    (re.compile(r"\b1//[0-9A-Za-z_-]{20,}\b"), "<redacted-refresh-token>"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"), "<redacted-api-key>"),
    (re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9._~+/=-]{20,}"), r"\1<redacted-bearer>"),
    (re.compile(r"\b[A-Za-z0-9._%+-]+@(?!example\.com\b)[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "<redacted-email>"),
)

CORE_PREAMBLE = """# Antigravity Environment Pack (Core)

Attach this file together with a project's `repo-bundle.md` so another AI (Gemini App, Google AI Studio, etc.)
can reproduce the Antigravity working style, rules, subagent contracts, and CLI tool preferences.

- Follow the global and conditional rules below.
- When suggesting shell commands, prefer the installed token-efficient CLIs and `~/.local/bin` helpers listed at the end.
- All local user paths and secrets have been sanitized.
"""

SKILLS_PREAMBLE = """# Antigravity Environment Pack (Skills & Workflows)

Optional companion bundle to `antigravity-env-core.md`. Attach when tasks involve specific skills or multi-agent workflows.
"""

LINUX_PREAMBLE = """# Antigravity Environment Pack (Linux Cloud)

Lightweight pack for ephemeral Linux `x86_64` cloud VMs (**Cloud Antigravity** Ubuntu 24.04, **Gemini Task** Debian 12, **Google AI Studio Build**).
Windows-only rules and `.exe` lists are excluded to save tokens. Ignore any Windows/PowerShell-specific notes in global rules.

## Cloud Quick Start (Google Drive 1-Stop, No GitHub Auth Needed)
```bash
# 1. Unpack Drive snapshot/latest-main.zip + install offline CLI bundle from Drive _tools/
bash cloud-bootstrap.sh init latest-main.zip /tmp/work --bundle core-linux-x86_64.tar.gz
export PATH="$HOME/.local/bin:$PATH"

# 2. Edit files in /tmp/work, then pack a validated .patch for Drive outbox/
bash cloud-bootstrap.sh pack /tmp/work fix.patch
```
(If no local `*-linux-x86_64.tar.gz` bundle is attached, `--tools core` falls back to GitHub automatically.)
"""

WINDOWS_ONLY_RULE_PREFIXES = ("windows-", "ps-")

PROMPTS_MD = """# DevBridge Ready-to-Paste Prompts

## 1. Gemini Gem (Chat + Docs Export -> GitHub PR)
Attach `_env/antigravity-env-core.md` and `_env/workspace-index.md` as Gem knowledge, then set:
> You are my development partner synced with GitHub via Google Drive (`DevBridge/`).
> Follow all rules and CLI preferences in `antigravity-env-core.md`.
> When proposing code changes to apply via DevBridge, output a single fenced ```diff``` block (valid `git apply` unified diff). I can export your reply to Google Docs and drop it into `DevBridge/<Repo>/outbox/` to auto-create a GitHub PR.

## 2. Gemini Scheduled Actions (Daily Morning Brief)
> Every morning at 8:30, check `@Google Docs` `DevBridge_Dashboard` and any Gmail messages with subject `[DevBridge] Patch failed`. Summarize active repos, latest commits, and any failed patches that need attention.

## 3. Cloud Antigravity / Gemini Task (Linux VM — Google Drive Only)
> Read `DevBridge/_env/antigravity-env-linux.md` from Google Drive first. Run `bash cloud-bootstrap.sh init <latest-main.zip> /tmp/work --bundle <core-linux-x86_64.tar.gz>` (from `DevBridge/_tools/`) to unpack the repo and install CLI tools offline. After verifying edits, run `bash cloud-bootstrap.sh pack /tmp/work` and save the `.patch` to `DevBridge/<Repo>/outbox/`.

## 4. Google AI Studio (Minimal 2-File Context)
Attach `_env/antigravity-env-linux.md` + `<Repo>/snapshot/<Repo>__overview.md` (only 2 files) before starting a design or review session.
"""


def sanitize_text(text: str, home_dir: Path | None = None) -> str:
    raw_home = str(home_dir) if home_dir is not None else str(Path.home().resolve())
    candidates = {raw_home, raw_home.replace("\\", "/"), raw_home.replace("/", "\\")}
    out = text
    for h in sorted(candidates, key=len, reverse=True):
        if h:
            out = out.replace(h, "~")
    for pattern, repl in SECRET_PATTERNS:
        out = pattern.sub(repl, out)
    return out


def _extract_first_docline(path: Path) -> str:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[:15]
    except OSError:
        return ""
    for s in (ln.strip() for ln in lines):
        if not s or s.startswith(("#!", "from __future__")):
            continue
        if s.startswith(('"""', "'''")) and (cleaned := s.strip("\"' ")):
            return cleaned
        if s.startswith("#") and (cleaned := s.lstrip("# ").strip()) and not cleaned.lower().startswith(("coding:", "type:")):
            return cleaned
    return ""


def scan_local_bin(local_bin: Path) -> tuple[list[tuple[str, str]], list[str]]:
    if not local_bin.is_dir():
        return [], []
    helpers, binaries = [], []
    for item in sorted(local_bin.iterdir(), key=lambda p: p.name.lower()):
        if not item.is_file():
            continue
        if (suf := item.suffix.lower()) in (".py", ".ps1"):
            helpers.append((item.stem, _extract_first_docline(item)))
        elif suf == ".exe":
            binaries.append(item.stem)
    return helpers, binaries


def _render_section(title: str, rel_label: str, content: str) -> str:
    return f"\n## {title}\n\n<!-- source: {rel_label} -->\n\n{content.strip()}\n"


def build_env_pack(
    *,
    gemini_dir: Path | None = None,
    local_bin: Path | None = None,
    home_dir: Path | None = None,
) -> tuple[str, str, dict[str, object]]:
    home = home_dir or Path.home()
    gdir = gemini_dir or (home / ".gemini")
    cfg = gdir / "config"
    lbin = local_bin or (home / ".local" / "bin")

    core_parts = [CORE_PREAMBLE.strip()]
    linux_parts = [LINUX_PREAMBLE.strip()]
    skills_parts = [SKILLS_PREAMBLE.strip()]
    manifest_files: list[dict[str, object]] = []

    def add_file(target_parts: list[str], title: str, path: Path, label: str, *, also_linux: bool = False) -> None:
        raw = path.read_text(encoding="utf-8", errors="replace")
        sanitized = sanitize_text(raw, home)
        rendered = _render_section(title, label, sanitized)
        target_parts.append(rendered)
        if also_linux:
            linux_parts.append(rendered)
        manifest_files.append({
            "label": label,
            "bytes": len(sanitized.encode("utf-8")),
            "sha256": hashlib.sha256(sanitized.encode("utf-8")).hexdigest()[:16],
        })

    global_md = gdir / "GEMINI.md"
    if global_md.is_file():
        add_file(core_parts, "Global Rules (GEMINI.md)", global_md, "~/.gemini/GEMINI.md", also_linux=True)

    rules_dir = cfg / "rules"
    if rules_dir.is_dir():
        for md in sorted(rules_dir.glob("*.md")):
            is_win = md.name.lower().startswith(WINDOWS_ONLY_RULE_PREFIXES)
            add_file(core_parts, f"Rule: {md.name}", md, f"~/.gemini/config/rules/{md.name}", also_linux=not is_win)

    agents_dir = cfg / "agents"
    if agents_dir.is_dir():
        for md in sorted(agents_dir.glob("*/agent.md")):
            add_file(core_parts, f"Agent: {md.parent.name}", md, f"~/.gemini/config/agents/{md.parent.name}/agent.md", also_linux=True)

    helpers, binaries = scan_local_bin(lbin)
    if helpers or binaries:
        inv_lines = ["## Installed Token-Efficient CLIs & Helpers (`~/.local/bin`)"]
        if helpers:
            inv_lines.append("\n### Custom Helpers")
            for name, desc in helpers:
                inv_lines.append(f"- `{name}`" + (f": {sanitize_text(desc, home)}" if desc else ""))
        if binaries:
            inv_lines.append("\n### Installed CLI Binaries")
            inv_lines.append(", ".join(f"`{b}`" for b in binaries))
        core_parts.append("\n" + "\n".join(inv_lines) + "\n")

    skills_dir = cfg / "skills"
    if skills_dir.is_dir():
        for md in sorted(skills_dir.glob("*/SKILL.md")):
            add_file(skills_parts, f"Skill: {md.parent.name}", md, f"~/.gemini/config/skills/{md.parent.name}/SKILL.md")

    wf_dir = cfg / "workflows"
    if wf_dir.is_dir():
        wf_readme = wf_dir / "README.md"
        if wf_readme.is_file():
            add_file(skills_parts, "Workflows Overview", wf_readme, "~/.gemini/config/workflows/README.md")
        wf_scripts = sorted(wf_dir.glob("*.py"))
        if wf_scripts:
            wf_lines = ["## Workflow Scripts (`~/.gemini/config/workflows/`)"]
            for py in wf_scripts:
                desc = sanitize_text(_extract_first_docline(py), home)
                wf_lines.append(f"- `{py.name}`" + (f": {desc}" if desc else ""))
            skills_parts.append("\n" + "\n".join(wf_lines) + "\n")

    core_md = "\n".join(core_parts).rstrip() + "\n"
    linux_md = "\n".join(linux_parts).rstrip() + "\n"
    skills_md = "\n".join(skills_parts).rstrip() + "\n"
    manifest: dict[str, object] = {
        "schema_version": 2,
        "generated_at": datetime.now(UTC).isoformat(),
        "core_bytes": len(core_md.encode("utf-8")),
        "linux_bytes": len(linux_md.encode("utf-8")),
        "skills_bytes": len(skills_md.encode("utf-8")),
        "linux_md": linux_md,
        "files": manifest_files,
        "cli_helpers": [name for name, _ in helpers],
        "cli_binaries": binaries,
    }
    return core_md, skills_md, manifest


def _write_if_changed(path: Path, content: str) -> bool:
    if path.is_file() and path.read_text(encoding="utf-8", errors="replace") == content:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")
    return True


def find_gdrive_env_dir(folder_name: str = "_env") -> Path | None:
    for letter in "GFEDHIJKLMNOPQRSTUVWXYZ":
        for drive_root in (f"{letter}:\\マイドライブ\\DevBridge", f"{letter}:\\My Drive\\DevBridge"):
            p = Path(drive_root)
            if p.is_dir():
                return p / folder_name
    return None


def _git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(repo), *args], check=False, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.stdout.strip() if r.returncode == 0 else ""


def build_workspace_index(projects_dir: Path, home_dir: Path | None = None) -> str:
    if not projects_dir.is_dir():
        return ""
    rows: list[str] = []
    for d in sorted(projects_dir.iterdir(), key=lambda p: p.name.lower()):
        if not (d.is_dir() and (d / ".git").exists()):
            continue
        branch = _git(d, "rev-parse", "--abbrev-ref", "HEAD") or "?"
        last = _git(d, "log", "-1", "--format=%h (%cs) %s") or "(no commits)"
        dirty = " *" if _git(d, "status", "--porcelain") else ""
        rows.append(f"- **{d.name}** (`{branch}`{dirty}): {sanitize_text(last, home_dir)}")
    return "# Workspace Index (`~/Projects`)\n\n" + "\n".join(rows) + "\n" if rows else ""


def write_env_pack(
    out_dir: Path,
    core_md: str,
    skills_md: str,
    manifest: dict[str, object],
    *,
    workspace_md: str = "",
) -> tuple[list[Path], int]:
    out_dir.mkdir(parents=True, exist_ok=True)
    linux_md = str(manifest.pop("linux_md", ""))
    targets = [
        (out_dir / "antigravity-env-core.md", core_md),
        (out_dir / "antigravity-env-skills.md", skills_md),
        (out_dir / "prompts.md", PROMPTS_MD),
    ]
    if linux_md:
        targets.append((out_dir / "antigravity-env-linux.md", linux_md))
    bootstrap_src = Path(__file__).resolve().parent / "cloud-bootstrap.sh"
    if bootstrap_src.is_file():
        targets.append((out_dir / "cloud-bootstrap.sh", bootstrap_src.read_text(encoding="utf-8")))
    if workspace_md:
        targets.append((out_dir / "workspace-index.md", workspace_md))
    changed = sum(1 for p, txt in targets if _write_if_changed(p, txt))
    manifest_path = out_dir / "env-manifest.json"
    if changed > 0 or not manifest_path.is_file():
        manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        changed += 1
    return [p for p, _ in targets] + [manifest_path], changed


def upload_via_gdrive(files: list[Path], root_folder_id: str, folder_name: str = "_env") -> str:
    from onboard_repo import _ensure_folder, _run_cmd, parse_folders_from_ls

    gdrive_bin = shutil.which("gdrive") or "gdrive"
    env_folder_id = _ensure_folder(root_folder_id, folder_name, parse_folders_from_ls(_run_cmd(["gdrive", "readonly", "ls", root_folder_id])))
    existing = parse_folders_from_ls(_run_cmd(["gdrive", "readonly", "ls", env_folder_id]))
    for path in files:
        args = ["update", existing[path.name], str(path)] if path.name in existing else ["upload", "--parent", env_folder_id, str(path)]
        subprocess.run([gdrive_bin, "mutate", *args], check=True)
    return env_folder_id


def main() -> int:
    parser = argparse.ArgumentParser(description="Export sanitized Antigravity Environment Pack for other AIs.")
    parser.add_argument("--output-dir", type=Path, help="Output directory (default: auto-detected Google Drive DevBridge/_env or .devbridge-env)")
    parser.add_argument("--upload-root-id", help="Google Drive DevBridge root folder ID to upload into _env/")
    parser.add_argument("--folder-name", default="_env", help="Subfolder name under DevBridge root (default: _env)")
    args = parser.parse_args()

    out_dir = args.output_dir or find_gdrive_env_dir(args.folder_name) or Path(".devbridge-env")
    core_md, skills_md, manifest = build_env_pack()
    workspace_md = build_workspace_index(Path.home() / "Projects")
    written, changed = write_env_pack(out_dir, core_md, skills_md, manifest, workspace_md=workspace_md)
    status = f"updated {changed} file(s)" if changed else "up-to-date (no changes)"
    print(f"{status} in {out_dir} (core={manifest['core_bytes']}B, skills={manifest['skills_bytes']}B, ws={len(workspace_md.encode('utf-8'))}B)")

    if args.upload_root_id:
        try:
            folder_id = upload_via_gdrive(written, args.upload_root_id, args.folder_name)
        except (OSError, ValueError, subprocess.CalledProcessError) as exc:
            print(f"error: upload failed: {exc}", file=sys.stderr)
            return 1
        print(f"uploaded to Drive folder {args.folder_name}/ (ID: {folder_id})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
