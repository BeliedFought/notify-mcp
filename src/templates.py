"""Template loading and variable rendering."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from .formatting import FormatError, normalize_format

ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_TOKEN_PATTERN = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")


class TemplateError(Exception):
    """Raised when a template cannot be loaded or rendered."""


@dataclass
class Template:
    id: str
    subject: str
    text: str
    url: str = ""
    format: str = "plain"


def _template_path(config_root: Path, template_id: str) -> Path:
    if not isinstance(template_id, str) or not ID_PATTERN.fullmatch(template_id):
        raise TemplateError(f"invalid template id: {template_id!r}")
    return Path(config_root) / "templates" / f"{template_id}.json"


def load_template(config_root: Path, template_id: str) -> Template:
    """Load templates/<template_id>.json; subject, text and url default to empty."""
    path = _template_path(config_root, template_id)
    if not path.exists():
        raise TemplateError(f"template not found: {path}")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise TemplateError(
            f"cannot read template {path}: {type(exc).__name__}"
        ) from exc
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise TemplateError(
            f"invalid JSON in template {path} at line {exc.lineno} column {exc.colno}"
        ) from exc
    if not isinstance(raw, dict):
        raise TemplateError(f"template {path}: root must be an object")
    fields: dict[str, str] = {}
    for field in ("subject", "text", "url"):
        value = raw.get(field, "")
        if not isinstance(value, str):
            raise TemplateError(f"template {path}: {field} must be a string")
        fields[field] = value
    raw_format = raw.get("format", "plain")
    if not isinstance(raw_format, str):
        raise TemplateError(f"template {path}: format must be a string")
    try:
        fields["format"] = normalize_format(raw_format)
    except FormatError as exc:
        raise TemplateError(f"template {path}: {exc}") from None
    return Template(
        id=template_id,
        subject=fields["subject"],
        text=fields["text"],
        url=fields["url"],
        format=fields["format"],
    )


def list_templates(config_root: Path) -> list[str]:
    """Return sorted template ids found in templates/*.json."""
    templates_dir = Path(config_root) / "templates"
    if not templates_dir.exists():
        return []
    if not templates_dir.is_dir():
        raise TemplateError(f"templates path is not a directory: {templates_dir}")
    try:
        entries = sorted(templates_dir.iterdir(), key=lambda item: item.name)
    except OSError as exc:
        raise TemplateError(
            f"cannot list templates directory {templates_dir}: {type(exc).__name__}"
        ) from exc
    ids: list[str] = []
    for entry in entries:
        if entry.suffix != ".json":
            continue
        if not entry.is_file():
            raise TemplateError(f"template is not a regular file: {entry}")
        if not ID_PATTERN.fullmatch(entry.stem):
            raise TemplateError(
                f"invalid template id '{entry.stem}' in file: {entry}"
            )
        ids.append(entry.stem)
    return sorted(ids)


def render(text: str, variables: dict[str, object]) -> str:
    """Replace {{ name }} tokens with str(value), rejecting unknown tokens."""
    if not isinstance(text, str):
        raise TemplateError("template text must be a string")
    if not isinstance(variables, dict):
        raise TemplateError("template variables must be a mapping")

    def replace(match: re.Match[str]) -> str:
        token = match.group(1).strip()
        if token not in variables:
            label = token if token else "''"
            raise TemplateError(f"unknown template variable: {label}")
        return str(variables[token])

    return _TOKEN_PATTERN.sub(replace, text)
