"""Notification service: channel status, directory views, direct sends and broadcasts."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict
from pathlib import Path
from typing import Any

from . import attachments as attachments_mod
from . import channels, config as config_mod, directory, formatting, journal, paths, templates
from .attachments import Attachment, AttachmentError, check_limits
from .channels.base import ChannelError, DeliveryResult, OutboundMessage
from .config import ConfigError
from .directory import DirectoryError
from .templates import TemplateError

_SAFE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
_KEY_IGNORED_FIELDS = frozenset({"active", "kind", "name"})
_DELIVERY_STATUSES = frozenset({"ok", "failed", "skipped"})


class ServiceError(Exception):
    """Raised when a service request is invalid or blocked before delivery."""


def _state_path(state_dir: Path | None) -> Path:
    return Path(state_dir) if state_dir is not None else paths.state_dir()


def _load_config(config_root: Path | None) -> tuple[dict[str, Any], Path]:
    root = Path(config_root) if config_root is not None else paths.config_dir()
    try:
        cfg = config_mod.load_config(root)
    except ConfigError as exc:
        raise ServiceError(str(exc)) from None
    return cfg, root


def _load_book(root: Path) -> directory.AddressBook:
    try:
        return directory.load_directory(root)
    except DirectoryError as exc:
        raise ServiceError(str(exc)) from None


def _normalize_variables(variables: Any) -> dict[str, str]:
    if variables is None:
        return {}
    if not isinstance(variables, dict):
        raise ServiceError("variables must be an object")
    merged: dict[str, str] = {}
    for key, value in variables.items():
        if not isinstance(key, str):
            raise ServiceError("variable names must be strings")
        merged[key] = str(value)
    return merged


def resolve_content(
    text: str = "",
    subject: str = "",
    template: str | None = None,
    variables: dict[str, Any] | None = None,
    config_root: Path | None = None,
    *,
    url: str = "",
    format: str = "",
    _allow_empty: bool = False,
) -> tuple[str, str, str, dict[str, str], str]:
    """Load optional template defaults and normalize content variables."""
    for label, value in (("text", text), ("subject", subject), ("url", url)):
        if not isinstance(value, str):
            raise ServiceError(f"{label} must be a string")
    if template is not None and not isinstance(template, str):
        raise ServiceError("template must be a string")
    if format is not None and not isinstance(format, str):
        raise ServiceError("format must be a string")
    variables_merged = _normalize_variables(variables)

    text_template = text
    subject_template = subject
    url_template = url
    format_value = ""
    if format is not None and format.strip():
        try:
            format_value = formatting.normalize_format(format)
        except formatting.FormatError as exc:
            raise ServiceError(str(exc)) from None

    if template:
        root = Path(config_root) if config_root is not None else paths.config_dir()
        try:
            loaded = templates.load_template(root, template)
        except TemplateError as exc:
            raise ServiceError(str(exc)) from None
        if not text_template:
            text_template = loaded.text
        if not subject_template:
            subject_template = loaded.subject
        if not url_template:
            url_template = loaded.url
        if not format_value:
            format_value = loaded.format

    if (
        not _allow_empty
        and not text.strip()
        and not template
        and not url.strip()
    ):
        raise ServiceError("at least one of text, template or url is required")

    return (
        text_template,
        subject_template,
        url_template,
        variables_merged,
        format_value or "plain",
    )


def _configuration_problem(channel: str, config: dict[str, Any], root: Path) -> str | None:
    try:
        return channels.channel_configuration_problem(channel, config, root)
    except ChannelError as exc:
        return str(exc)


def _channel_selection(channels_arg: Any) -> list[str] | None:
    if channels_arg is None:
        return None
    if not isinstance(channels_arg, (list, tuple)):
        raise ServiceError("channels must be a list of channel names")
    selected: list[str] = []
    for item in channels_arg:
        if not isinstance(item, str) or not item.strip():
            raise ServiceError("channel names must be non-empty strings")
        if config_mod.channel_type(item) is None:
            raise ServiceError(f"unknown channel: {item}")
        if item not in selected:
            selected.append(item)
    if not selected:
        raise ServiceError("channels selection is empty")
    return selected


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _canonical_address(address: dict[str, Any]) -> dict[str, Any]:
    # Strip bookkeeping fields so a recipient address and a target pointing at
    # the same endpoint share one canonical destination key.
    return {
        key: value
        for key, value in address.items()
        if key not in _KEY_IGNORED_FIELDS
    }


def _destination_key(channel: str, address: dict[str, Any]) -> str:
    return _canonical_json([channel, _canonical_address(address)])


def _destination_label(channel: str, address: dict[str, Any]) -> str:
    kind = config_mod.channel_type(channel)
    if kind == "telegram":
        chat_id = address.get("chat_id", "")
        return f"{channel}:{str(chat_id).strip()}"
    if kind == "mail":
        return f"{channel}:{address.get('address', '')}"
    if kind == "bitrix24":
        if "user_id" in address:
            return f"{channel}:user:{str(address.get('user_id', '')).strip()}"
        return (
            f"{channel}:{address.get('kind', '')}:"
            f"{str(address.get('dialog_id', '')).strip()}"
        )
    if kind == "firefox":
        profile = address.get("profile") or "default"
        root_name = address.get("root") or "other"
        folder_path = address.get("folder_path") or []
        joined = "/".join(str(item) for item in folder_path)
        return f"{channel}:{profile}:{root_name}:/{joined}"
    return f"{channel}:{_canonical_json(_canonical_address(address))}"


def _make_destination(
    entity: str,
    entity_id: str,
    entity_name: str,
    channel: str,
    address: dict[str, Any],
) -> dict[str, Any]:
    cleaned = {key: value for key, value in address.items() if key != "active"}
    return {
        "entity": entity,
        "id": entity_id,
        "name": entity_name,
        "channel": channel,
        "address": cleaned,
        "key": _destination_key(channel, cleaned),
        "label": _destination_label(channel, cleaned),
    }


def _resolve_attachments(
    attachment_paths: Any,
    config: dict[str, Any],
    root: Path,
) -> list[Attachment]:
    if attachment_paths is None:
        return []
    if not isinstance(attachment_paths, (list, tuple)):
        raise ServiceError("attachments must be a list of absolute paths")
    allowed_roots = config.get("attachments", {}).get("allowed_roots") or []
    try:
        return attachments_mod.resolve_attachments(list(attachment_paths), allowed_roots)
    except AttachmentError as exc:
        raise ServiceError(str(exc)) from None


def _attachments_out(attachments: list[Attachment]) -> list[dict[str, Any]]:
    return [asdict(attachment) for attachment in attachments]


def _journal_attachments(attachments: list[Attachment]) -> list[dict[str, Any]]:
    return [
        {"name": item.name, "size": item.size, "sha256": item.sha256}
        for item in attachments
    ]


def _render_destination(
    destination: dict[str, Any],
    text_template: str,
    subject_template: str,
    url_template: str,
    variables: dict[str, str],
) -> tuple[str, str, str]:
    merged = dict(variables)
    merged["id"] = destination["id"]
    merged["name"] = destination["name"]
    return (
        templates.render(text_template, merged),
        templates.render(subject_template, merged),
        templates.render(url_template, merged),
    )


def _content_problems(
    channel: str,
    text: str,
    subject: str,
    url: str,
    attachments: list[Attachment],
    config: dict[str, Any],
    root: Path,
    format_kind: str = "plain",
) -> list[str]:
    del subject  # Non-empty subject on a channel without subject support is not blocking.
    problems: list[str] = []
    try:
        capabilities = channels.channel_capabilities(channel)
    except ChannelError as exc:
        return [str(exc)]

    has_url = bool(url.strip())
    has_text = bool(text.strip())

    if not formatting.supports_format(capabilities.formatting, format_kind):
        problems.append(
            f"channel {channel} does not support format {format_kind}"
        )
    if has_url and not capabilities.url:
        problems.append(f"channel {channel} does not support url")
    if config_mod.channel_type(channel) == "firefox":
        if not has_url:
            problems.append("firefox channel requires a non-empty url")
        if not has_text:
            problems.append("firefox channel requires a non-empty title in text")
    elif not has_text and not attachments and not has_url:
        problems.append("message text is empty and there are no attachments or url")

    if attachments:
        if not capabilities.attachments:
            problems.append(f"channel {channel} does not support attachments")
        else:
            try:
                adapter_limits = channels.channel_limits(channel, config, root)
            except ChannelError as exc:
                problems.append(str(exc))
            else:
                config_limits = config.get("attachments", {})
                effective_file = min(
                    int(adapter_limits.max_file_bytes),
                    int(config_limits.get("max_file_bytes", adapter_limits.max_file_bytes)),
                )
                effective_total = min(
                    int(adapter_limits.max_total_bytes),
                    int(config_limits.get("max_total_bytes", adapter_limits.max_total_bytes)),
                )
                problems.extend(
                    check_limits(attachments, effective_file, effective_total)
                )
    return problems


def _delivery_to_dict(raw: Any, destination: dict[str, Any]) -> dict[str, Any]:
    if isinstance(raw, DeliveryResult):
        status = raw.status
        detail = raw.detail
        message_ids = [str(item) for item in raw.message_ids]
        result = {
            "channel": raw.channel,
            "destination": raw.destination,
            "status": status,
            "detail": detail,
            "message_ids": message_ids,
        }
    elif isinstance(raw, dict):
        status = str(raw.get("status", "failed"))
        result = {
            "channel": str(raw.get("channel", destination["channel"])),
            "destination": str(raw.get("destination", destination["label"])),
            "status": status,
            "detail": str(raw.get("detail", "")),
            "message_ids": [str(item) for item in (raw.get("message_ids") or [])],
        }
    else:
        result = _failure_result(
            destination,
            ChannelError(
                f"adapter returned unsupported result type: {type(raw).__name__}"
            ),
        )
    if result["status"] not in _DELIVERY_STATUSES:
        result["status"] = "failed"
        result["detail"] = (
            f"{result['detail']}; " if result["detail"] else ""
        ) + "adapter returned an unknown delivery status"
    return result


def _failure_result(destination: dict[str, Any], exc: Exception) -> dict[str, Any]:
    if isinstance(exc, ChannelError):
        detail = str(exc)
    else:
        detail = f"unexpected error: {type(exc).__name__}"
    return {
        "channel": destination["channel"],
        "destination": destination["label"],
        "status": "failed",
        "detail": detail,
        "message_ids": [],
    }


def _deliver(
    destination: dict[str, Any],
    text: str,
    subject: str,
    url: str,
    format_kind: str,
    attachments: list[Attachment],
    config: dict[str, Any],
    root: Path,
) -> dict[str, Any]:
    try:
        adapter = channels.get_channel(destination["channel"])
        message = OutboundMessage(
            text=text,
            subject=subject,
            url=url,
            attachments=list(attachments),
            format=format_kind,
        )
        raw = adapter.send(destination["address"], message, config, root)
        return _delivery_to_dict(raw, destination)
    except Exception as exc:  # noqa: BLE001 - adapter failures become results
        return _failure_result(destination, exc)


def _results_ok(results: list[dict[str, Any]]) -> bool:
    return all(result.get("status") in ("ok", "skipped") for result in results)


def _status_counts(results: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for result in results:
        status = str(result.get("status", "failed"))
        counts[status] = counts.get(status, 0) + 1
    return counts


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    paths.ensure_dir(path.parent)
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    try:
        paths.ensure_private_file(path, text)
    except OSError as exc:
        raise ServiceError(
            f"cannot write {path.parent.name}/{path.name}: {type(exc).__name__}"
        ) from None


def _read_json(path: Path, label: str) -> Any:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ServiceError(f"cannot read {label}: {type(exc).__name__}") from None
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ServiceError(
            f"invalid JSON in {label} at line {exc.lineno} column {exc.colno}"
        ) from None


def list_channels_data(config_root: Path | None = None) -> dict[str, Any]:
    """Return built-in channels with configured state, capabilities and limits."""
    config, root = _load_config(config_root)
    items: list[dict[str, Any]] = []
    for name in sorted(config.get("channels", {})):
        adapter = channels.get_channel(name)
        problem = adapter.configuration_problem(config, root)
        capabilities = adapter.capabilities()
        limits = adapter.limits(config, root)
        items.append(
            {
                "name": name,
                "type": config_mod.channel_type(name),
                "configured": problem is None,
                "problem": problem,
                "capabilities": asdict(capabilities),
                "limits": asdict(limits),
            }
        )
    return {"channels": items}


def list_directory_data(config_root: Path | None = None) -> dict[str, Any]:
    """Return address book summaries without raw addresses or secrets."""
    root = Path(config_root) if config_root is not None else paths.config_dir()
    book = _load_book(root)

    recipients: list[dict[str, Any]] = []
    for recipient_id in sorted(book.recipients):
        recipient = book.recipients[recipient_id]
        channels_seen = sorted(
            {
                str(address.get("channel", ""))
                for address in recipient.addresses
                if address.get("channel")
            }
        )
        recipients.append(
            {
                "id": recipient.id,
                "name": recipient.name,
                "active": recipient.active,
                "channels": channels_seen,
                "addresses": len(recipient.addresses),
            }
        )

    targets: list[dict[str, Any]] = []
    for target_id in sorted(book.targets):
        target = book.targets[target_id]
        targets.append(
            {
                "id": target.id,
                "name": target.name,
                "channel": target.channel,
                "kind": target.kind,
            }
        )

    lists: list[dict[str, Any]] = []
    for list_id in sorted(book.lists):
        listing = book.lists[list_id]
        lists.append(
            {
                "id": listing.id,
                "name": listing.name,
                "channels": list(listing.channels),
                "members": len(listing.members),
                "targets": len(listing.targets),
            }
        )

    return {"recipients": recipients, "targets": targets, "lists": lists}


def send_message(
    to: str,
    text: str = "",
    subject: str = "",
    url: str = "",
    template: str | None = None,
    variables: dict[str, Any] | None = None,
    channels: list[str] | None = None,
    attachments: list[str] | None = None,
    format: str = "",
    config_root: Path | None = None,
    state_dir: Path | None = None,
) -> dict[str, Any]:
    """Send one message to a recipient or target from the address book."""
    config, root = _load_config(config_root)
    state = _state_path(state_dir)
    book = _load_book(root)

    if not isinstance(to, str) or not to.strip():
        raise ServiceError("to must be a non-empty recipient or target id")
    to_id = to
    recipient = book.recipients.get(to_id)
    target = book.targets.get(to_id)
    if recipient is not None and target is not None:
        raise ServiceError(f"id is ambiguous between recipient and target: {to_id}")
    if recipient is None and target is None:
        available = sorted(set(book.recipients) | set(book.targets))
        listing = ", ".join(available) if available else "(none)"
        raise ServiceError(
            f"unknown recipient or target id: {to_id}; available ids: {listing}"
        )

    selected_channels = _channel_selection(channels)
    resolved_attachments = _resolve_attachments(attachments, config, root)
    (
        text_template,
        subject_template,
        url_template,
        variables_merged,
        format_kind,
    ) = resolve_content(
        text,
        subject,
        template,
        variables,
        root,
        url=url,
        format=format,
        _allow_empty=bool(resolved_attachments),
    )

    destinations: list[dict[str, Any]] = []
    if target is not None:
        if selected_channels is not None and target.channel not in selected_channels:
            raise ServiceError(
                f"target '{target.id}' channel '{target.channel}' is not selected"
            )
        destinations.append(
            _make_destination(
                "target",
                target.id,
                target.name,
                target.channel,
                target.raw,
            )
        )
    else:
        assert recipient is not None
        if not recipient.active:
            raise ServiceError(f"recipient '{recipient.id}' is inactive")
        seen_keys: set[str] = set()
        for address in recipient.addresses:
            channel = address.get("channel")
            if not isinstance(channel, str):
                continue
            if selected_channels is not None and channel not in selected_channels:
                continue
            if not address.get("active", True):
                continue
            if _configuration_problem(channel, config, root) is not None:
                continue
            destination = _make_destination(
                "recipient",
                recipient.id,
                recipient.name,
                channel,
                address,
            )
            if destination["key"] in seen_keys:
                continue
            seen_keys.add(destination["key"])
            destinations.append(destination)
        if not destinations:
            raise ServiceError(
                f"recipient '{recipient.id}' has no active configured destinations"
            )

    problems: list[str] = []
    rendered_plan: list[tuple[dict[str, Any], str, str, str]] = []
    for destination in destinations:
        label = f"{destination['id']} ({destination['channel']})"
        problem = _configuration_problem(destination["channel"], config, root)
        if problem is not None:
            problems.append(f"{label}: channel is not configured: {problem}")
            continue
        try:
            rendered_text, rendered_subject, rendered_url = _render_destination(
                destination,
                text_template,
                subject_template,
                url_template,
                variables_merged,
            )
        except TemplateError as exc:
            problems.append(f"{label}: template render failed: {exc}")
            continue
        rendered_plan.append(
            (destination, rendered_text, rendered_subject, rendered_url)
        )
        for content_problem in _content_problems(
            destination["channel"],
            rendered_text,
            rendered_subject,
            rendered_url,
            resolved_attachments,
            config,
            root,
            format_kind,
        ):
            problems.append(f"{label}: {content_problem}")

    if problems:
        raise ServiceError("; ".join(problems))

    results: list[dict[str, Any]] = []
    journal_attachments = _journal_attachments(resolved_attachments)
    for destination, rendered_text, rendered_subject, rendered_url in rendered_plan:
        result = _deliver(
            destination,
            rendered_text,
            rendered_subject,
            rendered_url,
            format_kind,
            resolved_attachments,
            config,
            root,
        )
        results.append(result)
        journal.append_event(
            state,
            {
                "type": "send_destination",
                "to": to_id,
                "entity": destination["entity"],
                "id": destination["id"],
                "channel": destination["channel"],
                "destination": result["destination"],
                "status": result["status"],
                "message_ids": result["message_ids"],
                "attachments": journal_attachments,
            },
        )

    ok = _results_ok(results)
    journal.append_event(
        state,
        {
            "type": "send_summary",
            "to": to_id,
            "ok": ok,
            "destinations": len(results),
            "status_counts": _status_counts(results),
            "attachments": journal_attachments,
        },
    )
    return {
        "ok": ok,
        "results": results,
        "attachments": _attachments_out(resolved_attachments),
    }


def preview_broadcast(
    list_id: str,
    text: str = "",
    subject: str = "",
    url: str = "",
    template: str | None = None,
    variables: dict[str, Any] | None = None,
    attachments: list[str] | None = None,
    format: str = "",
    config_root: Path | None = None,
    state_dir: Path | None = None,
) -> dict[str, Any]:
    """Expand a list, validate destinations, and store a preview for later send."""
    config, root = _load_config(config_root)
    state = _state_path(state_dir)
    book = _load_book(root)

    if not isinstance(list_id, str) or not list_id.strip():
        raise ServiceError("list_id must be a non-empty list id")
    listing = book.lists.get(list_id)
    if listing is None:
        available = sorted(book.lists)
        listing_text = ", ".join(available) if available else "(none)"
        raise ServiceError(
            f"unknown list id: {list_id}; available lists: {listing_text}"
        )

    resolved_attachments = _resolve_attachments(attachments, config, root)
    (
        text_template,
        subject_template,
        url_template,
        variables_merged,
        format_kind,
    ) = resolve_content(
        text,
        subject,
        template,
        variables,
        root,
        url=url,
        format=format,
        _allow_empty=bool(resolved_attachments),
    )

    destinations: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    for member_id in sorted(listing.members):
        member = listing.members[member_id]
        recipient = book.recipients.get(member_id)
        if recipient is None:
            continue
        member_channels = member.get("channels") or []
        if member_channels:
            selected = list(member_channels)
        elif listing.channels:
            selected = list(listing.channels)
        else:
            selected = []
            for address in recipient.addresses:
                channel = address.get("channel")
                if isinstance(channel, str) and channel not in selected:
                    selected.append(channel)
        for address in recipient.addresses:
            channel = str(address.get("channel", ""))
            if not recipient.active:
                skipped.append(
                    {
                        "id": member_id,
                        "channel": channel,
                        "reason": "recipient_inactive",
                    }
                )
                continue
            if not member.get("active", True):
                skipped.append(
                    {
                        "id": member_id,
                        "channel": channel,
                        "reason": "member_inactive",
                    }
                )
                continue
            if not address.get("active", True):
                skipped.append(
                    {
                        "id": member_id,
                        "channel": channel,
                        "reason": "address_inactive",
                    }
                )
                continue
            if channel not in selected:
                skipped.append(
                    {"id": member_id, "channel": channel, "reason": "unselected"}
                )
                continue
            if _configuration_problem(channel, config, root) is not None:
                skipped.append(
                    {"id": member_id, "channel": channel, "reason": "unconfigured"}
                )
                continue
            destination = _make_destination(
                "recipient",
                member_id,
                recipient.name,
                channel,
                address,
            )
            if destination["key"] in seen_keys:
                skipped.append(
                    {"id": member_id, "channel": channel, "reason": "duplicate"}
                )
                continue
            seen_keys.add(destination["key"])
            destinations.append(destination)

    for target_id in listing.targets:
        target = book.targets.get(target_id)
        if target is None:
            continue
        channel = target.channel
        if _configuration_problem(channel, config, root) is not None:
            skipped.append(
                {"id": target.id, "channel": channel, "reason": "unconfigured"}
            )
            continue
        destination = _make_destination(
            "target",
            target.id,
            target.name,
            channel,
            target.raw,
        )
        if destination["key"] in seen_keys:
            skipped.append(
                {"id": target.id, "channel": channel, "reason": "duplicate"}
            )
            continue
        seen_keys.add(destination["key"])
        destinations.append(destination)

    errors: list[str] = []
    for destination in destinations:
        label = f"{destination['id']} ({destination['channel']})"
        try:
            rendered_text, rendered_subject, rendered_url = _render_destination(
                destination,
                text_template,
                subject_template,
                url_template,
                variables_merged,
            )
        except TemplateError as exc:
            errors.append(f"{label}: template render failed: {exc}")
            destination["subject"] = ""
            destination["text"] = ""
            destination["url"] = ""
            continue
        destination["subject"] = rendered_subject
        destination["text"] = rendered_text
        destination["url"] = rendered_url
        for content_problem in _content_problems(
            destination["channel"],
            rendered_text,
            rendered_subject,
            rendered_url,
            resolved_attachments,
            config,
            root,
            format_kind,
        ):
            errors.append(f"{label}: {content_problem}")

    if not destinations:
        errors.append("broadcast list has no destinations")

    ok = not errors
    destination_keys = sorted(destination["key"] for destination in destinations)
    fingerprint = {
        "list_id": list_id,
        "text_template": text_template,
        "subject_template": subject_template,
        "url_template": url_template,
        "variables": variables_merged,
        "format": format_kind,
        "attachments": [
            {"name": item.name, "size": item.size, "sha256": item.sha256}
            for item in resolved_attachments
        ],
        "destination_keys": destination_keys,
    }
    broadcast_id = hashlib.sha256(
        _canonical_json(fingerprint).encode("utf-8")
    ).hexdigest()[:16]

    by_channel: dict[str, int] = {}
    for destination in destinations:
        channel = destination["channel"]
        by_channel[channel] = by_channel.get(channel, 0) + 1
    counts = {
        "by_channel": by_channel,
        "destinations": len(destinations),
        "skipped": len(skipped),
    }

    samples: list[dict[str, Any]] = []
    per_channel: dict[str, int] = {}
    for destination in destinations:
        channel = destination["channel"]
        current = per_channel.get(channel, 0)
        if current >= 3:
            continue
        per_channel[channel] = current + 1
        samples.append(
            {
                "channel": channel,
                "label": destination["label"],
                "id": destination["id"],
                "subject": destination["subject"],
                "text": destination["text"],
                "url": destination["url"],
            }
        )

    preview_payload = {
        "broadcast_id": broadcast_id,
        "list_id": list_id,
        "ok": ok,
        "text_template": text_template,
        "subject_template": subject_template,
        "url_template": url_template,
        "variables": variables_merged,
        "format": format_kind,
        "template": template,
        "attachments": _attachments_out(resolved_attachments),
        "destinations": destinations,
        "skipped": skipped,
        "errors": errors,
        "counts": counts,
    }
    paths.ensure_dir(state)
    _write_json_atomic(state / "previews" / f"{broadcast_id}.json", preview_payload)

    return {
        "broadcast_id": broadcast_id,
        "ok": ok,
        "counts": counts,
        "destinations": destinations,
        "skipped": skipped,
        "errors": errors,
        "samples": samples,
    }


def _result_copy(result: dict[str, Any]) -> dict[str, Any]:
    return {
        "channel": str(result.get("channel", "")),
        "destination": str(result.get("destination", "")),
        "status": str(result.get("status", "failed")),
        "detail": str(result.get("detail", "")),
        "message_ids": [str(item) for item in (result.get("message_ids") or [])],
    }


def send_broadcast(
    broadcast_id: str,
    config_root: Path | None = None,
    state_dir: Path | None = None,
) -> dict[str, Any]:
    """Send destinations from a stored preview, skipping already completed ones."""
    if not isinstance(broadcast_id, str) or not _SAFE_ID_PATTERN.fullmatch(
        broadcast_id
    ):
        raise ServiceError("invalid broadcast id")
    state = _state_path(state_dir)
    preview_path = state / "previews" / f"{broadcast_id}.json"
    if not preview_path.exists():
        raise ServiceError(f"broadcast preview not found: {broadcast_id}")
    preview = _read_json(preview_path, "broadcast preview")
    if not isinstance(preview, dict):
        raise ServiceError("broadcast preview is corrupt")
    if not preview.get("ok"):
        stored_errors = preview.get("errors") or []
        if isinstance(stored_errors, list) and stored_errors:
            detail = "; ".join(str(item) for item in stored_errors)
        else:
            detail = "preview is not ok"
        raise ServiceError(f"broadcast preview is blocked: {detail}")

    destinations = preview.get("destinations")
    if not isinstance(destinations, list) or not destinations:
        raise ServiceError("broadcast preview has no destinations")
    destination_keys: list[str] = []
    for destination in destinations:
        if (
            not isinstance(destination, dict)
            or not isinstance(destination.get("channel"), str)
            or not isinstance(destination.get("address"), dict)
            or not isinstance(destination.get("id"), str)
            or not isinstance(destination.get("name"), str)
        ):
            raise ServiceError("broadcast preview destinations are corrupt")
        key = _destination_key(destination["channel"], destination["address"])
        destination_keys.append(key)

    sent_path = state / "sent" / f"{broadcast_id}.json"
    existing_results: dict[str, dict[str, Any]] = {}
    if sent_path.exists():
        stored = _read_json(sent_path, "broadcast sent record")
        if not isinstance(stored, dict) or not isinstance(stored.get("results"), dict):
            raise ServiceError("broadcast sent record is corrupt")
        for key, value in stored["results"].items():
            if not isinstance(key, str) or not isinstance(value, dict):
                raise ServiceError("broadcast sent record is corrupt")
            existing_results[key] = _result_copy(value)

    def _is_done(key: str) -> bool:
        result = existing_results.get(key)
        return bool(result and result.get("status") in ("ok", "skipped"))

    if all(_is_done(key) for key in destination_keys):
        results = [_result_copy(existing_results[key]) for key in destination_keys]
        return {"ok": True, "already_sent": True, "results": results}

    config, root = _load_config(config_root)

    list_id = preview.get("list_id")
    if not isinstance(list_id, str):
        raise ServiceError("broadcast preview is corrupt")
    text_template = preview.get("text_template")
    subject_template = preview.get("subject_template")
    url_template = preview.get("url_template")
    if not all(
        isinstance(value, str)
        for value in (text_template, subject_template, url_template)
    ):
        raise ServiceError("broadcast preview content is corrupt")
    stored_variables = preview.get("variables") or {}
    if not isinstance(stored_variables, dict):
        raise ServiceError("broadcast preview variables are corrupt")
    variables = _normalize_variables(stored_variables)
    stored_format = preview.get("format", "plain")
    if not isinstance(stored_format, str):
        raise ServiceError("broadcast preview format is corrupt")
    try:
        format_kind = formatting.normalize_format(stored_format)
    except formatting.FormatError as exc:
        raise ServiceError(f"broadcast preview format is corrupt: {exc}") from None

    stored_attachments = preview.get("attachments") or []
    if not isinstance(stored_attachments, list):
        raise ServiceError("broadcast preview attachments are corrupt")
    attachment_paths: list[str] = []
    for item in stored_attachments:
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            raise ServiceError("broadcast preview attachments are corrupt")
        attachment_paths.append(item["path"])
    if attachment_paths:
        allowed_roots = config.get("attachments", {}).get("allowed_roots") or []
        try:
            resolved_attachments = attachments_mod.resolve_attachments(
                attachment_paths, allowed_roots
            )
        except AttachmentError as exc:
            raise ServiceError(
                f"attachments changed since preview: {exc}"
            ) from None
    else:
        resolved_attachments = []
    if len(resolved_attachments) != len(stored_attachments):
        raise ServiceError("attachments changed since preview")
    for stored_attachment, fresh_attachment in zip(
        stored_attachments, resolved_attachments
    ):
        stored_size = stored_attachment.get("size")
        stored_sha = stored_attachment.get("sha256")
        stored_name = stored_attachment.get("name")
        if (
            not isinstance(stored_size, int)
            or isinstance(stored_size, bool)
            or stored_size != fresh_attachment.size
            or stored_sha != fresh_attachment.sha256
            or stored_name != fresh_attachment.name
        ):
            raise ServiceError(
                f"attachment changed since preview: {fresh_attachment.name}"
            )

    pending: list[
        tuple[str, dict[str, Any], str, str, str]
    ] = []
    for destination, key in zip(destinations, destination_keys):
        if _is_done(key):
            continue
        try:
            rendered_text, rendered_subject, rendered_url = _render_destination(
                destination,
                text_template,
                subject_template,
                url_template,
                variables,
            )
        except TemplateError as exc:
            raise ServiceError(
                f"template render failed for {destination.get('id')}: {exc}"
            ) from None
        pending.append(
            (
                key,
                destination,
                rendered_text,
                rendered_subject,
                rendered_url,
            )
        )

    results_map = dict(existing_results)
    journal_attachments = _journal_attachments(resolved_attachments)
    for key, destination, rendered_text, rendered_subject, rendered_url in pending:
        result = _deliver(
            destination,
            rendered_text,
            rendered_subject,
            rendered_url,
            format_kind,
            resolved_attachments,
            config,
            root,
        )
        results_map[key] = result
        _write_json_atomic(
            sent_path,
            {"broadcast_id": broadcast_id, "results": results_map},
        )
        journal.append_event(
            state,
            {
                "type": "broadcast_destination",
                "broadcast_id": broadcast_id,
                "list_id": list_id,
                "id": destination["id"],
                "channel": destination["channel"],
                "destination": result["destination"],
                "status": result["status"],
                "message_ids": result["message_ids"],
                "attachments": journal_attachments,
            },
        )

    results = [_result_copy(results_map[key]) for key in destination_keys]
    ok = _results_ok(results)
    journal.append_event(
        state,
        {
            "type": "broadcast_summary",
            "broadcast_id": broadcast_id,
            "list_id": list_id,
            "ok": ok,
            "destinations": len(results),
            "status_counts": _status_counts(results),
            "attachments": journal_attachments,
        },
    )
    return {
        "ok": ok,
        "already_sent": False,
        "results": results,
        "errors": [],
    }
