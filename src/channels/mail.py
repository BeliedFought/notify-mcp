"""Yandex Mail SMTP SSL channel adapter."""

from __future__ import annotations

import email.utils
import smtplib
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from ..config import SecretError, resolve_secret
from ..formatting import FormatError, normalize_format, render_mail_bodies
from .base import (
    Capabilities,
    ChannelError,
    DeliveryResult,
    Limits,
    OutboundMessage,
)

DEFAULT_HOST = "smtp.yandex.ru"
DEFAULT_MAX_FILE_BYTES = 25 * 1024 * 1024
DEFAULT_MAX_TOTAL_BYTES = 25 * 1024 * 1024
REQUEST_TIMEOUT = 30
PASSWORD_ENV_VAR = "NOTIFY_MCP_YANDEX_PASSWORD"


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
        if isinstance(cid, str) and cid.startswith("mail-") and isinstance(channels[cid], dict):
            return channels[cid]
    return None


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _sanitize(text: str, password: str) -> str:
    result = str(text)
    if password:
        result = result.replace(password, "***")
    return result


def _has_control_or_space(value: str) -> bool:
    return any(
        ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in value
    )


def _address_problem(value: Any) -> str | None:
    if not isinstance(value, str) or not value:
        return "address must be a non-empty string"
    if _has_control_or_space(value):
        return "address must be a bare email without whitespace or control characters"
    if value.count("@") != 1:
        return "address must contain exactly one '@'"
    display_name, parsed = email.utils.parseaddr(value)
    if display_name or parsed != value:
        return "address must be a bare email without a display name"
    local, domain = value.split("@", 1)
    if not local or not domain:
        return "address must have non-empty local and domain parts"
    if local.startswith(".") or local.endswith(".") or ".." in local:
        return "address local part is invalid"
    if (
        "." not in domain
        or domain.startswith(".")
        or domain.endswith(".")
        or ".." in domain
    ):
        return "address domain must contain a dot"
    return None


def _header_problem(field: str, value: str) -> str | None:
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        return f"{field} must not contain newline or control characters"
    return None


def _structural_problem(settings: dict[str, Any], label: str = "channels.mail") -> str | None:
    if settings.get("enabled") is False:
        return "mail channel is disabled"
    username = settings.get("username")
    if not isinstance(username, str) or not username.strip():
        return f"{label}.username must be a non-empty string"
    username_problem = _header_problem(f"{label}.username", username)
    if username_problem is not None:
        return username_problem
    from_addr = settings.get("from")
    if not isinstance(from_addr, str) or not from_addr.strip():
        return f"{label}.from must be a non-empty string"
    from_problem = _header_problem(f"{label}.from", from_addr)
    if from_problem is not None:
        return from_problem
    host = settings.get("host", DEFAULT_HOST)
    if not isinstance(host, str) or not host.strip():
        return f"{label}.host must be a non-empty string"
    port = settings.get("port")
    if not _is_int(port) or not (1 <= port <= 65535):
        return f"{label}.port must be an integer between 1 and 65535"
    security = settings.get("security")
    if security not in ("ssl",):
        return f"{label}.security must be 'ssl'"
    return None


def _split_content_type(content_type: str) -> tuple[str, str]:
    raw = content_type if isinstance(content_type, str) else ""
    base = raw.split(";", 1)[0].strip().lower()
    maintype, sep, subtype = base.partition("/")
    if (
        not sep
        or not maintype
        or not subtype
        or any(ch.isspace() for ch in maintype + subtype)
    ):
        return "application", "octet-stream"
    return maintype, subtype


def _close_smtp(connection: Any) -> None:
    quit_method = getattr(connection, "quit", None)
    if callable(quit_method):
        try:
            quit_method()
            return
        except (smtplib.SMTPException, OSError):
            pass
    close_method = getattr(connection, "close", None)
    if callable(close_method):
        try:
            close_method()
        except (smtplib.SMTPException, OSError):
            pass


class MailChannel:
    name = "mail"

    def __init__(self, channel_id: str | None = None) -> None:
        self.channel_id = channel_id or "mail-01"
        self.name = self.channel_id

    def _label(self) -> str:
        return f"channels.{self.channel_id or 'mail'}"

    def _env_var(self) -> str:
        if not self.channel_id:
            return PASSWORD_ENV_VAR
        return "NOTIFY_MCP_" + self.channel_id.upper().replace("-", "_") + "_PASSWORD"

    def capabilities(self) -> Capabilities:
        return Capabilities(
            subject=True,
            attachments=True,
            formatting="plain,markdown,html",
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
        problem = _structural_problem(settings, self._label())
        if problem is not None:
            return problem
        try:
            resolve_secret(
                settings,
                "password_file",
                Path(config_root),
                env_var=self._env_var(),
            )
        except SecretError as exc:
            return str(exc)
        return None

    def validate_address(self, address: dict[str, Any]) -> list[str]:
        if not isinstance(address, dict):
            return ["address must be an object"]
        problem = _address_problem(address.get("address"))
        if problem is not None:
            return [problem]
        return []

    def validate_target(self, target: dict[str, Any]) -> list[str]:
        if not isinstance(target, dict):
            return ["target must be an object"]
        errors: list[str] = []
        if target.get("kind") != "mailbox":
            errors.append("kind must be 'mailbox'")
        problem = _address_problem(target.get("address"))
        if problem is not None:
            errors.append(problem)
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

        settings = _settings(config, self.channel_id)
        if settings is None:
            raise ChannelError(f"{self._label()} must be an object")
        problem = _structural_problem(settings, self._label())
        if problem is not None:
            raise ChannelError(problem)

        to_addr = address["address"]
        username = settings["username"].strip()
        from_addr = settings["from"].strip()
        host = settings.get("host", DEFAULT_HOST).strip()
        port = settings["port"]
        text = message.text if isinstance(message.text, str) else ""
        subject = message.subject if isinstance(message.subject, str) else ""

        for field, value in (("subject", subject), ("from", from_addr)):
            header_problem = _header_problem(field, value)
            if header_problem is not None:
                raise ChannelError(header_problem)

        try:
            password = resolve_secret(
                settings,
                "password_file",
                Path(config_root),
                env_var=self._env_var(),
            )
        except SecretError as exc:
            raise ChannelError(str(exc)) from exc

        try:
            format_kind = normalize_format(message.format)
        except FormatError as exc:
            raise ChannelError(str(exc)) from None
        plain_body, html_body = render_mail_bodies(text, format_kind)

        email_message = EmailMessage()
        email_message["From"] = from_addr
        email_message["To"] = to_addr
        if subject:
            email_message["Subject"] = subject
        email_message.set_content(plain_body, subtype="plain", charset="utf-8")
        email_message.add_alternative(html_body, subtype="html", charset="utf-8")

        for attachment in message.attachments or []:
            try:
                data = Path(attachment.path).read_bytes()
            except OSError as exc:
                raise ChannelError(
                    f"cannot read attachment {attachment.name}: {type(exc).__name__}"
                ) from exc
            maintype, subtype = _split_content_type(attachment.content_type)
            try:
                email_message.add_attachment(
                    data, maintype, subtype, filename=attachment.name
                )
            except (TypeError, ValueError) as exc:
                raise ChannelError(
                    _sanitize(
                        f"cannot attach {attachment.name}: {exc}", password
                    )
                ) from None

        connection = None
        try:
            connection = smtplib.SMTP_SSL(
                host, port, timeout=REQUEST_TIMEOUT
            )
            connection.login(username, password)
            connection.send_message(
                email_message, from_addr=from_addr, to_addrs=[to_addr]
            )
        except (smtplib.SMTPException, OSError) as exc:
            raise ChannelError(
                _sanitize(f"SMTP error: {exc}", password)
            ) from None
        finally:
            if connection is not None:
                _close_smtp(connection)

        header = email_message.get("Message-ID")
        message_id = str(header).strip() if header is not None else ""
        channel_name = self.channel_id or "mail"
        return DeliveryResult(
            channel=channel_name,
            destination=f"{channel_name}:{to_addr}",
            status="ok",
            detail="",
            message_ids=[message_id] if message_id else [],
        )
