"""Shared channel adapter contract, capabilities and result records."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..attachments import Attachment


class ChannelError(Exception):
    """Raised when a channel adapter cannot validate or deliver a message."""


@dataclass
class Capabilities:
    subject: bool
    attachments: bool
    formatting: str
    url: bool = False


@dataclass
class Limits:
    max_file_bytes: int
    max_total_bytes: int


@dataclass
class OutboundMessage:
    text: str
    subject: str = ""
    url: str = ""
    attachments: list[Attachment] = field(default_factory=list)
    format: str = "plain"


@dataclass
class Destination:
    channel: str
    address: dict[str, Any]
    label: str
    recipient_id: str | None = None
    recipient_name: str = ""


@dataclass
class DeliveryResult:
    channel: str
    destination: str
    status: str
    detail: str = ""
    message_ids: list[str] = field(default_factory=list)


DELIVERY_STATUSES = ("ok", "failed", "skipped")
