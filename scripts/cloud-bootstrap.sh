#!/usr/bin/env bash
# DevBridge Linux Cloud Bootstrap (Cloud Antigravity / Gemini Task / AI Studio Build)
# Usage:
#   bash cloud-bootstrap.sh init <latest-main.zip> [workdir] [--tools slim|core|minimal|full]
#   bash cloud-bootstrap.sh pack [workdir] [output.patch]
#   bash cloud-bootstrap.sh tools [slim|core|minimal|full]
#   bash cloud-bootstrap.sh status [workdir]
set -euo pipefail

MAX_PATCH_BYTES="${DEVBRIDGE_MAX_PATCH_BYTES:-5242880}"
TOOLS_REPO="https://github.com/kohama13135/antigravity-cloud-tools"
TOOLS_RAW="https://raw.githubusercontent.com/kohama13135/antigravity-cloud-tools/main/install.sh"

die() { echo "error: $*" >&2; exit 1; }

install_tools() {
  local mode="${1:-slim}"
  export PATH="$HOME/.local/bin:$PATH"
  if command -v rg >/dev/null 2>&1 && command -v git-brief >/dev/null 2>&1; then
    echo "antigravity-cloud-tools already installed in $HOME/.local/bin"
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
  local workdir="/tmp/devbridge-work" tools_mode=""
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --tools) tools_mode="${2:-slim}"; shift 2 ;;
      *) workdir="$1"; shift ;;
    esac
  done
  [[ -n "$tools_mode" ]] && install_tools "$tools_mode"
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
  tools) shift; install_tools "${1:-slim}" ;;
  status) shift; cmd_status "$@" ;;
  *)
    echo "Usage: bash cloud-bootstrap.sh <init|pack|tools|status> [args...]" >&2
    exit 1
    ;;
esac
