#!/usr/bin/env bash
# DevBridge Linux Cloud Bootstrap (Cloud Antigravity / Gemini Task / AI Studio)
# Fast, secure GitHub App 1h-token workflow + antigravity-cloud-tools.
#
# Usage:
#   eval "$(bash cloud-bootstrap.sh gh-token [project] [--read|--write])"
#   bash cloud-bootstrap.sh gh-clone <repo|owner/repo[@branch]> [workdir] [--branch <name>] [--tools slim|core|full] [--digest]
#   bash cloud-bootstrap.sh gh-start <project> [workdir] [--read|--write] [--branch <name>] [--tools slim|core|full] [--digest]
#   bash cloud-bootstrap.sh gh-pr [workdir] [--title "..."] [--body "..."] [--base main]
#   bash cloud-bootstrap.sh gh-repos
#   bash cloud-bootstrap.sh init <owner/repo[@branch]|github-url> [workdir] [--tools slim|core|full] [--digest]
#   bash cloud-bootstrap.sh ready [workdir] [--tools slim|core|full]
#   bash cloud-bootstrap.sh digest [workdir] [max_lines_per_md]
#   bash cloud-bootstrap.sh health [workdir] [--deep]
#   bash cloud-bootstrap.sh tools [slim|core|full|<path-to-tar.gz>]
#   bash cloud-bootstrap.sh status [workdir]
set -euo pipefail

TOOLS_REPO="https://github.com/kohama13135/antigravity-cloud-tools"
TOOLS_RAW="https://raw.githubusercontent.com/kohama13135/antigravity-cloud-tools/main/install.sh"
TOOLS_BUNDLE_BASE="https://github.com/kohama13135/antigravity-cloud-tools/releases/download/bundles-latest"

die() { echo "error: $*" >&2; exit 1; }

require_broker_env() {
  [[ -n "${DEVBRIDGE_API_URL:-}" && -n "${DEVBRIDGE_API_TOKEN:-}" ]] \
    || die "set DEVBRIDGE_API_URL and DEVBRIDGE_API_TOKEN first"
  command -v curl >/dev/null 2>&1 || die "curl is required"
  command -v python3 >/dev/null 2>&1 || die "python3 is required"
}

# Send JSON POST via stdin so DEVBRIDGE_API_TOKEN never appears in URLs or `ps` argv.
broker_post() {
  local action="$1" project="${2:-}" scope="${3:-}"
  require_broker_env
  python3 -c '
import json, os, sys
payload = {"token": os.environ["DEVBRIDGE_API_TOKEN"], "action": sys.argv[1]}
if sys.argv[2]: payload["project"] = sys.argv[2]
if sys.argv[3]: payload["scope"] = sys.argv[3]
sys.stdout.write(json.dumps(payload))
' "$action" "$project" "$scope" \
    | curl -fsSL --connect-timeout 10 --max-time 60 \
        -H "Content-Type: application/json" \
        --data-binary @- "$DEVBRIDGE_API_URL"
}

finalize_bin_dir() {
  local bin_dir="$1" mode="${2:-core}"
  local lib_dir="$HOME/.local/lib/ai-kit"
  local skill_dir="$HOME/.agents/skills/cloud-token-tools"
  if [[ -d "$bin_dir/.bundle-meta/ai_kit" ]]; then
    mkdir -p "$lib_dir"
    rm -rf "$lib_dir/ai_kit"
    mv "$bin_dir/.bundle-meta/ai_kit" "$lib_dir/ai_kit"
  fi
  if [[ -f "$bin_dir/.bundle-meta/SKILL.md" ]]; then
    mkdir -p "$skill_dir"
    mv "$bin_dir/.bundle-meta/SKILL.md" "$skill_dir/SKILL.md"
  fi
  rm -rf "$bin_dir/.bundle-meta"
  chmod +x "$bin_dir"/* 2>/dev/null || true
  [[ -x "$bin_dir/ast-grep" ]] && ln -sf "ast-grep" "$bin_dir/sg"
  printf '%s\n' "$mode" > "$bin_dir/.installed-mode"
  if [[ "$bin_dir" != "/usr/local/bin" && -d /usr/local/bin && -w /usr/local/bin ]]; then
    local f name target
    for f in "$bin_dir"/*; do
      [[ -x "$f" && -f "$f" ]] || continue
      name="$(basename "$f")"
      target="/usr/local/bin/$name"
      [[ ! -e "$target" || -L "$target" ]] && ln -sf "$f" "$target"
    done
  fi
  export PATH="$bin_dir:$PATH"
}

install_bundle_tarball() {
  local tarball="$1" mode="${2:-core}"
  local bin_dir="${BIN_DIR:-$HOME/.local/bin}"
  local sums_file
  sums_file="$(dirname "$tarball")/SHA256SUMS.txt"
  if [[ -f "$sums_file" ]] && command -v sha256sum >/dev/null 2>&1; then
    local base
    base="$(basename "$tarball")"
    if grep -q "  ${base}\$" "$sums_file"; then
      (cd "$(dirname "$tarball")" && grep "  ${base}\$" SHA256SUMS.txt | sha256sum -c --status) \
        || die "SHA-256 verification failed for $tarball"
    fi
  fi
  mkdir -p "$bin_dir"
  if [[ "$tarball" == *.tar.zst ]]; then
    zstd -d -q -c "$tarball" | tar -xf - -C "$bin_dir"
  else
    tar -xzf "$tarball" -C "$bin_dir"
  fi
  finalize_bin_dir "$bin_dir" "$mode"
  echo "installed offline bundle from $tarball into $bin_dir" >&2
}

stream_remote_bundle() {
  local mode="${1:-core}"
  local bin_dir="${BIN_DIR:-$HOME/.local/bin}"
  command -v curl >/dev/null 2>&1 || return 1
  mkdir -p "$bin_dir"
  if command -v zstd >/dev/null 2>&1; then
    if curl -fsSL --connect-timeout 10 --max-time 60 "${TOOLS_BUNDLE_BASE}/${mode}-linux-x86_64.tar.zst" 2>/dev/null | zstd -d -q | tar -xf - -C "$bin_dir"; then
      finalize_bin_dir "$bin_dir" "$mode"
      echo "installed antigravity-cloud-tools (--$mode, .tar.zst) into $bin_dir" >&2
      return 0
    fi
  fi
  if curl -fsSL --connect-timeout 10 --max-time 60 "${TOOLS_BUNDLE_BASE}/${mode}-linux-x86_64.tar.gz" 2>/dev/null | tar -xzf - -C "$bin_dir"; then
    finalize_bin_dir "$bin_dir" "$mode"
    echo "installed antigravity-cloud-tools (--$mode, .tar.gz) into $bin_dir" >&2
    return 0
  fi
  return 1
}

mode_rank() {
  case "${1:-}" in
    slim) echo 1 ;;
    core) echo 2 ;;
    full) echo 3 ;;
    *) echo 0 ;;
  esac
}

install_tools() {
  local mode="${1:-core}" bundle="${2:-}"
  local bin_dir="${BIN_DIR:-$HOME/.local/bin}"
  export PATH="$bin_dir:$PATH"
  if [[ -z "$bundle" ]] && command -v rg >/dev/null 2>&1 && command -v git-brief >/dev/null 2>&1; then
    local cur_mode=""
    [[ -f "$bin_dir/.installed-mode" ]] && cur_mode="$(tr -d '[:space:]' < "$bin_dir/.installed-mode")"
    if (( $(mode_rank "$cur_mode") >= $(mode_rank "$mode") )) && (( $(mode_rank "$mode") > 0 )); then
      echo "antigravity-cloud-tools ($cur_mode) already installed in $bin_dir" >&2
      return 0
    fi
  fi
  if [[ -n "$bundle" && -f "$bundle" ]]; then
    install_bundle_tarball "$bundle" "$mode"
    return 0
  fi
  if stream_remote_bundle "$mode"; then
    return 0
  fi
  if command -v curl >/dev/null 2>&1 && curl -fsSL "$TOOLS_RAW" | bash -s -- "--$mode" --fast; then
    echo "installed antigravity-cloud-tools (--$mode)" >&2
  else
    local tmp="/tmp/antigravity-cloud-tools"
    rm -rf "$tmp"
    git clone --depth 1 --single-branch -q "$TOOLS_REPO.git" "$tmp"
    bash "$tmp/install.sh" "--$mode" --fast
  fi
}

clone_github_repo() {
  local spec="$1" dest="$2" branch="" url=""
  spec="${spec#github:}"
  if [[ "$spec" == *@* && "$spec" != https://* ]]; then
    branch="${spec#*@}"
    spec="${spec%%@*}"
  fi
  if [[ "$spec" == https://github.com/* ]]; then
    url="${spec%.git}.git"
  else
    url="https://github.com/${spec%.git}.git"
  fi
  if [[ -d "$dest/.git" ]]; then
    local cur_url
    cur_url="$(git -C "$dest" remote get-url origin 2>/dev/null || true)"
    if [[ "${cur_url%.git}.git" == "$url" ]]; then
      local ref="${branch:-HEAD}"
      if git -C "$dest" fetch --depth 1 -q origin "$ref" 2>/dev/null; then
        git -C "$dest" reset --hard -q FETCH_HEAD
        git -C "$dest" clean -fdx -q
        return 0
      fi
    fi
  fi
  rm -rf "$dest"
  local -a args=(clone --depth 1 --single-branch -q)
  [[ -n "$branch" ]] && args+=(--branch "$branch")
  git "${args[@]}" "$url" "$dest"
}

cmd_digest() {
  local workdir="${1:-/tmp/devbridge-work}"
  local max_lines="${2:-120}"
  [[ -d "$workdir" ]] || die "workdir not found: $workdir"
  echo "# DevBridge Project Digest ($workdir)"
  if [[ -d "$workdir/.git" ]]; then
    echo "- HEAD: $(git -C "$workdir" log -1 --oneline 2>/dev/null || echo 'unknown')"
  fi
  if command -v scc >/dev/null 2>&1; then
    echo ""
    echo "## Complexity & LOC (scc)"
    scc --no-cocomo --no-size "$workdir" 2>/dev/null | head -n 40 || true
  elif command -v tokei >/dev/null 2>&1; then
    echo ""
    echo "## LOC (tokei)"
    tokei --compact "$workdir" 2>/dev/null | head -n 40 || true
  fi
  if command -v eza >/dev/null 2>&1; then
    echo ""
    echo "## Layout (eza -L 2)"
    eza --tree -L 2 --git-ignore "$workdir" 2>/dev/null | head -n 100 || true
  elif [[ -d "$workdir/.git" ]]; then
    echo ""
    echo "## Files (first 120)"
    git -C "$workdir" ls-files | head -n 120 | sed 's/^/- /'
  fi
  local -a md_files=()
  local f
  for f in "$workdir/README.md" "$workdir/AGENTS.md" "$workdir/CLAUDE.md"; do
    [[ -f "$f" ]] && md_files+=("$f")
  done
  if [[ -d "$workdir/docs" ]]; then
    while IFS= read -r f; do
      md_files+=("$f")
    done < <(find "$workdir/docs" -maxdepth 2 -type f -name '*.md' | sort)
  fi
  for f in "${md_files[@]}"; do
    local total
    total=$(wc -l < "$f" | tr -d ' ')
    echo ""
    echo "## ${f#"$workdir"/} (${total} lines)"
    head -n "$max_lines" "$f"
    (( total > max_lines )) && echo "... (truncated at ${max_lines}/${total} lines)"
  done
}

cmd_gh_repos() {
  broker_post "repos" "" "" | python3 -c '
import json, sys
d = json.load(sys.stdin)
if not d.get("ok"): sys.exit("error: " + str(d.get("error", "unknown")))
for k, v in sorted(d.get("repos", {}).items()):
    print(f"{k}\t{v}")
'
}

cmd_gh_token() {
  local project="" scope="write"
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --read) scope="read"; shift ;;
      --write) scope="write"; shift ;;
      -*) die "unknown option: $1" ;;
      *) project="$1"; shift ;;
    esac
  done

  # shellcheck disable=SC2016
  broker_post "gh_token" "$project" "$scope" | python3 -c '
import json, shlex, sys
d = json.load(sys.stdin)
if not d.get("ok"): sys.exit("error: " + str(d.get("error", "unknown")))
tok = shlex.quote(d["token"])
repo = shlex.quote(d["repo"])
proj = shlex.quote(d["project"])
owner = shlex.quote(d.get("owner", ""))
print(f"export GH_TOKEN={tok}")
print(f"export GITHUB_TOKEN={tok}")
print(f"export DEVBRIDGE_REPO={repo}")
print(f"export DEVBRIDGE_PROJECT={proj}")
if d.get("owner"): print(f"export DEVBRIDGE_OWNER={owner}")
print("git config --global credential.https://github.com.helper '\''!f() { echo username=x-access-token; echo password=$GH_TOKEN; }; f'\''")
print("git config --global user.name >/dev/null 2>&1 || git config --global user.name \"${DEVBRIDGE_GIT_NAME:-DevBridge Cloud}\"")
print("git config --global user.email >/dev/null 2>&1 || git config --global user.email \"${DEVBRIDGE_GIT_EMAIL:-devbridge-cloud@users.noreply.github.com}\"")
print("# issued 1h %s token for %s (expires %s)" % (d.get("scope", "write"), d["repo"], d["expires_at"]), file=sys.stderr)
'
}

cmd_gh_clone() {
  local spec="${1:-}"
  [[ -n "$spec" ]] || die "Usage: bash cloud-bootstrap.sh gh-clone <repo|owner/repo[@branch]> [workdir] [--branch <name>] [--tools slim|core|full] [--digest]"
  shift
  local workdir="" branch="" tools_mode="" run_digest=0
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --branch) branch="${2:-}"; shift 2 ;;
      --tools) tools_mode="${2:-core}"; shift 2 ;;
      --digest) run_digest=1; shift ;;
      *) workdir="$1"; shift ;;
    esac
  done
  local tools_pid=""
  if [[ -n "$tools_mode" ]]; then
    install_tools "$tools_mode" &
    tools_pid=$!
  fi
  if [[ "$spec" != */* && "$spec" != https://* ]]; then
    local owner="${DEVBRIDGE_OWNER:-kohama13135}"
    spec="${owner}/${spec}"
  fi
  local repo_base="${spec##*/}"
  repo_base="${repo_base%%@*}"
  repo_base="${repo_base%.git}"
  [[ -n "$workdir" ]] || workdir="/tmp/${repo_base}"
  clone_github_repo "$spec" "$workdir"
  [[ -n "$branch" ]] && git -C "$workdir" checkout -B "$branch" -q
  if [[ -n "$tools_pid" ]]; then
    wait "$tools_pid" || die "tool installation failed"
    export PATH="$HOME/.local/bin:$PATH"
  fi
  echo "cloned: $workdir ($spec${branch:+, branch=$branch})"
  (( run_digest == 1 )) && cmd_digest "$workdir"
}

cmd_gh_start() {
  local project="${1:-}"
  [[ -n "$project" ]] || die "Usage: bash cloud-bootstrap.sh gh-start <project> [workdir] [--read|--write] [--branch <name>] [--tools slim|core|full] [--digest]"
  shift
  local workdir="/tmp/devbridge-work" scope="write" branch="" tools_mode="core" run_digest=0
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --read) scope="read"; shift ;;
      --write) scope="write"; shift ;;
      --branch) branch="${2:-}"; shift 2 ;;
      --tools) tools_mode="${2:-core}"; shift 2 ;;
      --no-tools) tools_mode=""; shift ;;
      --digest) run_digest=1; shift ;;
      *) workdir="$1"; shift ;;
    esac
  done

  # Start tool install in parallel with token exchange + shallow clone
  local tools_pid=""
  if [[ -n "$tools_mode" ]]; then
    install_tools "$tools_mode" &
    tools_pid=$!
  fi

  # Reuse existing GH_TOKEN + DEVBRIDGE_REPO if already exported for this project;
  # otherwise issue a fresh 1h token (also configures in-memory git credential helper).
  if [[ -z "${GH_TOKEN:-}" || "${DEVBRIDGE_PROJECT:-}" != "$project" || -z "${DEVBRIDGE_REPO:-}" ]]; then
    local eval_out
    eval_out="$(cmd_gh_token "$project" "--$scope")"
    eval "$eval_out"
  fi
  clone_github_repo "$DEVBRIDGE_REPO" "$workdir"
  if [[ -n "$branch" ]]; then
    git -C "$workdir" checkout -B "$branch" -q
  fi

  if [[ -n "$tools_pid" ]]; then
    wait "$tools_pid" || die "tool installation failed"
    export PATH="$HOME/.local/bin:$PATH"
  fi

  echo "ready: $workdir ($DEVBRIDGE_REPO, scope=$scope${branch:+, branch=$branch})"
  (( run_digest == 1 )) && cmd_digest "$workdir"
}

cmd_gh_pr() {
  local workdir="/tmp/devbridge-work" title="" body="" base="main"
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --title) title="${2:-}"; shift 2 ;;
      --body) body="${2:-}"; shift 2 ;;
      --base) base="${2:-main}"; shift 2 ;;
      *) workdir="$1"; shift ;;
    esac
  done
  [[ -d "$workdir/.git" ]] || die "not a git repo: $workdir"
  local token="${GH_TOKEN:-${GITHUB_TOKEN:-}}"
  [[ -n "$token" ]] || die "GH_TOKEN is not set (run: eval \"\$(bash cloud-bootstrap.sh gh-token <project>)\")"

  local head_branch
  head_branch="$(git -C "$workdir" rev-parse --abbrev-ref HEAD)"
  [[ "$head_branch" != "$base" && "$head_branch" != "HEAD" ]] \
    || die "create a feature branch first (currently on $head_branch)"
  [[ -n "$title" ]] || title="$(git -C "$workdir" log -1 --pretty=%s)"

  if [[ -n "$(git -C "$workdir" status --porcelain)" ]]; then
    echo "warning: uncommitted changes in $workdir (not included in push)" >&2
  fi
  git -C "$workdir" push -u origin "$head_branch"
  if command -v gh >/dev/null 2>&1; then
    (cd "$workdir" && gh pr create --base "$base" --head "$head_branch" --title "$title" --body "${body:-Created from cloud Linux via DevBridge.}")
    return 0
  fi

  # Fallback: GitHub REST API (no gh CLI required)
  local remote_url repo
  remote_url="$(git -C "$workdir" remote get-url origin)"
  repo="$(echo "$remote_url" | sed -E 's#^https://github\.com/##; s#\.git/?$##; s#/$##')"
  python3 -c '
import json, sys
print(json.dumps({"title": sys.argv[1], "head": sys.argv[2], "base": sys.argv[3], "body": sys.argv[4]}))
' "$title" "$head_branch" "$base" "${body:-Created from cloud Linux via DevBridge.}" \
    | curl -fsSL \
        -H "Authorization: Bearer $token" \
        -H "Accept: application/vnd.github+json" \
        -H "X-GitHub-Api-Version: 2022-11-28" \
        --data-binary @- "https://api.github.com/repos/${repo}/pulls" \
    | python3 -c '
import json, sys
d = json.load(sys.stdin)
print(d.get("html_url") or json.dumps(d))
'
}

cmd_init() {
  local src="${1:-}"
  [[ -n "$src" ]] || die "usage: cloud-bootstrap.sh init <owner/repo[@branch]|github-url> [workdir] [--tools slim|core|full] [--digest]"
  shift
  local workdir="/tmp/devbridge-work" tools_mode="" bundle_path="" run_digest=0
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --tools) tools_mode="${2:-core}"; shift 2 ;;
      --bundle) bundle_path="${2:-}"; tools_mode="${tools_mode:-core}"; shift 2 ;;
      --digest) run_digest=1; shift ;;
      *) workdir="$1"; shift ;;
    esac
  done
  local tools_pid=""
  if [[ -n "$tools_mode" ]]; then
    install_tools "$tools_mode" "$bundle_path" &
    tools_pid=$!
  fi
  clone_github_repo "$src" "$workdir"
  if [[ -n "$tools_pid" ]]; then
    wait "$tools_pid" || die "tool installation failed"
    export PATH="$HOME/.local/bin:$PATH"
  fi
  echo "ready: $workdir"
  (( run_digest == 1 )) && cmd_digest "$workdir"
}

cmd_ready() {
  local workdir="/tmp/devbridge-work" tools_mode="core" bundle_path=""
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --tools) tools_mode="${2:-core}"; shift 2 ;;
      --bundle) bundle_path="${2:-}"; shift 2 ;;
      *) workdir="$1"; shift ;;
    esac
  done
  install_tools "$tools_mode" "$bundle_path" &
  local tools_pid=$!
  cmd_digest "$workdir"
  wait "$tools_pid" || die "tool installation failed"
  export PATH="$HOME/.local/bin:$PATH"
}

cmd_health() {
  local workdir="/tmp/devbridge-work" deep=0
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --deep) deep=1; shift ;;
      *) workdir="$1"; shift ;;
    esac
  done
  [[ -d "$workdir" ]] || die "workdir not found: $workdir"
  export PATH="$HOME/.local/bin:$PATH"
  echo "# DevBridge Code Health ($workdir)"
  if command -v scc >/dev/null 2>&1; then
    echo "## scc"
    scc --no-cocomo --no-size "$workdir" 2>/dev/null | head -n 30 || true
  elif command -v tokei >/dev/null 2>&1; then
    echo "## tokei"
    tokei --compact "$workdir" 2>/dev/null | head -n 30 || true
  fi
  if command -v ruff >/dev/null 2>&1 && find "$workdir" -maxdepth 3 -name '*.py' -print -quit 2>/dev/null | grep -q .; then
    echo "## ruff"
    ruff check "$workdir" || true
  fi
  if command -v shellcheck >/dev/null 2>&1; then
    local -a sh_files=()
    while IFS= read -r f; do sh_files+=("$f"); done < <(find "$workdir" -maxdepth 3 -name '*.sh' 2>/dev/null | sort)
    if (( ${#sh_files[@]} > 0 )); then
      echo "## shellcheck"
      shellcheck "${sh_files[@]}" || true
    fi
  fi
  if command -v biome >/dev/null 2>&1 && [[ -f "$workdir/package.json" ]]; then
    echo "## biome"
    biome check "$workdir" 2>/dev/null | head -n 40 || true
  fi
  if (( deep == 1 )); then
    if command -v uvx >/dev/null 2>&1; then
      echo "## lizard (complexity > 12, len > 60)"
      uvx lizard -w -C 12 -L 60 "$workdir" 2>/dev/null | head -n 40 || true
      if find "$workdir" -maxdepth 3 -name '*.py' -print -quit 2>/dev/null | grep -q .; then
        echo "## skylos (dead code / SAST)"
        uvx skylos "$workdir" 2>/dev/null | head -n 40 || true
        echo "## complexipy (cognitive complexity)"
        uvx complexipy "$workdir" 2>/dev/null | head -n 30 || true
      fi
      if [[ -f "$workdir/pyproject.toml" ]]; then
        echo "## deptry (Python deps)"
        uvx deptry "$workdir" 2>/dev/null | head -n 30 || true
      fi
    fi
    if [[ -f "$workdir/package.json" ]] && command -v npx >/dev/null 2>&1; then
      echo "## knip (JS/TS unused)"
      (cd "$workdir" && npx --yes knip --no-progress 2>/dev/null | head -n 40) || true
    fi
  fi
}

cmd_status() {
  local workdir="${1:-/tmp/devbridge-work}"
  [[ -d "$workdir/.git" ]] || die "not a git repo: $workdir"
  export PATH="$HOME/.local/bin:$PATH"
  if command -v git-brief >/dev/null 2>&1; then
    git-brief "$workdir"
  else
    git -C "$workdir" status --short
    git -C "$workdir" diff --stat
  fi
}

case "${1:-}" in
  gh-token) shift; cmd_gh_token "$@" ;;
  gh-clone) shift; cmd_gh_clone "$@" ;;
  gh-start) shift; cmd_gh_start "$@" ;;
  gh-pr) shift; cmd_gh_pr "$@" ;;
  gh-repos) shift; cmd_gh_repos "$@" ;;
  init) shift; cmd_init "$@" ;;
  ready) shift; cmd_ready "$@" ;;
  digest) shift; cmd_digest "$@" ;;
  health) shift; cmd_health "$@" ;;
  tools)
    shift
    if [[ -n "${1:-}" && -f "${1:-}" ]]; then
      install_tools "core" "$1"
    else
      install_tools "${1:-core}" "${2:-}"
    fi
    ;;
  status) shift; cmd_status "$@" ;;
  *)
    echo "Usage: bash cloud-bootstrap.sh <gh-token|gh-clone|gh-start|gh-pr|gh-repos|init|ready|digest|health|tools|status> [args...]" >&2
    exit 1
    ;;
esac
