"""Append-only JSONL journal for sends, broadcasts and updates."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import paths

EVENTS_FILENAME = "events.jsonl"


def _utc_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def append_event(state_dir: Path, event: dict) -> None:
    """Append one JSON object to state/events.jsonl with a UTC timestamp."""
    if not isinstance(event, dict):
        raise TypeError("journal event must be a mapping")
    state = Path(state_dir)
    paths.ensure_dir(state)
    record = dict(event)
    record["ts"] = _utc_timestamp()
    line = json.dumps(record, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    data = (line + "\n").encode("utf-8")
    events_path = state / EVENTS_FILENAME

    fd = os.open(
        events_path,
        os.O_WRONLY | os.O_CREAT | os.O_APPEND,
        0o600,
    )
    try:
        with os.fdopen(fd, "ab") as handle:
            handle.write(data)
    except BaseException:
        try:
            os.close(fd)
        except OSError:
            pass
        raise

    try:
        if os.name != "nt":
            os.chmod(events_path, 0o600)
    except OSError:
        pass


def read_events(state_dir: Path) -> list[dict[str, Any]]:
    """Read all valid JSON object lines from state/events.jsonl."""
    events_path = Path(state_dir) / EVENTS_FILENAME
    if not events_path.exists():
        return []
    try:
        text = events_path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"journal is not valid UTF-8: {events_path}") from exc
    events: list[dict[str, Any]] = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"invalid JSON in journal {events_path} at line {line_number}"
            ) from exc
        if not isinstance(parsed, dict):
            raise ValueError(
                f"journal line {line_number} in {events_path} must be a JSON object"
            )
        events.append(parsed)
    return events
