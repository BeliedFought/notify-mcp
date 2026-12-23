"""Interactive setup wizard for numbered notify-mcp channels."""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Callable, TextIO

from . import config as config_mod
from . import directory, paths, secret_store

ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
SECRET_KINDS = ("mail", "telegram", "bitrix24")


class SetupError(Exception):
    """Raised when setup input or state is invalid."""


def _ask(
    prompt: str,
    reader: Callable[[str], str],
    default: str = "",
) -> str:
    suffix = f" [{default}]" if default else ""
    try:
        answer = reader(f"{prompt}{suffix}: ")
    except EOFError:
        return default
    except KeyboardInterrupt:
        raise SetupError("setup cancelled") from None
    if answer.strip() == "":
        return default
    return answer.strip()


def next_channel_id(cfg: dict[str, Any], kind: str) -> str:
    counters = cfg.setdefault("counters", config_mod.default_counters())
    existing = [
        config_mod.channel_number(cid)
        for cid in cfg.get("channels", {})
        if config_mod.channel_type(cid) == kind
    ]
    current = counters.get(kind, 0)
    if not isinstance(current, int) or isinstance(current, bool):
        current = 0
    number = max([current, *existing]) + 1
    if number > config_mod.MAX_CHANNELS_PER_TYPE:
        raise SetupError(
            f"maximum {config_mod.MAX_CHANNELS_PER_TYPE} {kind} channels reached"
        )
    counters[kind] = number
    return config_mod.channel_id(kind, number)


def _write_recipient(
    root: Path, recipient_id: str, name: str, addresses: list[dict[str, Any]]
) -> Path:
    target = root / "directory" / "recipients" / f"{recipient_id}.json"
    payload = {"name": name, "addresses": addresses}
    return paths.ensure_private_file(
        target, json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    )


def _ask_recipient(
    root: Path,
    cfg: dict[str, Any],
    reader: Callable[[str], str],
    out: TextIO,
) -> bool:
    if _ask("Add an address book recipient now? (y/N)", reader, "n").lower() not in ("y", "yes"):
        return False
    recipient_id = _ask("Recipient id (lowercase, dashes/underscores)", reader)
    if not ID_PATTERN.match(recipient_id):
        out.write("invalid recipient id\n")
        return False
    target = root / "directory" / "recipients" / f"{recipient_id}.json"
    if target.exists():
        if _ask(f"Recipient {recipient_id} exists; replace? (y/N)", reader, "n").lower() not in ("y", "yes"):
            return False
    name = _ask("Recipient name", reader, recipient_id)
    addresses: list[dict[str, Any]] = []
    for cid in sorted(cfg.get("channels", {})):
        kind = config_mod.channel_type(cid)
        if kind == "mail":
            value = _ask(f"Email address for {cid} (blank to skip)", reader)
            if value:
                addresses.append({"channel": cid, "address": value})
        elif kind == "telegram":
            value = _ask(f"Telegram chat id for {cid} (blank to skip)", reader)
            if value:
                addresses.append({"channel": cid, "chat_id": value})
        elif kind == "bitrix24":
            value = _ask(f"Bitrix24 user id for {cid} (blank to skip)", reader)
            if value:
                addresses.append({"channel": cid, "user_id": value})
    if not addresses:
        out.write("no addresses entered; recipient not written\n")
        return False
    _write_recipient(root, recipient_id, name, addresses)
    out.write(f"recipient written: {target}\n")
    return True


def run_setup(
    root: Path,
    *,
    reader: Callable[[str], str] | None = None,
    out: TextIO | None = None,
    reset_config: bool = False,
    empty_secret: Callable[[Path, str], Any] | None = None,
) -> dict[str, Any]:
    """Interact with the user through reader, create channels and files."""
    root = Path(root)
    read = reader or input
    output = out or sys.stdout
    root = paths.ensure_dir(root)
    paths.ensure_dir(root / "secrets")
    paths.ensure_dir(root / "templates")
    for kind in ("recipients", "targets", "lists"):
        paths.ensure_dir(root / "directory" / kind)
    config_file = root / "config" / "config.ini"
    if reset_config or not config_file.exists():
        cfg = config_mod.default_config()
        config_mod.write_config(root, cfg)
    else:
        cfg = config_mod.load_config(root)

    created: list[str] = []
    output.write("notify-mcp channel setup (numbered ids mail-01.., telegram-01.., max 99 per type)\n")
    while True:
        action = _ask("Add channel: mail, telegram, bitrix24, firefox, or done", read, "done").lower()
        if action in ("done", "d", "q", "quit", ""):
            break
        if action in ("mail", "telegram", "bitrix24", "firefox"):
            cid = next_channel_id(cfg, action)
            settings = config_mod.default_channel_config(action, cid)
            if action == "mail":
                username = ""
                while not username:
                    username = _ask("Mail username (full email)", read)
                    if not username:
                        output.write("username is required\n")
                settings["username"] = username
                settings["from"] = _ask("Mail From address", read, username)
            elif action == "firefox":
                settings["profiles_root"] = _ask(
                    "Firefox profiles root (blank for platform default)", read, ""
                )
            cfg["channels"][cid] = settings
            config_mod.write_config(root, cfg)
            created.append(cid)
            output.write(f"channel added: {cid} ({action})\n")
            if action in SECRET_KINDS:
                choice = _ask(
                    f"Secret for {cid}: e=enter now, m=create empty file for manual fill, s=skip",
                    read,
                    "s",
                ).lower()
                if choice in ("e", "enter"):
                    secret_store.set_secret(root, cid)
                    output.write(f"secret entered for {cid}\n")
                elif choice in ("m", "manual", "empty"):
                    if empty_secret is not None:
                        empty_secret(root, cid)
                    else:
                        secret_store.set_secret(root, cid, empty=True)
                    output.write(f"empty secret file created for {cid}\n")
            continue
        output.write("unknown action; use mail, telegram, bitrix24, firefox or done\n")

    config_mod.write_config(root, cfg)
    _ask_recipient(root, cfg, read, output)

    errors: list[str] = []
    try:
        cfg = config_mod.load_config(root)
    except config_mod.ConfigError as exc:
        errors.append(str(exc))
    errors.extend(directory.validate_directory(root))
    for error in errors:
        output.write(f"validation error: {error}\n")
    return {
        "ok": not errors,
        "channels": sorted(cfg.get("channels", {}).keys()),
        "created": created,
        "errors": errors,
    }
