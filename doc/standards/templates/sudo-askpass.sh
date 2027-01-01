#!/bin/sh
# Headless askpass for sudo -A (project_standards.md 05.04, level 3).
# Prints the first line of a user-created 0600 password file; diagnostics go to stderr.
set -eu

pass_file="${SUDO_PASS_FILE:-$HOME/.config/sudo-pass}"

if [ ! -f "$pass_file" ]; then
    echo "askpass: password file not found: $pass_file" >&2
    exit 1
fi
if [ -L "$pass_file" ]; then
    echo "askpass: password file must not be a symlink" >&2
    exit 1
fi
if [ ! -O "$pass_file" ]; then
    echo "askpass: password file must be owned by the current user" >&2
    exit 1
fi
mode="$(stat -c %a "$pass_file")"
if [ "$mode" != "600" ]; then
    echo "askpass: password file must have mode 0600, got $mode" >&2
    exit 1
fi

head -n 1 "$pass_file" | tr -d '\r'
