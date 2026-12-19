"""Channel registry with lazy adapter loading."""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

from .base import Capabilities, ChannelError, Limits

CHANNEL_NAMES = ("telegram", "mail", "bitrix24", "firefox")

_ADAPTER_TARGETS = {
    "telegram": (".telegram", "TelegramChannel"),
    "mail": (".mail", "MailChannel"),
    "bitrix24": (".bitrix24", "Bitrix24Channel"),
    "firefox": (".firefox", "FirefoxChannel"),
}


def get_channel(name: str) -> Any:
    """Return the adapter instance for name, or raise ChannelError."""
    if name not in CHANNEL_NAMES:
        raise ChannelError(f"unknown channel: {name}")
    module_name, class_name = _ADAPTER_TARGETS[name]
    full_name = f"{__name__}{module_name}"
    try:
        module = importlib.import_module(module_name, __name__)
    except ModuleNotFoundError as exc:
        if exc.name == full_name:
            raise ChannelError(f"channel not implemented: {name}") from exc
        raise
    adapter_class = getattr(module, class_name, None)
    if adapter_class is None:
        raise ChannelError(f"channel not implemented: {name}")
    return adapter_class()


def validate_address(channel: str, address: dict[str, Any]) -> list[str]:
    """Validate an address through its adapter when the adapter is available.

    Unknown or not-yet-implemented channels have no schema to check here, so
    the address book keeps loading while later adapters are still absent.
    """
    try:
        adapter = get_channel(channel)
    except ChannelError:
        return []
    return adapter.validate_address(address)


def validate_target(channel: str, target: dict[str, Any]) -> list[str]:
    """Validate a target through its adapter when the adapter is available."""
    try:
        adapter = get_channel(channel)
    except ChannelError:
        return []
    return adapter.validate_target(target)


def channel_limits(name: str, config: dict[str, Any], config_root: Path) -> Limits:
    return get_channel(name).limits(config, config_root)


def channel_capabilities(name: str) -> Capabilities:
    return get_channel(name).capabilities()


def channel_configuration_problem(
    name: str, config: dict[str, Any], config_root: Path
) -> str | None:
    return get_channel(name).configuration_problem(config, config_root)
