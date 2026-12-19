#!/usr/bin/env bash
set -euo pipefail

REPO_URL="https://github.com/BeliedFought/notify-mcp.git"
REF="refs/heads/main"

for cmd in git python3 curl tar; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
        echo "missing required command: $cmd" >&2
        exit 1
    fi
done

SHA="$(git ls-remote "$REPO_URL" "$REF" | awk '{print $1; exit}')"
if [ -z "$SHA" ]; then
    echo "cannot resolve remote ref: $REF" >&2
    exit 1
fi

TMP_DIR="$(mktemp -d)"
cleanup() {
    rm -rf "$TMP_DIR"
}
trap cleanup EXIT

ARCHIVE="$TMP_DIR/notify-mcp.tar.gz"
URL="https://github.com/BeliedFought/notify-mcp/archive/${SHA}.tar.gz"
curl -fsSL "$URL" -o "$ARCHIVE"

mkdir -p "$TMP_DIR/src"
tar -xzf "$ARCHIVE" -C "$TMP_DIR/src"
ROOT="$(find "$TMP_DIR/src" -mindepth 1 -maxdepth 1 -type d | head -n 1)"
if [ -z "$ROOT" ] || [ ! -f "$ROOT/scripts/install_local.py" ]; then
    echo "unexpected archive layout" >&2
    exit 1
fi

python3 "$ROOT/scripts/install_local.py" --source "$ROOT" --sha "$SHA"
