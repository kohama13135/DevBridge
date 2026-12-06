# Cloud Linux Prompt Templates

Copy-paste into Gemini App Task, Google AI Studio, or Antigravity Cloud Linux sessions.

## 1. Quick Start (Read + Write + PR)

```bash
export DEVBRIDGE_API_URL="https://script.google.com/macros/s/<DEPLOYMENT_ID>/exec"
export DEVBRIDGE_API_TOKEN="<YOUR_API_TOKEN>"
curl -fsSL https://raw.githubusercontent.com/kohama13135/DevBridge/main/scripts/cloud-bootstrap.sh -o /tmp/cb.sh

# Issue 1h token (in-memory only) + parallel tools install + shallow clone + branch
eval "$(bash /tmp/cb.sh gh-token <PROJECT>)"
bash /tmp/cb.sh gh-start <PROJECT> /tmp/work --branch feat/cloud-task --digest
```

When done editing in `/tmp/work`:

```bash
cd /tmp/work
git add -A && git commit -m "feat: <summary>"
bash /tmp/cb.sh gh-pr /tmp/work --title "feat: <summary>"
```

## 2. Read-Only Survey (Least Privilege)

Use `--read` when you only need to inspect a Private repository without push permission:

```bash
eval "$(bash /tmp/cb.sh gh-token <PROJECT> --read)"
bash /tmp/cb.sh gh-start <PROJECT> /tmp/work --read --digest
```

## 3. List Allowed Repositories

```bash
bash /tmp/cb.sh gh-repos
```
