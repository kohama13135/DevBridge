# DevBridge

Fast, secure **GitHub App 1-hour token broker (GAS Web App)** + **Linux cloud bootstrap** for ephemeral cloud sandboxes (Gemini App Task, Google AI Studio, Antigravity Cloud).

## Why DevBridge?

- **Direct GitHub in ephemeral Linux**: `git clone` (including Private repos), `git commit`, `git push`, and PR creation without storing a long-lived PAT or SSH key in cloud sessions.
- **Least-privilege & short-lived**:
  - **1-hour expiry** (`ghs_...` GitHub App Installation Token), in-memory only (`credential.https://github.com.helper` reads `$GH_TOKEN`, never written to disk).
  - **Single-repo scoped** via `REPO_MAP_JSON` allowlist.
  - **`--read` / `--write` scope selection**: read-only sessions get `contents: read` only; write sessions get `contents: write, pull_requests: write`.
  - **POST-only JSON API**: `API_TOKEN` is sent via stdin POST body (never in URLs or `ps` arguments), protected with constant-time comparison and CacheService rate limiting.
  - **Zero Google Drive / Gmail / Docs scopes**: GAS manifest only requests `script.external_request`.
- **Fast startup**: `gh-start` / `gh-clone --tools slim|core|full` installs `antigravity-cloud-tools` (`rg`, `fd`, `jq`, `ruff`, `shellcheck`, `uv`, `git-brief`, etc.) in parallel with token issuance and shallow `git clone --depth 1`.
- **Zero-token code health**: `digest` includes `scc`/`tokei` LOC & complexity summaries, and `health [--deep]` runs `ruff`, `shellcheck`, plus on-demand `uvx` analyzers (`lizard`, `skylos`).

## Quick Start (Cloud Linux)

```bash
export DEVBRIDGE_API_URL="https://script.google.com/macros/s/<DEPLOYMENT_ID>/exec"
export DEVBRIDGE_API_TOKEN="<YOUR_API_TOKEN>"

# 1) All-in-one: issue 1h token + parallel tools install + shallow clone + branch
curl -fsSL https://raw.githubusercontent.com/kohama13135/DevBridge/main/scripts/cloud-bootstrap.sh -o /tmp/cb.sh
bash /tmp/cb.sh gh-start DevBridge /tmp/work --branch feat/cloud-edit --digest

# 2) In the current shell, export GH_TOKEN for git push / PR creation
eval "$(bash /tmp/cb.sh gh-token DevBridge)"

# 3) Commit, push, and open a PR (works with or without gh CLI)
bash /tmp/cb.sh gh-pr /tmp/work --title "feat: cloud update"
```

## Architecture

```
Cloud Linux Sandbox ──(POST JSON: API_TOKEN, project, scope)──▶ GAS Web App (gas/Code.gs)
                                                                      │
                                                    RS256 JWT (GH_APP_PRIVATE_KEY)
                                                                      ▼
Cloud Linux Sandbox ◀──(1h single-repo ghs_... token)──── GitHub App Installation API
        │
        └── git clone / commit / push / PR directly to GitHub
```

## Repository Layout

- `gas/Code.gs` — GAS Web App GitHub App token broker (~140 lines, zero Drive scopes).
- `gas/appsscript.json` — Minimal GAS manifest (`script.external_request` only).
- `scripts/cloud-bootstrap.sh` — Cloud Linux CLI (`gh-token`, `gh-clone`, `gh-start`, `gh-pr`, `gh-repos`, `init`, `ready`, `digest`, `health`, `tools`, `status`).
- `docs/setup.md` — GitHub App & GAS Script Properties setup guide.
- `docs/gemini-prompts.md` — Copy-paste prompt templates for cloud Linux sessions.
