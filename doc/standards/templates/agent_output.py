"""Canonical helper for the `agent` output format.

Implements `doc/standards/cli_output_standards.md` section 01.04: compact
English facts for an agent reading a script's stdout, no timestamp, no
markers, no color, no locale.

Each skill package that uses the format copies this file byte-identically to
`<skill>/scripts/agent_output.py`. Edit only the canonical copy in
`doc/standards/templates/`; never edit a package copy.
"""

import sys
from typing import NoReturn


def _force_utf8_streams() -> None:
    """Write UTF-8 agent output regardless of the host console code page.

    A Windows OpenSSH logon runs Python on the OEM code page (cp866/cp1251);
    a path or a name outside it raised UnicodeEncodeError and killed the run
    before the fact could be reported. The agent format is read as UTF-8.
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


_force_utf8_streams()


def _clean(value: object) -> str:
    """Return one-line text: empty or None becomes `-`, line breaks become spaces."""
    text = "-" if value is None else str(value)
    if text == "":
        text = "-"
    return text.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")


def say(key: object, value: object) -> None:
    """Print one `Key: value` fact line to stdout."""
    label = _clean(key)
    if label:
        label = label[0].upper() + label[1:]
    print(f"{label}: {_clean(value)}")


def summary(operation: str, **counts: object) -> None:
    """Print the optional `Operation: 22 repos, 21 updated` summary line.

    Keyword order is preserved and labels are not inflected: pass invariant
    count nouns or adjectives such as `repos`, `updated`, `failed`. At least
    one count is required; a call without counts is a usage error.

    Raises:
        SystemExit: no count was passed (usage error, code 2).
    """
    if not counts:
        error("summary requires at least one count", 2)
    parts = [f"{_clean(count)} {_clean(label)}" for label, count in counts.items()]
    print(f"{_clean(operation)}: {', '.join(parts)}")


def failed(obj: object, reason: object) -> None:
    """Print one `- object - failed (reason)` batch failure line to stdout."""
    print(f"- {_clean(obj)} - failed ({_clean(reason)})")


def report_path(path: object) -> None:
    """Print one `Report: path` line to stdout."""
    print(f"Report: {_clean(path)}")


def error(text: object, code: int = 1) -> NoReturn:
    """Print `error: text` to stderr and exit with the given code.

    Raises:
        SystemExit: always, with the given code.
    """
    print(f"error: {_clean(text)}", file=sys.stderr)
    raise SystemExit(code)
