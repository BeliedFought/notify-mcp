"""Per-machine address book loading and validation."""

from __future__ import annotations

import importlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]*$")

_KINDS = ("recipients", "targets", "lists")
_RECIPIENT_KEYS = frozenset({"name", "active", "addresses"})
_LIST_KEYS = frozenset({"name", "channels", "targets", "members"})
_MEMBER_KEYS = frozenset({"channels", "active"})


class DirectoryError(Exception):
    """Raised when the address book contains validation errors."""


@dataclass
class Recipient:
    id: str
    name: str
    active: bool
    addresses: list[dict[str, Any]]


@dataclass
class TargetEntity:
    id: str
    name: str
    channel: str
    kind: str
    raw: dict[str, Any]


@dataclass
class ListEntity:
    id: str
    name: str
    channels: list[str]
    targets: list[str]
    members: dict[str, dict[str, Any]]


@dataclass
class AddressBook:
    recipients: dict[str, Recipient]
    targets: dict[str, TargetEntity]
    lists: dict[str, ListEntity]
    config_root: Path


def _err(path: Path, field: str, message: str) -> str:
    if field:
        return f"{path}: {field}: {message}"
    return f"{path}: {message}"


def _adapter_module() -> Any | None:
    try:
        return importlib.import_module("notify_mcp.channels")
    except ImportError:
        return None


def _load_json_object(path: Path, errors: list[str]) -> dict[str, Any] | None:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        errors.append(_err(path, "", f"cannot read file: {type(exc).__name__}"))
        return None
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        errors.append(
            _err(
                path,
                "",
                f"invalid JSON at line {exc.lineno} column {exc.colno}",
            )
        )
        return None
    if not isinstance(raw, dict):
        errors.append(_err(path, "root", "must be an object"))
        return None
    return raw


def _parse_string_list(
    path: Path,
    field: str,
    value: Any,
    errors: list[str],
) -> list[str] | None:
    if not isinstance(value, list):
        errors.append(_err(path, field, "must be a list of strings"))
        return None
    result: list[str] = []
    ok = True
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item:
            errors.append(
                _err(path, f"{field}[{index}]", "must be a non-empty string")
            )
            ok = False
            continue
        result.append(item)
    return result if ok else None


def _adapter_problems(validator: Any, channel: str, payload: dict[str, Any]) -> list[str]:
    try:
        problems = validator(channel, payload)
    except Exception as exc:  # noqa: BLE001 - surface adapter errors as validation errors
        return [str(exc) or type(exc).__name__]
    if not problems:
        return []
    if isinstance(problems, str):
        return [problems]
    return [str(problem) for problem in problems]


def _parse_recipient(
    id_: str,
    path: Path,
    raw: dict[str, Any],
    validate_address: Any | None,
    errors: list[str],
) -> Recipient | None:
    before = len(errors)
    for key in sorted(raw):
        if key not in _RECIPIENT_KEYS:
            errors.append(_err(path, key, "unknown field"))

    name = raw.get("name", id_)
    if not isinstance(name, str):
        errors.append(_err(path, "name", "must be a string"))
        name = id_
    active = raw.get("active", True)
    if not isinstance(active, bool):
        errors.append(_err(path, "active", "must be a boolean"))
        active = True

    addresses: list[dict[str, Any]] = []
    if "addresses" not in raw:
        errors.append(_err(path, "addresses", "is required"))
    else:
        raw_addresses = raw["addresses"]
        if not isinstance(raw_addresses, list):
            errors.append(_err(path, "addresses", "must be a list"))
        elif not raw_addresses:
            errors.append(_err(path, "addresses", "must not be empty"))
        else:
            for index, item in enumerate(raw_addresses):
                field = f"addresses[{index}]"
                if not isinstance(item, dict):
                    errors.append(_err(path, field, "must be an object"))
                    continue
                channel = item.get("channel")
                item_ok = True
                if not isinstance(channel, str) or not channel:
                    errors.append(
                        _err(path, f"{field}.channel", "must be a non-empty string")
                    )
                    item_ok = False
                if "active" in item and not isinstance(item["active"], bool):
                    errors.append(_err(path, f"{field}.active", "must be a boolean"))
                    item_ok = False
                normalized = dict(item)
                normalized.setdefault("active", True)
                if item_ok and validate_address is not None:
                    problems = _adapter_problems(
                        validate_address, channel, dict(normalized)
                    )
                    for problem in problems:
                        errors.append(
                            _err(path, field, f"channel {channel}: {problem}")
                        )
                    if problems:
                        item_ok = False
                if item_ok:
                    addresses.append(normalized)

    if len(errors) != before:
        return None
    return Recipient(id=id_, name=name, active=active, addresses=addresses)


def _parse_target(
    id_: str,
    path: Path,
    raw: dict[str, Any],
    validate_target: Any | None,
    errors: list[str],
) -> TargetEntity | None:
    before = len(errors)
    name = raw.get("name", id_)
    if not isinstance(name, str):
        errors.append(_err(path, "name", "must be a string"))
        name = id_
    channel = raw.get("channel")
    if not isinstance(channel, str) or not channel:
        errors.append(_err(path, "channel", "must be a non-empty string"))
        channel = ""
    kind = raw.get("kind")
    if not isinstance(kind, str) or not kind:
        errors.append(_err(path, "kind", "must be a non-empty string"))
        kind = ""

    if validate_target is not None and channel and len(errors) == before:
        problems = _adapter_problems(validate_target, channel, dict(raw))
        for problem in problems:
            errors.append(_err(path, "target", f"channel {channel}: {problem}"))

    if len(errors) != before:
        return None
    return TargetEntity(
        id=id_,
        name=name,
        channel=channel,
        kind=kind,
        raw=dict(raw),
    )


def _parse_list(
    id_: str,
    path: Path,
    raw: dict[str, Any],
    recipient_ids: set[str],
    target_ids: set[str],
    errors: list[str],
) -> ListEntity | None:
    before = len(errors)
    for key in sorted(raw):
        if key not in _LIST_KEYS:
            errors.append(_err(path, key, "unknown field"))

    name = raw.get("name", id_)
    if not isinstance(name, str):
        errors.append(_err(path, "name", "must be a string"))
        name = id_

    channels: list[str] = []
    if "channels" in raw:
        parsed = _parse_string_list(path, "channels", raw["channels"], errors)
        if parsed is not None:
            channels = parsed

    targets: list[str] = []
    if "targets" in raw:
        raw_targets = raw["targets"]
        if not isinstance(raw_targets, list):
            errors.append(_err(path, "targets", "must be a list of target ids"))
        else:
            seen: set[str] = set()
            for index, item in enumerate(raw_targets):
                field = f"targets[{index}]"
                if not isinstance(item, str) or not item:
                    errors.append(_err(path, field, "must be a non-empty string"))
                    continue
                if not ID_PATTERN.fullmatch(item):
                    errors.append(_err(path, field, f"invalid target id '{item}'"))
                    continue
                if item in seen:
                    errors.append(_err(path, field, f"duplicate target id '{item}'"))
                    continue
                seen.add(item)
                if item not in target_ids:
                    errors.append(_err(path, field, f"unknown target id '{item}'"))
                    continue
                targets.append(item)

    members: dict[str, dict[str, Any]] = {}
    if "members" in raw:
        raw_members = raw["members"]
        if not isinstance(raw_members, dict):
            errors.append(_err(path, "members", "must be an object"))
        else:
            for member_id, member_raw in raw_members.items():
                field = f"members.{member_id}"
                if not isinstance(member_id, str) or not ID_PATTERN.fullmatch(member_id):
                    errors.append(
                        _err(path, field, f"invalid recipient id '{member_id}'")
                    )
                    continue
                if member_id not in recipient_ids:
                    errors.append(
                        _err(path, field, f"unknown recipient id '{member_id}'")
                    )
                    continue
                if not isinstance(member_raw, dict):
                    errors.append(_err(path, field, "must be an object"))
                    continue
                for key in sorted(member_raw):
                    if key not in _MEMBER_KEYS:
                        errors.append(_err(path, f"{field}.{key}", "unknown field"))
                member_channels: list[str] = []
                if "channels" in member_raw:
                    parsed = _parse_string_list(
                        path, f"{field}.channels", member_raw["channels"], errors
                    )
                    if parsed is not None:
                        member_channels = parsed
                member_active = member_raw.get("active", True)
                if not isinstance(member_active, bool):
                    errors.append(
                        _err(path, f"{field}.active", "must be a boolean")
                    )
                    member_active = True
                members[member_id] = {
                    "channels": member_channels,
                    "active": member_active,
                }

    if len(errors) != before:
        return None
    return ListEntity(
        id=id_,
        name=name,
        channels=channels,
        targets=targets,
        members=members,
    )


def _scan(config_root: Path) -> tuple[AddressBook, list[str]]:
    root = Path(config_root)
    directory_root = root / "directory"
    errors: list[str] = []

    adapter = _adapter_module()
    validate_address = getattr(adapter, "validate_address", None) if adapter else None
    validate_target = getattr(adapter, "validate_target", None) if adapter else None
    if not callable(validate_address):
        validate_address = None
    if not callable(validate_target):
        validate_target = None

    kind_entries: dict[str, list[tuple[str, Path]]] = {kind: [] for kind in _KINDS}
    kind_ids: dict[str, set[str]] = {kind: set() for kind in _KINDS}
    seen_ids: dict[str, Path] = {}

    if directory_root.exists() and not directory_root.is_dir():
        errors.append(_err(directory_root, "directory", "must be a directory"))
    elif directory_root.is_dir():
        for kind in _KINDS:
            kind_dir = directory_root / kind
            if not kind_dir.exists():
                continue
            if not kind_dir.is_dir():
                errors.append(_err(kind_dir, "directory", "must be a directory"))
                continue
            try:
                entries = sorted(kind_dir.iterdir(), key=lambda item: item.name)
            except OSError as exc:
                errors.append(
                    _err(
                        kind_dir,
                        "",
                        f"cannot list directory: {type(exc).__name__}",
                    )
                )
                continue
            for entry in entries:
                if entry.suffix != ".json":
                    continue
                if not entry.is_file():
                    errors.append(_err(entry, "id", "must be a regular file"))
                    continue
                stem = entry.stem
                if not ID_PATTERN.fullmatch(stem):
                    errors.append(
                        _err(
                            entry,
                            "id",
                            f"'{stem}' must match {ID_PATTERN.pattern}",
                        )
                    )
                    continue
                kind_ids[kind].add(stem)
                previous = seen_ids.get(stem)
                if previous is not None:
                    errors.append(
                        _err(
                            entry,
                            "id",
                            f"duplicate id '{stem}' already used by {previous}",
                        )
                    )
                    continue
                seen_ids[stem] = entry
                kind_entries[kind].append((stem, entry))

    recipients: dict[str, Recipient] = {}
    for id_, path in kind_entries["recipients"]:
        raw = _load_json_object(path, errors)
        if raw is None:
            continue
        entity = _parse_recipient(id_, path, raw, validate_address, errors)
        if entity is not None:
            recipients[id_] = entity

    targets: dict[str, TargetEntity] = {}
    for id_, path in kind_entries["targets"]:
        raw = _load_json_object(path, errors)
        if raw is None:
            continue
        entity = _parse_target(id_, path, raw, validate_target, errors)
        if entity is not None:
            targets[id_] = entity

    lists: dict[str, ListEntity] = {}
    for id_, path in kind_entries["lists"]:
        raw = _load_json_object(path, errors)
        if raw is None:
            continue
        entity = _parse_list(
            id_,
            path,
            raw,
            kind_ids["recipients"],
            kind_ids["targets"],
            errors,
        )
        if entity is not None:
            lists[id_] = entity

    book = AddressBook(
        recipients=recipients,
        targets=targets,
        lists=lists,
        config_root=root,
    )
    return book, errors


def validate_directory(config_root: Path) -> list[str]:
    """Return a sorted list of all address book validation errors."""
    _, errors = _scan(config_root)
    return sorted(errors)


def load_directory(config_root: Path) -> AddressBook:
    """Load the address book, raising DirectoryError when it is invalid."""
    book, errors = _scan(config_root)
    if errors:
        raise DirectoryError("; ".join(sorted(errors)))
    return book
