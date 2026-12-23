"""User-facing secret provisioning for numbered notify-mcp channels.

Follows the repository secret provisioning standard: hidden double-entry input,
confirmation before replacing or clearing, one-line stdin input in scripts,
atomic 0600 files in a 0700 directory, and status output that never includes
the secret value.
"""

from __future__ import annotations

import getpass
import os
import stat
import sys
from pathlib import Path
from typing import Any, TextIO

from . import config as config_mod
from . import paths


class SecretStoreError(Exception):
    """Raised when a secret file cannot be read or written safely."""


_SECRET_FIELDS = {
    "mail": "password_file",
    "telegram": "token_file",
    "bitrix24": "webhook_file",
}


def secret_field(channel_id: str) -> str:
    kind = config_mod.channel_type(channel_id)
    if kind is None:
        raise SecretStoreError(f"invalid channel id: {channel_id}")
    field = _SECRET_FIELDS.get(kind)
    if field is None:
        raise SecretStoreError(f"channel {channel_id} ({kind}) has no secret")
    return field


def _channel_entry(root: Path, channel_id: str) -> tuple[str, dict[str, Any], Path]:
    cfg = config_mod.load_config(root)
    settings = cfg.get("channels", {}).get(channel_id)
    if not isinstance(settings, dict):
        raise SecretStoreError(f"unknown channel: {channel_id}")
    field = secret_field(channel_id)
    raw = settings.get(field)
    if not isinstance(raw, str) or not raw.strip():
        raise SecretStoreError(f"channels.{channel_id}.{field} is not set")
    candidate = Path(raw.strip()).expanduser()
    if not candidate.is_absolute():
        candidate = Path(root) / candidate
    target = candidate.resolve()
    secrets_root = (Path(root) / "secrets").resolve()
    try:
        target.relative_to(secrets_root)
    except ValueError:
        raise SecretStoreError(
            f"secret file must live under {secrets_root}: {target}"
        ) from None
    return field, settings, target


def _mode_text(path: Path) -> str:
    try:
        return oct(stat.S_IMODE(os.lstat(path).st_mode))[2:].zfill(4)
    except OSError:
        return ""


def _entry_status(root: Path, channel_id: str, target: Path) -> dict[str, Any]:
    base = {
        "channel": channel_id,
        "type": config_mod.channel_type(channel_id),
        "path": str(target.relative_to(root.resolve()))
        if target.is_relative_to(root.resolve()) else str(target),
    }
    if not os.path.lexists(target):
        return {**base, "state": "missing", "mode": "", "configured": False}
    try:
        info = os.lstat(target)
    except OSError:
        return {**base, "state": "invalid", "mode": "", "configured": False}
    mode = _mode_text(target)
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        return {**base, "state": "invalid", "mode": mode, "configured": False,
                "problem": "secret file is not a regular file"}
    if os.name != "nt" and (stat.S_IMODE(info.st_mode) & 0o077):
        return {**base, "state": "invalid", "mode": mode, "configured": False,
                "problem": "secret file permissions must be 0600 or stricter"}
    try:
        text = target.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {**base, "state": "invalid", "mode": mode, "configured": False,
                "problem": "cannot read secret file"}
    if text.strip():
        return {**base, "state": "filled", "mode": mode, "configured": True}
    return {**base, "state": "empty", "mode": mode, "configured": False,
            "problem": "secret file is empty"}


def status(root: Path, channel_id: str | None = None) -> dict[str, Any]:
    """Return secret file state without reading values into output."""
    root_path = Path(root)
    cfg = config_mod.load_config(root_path)
    names = (
        [channel_id]
        if channel_id is not None
        else sorted(cfg.get("channels", {}).keys())
    )
    entries = []
    for name in names:
        if config_mod.channel_type(name) is None:
            raise SecretStoreError(f"invalid channel id: {name}")
        if name not in cfg.get("channels", {}):
            raise SecretStoreError(f"unknown channel: {name}")
        try:
            _field, _settings, target = _channel_entry(root_path, name)
        except SecretStoreError as exc:
            kind = config_mod.channel_type(name)
            entries.append({
                "channel": name,
                "type": kind,
                "path": "",
                "state": "invalid",
                "mode": "",
                "configured": False,
                "problem": str(exc),
            })
            continue
        entries.append(_entry_status(root_path, name, target))
    if channel_id is not None:
        return {"ok": entries[0]["configured"], "secret": entries[0]}
    return {"ok": all(item["configured"] for item in entries), "secrets": entries}


def _hidden_prompt(prompt: str) -> str:
    return getpass.getpass(prompt)


def _line_prompt(prompt: str) -> str:
    return input(prompt)


def _confirm(prompt: str, reader: Any) -> bool:
    try:
        answer = reader(prompt)
    except (EOFError, KeyboardInterrupt):
        return False
    return str(answer).strip().lower() in ("y", "yes")


def _read_secret_value(empty: bool, stream: TextIO) -> str:
    if empty:
        return ""
    if getattr(stream, "isatty", lambda: False)():
        for attempt in range(2):
            first = _hidden_prompt("Secret: ")
            if first == "":
                if _confirm(
                    "Create an empty 0600 secret file for manual entry? [y/N] ",
                    _line_prompt,
                ):
                    return ""
                continue
            second = _hidden_prompt("Repeat secret: ")
            if first == second:
                return first
            print("Secret inputs do not match", file=sys.stderr)
        raise SecretStoreError("secret inputs do not match")
    line = stream.readline()
    if line == "":
        raise SecretStoreError("no secret value on stdin; use --empty for an empty file")
    value = line.rstrip("\r\n")
    if value.strip() == "":
        raise SecretStoreError(
            "empty secret on stdin; use --empty to create an empty secret file"
        )
    return value


def set_secret(
    root: Path,
    channel_id: str,
    *,
    empty: bool = False,
    stream: TextIO | None = None,
    confirm_reader: Any = None,
) -> dict[str, Any]:
    """Create or replace one channel secret file with hidden input."""
    root_path = Path(root)
    _field, _settings, target = _channel_entry(root_path, channel_id)
    reader = confirm_reader or _line_prompt
    stream = stream or sys.stdin

    if os.path.lexists(target):
        try:
            info = os.lstat(target)
        except OSError as exc:
            raise SecretStoreError(f"cannot access secret file: {type(exc).__name__}") from exc
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
            raise SecretStoreError(f"secret path is not a regular file: {target}")
        if not _confirm(f"Replace existing secret file {target}? [y/N] ", reader):
            return {"ok": False, "cancelled": True, "channel": channel_id,
                    "path": str(target.relative_to(root_path.resolve()))}

    value = _read_secret_value(empty, stream)
    paths.ensure_dir(target.parent)
    paths.ensure_private_file(target, value + "\n" if value else "")
    result = _entry_status(root_path, channel_id, target)
    return {"ok": result["configured"] or (empty and result["state"] == "empty"),
            "channel": channel_id, "type": result["type"],
            "path": result["path"], "state": result["state"], "mode": result["mode"]}


def clear_secret(
    root: Path,
    channel_id: str,
    *,
    yes: bool = False,
    confirm_reader: Any = None,
) -> dict[str, Any]:
    """Remove one channel secret file after explicit confirmation."""
    root_path = Path(root)
    _field, _settings, target = _channel_entry(root_path, channel_id)
    reader = confirm_reader or _line_prompt
    if not os.path.lexists(target):
        return {"ok": True, "channel": channel_id, "state": "missing",
                "path": str(target.relative_to(root_path.resolve()))}
    info = os.lstat(target)
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise SecretStoreError(f"secret path is not a regular file: {target}")
    if not yes and not _confirm(f"Remove secret file {target}? [y/N] ", reader):
        return {"ok": False, "cancelled": True, "channel": channel_id,
                "path": str(target.relative_to(root_path.resolve()))}
    target.unlink()
    return {"ok": True, "channel": channel_id, "state": "missing",
            "path": str(target.relative_to(root_path.resolve()))}
