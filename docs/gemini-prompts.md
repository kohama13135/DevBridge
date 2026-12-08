# Cloud Linux Prompt Templates

Copy-paste into Gemini App Task, Google AI Studio, or Antigravity Cloud Linux sessions.

## 1. Quick Start (Account-Wide Access + Clone DevBridge Only)

```bash
export DEVBRIDGE_API_URL="https://script.google.com/macros/s/<DEPLOYMENT_ID>/exec"
export DEVBRIDGE_API_TOKEN="<YOUR_API_TOKEN>"
curl -fsSL https://raw.githubusercontent.com/kohama13135/DevBridge/main/scripts/cloud-bootstrap.sh -o /tmp/cb.sh

# 1) Issue 1h token for all installed repos (in-memory only) + parallel tools install + clone DevBridge only
eval "$(bash /tmp/cb.sh gh-token)"
bash /tmp/cb.sh gh-clone DevBridge /tmp/DevBridge --tools core --digest
```

Clone any other repository on-demand when needed:

```bash
bash /tmp/cb.sh gh-clone <REPO_NAME> /tmp/<REPO_NAME> --branch feat/cloud-task --digest
```

When done editing:

```bash
cd /tmp/<REPO_NAME>
git add -A && git commit -m "feat: <summary>"
bash /tmp/cb.sh gh-pr /tmp/<REPO_NAME> --title "feat: <summary>"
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

## 4. Zero-Token Code Health & Deep Survey (On-Demand `uvx`)

Run fast static checks before editing (add `--deep` to run `uvx lizard` + `uvx skylos`):

```bash
bash /tmp/cb.sh health /tmp/<REPO_NAME> --deep
```

Additional on-demand `uvx` analyzers available whenever `--tools core` or `full` is installed:

```bash
uvx code-review-graph update --brief   # repo architecture / impact / detect-changes
uvx deptry .                           # Python unused/missing deps
uvx complexipy .                       # Python cognitive complexity
uvx tach check                         # Python module boundaries/cycles
```
