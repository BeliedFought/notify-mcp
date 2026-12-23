"""Telegram Bot API channel adapter."""

from __future__ import annotations

import http.client
import json
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from ..attachments import Attachment
from ..config import SecretError, resolve_secret
from .base import (
    Capabilities,
    ChannelError,
    DeliveryResult,
    Limits,
    OutboundMessage,
)

DEFAULT_MAX_FILE_BYTES = 50 * 1024 * 1024
DEFAULT_MAX_TOTAL_BYTES = 50 * 1024 * 1024
CAPTION_LIMIT = 1024
REQUEST_TIMEOUT = 30
VALID_TARGET_KINDS = ("channel", "chat")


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
        if isinstance(cid, str) and cid.startswith("telegram-") and isinstance(channels[cid], dict):
            return channels[cid]
    return None


def _sanitize(text: str, token: str) -> str:
    result = str(text)
    if token:
        result = result.replace(token, "***")
        encoded = urllib.parse.quote(token, safe="")
        if encoded != token:
            result = result.replace(encoded, "***")
    return result


def _safe_header_value(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\r", "").replace("\n", "")


def _extract_message_id(payload: Any, method: str) -> str:
    if not isinstance(payload, dict):
        raise ChannelError(f"invalid response from Telegram API for {method}: expected object")
    ok = payload.get("ok")
    result = payload.get("result")
    if ok is False or (ok is not True and not isinstance(result, dict)):
        description = payload.get("description", "unknown error")
        error_code = payload.get("error_code")
        if error_code is not None:
            raise ChannelError(f"Telegram API error {error_code}: {description}")
        raise ChannelError(f"Telegram API error: {description}")
    if not isinstance(result, dict) or "message_id" not in result:
        raise ChannelError(
            f"Telegram API response for {method} is missing result.message_id"
        )
    return str(result["message_id"])


def _http_error_detail(exc: urllib.error.HTTPError) -> str:
    description = ""
    try:
        raw = exc.read()
        if raw:
            payload = json.loads(raw.decode("utf-8"))
            if isinstance(payload, dict):
                value = payload.get("description")
                if isinstance(value, str) and value:
                    description = value
    except Exception:  # noqa: BLE001 - best effort detail only
        description = ""
    finally:
        close = getattr(exc, "close", None)
        if callable(close):
            try:
                close()
            except Exception:  # noqa: BLE001
                pass
    if description:
        return description
    reason = getattr(exc, "reason", "")
    return str(reason) if reason else ""


def _api_call(
    token: str,
    method: str,
    body: bytes,
    content_type: str,
) -> str:
    url = f"https://api.telegram.org/bot{token}/{method}"
    request = urllib.request.Request(url, data=body, method="POST")
    request.add_header("Content-Type", content_type)
    try:
        response = urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT)
    except urllib.error.HTTPError as exc:
        detail = _http_error_detail(exc)
        message = f"Telegram API HTTP error {exc.code}"
        if detail:
            message = f"{message}: {detail}"
        raise ChannelError(_sanitize(message, token)) from None
    except urllib.error.URLError as exc:
        raise ChannelError(
            _sanitize(f"Telegram network error: {exc.reason}", token)
        ) from None
    except OSError as exc:
        raise ChannelError(
            _sanitize(f"Telegram network error: {exc}", token)
        ) from None

    try:
        raw = response.read()
    except (OSError, http.client.HTTPException) as exc:
        raise ChannelError(
            _sanitize(f"Telegram network error: {exc}", token)
        ) from None
    finally:
        close = getattr(response, "close", None)
        if callable(close):
            try:
                close()
            except OSError:
                pass

    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ChannelError(
            _sanitize(
                f"invalid JSON response from Telegram API for {method}", token
            )
        ) from None
    try:
        return _extract_message_id(payload, method)
    except ChannelError as exc:
        raise ChannelError(_sanitize(str(exc), token)) from None


def _form_request(token: str, method: str, fields: dict[str, str]) -> str:
    body = urllib.parse.urlencode(fields).encode("utf-8")
    return _api_call(token, method, body, "application/x-www-form-urlencoded")


def _multipart_body(
    boundary: str,
    fields: list[tuple[str, str]],
    attachment: Attachment,
    data: bytes,
) -> bytes:
    chunks: list[bytes] = []
    for name, value in fields:
        chunks.append(f"--{boundary}\r\n".encode("utf-8"))
        chunks.append(
            f'Content-Disposition: form-data; name="{_safe_header_value(name)}"\r\n\r\n'.encode(
                "utf-8"
            )
        )
        chunks.append(str(value).encode("utf-8"))
        chunks.append(b"\r\n")
    filename = _safe_header_value(attachment.name)
    chunks.append(f"--{boundary}\r\n".encode("utf-8"))
    chunks.append(
        (
            f'Content-Disposition: form-data; name="document"; '
            f'filename="{filename}"\r\n'
        ).encode("utf-8")
    )
    content_type = attachment.content_type or "application/octet-stream"
    chunks.append(f"Content-Type: {content_type}\r\n\r\n".encode("utf-8"))
    chunks.append(data)
    chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks)


def _send_document(
    token: str,
    chat_id: str,
    attachment: Attachment,
    caption: str | None,
) -> str:
    try:
        data = Path(attachment.path).read_bytes()
    except OSError as exc:
        raise ChannelError(
            f"cannot read attachment {attachment.name}: {type(exc).__name__}"
        ) from exc
    boundary = uuid.uuid4().hex
    fields = [("chat_id", chat_id)]
    if caption:
        fields.append(("caption", caption))
    body = _multipart_body(boundary, fields, attachment, data)
    return _api_call(
        token,
        "sendDocument",
        body,
        f"multipart/form-data; boundary={boundary}",
    )


class TelegramChannel:
    name = "telegram"

    def __init__(self, channel_id: str | None = None) -> None:
        self.channel_id = channel_id or "telegram-01"
        self.name = self.channel_id

    def _label(self) -> str:
        return f"channels.{self.channel_id or 'telegram'}"

    def _env_var(self) -> str:
        if not self.channel_id:
            return "NOTIFY_MCP_TELEGRAM_TOKEN"
        return "NOTIFY_MCP_" + self.channel_id.upper().replace("-", "_") + "_TOKEN"

    def capabilities(self) -> Capabilities:
        return Capabilities(
            subject=False,
            attachments=True,
            formatting="plain",
            url=False,
        )

    def limits(self, config: dict[str, Any], config_root: Path) -> Limits:
        return Limits(
            max_file_bytes=DEFAULT_MAX_FILE_BYTES,
            max_total_bytes=DEFAULT_MAX_TOTAL_BYTES,
        )

    def configuration_problem(
        self, config: dict[str, Any], config_root: Path
    ) -> str | None:
        settings = _settings(config, self.channel_id)
        if settings is None:
            return f"{self._label()} must be an object"
        if settings.get("enabled") is False:
            return "telegram channel is disabled"
        try:
            resolve_secret(
                settings,
                "token_file",
                Path(config_root),
                env_var=self._env_var(),
            )
        except SecretError as exc:
            return str(exc)
        return None

    def validate_address(self, address: dict[str, Any]) -> list[str]:
        if not isinstance(address, dict):
            return ["address must be an object"]
        chat_id = address.get("chat_id")
        if not isinstance(chat_id, str) or not chat_id.strip():
            return ["chat_id must be a non-empty string"]
        return []

    def validate_target(self, target: dict[str, Any]) -> list[str]:
        if not isinstance(target, dict):
            return ["target must be an object"]
        errors: list[str] = []
        kind = target.get("kind")
        if kind not in VALID_TARGET_KINDS:
            errors.append("kind must be 'channel' or 'chat'")
        chat_id = target.get("chat_id")
        if not isinstance(chat_id, str) or not chat_id.strip():
            errors.append("chat_id must be a non-empty string")
        return errors

    def send(
        self,
        address: dict[str, Any],
        message: OutboundMessage,
        config: dict[str, Any],
        config_root: Path,
    ) -> DeliveryResult:
        problems = self.validate_address(address)
        if problems:
            raise ChannelError("; ".join(problems))
        text = message.text if isinstance(message.text, str) else ""
        attachments = list(message.attachments or [])
        if not attachments and not text.strip():
            raise ChannelError("message text is empty and there are no attachments")

        settings = _settings(config, self.channel_id)
        if settings is None:
            raise ChannelError(f"{self._label()} must be an object")
        if settings.get("enabled") is False:
            raise ChannelError("telegram channel is disabled")
        try:
            token = resolve_secret(
                settings,
                "token_file",
                Path(config_root),
                env_var=self._env_var(),
            )
        except SecretError as exc:
            raise ChannelError(str(exc)) from exc

        chat_id = address["chat_id"].strip()
        message_ids: list[str] = []
        caption_allowed = (
            len(attachments) == 1
            and len(text) <= CAPTION_LIMIT
            and bool(text)
        )
        for attachment in attachments:
            caption = text if caption_allowed else None
            message_ids.append(
                _send_document(token, chat_id, attachment, caption)
            )
        if text and not caption_allowed:
            message_ids.append(
                _form_request(
                    token,
                    "sendMessage",
                    {"chat_id": chat_id, "text": text},
                )
            )
        channel_name = self.channel_id or "telegram"
        return DeliveryResult(
            channel=channel_name,
            destination=f"{channel_name}:{chat_id}",
            status="ok",
            detail="",
            message_ids=message_ids,
        )
