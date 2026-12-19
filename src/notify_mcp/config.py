"""Configuration loading and secret resolution."""

from __future__ import annotations

import copy
import json
import math
import os
from pathlib import Path
from typing import Any

from . import paths


class ConfigError(Exception):
    """Raised when config.json is unreadable or has invalid fields."""


class SecretError(Exception):
    """Raised when a secret cannot be resolved; never contains the value."""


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
            "ref": "refs/heads/main",
        },
    }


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


def load_config(config_root: Path | None = None) -> dict[str, Any]:
    root = Path(config_root) if config_root is not None else paths.config_dir()
    config_file = root / "config.json"
    if not config_file.exists():
        return default_config()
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
