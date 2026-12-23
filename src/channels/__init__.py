"""Channel registry with lazy adapter loading for numbered channel instances."""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

from ..config import CHANNEL_TYPES, channel_type
from .base import Capabilities, ChannelError, Limits

_ADAPTER_TARGETS = {
    "telegram": (".telegram", "TelegramChannel"),
    "mail": (".mail", "MailChannel"),
    "bitrix24": (".bitrix24", "Bitrix24Channel"),
    "firefox": (".firefox", "FirefoxChannel"),
}
# Canonical first instance id of every channel type.
CHANNEL_NAMES = ("telegram-01", "mail-01", "bitrix24-01", "firefox-01")


def get_channel(channel_id: str) -> Any:
    """Return the adapter instance bound to channel_id, or raise ChannelError."""
    kind = channel_type(channel_id)
    if kind is None or kind not in CHANNEL_TYPES:
        raise ChannelError(f"unknown channel: {channel_id}")
    module_name, class_name = _ADAPTER_TARGETS[kind]
    full_name = f"{__name__}{module_name}"
    try:
        module = importlib.import_module(module_name, __name__)
    except ModuleNotFoundError as exc:
        if exc.name == full_name:
            raise ChannelError(f"channel not implemented: {channel_id}") from exc
        raise
    adapter_class = getattr(module, class_name, None)
    if adapter_class is None:
        raise ChannelError(f"channel not implemented: {channel_id}")
    return adapter_class(channel_id)


def validate_address(channel: str, address: dict[str, Any]) -> list[str]:
    """Validate an address through its channel adapter."""
    try:
        adapter = get_channel(channel)
    except ChannelError:
        return [f"unknown channel: {channel}"]
    return adapter.validate_address(address)


def validate_target(channel: str, target: dict[str, Any]) -> list[str]:
    """Validate a target through its channel adapter."""
    try:
        adapter = get_channel(channel)
    except ChannelError:
        return [f"unknown channel: {channel}"]
    return adapter.validate_target(target)


def channel_limits(name: str, config: dict[str, Any], config_root: Path) -> Limits:
    return get_channel(name).limits(config, config_root)


def channel_capabilities(name: str) -> Capabilities:
    return get_channel(name).capabilities()


def channel_configuration_problem(
    name: str, config: dict[str, Any], config_root: Path
) -> str | None:
    return get_channel(name).configuration_problem(config, config_root)
