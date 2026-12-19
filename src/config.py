"""Configuration loading, canonical paths and secret resolution."""

from __future__ import annotations

import configparser
import copy
import json
import math
import os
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


def default_config() -> dict[str, Any]:
    return {
        "channels": {
            "telegram": {
                "enabled": True,
                "token_file": "secrets/telegram-token",
            },
            "mail": {
                "enabled": True,
                "host": "smtp.yandex.ru",
                "port": 465,
                "security": "ssl",
                "username": "",
                "from": "",
                "password_file": "secrets/yandex-password",
            },
            "bitrix24": {
                "enabled": True,
                "webhook_file": "secrets/bitrix24-webhook",
                "rate_limit_per_sec": 1.0,
                "upload_folder_id": "",
            },
            "firefox": {
                "enabled": True,
                "profiles_root": "",
                "timeout_seconds": 5,
            },
        },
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


def default_config_ini_text() -> str:
    """Render the canonical config/config.ini example from defaults."""
    return (
        "[app]\n"
        f"name = {APP_NAME_FALLBACK}\n"
        'version = 0.1.0\n'
        "language = en\n\n"
        "[channels.telegram]\n"
        "enabled = true\n"
        "token_file = secrets/telegram-token\n\n"
        "[channels.mail]\n"
        "enabled = true\n"
        "host = smtp.yandex.ru\n"
        "port = 465\n"
        "security = ssl\n"
        "username =\n"
        "from =\n"
        "password_file = secrets/yandex-password\n\n"
        "[channels.bitrix24]\n"
        "enabled = true\n"
        "webhook_file = secrets/bitrix24-webhook\n"
        "rate_limit_per_sec = 1.0\n"
        "upload_folder_id =\n\n"
        "[channels.firefox]\n"
        "enabled = true\n"
        "profiles_root =\n"
        "timeout_seconds = 5\n\n"
        "[attachments]\n"
        "allowed_roots =\n"
        "max_file_bytes = 26214400\n"
        "max_total_bytes = 26214400\n\n"
        "[broadcast]\n"
        "rate_limit_per_sec = 1.0\n\n"
        "[update]\n"
        "auto = true\n"
        "check_interval_hours = 6\n"
        "repo_url = https://github.com/BeliedFought/notify-mcp.git\n"
        "ref = refs/heads/master\n"
    )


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
    telegram = channels.get("telegram")
    if not isinstance(telegram, dict):
        raise ConfigError("channels.telegram must be an object")
    _require_bool(telegram.get("enabled"), "channels.telegram.enabled")
    _require_str(telegram.get("token_file"), "channels.telegram.token_file")

    mail = channels.get("mail")
    if not isinstance(mail, dict):
        raise ConfigError("channels.mail must be an object")
    _require_bool(mail.get("enabled"), "channels.mail.enabled")
    _require_str(mail.get("host"), "channels.mail.host")
    _require_int(mail.get("port"), "channels.mail.port", minimum=1, maximum=65535)
    _require_str(mail.get("security"), "channels.mail.security")
    _require_str(mail.get("username"), "channels.mail.username")
    _require_str(mail.get("from"), "channels.mail.from")
    _require_str(mail.get("password_file"), "channels.mail.password_file")

    bitrix = channels.get("bitrix24")
    if not isinstance(bitrix, dict):
        raise ConfigError("channels.bitrix24 must be an object")
    _require_bool(bitrix.get("enabled"), "channels.bitrix24.enabled")
    _require_str(bitrix.get("webhook_file"), "channels.bitrix24.webhook_file")
    _require_rate(bitrix.get("rate_limit_per_sec"), "channels.bitrix24.rate_limit_per_sec")
    _require_str(bitrix.get("upload_folder_id"), "channels.bitrix24.upload_folder_id")

    firefox = channels.get("firefox")
    if not isinstance(firefox, dict):
        raise ConfigError("channels.firefox must be an object")
    _require_bool(firefox.get("enabled"), "channels.firefox.enabled")
    _require_str(firefox.get("profiles_root"), "channels.firefox.profiles_root")
    _require_rate(firefox.get("timeout_seconds"), "channels.firefox.timeout_seconds")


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
    for section in parser.sections():
        if section.startswith("channels."):
            name = section.split(".", 1)[1].strip()
            if not name:
                continue
            values = parser[section]
            if name in channels:
                defaults = channels[name]
                for key in defaults:
                    if key in values:
                        defaults[key] = _convert_option(
                            defaults[key], values[key], f"channels.{name}.{key}"
                        )
            else:
                channels[name] = {key: value.strip() for key, value in values.items()}

    section_map = {
        "attachments": result["attachments"],
        "broadcast": result["broadcast"],
        "update": result["update"],
    }
    for section, target in section_map.items():
        if not parser.has_section(section):
            continue
        values = parser[section]
        for key in target:
            if key in values:
                target[key] = _convert_option(
                    target[key], values[key], f"{section}.{key}"
                )

    _validate_channels(result["channels"])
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
        channels = copy.deepcopy(defaults["channels"])
        for name, value in channels_raw.items():
            if not isinstance(value, dict):
                raise ConfigError(f"channels.{name} must be an object")
            if name in channels:
                channels[name].update(copy.deepcopy(value))
            else:
                channels[name] = copy.deepcopy(value)
        result["channels"] = channels
    else:
        result["channels"] = copy.deepcopy(defaults["channels"])
    _validate_channels(result["channels"])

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
