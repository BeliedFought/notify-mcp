"""Firefox bookmarks channel adapter writing to a closed profile's places.sqlite."""

from __future__ import annotations

import configparser
import hashlib
import math
import os
import secrets
import shutil
import sqlite3
import sys
import time
import urllib.parse
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .. import paths
from .base import (
    Capabilities,
    ChannelError,
    DeliveryResult,
    Limits,
    OutboundMessage,
)

PROFILES_ROOT_ENV_VAR = "NOTIFY_MCP_FIREFOX_PROFILES_ROOT"
DEFAULT_TIMEOUT_SECONDS = 5
VALID_ROOTS = ("other", "menu", "toolbar", "mobile")
ROOT_GUIDS = {
    "other": "unfiled_____",
    "menu": "menu________",
    "toolbar": "toolbar_____",
    "mobile": "mobile______",
}
LOCK_NAMES = ("lock", "parent.lock")
GUID_ALPHABET = (
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_"
)
GUID_LENGTH = 12
REQUIRED_TABLES = ("moz_bookmarks", "moz_places")


def _settings(config: dict[str, Any], channel_id: str | None = None) -> dict[str, Any] | None:
    if not isinstance(config, dict):
        return None
    channels = config.get("channels")
    if not isinstance(channels, dict):
        return None
    if channel_id is not None:
        settings = channels.get(channel_id)
        return settings if isinstance(settings, dict) else None
    for cid in sorted(channels):
        if isinstance(cid, str) and cid.startswith("firefox-") and isinstance(channels[cid], dict):
            return channels[cid]
    return None


def generate_guid() -> str:
    return "".join(secrets.choice(GUID_ALPHABET) for _ in range(GUID_LENGTH))


def _has_control(value: str) -> bool:
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in value)


def _url_problem(url: Any) -> str | None:
    if not isinstance(url, str) or not url:
        return "Firefox bookmark url is required"
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in url):
        return "Firefox bookmark url must not contain whitespace or control characters"
    if not (url.startswith("http://") or url.startswith("https://")):
        return "Firefox bookmark url must start with http:// or https://"
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError:
        return "Firefox bookmark url is invalid"
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return "Firefox bookmark url must include a scheme and host"
    return None


def _normalize_title(title: Any) -> str:
    if not isinstance(title, str):
        raise ChannelError("Firefox bookmark title is required")
    stripped = title.strip()
    if not stripped:
        raise ChannelError("Firefox bookmark title is required")
    if _has_control(stripped):
        raise ChannelError(
            "Firefox bookmark title must not contain control characters"
        )
    return stripped


def _folder_path_errors(folder_path: Any) -> list[str]:
    if not isinstance(folder_path, list):
        return ["folder_path must be a list of folder titles"]
    errors: list[str] = []
    for index, item in enumerate(folder_path):
        if not isinstance(item, str):
            errors.append(f"folder_path[{index}] must be a string")
            continue
        if not item.strip():
            errors.append(f"folder_path[{index}] must be a non-empty string")
        if "/" in item or "\\" in item:
            errors.append(
                f"folder_path[{index}] must not contain path separators"
            )
        if _has_control(item):
            errors.append(
                f"folder_path[{index}] must not contain control characters"
            )
    return errors


def _safe_expanduser(path: Path) -> Path:
    try:
        return path.expanduser()
    except RuntimeError:
        return path


def _home_dir() -> Path:
    env_names = ("USERPROFILE", "HOME") if os.name == "nt" else ("HOME",)
    for name in env_names:
        value = os.environ.get(name, "")
        if value.strip():
            return Path(value.strip())
    try:
        return Path.home()
    except RuntimeError:
        return Path(".")


def profiles_root(
    config: dict[str, Any], config_root: Path, channel_id: str | None = None
) -> Path:
    settings = _settings(config, channel_id)
    if settings is None:
        raise ChannelError(f"channels.{channel_id or 'firefox'} must be an object")
    env_name = (
        "NOTIFY_MCP_" + channel_id.upper().replace("-", "_") + "_PROFILES_ROOT"
        if channel_id else PROFILES_ROOT_ENV_VAR
    )
    env_value = os.environ.get(env_name, "")
    if env_value.strip():
        return _safe_expanduser(Path(env_value.strip()))
    raw = settings.get("profiles_root", "")
    if raw is None:
        raw = ""
    if not isinstance(raw, str):
        raise ChannelError(f"channels.{channel_id or 'firefox'}.profiles_root must be a string")
    if raw.strip():
        candidate = _safe_expanduser(Path(raw.strip()))
        if not candidate.is_absolute():
            candidate = Path(config_root) / candidate
        return candidate
    if os.name == "nt":
        appdata = os.environ.get("APPDATA", "")
        if appdata.strip():
            base = _safe_expanduser(Path(appdata.strip()))
        else:
            base = _home_dir() / "AppData" / "Roaming"
        return base / "Mozilla" / "Firefox"
    if sys.platform == "darwin":
        return _home_dir() / "Library" / "Application Support" / "Firefox"
    return _home_dir() / ".mozilla" / "firefox"


def _timeout_seconds(settings: dict[str, Any], label: str = "channels.firefox") -> float:
    value = settings.get("timeout_seconds", DEFAULT_TIMEOUT_SECONDS)
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value <= 0
    ):
        raise ChannelError(
            f"{label}.timeout_seconds must be a positive number"
        )
    return float(value)


@dataclass
class _ProfileEntry:
    section: str
    name: str
    raw_path: str
    directory: Path
    default: bool
    last_component: str


def _last_component(raw_path: str) -> str:
    normalized = raw_path.replace("\\", "/").rstrip("/")
    return normalized.split("/")[-1]


def _available_profiles(profiles: list[_ProfileEntry]) -> str:
    if not profiles:
        return "none"
    labels = []
    for profile in profiles:
        if profile.name:
            labels.append(f"{profile.name} ({profile.raw_path})")
        else:
            labels.append(profile.raw_path)
    return ", ".join(labels)


def _read_profiles(root: Path) -> tuple[list[_ProfileEntry], list[str]]:
    ini_path = root / "profiles.ini"
    if not ini_path.is_file():
        raise ChannelError(f"Firefox profiles.ini not found: {ini_path}")
    parser = configparser.ConfigParser(interpolation=None)
    try:
        with ini_path.open("r", encoding="utf-8") as handle:
            parser.read_file(handle)
    except (OSError, UnicodeDecodeError, configparser.Error) as exc:
        raise ChannelError(
            f"cannot read Firefox profiles.ini: {type(exc).__name__}"
        ) from None

    profiles: list[_ProfileEntry] = []
    install_defaults: list[str] = []
    for section in parser.sections():
        options = parser[section]
        lower = section.lower()
        if lower.startswith("profile"):
            raw_path = (options.get("Path") or "").strip()
            if not raw_path:
                continue
            name = (options.get("Name") or "").strip()
            is_relative = (options.get("IsRelative") or "1").strip() != "0"
            default = (options.get("Default") or "0").strip() == "1"
            raw = _safe_expanduser(Path(raw_path))
            if is_relative:
                directory = root / raw
            else:
                directory = raw
            profiles.append(
                _ProfileEntry(
                    section=section,
                    name=name,
                    raw_path=raw_path,
                    directory=directory,
                    default=default,
                    last_component=_last_component(raw_path),
                )
            )
        elif lower.startswith("install"):
            default_dir = (options.get("Default") or "").strip()
            if default_dir:
                install_defaults.append(default_dir)
    return profiles, install_defaults


def _validate_profile_dir(
    profile: _ProfileEntry, profiles: list[_ProfileEntry]
) -> Path:
    if not profile.directory.is_dir():
        raise ChannelError(
            "Firefox profile directory not found: "
            f"{profile.directory}; available profiles: "
            f"{_available_profiles(profiles)}"
        )
    if not (profile.directory / "places.sqlite").is_file():
        raise ChannelError(
            f"Firefox profile {profile.name or profile.raw_path} has no "
            f"places.sqlite at {profile.directory / 'places.sqlite'}; "
            f"available profiles: {_available_profiles(profiles)}"
        )
    return profile.directory


def resolve_profile(root: Path, name: str) -> Path:
    root = Path(root)
    profiles, install_defaults = _read_profiles(root)
    requested = name.strip() if isinstance(name, str) else ""

    chosen: _ProfileEntry | None = None
    if requested in ("", "default"):
        for profile in profiles:
            if profile.default:
                chosen = profile
                break
        if chosen is None:
            for default_dir in install_defaults:
                candidate = _safe_expanduser(Path(default_dir))
                if not candidate.is_absolute():
                    candidate = root / candidate
                for profile in profiles:
                    if profile.raw_path == default_dir or profile.directory == candidate:
                        chosen = profile
                        break
                if chosen is not None:
                    break
        if chosen is None and profiles:
            chosen = profiles[0]
        if chosen is None:
            raise ChannelError(
                f"no Firefox profiles configured in {root / 'profiles.ini'}"
            )
    else:
        for profile in profiles:
            if requested in (
                profile.raw_path,
                profile.name,
                profile.last_component,
            ):
                chosen = profile
                break
        if chosen is None:
            candidate = _safe_expanduser(Path(requested))
            for profile in profiles:
                if profile.directory == candidate or str(profile.directory) == requested:
                    chosen = profile
                    break
        if chosen is None:
            raise ChannelError(
                f"Firefox profile not found: {requested}; available profiles: "
                f"{_available_profiles(profiles)}"
            )
    return _validate_profile_dir(chosen, profiles)


def check_profile_lock(profile_dir: Path) -> str | None:
    profile_dir = Path(profile_dir)
    for lock_name in LOCK_NAMES:
        lock_path = profile_dir / lock_name
        if os.path.lexists(lock_path):
            return (
                f"Firefox profile lock exists: {lock_name}; "
                "close Firefox before adding bookmarks"
            )
    return None


def _reverse_host(url: str) -> str:
    try:
        host = urllib.parse.urlsplit(url).hostname or ""
    except ValueError:
        host = ""
    return host[::-1]


def _url_hash(url: str) -> int:
    digest = hashlib.sha256(url.encode("utf-8")).digest()
    value = int.from_bytes(digest[:8], "big", signed=True)
    if value == 0:
        value = 1
    return value


def _table_names(conn: sqlite3.Connection, table: str) -> set[str]:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return {str(row[1]) for row in rows}


def _rollback(conn: sqlite3.Connection | None) -> None:
    if conn is None:
        return
    try:
        conn.execute("ROLLBACK")
    except sqlite3.Error:
        pass


def add_bookmark(
    db_path: Path,
    root: str,
    folder_path: list[str],
    url: str,
    title: str,
    backup_path: Path,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
) -> tuple[str, str]:
    db_path = Path(db_path)
    backup_path = Path(backup_path)
    if root not in ROOT_GUIDS:
        raise ChannelError(
            "root must be one of: " + ", ".join(VALID_ROOTS)
        )
    folder_errors = _folder_path_errors(folder_path)
    if folder_errors:
        raise ChannelError("; ".join(folder_errors))
    url_problem = _url_problem(url)
    if url_problem is not None:
        raise ChannelError(url_problem)
    clean_title = _normalize_title(title)
    if (
        isinstance(timeout_seconds, bool)
        or not isinstance(timeout_seconds, (int, float))
        or not math.isfinite(timeout_seconds)
        or timeout_seconds <= 0
    ):
        raise ChannelError("timeout_seconds must be a positive number")

    if not db_path.is_file():
        raise ChannelError(f"Firefox places database not found: {db_path}")
    try:
        paths.ensure_dir(backup_path.parent)
        shutil.copy2(db_path, backup_path)
    except OSError as exc:
        raise ChannelError(
            f"cannot back up Firefox places database: {type(exc).__name__}"
        ) from None

    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(
            str(db_path),
            timeout=float(timeout_seconds),
            isolation_level=None,
        )
        conn.execute("BEGIN IMMEDIATE")

        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
            " AND name IN ('moz_bookmarks', 'moz_places')"
        ).fetchall()
        found = {str(row[0]) for row in rows}
        missing = [name for name in REQUIRED_TABLES if name not in found]
        if missing:
            raise ChannelError(
                "Firefox places database is missing required tables: "
                + ", ".join(missing)
            )

        root_row = conn.execute(
            "SELECT id FROM moz_bookmarks WHERE guid=? AND type=2",
            (ROOT_GUIDS[root],),
        ).fetchone()
        if root_row is None:
            raise ChannelError(f"Firefox bookmark root not found: {root}")
        parent_id = int(root_row[0])

        now_us = int(time.time() * 1_000_000)
        for folder_title in folder_path:
            row = conn.execute(
                "SELECT id FROM moz_bookmarks WHERE parent=? AND type=2"
                " AND title=? ORDER BY id ASC LIMIT 1",
                (parent_id, folder_title),
            ).fetchone()
            if row is not None:
                parent_id = int(row[0])
                continue
            position = conn.execute(
                "SELECT COALESCE(MAX(position), -1) + 1 FROM moz_bookmarks"
                " WHERE parent=?",
                (parent_id,),
            ).fetchone()[0]
            cursor = conn.execute(
                "INSERT INTO moz_bookmarks"
                " (type, parent, position, title, dateAdded, lastModified,"
                " guid, syncStatus, syncChangeCounter)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    2,
                    parent_id,
                    int(position),
                    folder_title,
                    now_us,
                    now_us,
                    generate_guid(),
                    1,
                    1,
                ),
            )
            parent_id = int(cursor.lastrowid)

        duplicate = conn.execute(
            "SELECT b.id FROM moz_bookmarks b"
            " JOIN moz_places p ON p.id=b.fk"
            " WHERE b.type=1 AND b.parent=? AND p.url=? LIMIT 1",
            (parent_id, url),
        ).fetchone()
        if duplicate is not None:
            conn.execute("ROLLBACK")
            return "skipped", "bookmark already exists"

        place_row = conn.execute(
            "SELECT id FROM moz_places WHERE url=? ORDER BY id ASC LIMIT 1",
            (url,),
        ).fetchone()
        if place_row is not None:
            place_id = int(place_row[0])
        else:
            payload: dict[str, Any] = {
                "url": url,
                "title": clean_title,
                "rev_host": _reverse_host(url),
                "frecency": 1,
                "guid": generate_guid(),
                "url_hash": _url_hash(url),
                "dateAdded": now_us,
                "lastModified": now_us,
                "syncStatus": 1,
                "syncChangeCounter": 1,
            }
            existing = _table_names(conn, "moz_places")
            if "url" not in existing:
                raise ChannelError(
                    "Firefox places database moz_places table has no url column"
                )
            columns = [column for column in payload if column in existing]
            placeholders = ", ".join("?" for _ in columns)
            cursor = conn.execute(
                f"INSERT INTO moz_places ({', '.join(columns)})"
                f" VALUES ({placeholders})",
                [payload[column] for column in columns],
            )
            place_id = int(cursor.lastrowid)

        position = conn.execute(
            "SELECT COALESCE(MAX(position), -1) + 1 FROM moz_bookmarks"
            " WHERE parent=?",
            (parent_id,),
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO moz_bookmarks"
            " (type, fk, parent, position, title, dateAdded, lastModified,"
            " guid, syncStatus, syncChangeCounter)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                1,
                place_id,
                parent_id,
                int(position),
                clean_title,
                now_us,
                now_us,
                generate_guid(),
                1,
                1,
            ),
        )
        conn.execute("COMMIT")
        return "ok", "bookmark added"
    except ChannelError:
        _rollback(conn)
        raise
    except sqlite3.Error as exc:
        _rollback(conn)
        raise ChannelError(
            f"Firefox places database error: {type(exc).__name__}"
        ) from None
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass


class FirefoxChannel:
    name = "firefox"

    def __init__(self, channel_id: str | None = None) -> None:
        self.channel_id = channel_id or "firefox-01"
        self.name = self.channel_id

    def _label(self) -> str:
        return f"channels.{self.channel_id or 'firefox'}"

    def capabilities(self) -> Capabilities:
        return Capabilities(
            subject=False,
            attachments=False,
            formatting="plain",
            url=True,
        )

    def limits(self, config: dict[str, Any], config_root: Path) -> Limits:
        return Limits(max_file_bytes=0, max_total_bytes=0)

    def configuration_problem(
        self, config: dict[str, Any], config_root: Path
    ) -> str | None:
        settings = _settings(config, self.channel_id)
        if settings is None:
            return f"{self._label()} must be an object"
        if settings.get("enabled") is False:
            return "firefox channel is disabled"
        try:
            root = profiles_root(config, config_root, self.channel_id)
        except ChannelError as exc:
            return str(exc)
        if not root.is_dir():
            return f"Firefox profiles root is not a directory: {root}"
        return None

    def validate_address(self, address: dict[str, Any]) -> list[str]:
        return ["firefox channel accepts targets only"]

    def validate_target(self, target: dict[str, Any]) -> list[str]:
        if not isinstance(target, dict):
            return ["target must be an object"]
        errors: list[str] = []
        from ..config import channel_type as _channel_type
        if _channel_type(target.get("channel")) != "firefox":
            errors.append("channel must reference a firefox-NN channel")
        if target.get("kind") != "folder":
            errors.append("kind must be 'folder'")
        if "profile" in target and not isinstance(target.get("profile"), str):
            errors.append("profile must be a string")
        if "root" in target:
            root = target.get("root")
            if not isinstance(root, str) or root not in VALID_ROOTS:
                errors.append(
                    "root must be one of: " + ", ".join(VALID_ROOTS)
                )
        if "folder_path" in target:
            errors.extend(_folder_path_errors(target.get("folder_path")))
        return errors

    def send(
        self,
        address: dict[str, Any],
        message: OutboundMessage,
        config: dict[str, Any],
        config_root: Path,
    ) -> DeliveryResult:
        target_errors = self.validate_target(address)
        if target_errors:
            raise ChannelError("; ".join(target_errors))

        settings = _settings(config, self.channel_id)
        if settings is None:
            raise ChannelError(f"{self._label()} must be an object")
        if settings.get("enabled") is False:
            raise ChannelError("firefox channel is disabled")
        if message.attachments:
            raise ChannelError("firefox channel does not support attachments")

        url = message.url if isinstance(message.url, str) else ""
        if not url.strip():
            raise ChannelError("firefox channel requires a non-empty url")
        url_problem = _url_problem(url)
        if url_problem is not None:
            raise ChannelError(url_problem)
        title = _normalize_title(
            message.text if isinstance(message.text, str) else ""
        )
        timeout = _timeout_seconds(settings, self._label())

        root = profiles_root(config, config_root, self.channel_id)
        if not root.is_dir():
            raise ChannelError(f"Firefox profiles root is not a directory: {root}")
        profile_name = address.get("profile", "")
        profile_name = (
            profile_name.strip() if isinstance(profile_name, str) else ""
        )
        profile_dir = resolve_profile(root, profile_name)
        lock_reason = check_profile_lock(profile_dir)
        if lock_reason is not None:
            raise ChannelError(lock_reason)

        root_name = address.get("root", "other")
        folder_path = list(address.get("folder_path", []))
        backup_path = (
            paths.state_dir()
            / "firefox-backups"
            / f"{profile_dir.name}-places.sqlite.bak"
        )
        status, detail = add_bookmark(
            profile_dir / "places.sqlite",
            root_name,
            folder_path,
            url,
            title,
            backup_path,
            timeout_seconds=timeout,
        )
        profile_label = profile_name or "default"
        destination = (
            f"{self.channel_id}:{profile_label}:{root_name}:/{'/'.join(folder_path)}"
        )
        return DeliveryResult(
            channel=self.channel_id or "firefox",
            destination=destination,
            status=status,
            detail=detail,
            message_ids=[],
        )
