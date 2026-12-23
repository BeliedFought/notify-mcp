"""Configuration loading, canonical paths and secret resolution."""

from __future__ import annotations

import configparser
import copy
import json
import math
import os
import re
from pathlib import Path
from typing import Any

from . import paths

APP_NAME_FALLBACK = "notify-mcp"
APP_VERSION_FALLBACK = "dev"

PROJECT_ROOT: Path = paths.config_dir()
DATA_DIR: Path = paths.data_dir()
STATE_DIR: Path = paths.state_dir()
ENV_PATH: Path = PROJECT_ROOT / ".env"
CONFIG_PATH: Path = PROJECT_ROOT / "config" / "config.ini"


class ConfigError(Exception):
    """Raised when config/config.ini is unreadable or has invalid fields."""


class SecretError(Exception):
    """Raised when a secret cannot be resolved; never contains the value."""


def _load_env_file(path: Path) -> None:
    """Load simple KEY=VALUE lines into the process environment without overriding it."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


def _read_app_identity() -> tuple[str, str]:
    if not CONFIG_PATH.is_file():
        return APP_NAME_FALLBACK, APP_VERSION_FALLBACK
    parser = configparser.ConfigParser(
        interpolation=None, inline_comment_prefixes=(";", "#")
    )
    try:
        parser.read(CONFIG_PATH, encoding="utf-8")
    except (configparser.Error, OSError, UnicodeError):
        return APP_NAME_FALLBACK, APP_VERSION_FALLBACK
    name = parser.get("app", "name", fallback="").strip()
    version = parser.get("app", "version", fallback="").strip()
    return name or APP_NAME_FALLBACK, version or APP_VERSION_FALLBACK


_load_env_file(ENV_PATH)
APP_NAME, APP_VERSION = _read_app_identity()

# Canonical ConfigParser view for callers that follow the core template.
config = configparser.ConfigParser(
    interpolation=None, inline_comment_prefixes=(";", "#")
)
if CONFIG_PATH.is_file():
    try:
        config.read(CONFIG_PATH, encoding="utf-8")
    except (configparser.Error, OSError, UnicodeError):
        pass


CHANNEL_TYPES = ("mail", "telegram", "bitrix24", "firefox")
MAX_CHANNELS_PER_TYPE = 99
CHANNEL_ID_PATTERN = re.compile(r"^(mail|telegram|bitrix24|firefox)-(0[1-9]|[1-9][0-9])$")


def channel_type(channel_id: Any) -> str | None:
    """Return the channel type of a numbered id, or None when invalid."""
    if not isinstance(channel_id, str):
        return None
    match = CHANNEL_ID_PATTERN.match(channel_id)
    return match.group(1) if match else None


def channel_number(channel_id: str) -> int:
    return int(channel_id.rsplit("-", 1)[1])


def channel_id(kind: str, number: int) -> str:
    if kind not in CHANNEL_TYPES:
        raise ConfigError(f"unknown channel type: {kind}")
    if not 1 <= number <= MAX_CHANNELS_PER_TYPE:
        raise ConfigError(
            f"channel number for {kind} must be between 1 and {MAX_CHANNELS_PER_TYPE}"
        )
    return f"{kind}-{number:02d}"


def default_channel_config(kind: str, channel: str | None = None) -> dict[str, Any]:
    """Built-in fields of one numbered channel instance."""
    suffix = channel or f"{kind}-01"
    if kind == "mail":
        return {
            "enabled": True,
            "host": "smtp.yandex.ru",
            "port": 465,
            "security": "ssl",
            "username": "",
            "from": "",
            "password_file": f"secrets/{suffix}-password",
        }
    if kind == "telegram":
        return {
            "enabled": True,
            "token_file": f"secrets/{suffix}-token",
        }
    if kind == "bitrix24":
        return {
            "enabled": True,
            "webhook_file": f"secrets/{suffix}-webhook",
            "rate_limit_per_sec": 1.0,
            "upload_folder_id": "",
        }
    if kind == "firefox":
        return {
            "enabled": True,
            "profiles_root": "",
            "timeout_seconds": 5,
        }
    raise ConfigError(f"unknown channel type: {kind}")


def default_counters() -> dict[str, int]:
    return {kind: 0 for kind in CHANNEL_TYPES}


def default_config() -> dict[str, Any]:
    return {
        "channels": {},
        "counters": default_counters(),
        "attachments": {
            "allowed_roots": [],
            "max_file_bytes": 26214400,
            "max_total_bytes": 26214400,
        },
        "broadcast": {
            "rate_limit_per_sec": 1.0,
        },
        "update": {
            "auto": True,
            "check_interval_hours": 6,
            "repo_url": "https://github.com/BeliedFought/notify-mcp.git",
            "ref": "refs/heads/master",
        },
    }


def _render_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return ", ".join(str(item) for item in value)
    return str(value)


def config_ini_text(cfg: dict[str, Any]) -> str:
    """Render config.ini for the numbered channel schema."""
    lines = [
        "[app]",
        f"name = {APP_NAME_FALLBACK}",
        "version = 0.1.0",
        "language = en",
        "",
        "[counters]",
    ]
    counters = cfg.get("counters") or default_counters()
    for kind in CHANNEL_TYPES:
        lines.append(f"{kind} = {counters.get(kind, 0)}")
    for channel in sorted((cfg.get("channels") or {}).keys()):
        settings = cfg["channels"][channel]
        lines += ["", f"[channels.{channel}]"]
        for key, value in settings.items():
            lines.append(f"{key} = {_render_value(value)}")
    attachments = cfg.get("attachments") or {}
    lines += [
        "",
        "[attachments]",
        f"allowed_roots = {_render_value(attachments.get('allowed_roots', []))}",
        f"max_file_bytes = {attachments.get('max_file_bytes', 26214400)}",
        f"max_total_bytes = {attachments.get('max_total_bytes', 26214400)}",
        "",
        "[broadcast]",
        f"rate_limit_per_sec = {(cfg.get('broadcast') or {}).get('rate_limit_per_sec', 1.0)}",
    ]
    update = cfg.get("update") or {}
    lines += [
        "",
        "[update]",
        f"auto = {_render_value(update.get('auto', True))}",
        f"check_interval_hours = {update.get('check_interval_hours', 6)}",
        f"repo_url = {update.get('repo_url', 'https://github.com/BeliedFought/notify-mcp.git')}",
        f"ref = {update.get('ref', 'refs/heads/master')}",
        "",
    ]
    return "\n".join(lines)


def default_config_ini_text() -> str:
    """Render the canonical clean config/config.ini template."""
    return config_ini_text(default_config())


def write_config(config_root: Path, cfg: dict[str, Any]) -> Path:
    """Atomically write the canonical config.ini with mode 0600."""
    target = Path(config_root) / "config" / "config.ini"
    return paths.ensure_private_file(target, config_ini_text(cfg))


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _require_bool(value: Any, field: str) -> None:
    if not isinstance(value, bool):
        raise ConfigError(f"{field} must be a boolean")


def _require_str(value: Any, field: str) -> None:
    if not isinstance(value, str):
        raise ConfigError(f"{field} must be a string")


def _require_int(value: Any, field: str, minimum: int = 0, maximum: int | None = None) -> None:
    if not _is_int(value):
        raise ConfigError(f"{field} must be an integer")
    if value < minimum or (maximum is not None and value > maximum):
        if maximum is not None:
            raise ConfigError(f"{field} must be between {minimum} and {maximum}")
        raise ConfigError(f"{field} must be >= {minimum}")


def _require_rate(value: Any, field: str) -> None:
    if not _is_number(value):
        raise ConfigError(f"{field} must be a number")
    if value <= 0:
        raise ConfigError(f"{field} must be > 0")


def _validate_channels(channels: dict[str, Any]) -> None:
    if not isinstance(channels, dict):
        raise ConfigError("channels must be an object")
    for cid, settings in channels.items():
        kind = channel_type(cid)
        if kind is None:
            raise ConfigError(
                f"channels.{cid}: invalid channel id; expected <type>-NN "
                f"(types: {', '.join(CHANNEL_TYPES)}; NN 01..{MAX_CHANNELS_PER_TYPE})"
            )
        label = f"channels.{cid}"
        if not isinstance(settings, dict):
            raise ConfigError(f"{label} must be an object")
        _require_bool(settings.get("enabled"), f"{label}.enabled")
        if kind == "mail":
            _require_str(settings.get("host"), f"{label}.host")
            _require_int(settings.get("port"), f"{label}.port", minimum=1, maximum=65535)
            _require_str(settings.get("security"), f"{label}.security")
            _require_str(settings.get("username"), f"{label}.username")
            _require_str(settings.get("from"), f"{label}.from")
            _require_str(settings.get("password_file"), f"{label}.password_file")
        elif kind == "telegram":
            _require_str(settings.get("token_file"), f"{label}.token_file")
        elif kind == "bitrix24":
            _require_str(settings.get("webhook_file"), f"{label}.webhook_file")
            _require_rate(settings.get("rate_limit_per_sec"), f"{label}.rate_limit_per_sec")
            _require_str(settings.get("upload_folder_id"), f"{label}.upload_folder_id")
        elif kind == "firefox":
            _require_str(settings.get("profiles_root"), f"{label}.profiles_root")
            _require_rate(settings.get("timeout_seconds"), f"{label}.timeout_seconds")


def _validate_counters(counters: dict[str, Any]) -> None:
    if not isinstance(counters, dict):
        raise ConfigError("counters must be an object")
    for key, value in counters.items():
        if key not in CHANNEL_TYPES:
            raise ConfigError(f"counters.{key}: unknown channel type")
        _require_int(value, f"counters.{key}", minimum=0, maximum=MAX_CHANNELS_PER_TYPE)


def _merge_section(defaults: dict[str, Any], override: Any, field: str) -> dict[str, Any]:
    if not isinstance(override, dict):
        raise ConfigError(f"{field} must be an object")
    merged = copy.deepcopy(defaults)
    merged.update(copy.deepcopy(override))
    return merged


def _parse_bool(raw: str, field: str) -> bool:
    text = raw.strip().lower()
    if text == "true":
        return True
    if text == "false":
        return False
    raise ConfigError(f"{field} must be a boolean")


def _parse_int(raw: str, field: str) -> int:
    try:
        return int(raw.strip())
    except (TypeError, ValueError):
        raise ConfigError(f"{field} must be an integer") from None


def _parse_number(raw: str, field: str) -> float:
    try:
        value = float(raw.strip())
    except (TypeError, ValueError):
        raise ConfigError(f"{field} must be a number") from None
    if not math.isfinite(value):
        raise ConfigError(f"{field} must be a number")
    return value


def _parse_string_list(raw: str) -> list[str]:
    values = []
    for line in raw.replace(",", "\n").splitlines():
        item = line.strip()
        if item:
            values.append(item)
    return values


def _convert_option(default: Any, raw: str, field: str) -> Any:
    if isinstance(default, bool):
        return _parse_bool(raw, field)
    if isinstance(default, int) and not isinstance(default, bool):
        return _parse_int(raw, field)
    if isinstance(default, (int, float)) and not isinstance(default, bool):
        return _parse_number(raw, field)
    if isinstance(default, list):
        return _parse_string_list(raw)
    return raw.strip()


def _load_ini(config_file: Path) -> dict[str, Any]:
    parser = configparser.ConfigParser(
        interpolation=None, inline_comment_prefixes=(";", "#")
    )
    try:
        with config_file.open("r", encoding="utf-8") as handle:
            parser.read_file(handle)
    except (OSError, UnicodeError, configparser.Error) as exc:
        raise ConfigError(
            f"cannot read {config_file}: {type(exc).__name__}"
        ) from exc

    result = copy.deepcopy(default_config())
    channels = result["channels"]
    known_sections = {"app", "counters", "attachments", "broadcast", "update"}
    for section in parser.sections():
        if section in known_sections:
            continue
        if not section.startswith("channels."):
            raise ConfigError(f"unknown config section: [{section}]")
        cid = section.split(".", 1)[1].strip()
        kind = channel_type(cid)
        if kind is None:
            raise ConfigError(
                f"channels.{cid}: invalid channel id; expected <type>-NN "
                f"(types: {', '.join(CHANNEL_TYPES)}; NN 01..{MAX_CHANNELS_PER_TYPE})"
            )
        defaults = default_channel_config(kind, cid)
        values = parser[section]
        for key in values:
            if key not in defaults:
                raise ConfigError(f"channels.{cid}.{key}: unknown field")
            defaults[key] = _convert_option(
                defaults[key], values[key], f"channels.{cid}.{key}"
            )
        channels[cid] = defaults

    if parser.has_section("counters"):
        for key, raw in parser["counters"].items():
            if key not in CHANNEL_TYPES:
                raise ConfigError(f"counters.{key}: unknown channel type")
            result["counters"][key] = _parse_int(raw, f"counters.{key}")

    section_map = {
        "attachments": result["attachments"],
        "broadcast": result["broadcast"],
        "update": result["update"],
    }
    for section, target in section_map.items():
        if not parser.has_section(section):
            continue
        values = parser[section]
        for key in values:
            if key not in target:
                raise ConfigError(f"{section}.{key}: unknown field")
            target[key] = _convert_option(
                target[key], values[key], f"{section}.{key}"
            )

    _validate_channels(result["channels"])
    _validate_counters(result["counters"])
    attachments = result["attachments"]
    roots = attachments.get("allowed_roots")
    if not isinstance(roots, list) or any(not isinstance(item, str) for item in roots):
        raise ConfigError("attachments.allowed_roots must be a list of strings")
    _require_int(attachments.get("max_file_bytes"), "attachments.max_file_bytes")
    _require_int(attachments.get("max_total_bytes"), "attachments.max_total_bytes")
    _require_rate(result["broadcast"].get("rate_limit_per_sec"), "broadcast.rate_limit_per_sec")
    _require_bool(result["update"].get("auto"), "update.auto")
    hours = result["update"].get("check_interval_hours")
    if not _is_number(hours):
        raise ConfigError("update.check_interval_hours must be a number")
    if hours <= 0:
        raise ConfigError("update.check_interval_hours must be > 0")
    _require_str(result["update"].get("repo_url"), "update.repo_url")
    _require_str(result["update"].get("ref"), "update.ref")
    return result


def _load_legacy_json(config_file: Path) -> dict[str, Any]:
    try:
        raw = json.loads(config_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"cannot read {config_file}: {type(exc).__name__}") from exc
    except json.JSONDecodeError as exc:
        raise ConfigError(
            f"invalid JSON in {config_file} at line {exc.lineno} column {exc.colno}"
        ) from exc
    if not isinstance(raw, dict):
        raise ConfigError("config root must be an object")

    defaults = default_config()
    result: dict[str, Any] = copy.deepcopy(raw)

    if "channels" in raw:
        channels_raw = raw["channels"]
        if not isinstance(channels_raw, dict):
            raise ConfigError("channels must be an object")
        channels: dict[str, Any] = {}
        for name, value in channels_raw.items():
            kind = channel_type(name)
            if kind is None:
                raise ConfigError(
                    f"channels.{name}: invalid channel id; expected <type>-NN "
                    f"(types: {', '.join(CHANNEL_TYPES)}; NN 01..{MAX_CHANNELS_PER_TYPE})"
                )
            if not isinstance(value, dict):
                raise ConfigError(f"channels.{name} must be an object")
            merged = default_channel_config(kind, name)
            for key, item in value.items():
                if key not in merged:
                    raise ConfigError(f"channels.{name}.{key}: unknown field")
                merged[key] = copy.deepcopy(item)
            channels[name] = merged
        result["channels"] = channels
    else:
        result["channels"] = copy.deepcopy(defaults["channels"])
    if "counters" in raw:
        counters_raw = raw["counters"]
        if not isinstance(counters_raw, dict):
            raise ConfigError("counters must be an object")
        counters = default_counters()
        for key, value in counters_raw.items():
            if key not in CHANNEL_TYPES:
                raise ConfigError(f"counters.{key}: unknown channel type")
            counters[key] = value
        result["counters"] = counters
    else:
        result["counters"] = default_counters()
    _validate_channels(result["channels"])
    _validate_counters(result["counters"])

    if "attachments" in raw:
        attachments = _merge_section(
            defaults["attachments"], raw["attachments"], "attachments"
        )
    else:
        attachments = copy.deepcopy(defaults["attachments"])
    roots = attachments.get("allowed_roots")
    if not isinstance(roots, list) or any(not isinstance(item, str) for item in roots):
        raise ConfigError("attachments.allowed_roots must be a list of strings")
    _require_int(attachments.get("max_file_bytes"), "attachments.max_file_bytes")
    _require_int(attachments.get("max_total_bytes"), "attachments.max_total_bytes")
    result["attachments"] = attachments

    if "broadcast" in raw:
        broadcast = _merge_section(defaults["broadcast"], raw["broadcast"], "broadcast")
    else:
        broadcast = copy.deepcopy(defaults["broadcast"])
    _require_rate(broadcast.get("rate_limit_per_sec"), "broadcast.rate_limit_per_sec")
    result["broadcast"] = broadcast

    if "update" in raw:
        update = _merge_section(defaults["update"], raw["update"], "update")
    else:
        update = copy.deepcopy(defaults["update"])
    _require_bool(update.get("auto"), "update.auto")
    hours = update.get("check_interval_hours")
    if not _is_number(hours):
        raise ConfigError("update.check_interval_hours must be a number")
    if hours <= 0:
        raise ConfigError("update.check_interval_hours must be > 0")
    _require_str(update.get("repo_url"), "update.repo_url")
    _require_str(update.get("ref"), "update.ref")
    result["update"] = update

    return result


def load_config(config_root: Path | None = None) -> dict[str, Any]:
    root = Path(config_root) if config_root is not None else paths.config_dir()
    config_file = root / "config" / "config.ini"
    if config_file.exists():
        return _load_ini(config_file)
    legacy_file = root / "config.json"
    if legacy_file.exists():
        return _load_legacy_json(legacy_file)
    return default_config()


def resolve_secret(
    settings: dict[str, Any],
    key: str,
    config_root: Path,
    env_var: str = "",
) -> str:
    if env_var:
        env_value = os.environ.get(env_var, "")
        if env_value:
            stripped = env_value.strip()
            if not stripped:
                raise SecretError(f"secret environment variable is empty: {env_var}")
            return stripped
    if not isinstance(settings, dict):
        raise SecretError(f"settings for {key} must be an object")
    raw_path = settings.get(key)
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise SecretError(f"missing secret file setting: {key}")
    candidate = Path(raw_path).expanduser()
    if not candidate.is_absolute():
        candidate = Path(config_root) / candidate
    problem = paths.private_file_problem(candidate)
    if problem is not None:
        raise SecretError(problem)
    try:
        text = candidate.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise SecretError(f"cannot read secret file: {candidate}") from exc
    value = text.strip()
    if not value:
        raise SecretError(f"secret file is empty: {candidate}")
    return value
