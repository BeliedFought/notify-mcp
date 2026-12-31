#!/usr/bin/env bash
# Canonical helper for the `agent` output format.
#
# Implements doc/standards/cli_output_standards.md section 01.04: compact
# English facts for an agent reading a script's stdout, no timestamp, no
# markers, no color, no locale.
#
# Each skill package that uses the format copies this file byte-identically to
# <skill>/scripts/agent_output.sh. Edit only the canonical copy in
# doc/standards/templates/; never edit a package copy.
#
# Source this file from a skill script:
#   . "${CLAUDE_SKILL_DIR}/scripts/agent_output.sh"

_agent_clean() {
    local value="${1-}"
    if [[ -z "$value" ]]; then
        value="-"
    fi
    value="${value//$'\r\n'/ }"
    value="${value//$'\r'/ }"
    value="${value//$'\n'/ }"
    printf '%s' "$value"
}

say() {
    local key="${1-}" value="${2-}" first
    key="$(_agent_clean "$key")"
    if [[ -n "$key" ]]; then
        first="$(printf '%s' "${key:0:1}" | tr '[:lower:]' '[:upper:]')"
        key="${first}${key:1}"
    fi
    printf '%s: %s\n' "$key" "$(_agent_clean "$value")"
}

summary() {
    local operation="${1-}"
    # A missing operation leaves nothing to shift; ignore that failure under set -e.
    shift || true
    if [[ "$#" -eq 0 ]]; then
        printf 'error: summary requires at least one count\n' >&2
        return 2
    fi
    operation="$(_agent_clean "$operation")"
    local line="$operation: $(_agent_clean "$1")" part
    shift
    for part in "$@"; do
        line="$line, $(_agent_clean "$part")"
    done
    printf '%s\n' "$line"
}

failed() {
    printf '%s\n' "- $(_agent_clean "${1-}") - failed ($(_agent_clean "${2-}"))"
}

report_path() {
    printf 'Report: %s\n' "$(_agent_clean "${1-}")"
}

error() {
    local text="${1-}" code="${2:-1}"
    printf 'error: %s\n' "$(_agent_clean "$text")" >&2
    exit "$code"
}
