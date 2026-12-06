#!/usr/bin/env bash
# DevBridge Linux Cloud Bootstrap (Cloud Antigravity / Gemini Task / AI Studio Build)
# Usage:
#   bash cloud-bootstrap.sh init <zip|owner/repo[@branch]|github-url> [workdir] [--tools slim|core] [--bundle <tar.gz>] [--digest]
#   bash cloud-bootstrap.sh ready [workdir] [--tools slim|core] [--bundle <tar.gz>]
#   bash cloud-bootstrap.sh digest [workdir] [max_lines_per_md]
#   bash cloud-bootstrap.sh pack [workdir] [output.patch]
#   bash cloud-bootstrap.sh tools [slim|core|<path-to-tar.gz>]
#   bash cloud-bootstrap.sh drive <ls|get|push> [args...]
#   bash cloud-bootstrap.sh gh-token <project>
#   bash cloud-bootstrap.sh status [workdir]
set -euo pipefail

MAX_PATCH_BYTES="${DEVBRIDGE_MAX_PATCH_BYTES:-5242880}"
TOOLS_REPO="https://github.com/kohama13135/antigravity-cloud-tools"
TOOLS_RAW="https://raw.githubusercontent.com/kohama13135/antigravity-cloud-tools/main/install.sh"
TOOLS_BUNDLE_BASE="https://github.com/kohama13135/antigravity-cloud-tools/releases/download/bundles-latest"

die() { echo "error: $*" >&2; exit 1; }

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
  if [[ -x "$bin_dir/ast-grep" ]]; then
    ln -sf "ast-grep" "$bin_dir/sg"
  fi
  printf '%s\n' "$mode" > "$bin_dir/.installed-mode"
  if [[ "$bin_dir" != "/usr/local/bin" && -d /usr/local/bin && -w /usr/local/bin ]]; then
    local f name target
    for f in "$bin_dir"/*; do
      if [[ ! -x "$f" || ! -f "$f" ]]; then continue; fi
      name="$(basename "$f")"
      target="/usr/local/bin/$name"
      if [[ ! -e "$target" || -L "$target" ]]; then ln -sf "$f" "$target"; fi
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
  echo "installed offline bundle from $tarball into $bin_dir"
}

stream_remote_bundle() {
  local mode="${1:-core}"
  local bin_dir="${BIN_DIR:-$HOME/.local/bin}"
  command -v curl >/dev/null 2>&1 || return 1
  mkdir -p "$bin_dir"
  if command -v zstd >/dev/null 2>&1; then
    if curl -fsSL --connect-timeout 10 --max-time 60 "${TOOLS_BUNDLE_BASE}/${mode}-linux-x86_64.tar.zst" 2>/dev/null | zstd -d -q | tar -xf - -C "$bin_dir"; then
      finalize_bin_dir "$bin_dir" "$mode"
      echo "installed antigravity-cloud-tools (--$mode, stream .tar.zst) into $bin_dir"
      return 0
    fi
  fi
  if curl -fsSL --connect-timeout 10 --max-time 60 "${TOOLS_BUNDLE_BASE}/${mode}-linux-x86_64.tar.gz" 2>/dev/null | tar -xzf - -C "$bin_dir"; then
    finalize_bin_dir "$bin_dir" "$mode"
    echo "installed antigravity-cloud-tools (--$mode, stream .tar.gz) into $bin_dir"
    return 0
  fi
  return 1
}

find_local_bundle() {
  local mode="${1:-core}" script_dir
  script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  local -a exts=("tar.gz")
  command -v zstd >/dev/null 2>&1 && exts=("tar.zst" "tar.gz")
  local ext cand
  for ext in "${exts[@]}"; do
    for cand in \
      "./${mode}-linux-x86_64.${ext}" \
      "$script_dir/${mode}-linux-x86_64.${ext}" \
      "$script_dir/../_tools/${mode}-linux-x86_64.${ext}" \
      "./core-linux-x86_64.${ext}" \
      "./slim-linux-x86_64.${ext}"; do
      if [[ -f "$cand" ]]; then
        echo "$cand"
        return 0
      fi
    done
  done
  return 1
}

install_tools() {
  local mode="${1:-core}" bundle="${2:-}"
  export PATH="$HOME/.local/bin:$PATH"
  if command -v rg >/dev/null 2>&1 && command -v git-brief >/dev/null 2>&1; then
    echo "antigravity-cloud-tools already installed in $HOME/.local/bin"
    return 0
  fi
  if [[ -n "$bundle" && -f "$bundle" ]]; then
    install_bundle_tarball "$bundle" "$mode"
    return 0
  fi
  local local_bundle
  if local_bundle="$(find_local_bundle "$mode")"; then
    install_bundle_tarball "$local_bundle" "$mode"
    return 0
  fi
  if stream_remote_bundle "$mode"; then
    return 0
  fi
  if command -v curl >/dev/null 2>&1 && curl -fsSL "$TOOLS_RAW" | bash -s -- "--$mode" --fast; then
    echo "installed antigravity-cloud-tools (--$mode)"
  else
    local tmp="/tmp/antigravity-cloud-tools"
    rm -rf "$tmp"
    git clone --depth 1 --single-branch -q "$TOOLS_REPO.git" "$tmp"
    bash "$tmp/install.sh" "--$mode" --fast
  fi
}

extract_zip() {
  local zip_path="$1" dest="$2"
  if command -v unzip >/dev/null 2>&1; then
    unzip -q -o "$zip_path" -d "$dest"
  elif command -v python3 >/dev/null 2>&1; then
    python3 -m zipfile -e "$zip_path" "$dest"
  else
    die "neither unzip nor python3 is available"
  fi
}

clone_github_repo() {
  local spec="$1" dest="$2" branch="" url="" token="${GITHUB_TOKEN:-${GH_TOKEN:-}}"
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
  local -a git_auth=()
  [[ -n "$token" ]] && git_auth=(-c "http.extraHeader=Authorization: Bearer ${token}")
  if [[ -d "$dest/.git" ]]; then
    local cur_url
    cur_url="$(git -C "$dest" remote get-url origin 2>/dev/null || true)"
    if [[ "${cur_url%.git}.git" == "$url" ]]; then
      local ref="${branch:-HEAD}"
      if git "${git_auth[@]}" -C "$dest" fetch --depth 1 -q origin "$ref" 2>/dev/null; then
        git -C "$dest" reset --hard -q FETCH_HEAD
        git -C "$dest" clean -fdx -q
        return 0
      fi
    fi
  fi
  rm -rf "$dest"
  local -a args=(clone --depth 1 --single-branch -q)
  [[ -n "$branch" ]] && args+=(--branch "$branch")
  git "${git_auth[@]}" "${args[@]}" "$url" "$dest"
}

cmd_digest() {
  local workdir="${1:-/tmp/devbridge-work}"
  local max_lines="${2:-120}"
  [[ -d "$workdir" ]] || die "workdir not found: $workdir"
  echo "# DevBridge Project Digest ($workdir)"
  if [[ -d "$workdir/.git" ]]; then
    echo "- HEAD: $(git -C "$workdir" log -1 --oneline 2>/dev/null || echo 'unknown')"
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
  for f in ./antigravity-env-*.md; do
    [[ -f "$f" ]] && md_files+=("$f")
  done
  for f in "${md_files[@]}"; do
    local total
    total=$(wc -l < "$f" | tr -d ' ')
    echo ""
    echo "## ${f#"$workdir"/} (${total} lines)"
    head -n "$max_lines" "$f"
    if (( total > max_lines )); then
      echo "... (truncated at ${max_lines}/${total} lines)"
    fi
  done
}

cmd_init() {
  local src="${1:-}"
  [[ -n "$src" ]] || die "usage: cloud-bootstrap.sh init <zip|owner/repo[@branch]|github-url> [workdir] [--tools slim|core] [--digest]"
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
  if [[ -f "$src" ]]; then
    rm -rf "$workdir"
    mkdir -p "$workdir"
    extract_zip "$src" "$workdir"
    git -C "$workdir" init -q -b main
    git -C "$workdir" add -A
    git -C "$workdir" -c user.name="DevBridge" -c user.email="devbridge@local" commit -q -m "snapshot-base"
  elif [[ "$src" =~ ^(github:)?[A-Za-z0-9._-]+/[A-Za-z0-9._-]+(@[A-Za-z0-9._/-]+)?$ || "$src" == https://github.com/* ]]; then
    clone_github_repo "$src" "$workdir"
  else
    [[ -n "$tools_pid" ]] && wait "$tools_pid" || true
    die "source not found or invalid GitHub spec: $src"
  fi
  if [[ -n "$tools_pid" ]]; then
    wait "$tools_pid" || die "tool installation failed"
    export PATH="$HOME/.local/bin:$PATH"
  fi
  echo "ready: $workdir (edit files then run: bash cloud-bootstrap.sh pack $workdir)"
  (( run_digest == 1 )) && cmd_digest "$workdir"
  return 0
}

cmd_pack() {
  local workdir="${1:-/tmp/devbridge-work}"
  local out="${2:-$(date -u +%Y%m%d-%H%M%S)-cloud.patch}"
  [[ -d "$workdir/.git" ]] || die "not a DevBridge workdir: $workdir (run init first)"
  git -C "$workdir" add -A
  if git -C "$workdir" diff --cached --quiet; then
    git -C "$workdir" reset -q
    die "no changes detected in $workdir"
  fi
  git -C "$workdir" diff --cached --no-color > "$out"
  git -C "$workdir" reset -q
  local bytes
  bytes=$(wc -c < "$out" | tr -d ' ')
  (( bytes > 0 )) || die "generated patch is empty"
  (( bytes <= MAX_PATCH_BYTES )) || die "patch too large: ${bytes}B > ${MAX_PATCH_BYTES}B"
  git -C "$workdir" apply --check --reverse "$out" || die "generated patch failed reverse-apply check"
  echo "created: $out (${bytes}B) -> upload to DevBridge/<Repo>/outbox/"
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

cmd_status() {
  local workdir="${1:-/tmp/devbridge-work}"
  [[ -d "$workdir/.git" ]] || die "not a DevBridge workdir: $workdir"
  git -C "$workdir" status --short
  git -C "$workdir" diff --stat
}

cmd_drive() {
  local sub="${1:-}"
  shift || true
  local api_url="${DEVBRIDGE_API_URL:-}" api_token="${DEVBRIDGE_API_TOKEN:-}"
  [[ -n "$api_url" && -n "$api_token" ]] || die "set DEVBRIDGE_API_URL and DEVBRIDGE_API_TOKEN first"
  command -v curl >/dev/null 2>&1 || die "curl is required"
  command -v python3 >/dev/null 2>&1 || die "python3 is required"

  case "$sub" in
    ls)
      local rel="${1:-}"
      # shellcheck disable=SC2016
  curl -fsSL --connect-timeout 10 --max-time 60 -G "$api_url" \
        --data-urlencode "token=$api_token" \
        --data-urlencode "action=list" \
        --data-urlencode "path=$rel" | python3 -c '
import json, sys
d = json.load(sys.stdin)
if not d.get("ok"): sys.exit("error: " + str(d.get("error", "unknown")))
for f in d.get("folders", []): print(f + "/")
for f in d.get("files", []): print(f"{f[\"name\"]}\t{f[\"size\"]}B\t{f[\"updated\"]}")
'
      ;;
    get)
      local rel="${1:-}" out="${2:-}"
      [[ -n "$rel" ]] || die "Usage: drive get <path> [output_file]"
      [[ -n "$out" ]] || out="$(basename "$rel")"
      # shellcheck disable=SC2016
  curl -fsSL --connect-timeout 10 --max-time 60 -G "$api_url" \
        --data-urlencode "token=$api_token" \
        --data-urlencode "action=get" \
        --data-urlencode "path=$rel" | python3 -c '
import base64, json, sys
d = json.load(sys.stdin)
if not d.get("ok"): sys.exit("error: " + str(d.get("error", "unknown")))
data = base64.b64decode(d["content"])
out = sys.argv[1]
with open(out, "wb") as fp: fp.write(data)
print(f"downloaded: {out} ({len(data)}B)")
' "$out"
      ;;
    push)
      local project="${1:-}" patch_file="${2:-}" dispatch="false"
      [[ -n "$project" && -f "$patch_file" ]] || die "Usage: drive push <project> <patch_file> [--dispatch]"
      [[ "${3:-}" == "--dispatch" ]] && dispatch="true"
      local payload
      payload="$(python3 -c '
import base64, json, os, sys
with open(sys.argv[3], "rb") as fp: b64 = base64.b64encode(fp.read()).decode("ascii")
print(json.dumps({"token": sys.argv[1], "action": "push_patch", "project": sys.argv[2], "name": os.path.basename(sys.argv[3]), "encoding": "base64", "content": b64, "dispatch": sys.argv[4] == "true"}))
' "$api_token" "$project" "$patch_file" "$dispatch")"
      curl -fsSL --connect-timeout 10 --max-time 60 -X POST -H "Content-Type: application/json" \
        --data-binary "$payload" "$api_url" | python3 -c '
import json, sys
d = json.load(sys.stdin)
if not d.get("ok"): sys.exit("error: " + str(d.get("error", "unknown")))
print(f"uploaded: {d[\"project\"]}/outbox/{d[\"name\"]} ({d[\"size\"]}B, dispatched={d[\"dispatched\"]})")
'
      ;;
    *)
      die "Usage: bash cloud-bootstrap.sh drive <ls [path]|get <path> [out]|push <project> <patch> [--dispatch]>"
      ;;
  esac
}

cmd_gh_token() {
  local project="${1:-}"
  [[ -n "$project" ]] || die "Usage: eval \"\$(bash cloud-bootstrap.sh gh-token <project>)\""
  local api_url="${DEVBRIDGE_API_URL:-}" api_token="${DEVBRIDGE_API_TOKEN:-}"
  [[ -n "$api_url" && -n "$api_token" ]] || die "set DEVBRIDGE_API_URL and DEVBRIDGE_API_TOKEN first"
  command -v curl >/dev/null 2>&1 || die "curl is required"
  command -v python3 >/dev/null 2>&1 || die "python3 is required"

  # shellcheck disable=SC2016
  curl -fsSL --connect-timeout 10 --max-time 60 -G "$api_url" \
    --data-urlencode "token=$api_token" \
    --data-urlencode "action=gh_token" \
    --data-urlencode "project=$project" | python3 -c '
import json, shlex, sys
d = json.load(sys.stdin)
if not d.get("ok"): sys.exit("error: " + str(d.get("error", "unknown")))
tok = shlex.quote(d["token"])
print(f"export GH_TOKEN={tok}")
print(f"export GITHUB_TOKEN={tok}")
print("git config --global credential.helper '\''!f() { echo username=x-access-token; echo password=$GH_TOKEN; }; f'\''")
print(f"# issued 1h token for {d[\"repo\"]} (expires {d[\"expires_at\"]})", file=sys.stderr)
'
}

case "${1:-}" in
  init) shift; cmd_init "$@" ;;
  ready) shift; cmd_ready "$@" ;;
  digest) shift; cmd_digest "$@" ;;
  pack) shift; cmd_pack "$@" ;;
  drive) shift; cmd_drive "$@" ;;
  gh-token) shift; cmd_gh_token "$@" ;;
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
    echo "Usage: bash cloud-bootstrap.sh <init|ready|digest|pack|drive|tools|status> [args...]" >&2
    exit 1
    ;;
esac
