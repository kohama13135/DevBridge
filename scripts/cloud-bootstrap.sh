#!/usr/bin/env bash
# DevBridge Linux Cloud Bootstrap (Cloud Antigravity / Gemini Task / AI Studio Build)
# Usage:
#   bash cloud-bootstrap.sh init <latest-main.zip> [workdir] [--tools slim|core] [--bundle <tar.gz>]
#   bash cloud-bootstrap.sh pack [workdir] [output.patch]
#   bash cloud-bootstrap.sh tools [slim|core|<path-to-tar.gz>]
#   bash cloud-bootstrap.sh status [workdir]
set -euo pipefail

MAX_PATCH_BYTES="${DEVBRIDGE_MAX_PATCH_BYTES:-5242880}"
TOOLS_REPO="https://github.com/kohama13135/antigravity-cloud-tools"
TOOLS_RAW="https://raw.githubusercontent.com/kohama13135/antigravity-cloud-tools/main/install.sh"

die() { echo "error: $*" >&2; exit 1; }

install_bundle_tarball() {
  local tarball="$1"
  local bin_dir="${BIN_DIR:-$HOME/.local/bin}"
  local lib_dir="$HOME/.local/lib/ai-kit"
  local skill_dir="$HOME/.agents/skills/cloud-token-tools"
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
  tar -xzf "$tarball" -C "$bin_dir"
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
  echo "installed offline bundle from $tarball into $bin_dir"
}

find_local_bundle() {
  local mode="${1:-core}" script_dir
  script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  local cand
  for cand in \
    "./${mode}-linux-x86_64.tar.gz" \
    "$script_dir/${mode}-linux-x86_64.tar.gz" \
    "$script_dir/../_tools/${mode}-linux-x86_64.tar.gz" \
    "./core-linux-x86_64.tar.gz" \
    "./slim-linux-x86_64.tar.gz"; do
    if [[ -f "$cand" ]]; then
      echo "$cand"
      return 0
    fi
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
    install_bundle_tarball "$bundle"
    return 0
  fi
  local local_bundle
  if local_bundle="$(find_local_bundle "$mode")"; then
    install_bundle_tarball "$local_bundle"
    return 0
  fi
  if command -v curl >/dev/null 2>&1 && curl -fsSL "$TOOLS_RAW" | bash -s -- "--$mode"; then
    echo "installed antigravity-cloud-tools (--$mode)"
  else
    local tmp="/tmp/antigravity-cloud-tools"
    rm -rf "$tmp"
    git clone --depth 1 "$TOOLS_REPO.git" "$tmp"
    bash "$tmp/install.sh" "--$mode"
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

cmd_init() {
  local zip_path="${1:-}"
  [[ -n "$zip_path" && -f "$zip_path" ]] || die "usage: cloud-bootstrap.sh init <latest-main.zip> [workdir] [--tools slim|core]"
  shift
  local workdir="/tmp/devbridge-work" tools_mode="" bundle_path=""
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --tools) tools_mode="${2:-core}"; shift 2 ;;
      --bundle) bundle_path="${2:-}"; tools_mode="${tools_mode:-core}"; shift 2 ;;
      *) workdir="$1"; shift ;;
    esac
  done
  [[ -n "$tools_mode" ]] && install_tools "$tools_mode" "$bundle_path"
  rm -rf "$workdir"
  mkdir -p "$workdir"
  extract_zip "$zip_path" "$workdir"
  git -C "$workdir" init -q -b main
  git -C "$workdir" add -A
  git -C "$workdir" -c user.name="DevBridge" -c user.email="devbridge@local" commit -q -m "snapshot-base"
  echo "ready: $workdir (baseline commit created; edit files then run: bash cloud-bootstrap.sh pack $workdir)"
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

cmd_status() {
  local workdir="${1:-/tmp/devbridge-work}"
  [[ -d "$workdir/.git" ]] || die "not a DevBridge workdir: $workdir"
  git -C "$workdir" status --short
  git -C "$workdir" diff --stat
}

case "${1:-}" in
  init) shift; cmd_init "$@" ;;
  pack) shift; cmd_pack "$@" ;;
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
    echo "Usage: bash cloud-bootstrap.sh <init|pack|tools|status> [args...]" >&2
    exit 1
    ;;
esac
