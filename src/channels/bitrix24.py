"""Bitrix24 incoming webhook channel adapter."""

from __future__ import annotations

import base64
import http.client
import json
import math
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from ..config import SecretError, resolve_secret
from .base import (
    Capabilities,
    ChannelError,
    DeliveryResult,
    Limits,
    OutboundMessage,
)

DEFAULT_MAX_FILE_BYTES = 20 * 1024 * 1024
DEFAULT_MAX_TOTAL_BYTES = 20 * 1024 * 1024
REQUEST_TIMEOUT = 30
MAX_RETRIES = 2
RETRY_BACKOFF_SECONDS = 0.5
WEBHOOK_ENV_VAR = "NOTIFY_MCP_BITRIX24_WEBHOOK"
VALID_TARGET_KINDS = ("chat", "channel")
DEFAULT_RATE_LIMIT_PER_SEC = 1.0

_throttle_lock = threading.Lock()
_last_call_at: float | None = None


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
        if isinstance(cid, str) and cid.startswith("bitrix24-") and isinstance(channels[cid], dict):
            return channels[cid]
    return None


def _has_control_or_space(value: str) -> bool:
    return any(
        ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in value
    )


def _webhook_token(webhook: str) -> str:
    try:
        parsed = urllib.parse.urlsplit(webhook.rstrip("/"))
    except ValueError:
        return ""
    segments = [part for part in parsed.path.split("/") if part]
    if not segments:
        return ""
    return segments[-1]


def _sanitize(text: str, webhook: str) -> str:
    result = str(text)
    candidates: set[str] = set()
    if webhook:
        stripped = webhook.rstrip("/")
        candidates.add(webhook)
        candidates.add(stripped)
        token = _webhook_token(webhook)
        if token:
            candidates.add(token)
            encoded = urllib.parse.quote(token, safe="")
            if encoded != token:
                candidates.add(encoded)
    for candidate in sorted(candidates, key=len, reverse=True):
        if candidate:
            result = result.replace(candidate, "***")
    return result


def _webhook_problem(webhook: str, label: str = "channels.bitrix24") -> str | None:
    if _has_control_or_space(webhook):
        return (
            f"{label} webhook URL must not contain whitespace "
            "or control characters"
        )
    if not webhook.startswith("https://") or len(webhook) <= len("https://"):
        return f"{label} webhook URL must start with https://"
    return None


def _throttle(rate_limit_per_sec: float) -> None:
    global _last_call_at
    if rate_limit_per_sec <= 0:
        return
    interval = 1.0 / rate_limit_per_sec
    with _throttle_lock:
        now = time.monotonic()
        if _last_call_at is not None:
            elapsed = now - _last_call_at
            if elapsed < interval:
                time.sleep(interval - elapsed)
        _last_call_at = time.monotonic()


def _http_error_detail(exc: urllib.error.HTTPError, webhook: str) -> str:
    description = ""
    try:
        raw = exc.read()
        if raw:
            payload = json.loads(raw.decode("utf-8"))
            if isinstance(payload, dict):
                value = payload.get("error_description") or payload.get("error")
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
        return _sanitize(description, webhook)
    reason = getattr(exc, "reason", "")
    return _sanitize(str(reason), webhook) if reason else ""


def rest_call(
    webhook: str,
    method: str,
    payload: dict,
    rate_limit_per_sec: float,
) -> dict:
    """POST a JSON payload to a Bitrix24 webhook method with throttling."""
    url = webhook.rstrip("/") + "/" + method
    body = json.dumps(payload).encode("utf-8")
    attempts = MAX_RETRIES + 1
    for attempt in range(attempts):
        _throttle(rate_limit_per_sec)
        request = urllib.request.Request(url, data=body, method="POST")
        request.add_header("Content-Type", "application/json")
        try:
            response = urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT)
        except urllib.error.HTTPError as exc:
            status = exc.code
            detail = _http_error_detail(exc, webhook)
            if status == 429 or 500 <= status <= 599:
                if attempt < MAX_RETRIES:
                    time.sleep(RETRY_BACKOFF_SECONDS * (2 ** attempt))
                    continue
            message = f"Bitrix24 API HTTP error {status} for {method}"
            if detail:
                message = f"{message}: {detail}"
            raise ChannelError(_sanitize(message, webhook)) from None
        except urllib.error.URLError as exc:
            raise ChannelError(
                _sanitize(
                    f"Bitrix24 network error for {method}: {exc.reason}",
                    webhook,
                )
            ) from None
        except OSError as exc:
            raise ChannelError(
                _sanitize(
                    f"Bitrix24 network error for {method}: {exc}", webhook
                )
            ) from None

        try:
            raw = response.read()
        except (OSError, http.client.HTTPException) as exc:
            raise ChannelError(
                _sanitize(
                    f"Bitrix24 network error for {method}: {exc}", webhook
                )
            ) from None
        finally:
            close = getattr(response, "close", None)
            if callable(close):
                try:
                    close()
                except OSError:
                    pass

        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ChannelError(
                f"invalid JSON response from Bitrix24 API for {method}"
            ) from None
        if not isinstance(data, dict):
            raise ChannelError(
                f"invalid response from Bitrix24 API for {method}: expected object"
            )
        if "error" in data:
            description = (
                data.get("error_description")
                or data.get("error")
                or "unknown error"
            )
            raise ChannelError(
                _sanitize(
                    f"Bitrix24 API error for {method}: {description}",
                    webhook,
                )
            ) from None
        return data
    raise ChannelError(f"Bitrix24 API request failed for {method}")


def _response_result(response: Any, method: str) -> Any:
    if not isinstance(response, dict):
        raise ChannelError(
            f"invalid response from Bitrix24 API for {method}: expected object"
        )
    if "result" in response:
        return response["result"]
    return response


def _response_message_id(response: Any, method: str) -> str:
    result = _response_result(response, method)
    if isinstance(result, dict):
        raw_id = result.get("MESSAGE_ID")
        if raw_id in (None, ""):
            raw_id = result.get("ID")
    elif isinstance(result, (str, int)) and not isinstance(result, bool):
        raw_id = result
    else:
        raw_id = None
    if raw_id in (None, ""):
        raise ChannelError(
            f"Bitrix24 API response for {method} is missing result.MESSAGE_ID"
        )
    return str(raw_id)


class Bitrix24Channel:
    name = "bitrix24"

    def __init__(self, channel_id: str | None = None) -> None:
        self.channel_id = channel_id or "bitrix24-01"
        self.name = self.channel_id

    def _label(self) -> str:
        return f"channels.{self.channel_id or 'bitrix24'}"

    def _env_var(self) -> str:
        if not self.channel_id:
            return WEBHOOK_ENV_VAR
        return "NOTIFY_MCP_" + self.channel_id.upper().replace("-", "_") + "_WEBHOOK"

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
            return "bitrix24 channel is disabled"
        try:
            webhook = resolve_secret(
                settings,
                "webhook_file",
                Path(config_root),
                env_var=self._env_var(),
            )
        except SecretError as exc:
            return str(exc)
        return _webhook_problem(webhook, self._label())

    def validate_address(self, address: dict[str, Any]) -> list[str]:
        if not isinstance(address, dict):
            return ["address must be an object"]
        user_id = address.get("user_id")
        if not isinstance(user_id, str) or not user_id.strip():
            return ["user_id must be a non-empty string"]
        return []

    def validate_target(self, target: dict[str, Any]) -> list[str]:
        if not isinstance(target, dict):
            return ["target must be an object"]
        errors: list[str] = []
        kind = target.get("kind")
        if kind not in VALID_TARGET_KINDS:
            errors.append("kind must be 'chat' or 'channel'")
        dialog_id = target.get("dialog_id")
        if not isinstance(dialog_id, str) or not dialog_id.strip():
            errors.append("dialog_id must be a non-empty string")
        return errors

    def _resolve_destination(self, address: dict[str, Any]) -> tuple[str, str]:
        if not isinstance(address, dict):
            raise ChannelError("address must be an object")
        if "kind" in address or "dialog_id" in address:
            problems = self.validate_target(address)
            if problems:
                raise ChannelError("; ".join(problems))
            kind = address["kind"]
            dialog_id = address["dialog_id"].strip()
            return dialog_id, f"{self.channel_id}:{kind}:{dialog_id}"
        problems = self.validate_address(address)
        if problems:
            raise ChannelError("; ".join(problems))
        user_id = address["user_id"].strip()
        return user_id, f"{self.channel_id}:user:{user_id}"

    def _rate_limit(self, settings: dict[str, Any], label: str | None = None) -> float:
        value = settings.get("rate_limit_per_sec", DEFAULT_RATE_LIMIT_PER_SEC)
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or value <= 0
        ):
            raise ChannelError(
                f"{label or self._label()}.rate_limit_per_sec must be a positive number"
            )
        return float(value)

    def _call_sanitized(
        self,
        webhook: str,
        method: str,
        payload: dict,
        rate_limit_per_sec: float,
    ) -> Any:
        try:
            return rest_call(webhook, method, payload, rate_limit_per_sec)
        except ChannelError as exc:
            raise ChannelError(_sanitize(str(exc), webhook)) from None

    def send(
        self,
        address: dict[str, Any],
        message: OutboundMessage,
        config: dict[str, Any],
        config_root: Path,
    ) -> DeliveryResult:
        dialog_id, destination = self._resolve_destination(address)

        settings = _settings(config, self.channel_id)
        if settings is None:
            raise ChannelError(f"{self._label()} must be an object")
        if settings.get("enabled") is False:
            raise ChannelError("bitrix24 channel is disabled")
        try:
            webhook = resolve_secret(
                settings,
                "webhook_file",
                Path(config_root),
                env_var=self._env_var(),
            )
        except SecretError as exc:
            raise ChannelError(str(exc)) from exc
        problem = _webhook_problem(webhook, self._label())
        if problem is not None:
            raise ChannelError(problem)
        rate_limit = self._rate_limit(settings, self._label())

        text = message.text if isinstance(message.text, str) else ""
        attachments = list(message.attachments or [])
        upload_folder_id = ""
        if attachments:
            raw_folder = settings.get("upload_folder_id")
            if not isinstance(raw_folder, str) or not raw_folder.strip():
                raise ChannelError(
                    f"{self._label()}.upload_folder_id is required for attachments"
                )
            upload_folder_id = raw_folder.strip()

        encoded_files: list[tuple[Any, str]] = []
        for attachment in attachments:
            try:
                data = Path(attachment.path).read_bytes()
            except OSError as exc:
                raise ChannelError(
                    f"cannot read attachment {attachment.name}: {type(exc).__name__}"
                ) from exc
            encoded_files.append(
                (attachment, base64.b64encode(data).decode("ascii"))
            )

        attach_ids: list[str] = []
        for attachment, encoded in encoded_files:
            response = self._call_sanitized(
                webhook,
                "disk.folder.uploadfile",
                {
                    "id": upload_folder_id,
                    "data": {"NAME": attachment.name},
                    "fileContent": encoded,
                },
                rate_limit,
            )
            result = _response_result(response, "disk.folder.uploadfile")
            file_id = result.get("ID") if isinstance(result, dict) else None
            if file_id in (None, ""):
                raise ChannelError(
                    "Bitrix24 API response for disk.folder.uploadfile "
                    "is missing result.ID"
                )
            attach_ids.append(str(file_id))

        payload: dict[str, Any] = {
            "DIALOG_ID": dialog_id,
            "MESSAGE": text,
        }
        if attach_ids:
            payload["ATTACH"] = [{"ID": file_id} for file_id in attach_ids]
        response = self._call_sanitized(
            webhook,
            "im.message.add",
            payload,
            rate_limit,
        )
        message_id = _response_message_id(response, "im.message.add")
        return DeliveryResult(
            channel=self.channel_id or "bitrix24",
            destination=destination,
            status="ok",
            detail="",
            message_ids=[message_id],
        )
