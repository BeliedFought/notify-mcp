"""Formatting support shared by service validation and channel adapters."""

from __future__ import annotations

import html
import re
from typing import Any

FORMATS = ("plain", "markdown", "html")


class FormatError(Exception):
    """Raised when a requested format is unsupported or malformed."""


def normalize_format(value: Any) -> str:
    if value is None:
        return "plain"
    if not isinstance(value, str):
        raise FormatError("format must be a string")
    fmt = value.strip().lower()
    if not fmt:
        return "plain"
    if fmt not in FORMATS:
        raise FormatError(
            f"unsupported format: {fmt}; supported: {', '.join(FORMATS)}"
        )
    return fmt


def supports_format(formatting: Any, fmt: str) -> bool:
    if not isinstance(formatting, str):
        return False
    return fmt in [part.strip().lower() for part in formatting.split(",")]


_HTML_HEAD = """<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>
body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif; font-size: 15px; line-height: 1.6; color: #1a1a1a; margin: 0; padding: 24px; background-color: #f4f4f5; }
.container { max-width: 720px; margin: 0 auto; background-color: #ffffff; padding: 32px; border-radius: 8px; }
h1, h2, h3, h4 { color: #18181b; line-height: 1.3; }
h1 { font-size: 1.5em; border-bottom: 1px solid #e4e4e7; padding-bottom: 8px; }
h2 { font-size: 1.25em; }
h3 { font-size: 1.1em; }
a { color: #2563eb; }
table { border-collapse: collapse; width: 100%; margin: 16px 0; }
th, td { border: 1px solid #d4d4d8; padding: 8px 12px; text-align: left; }
th { background-color: #f4f4f5; }
code { background-color: #f4f4f5; padding: 2px 6px; border-radius: 4px; font-family: Consolas, monospace; font-size: 0.9em; }
pre { background-color: #18181b; color: #f4f4f5; padding: 16px; border-radius: 6px; overflow-x: auto; }
pre code { background-color: transparent; padding: 0; color: inherit; }
blockquote { border-left: 4px solid #d4d4d8; margin: 16px 0; padding: 8px 16px; color: #52525b; }
hr { border: none; border-top: 1px solid #e4e4e7; margin: 24px 0; }
</style>
</head>
<body>
<div class="container">
{body}
</div>
</body>
</html>
"""


def _is_full_html(text: str) -> bool:
    lowered = text.lstrip().lower()
    return lowered.startswith("<!doctype html") or lowered.startswith("<html")


def wrap_html(body_or_document: str) -> str:
    if _is_full_html(body_or_document):
        return body_or_document
    return _HTML_HEAD.replace("{body}", body_or_document)


def plain_to_html(text: str) -> str:
    return wrap_html(
        '<div style="white-space: pre-wrap;">' + html.escape(text) + "</div>"
    )


def html_to_plain(text: str) -> str:
    cleaned = re.sub(
        r"(?is)<(script|style)\b[^>]*>.*?</\1>", "", text or ""
    )
    cleaned = re.sub(r"(?i)<br\s*/?>", "\n", cleaned)
    cleaned = re.sub(
        r"(?i)</(p|div|li|tr|h[1-6]|blockquote|pre|table)\s*>", "\n", cleaned
    )
    cleaned = re.sub(r"(?s)<[^>]+>", "", cleaned)
    cleaned = html.unescape(cleaned)
    cleaned = re.sub(r"[ \t]+\n", "\n", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


_FENCE_RE = re.compile(r"^\s*```([A-Za-z0-9_+-]*)\s*$")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_UL_RE = re.compile(r"^\s*[-*+]\s+(.*)$")
_OL_RE = re.compile(r"^\s*\d+[.)]\s+(.*)$")
_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$")
_HR_RE = re.compile(r"^\s*([-*_])(?:\s*\1){2,}\s*$")


def _inline(text: str) -> str:
    tokens: list[str] = []

    def stash_code(match: re.Match[str]) -> str:
        tokens.append("<code>" + html.escape(match.group(1)) + "</code>")
        return f"\x00CODE{len(tokens) - 1}\x00"

    text = re.sub(r"`([^`\n]+)`", stash_code, text)
    escaped = html.escape(text)
    escaped = re.sub(
        r"\[([^\]]+)\]\(((?:https?://|mailto:)[^\s)]+)\)",
        lambda m: f'<a href="{m.group(2)}">{m.group(1)}</a>',
        escaped,
    )
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"__(.+?)__", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<em>\1</em>", escaped)
    escaped = re.sub(r"(?<!\w)_([^_\n]+)_(?!\w)", r"<em>\1</em>", escaped)
    escaped = re.sub(r"~~(.+?)~~", r"<del>\1</del>", escaped)
    escaped = re.sub(r"\x00CODE(\d+)\x00", lambda m: tokens[int(m.group(1))], escaped)
    return escaped


def _split_table_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def _is_table_start(lines: list[str], index: int) -> bool:
    if index + 1 >= len(lines):
        return False
    return "|" in lines[index] and bool(_TABLE_SEP_RE.match(lines[index + 1]))


def _block_html(lines: list[str]) -> tuple[list[str], int]:
    blocks: list[str] = []
    paragraph: list[str] = []

    def flush_paragraph() -> None:
        if paragraph:
            blocks.append("<p>" + "<br>\n".join(paragraph) + "</p>")
            paragraph.clear()

    index = 0
    total = len(lines)
    while index < total:
        line = lines[index]
        if not line.strip():
            flush_paragraph()
            index += 1
            continue
        fence = _FENCE_RE.match(line)
        if fence:
            flush_paragraph()
            lang = fence.group(1)
            index += 1
            code_lines: list[str] = []
            while index < total and not _FENCE_RE.match(lines[index]):
                code_lines.append(lines[index])
                index += 1
            index += 1 if index < total else 0
            cls = f' class="language-{html.escape(lang)}"' if lang else ""
            blocks.append(
                f"<pre><code{cls}>" + html.escape("\n".join(code_lines)) + "</code></pre>"
            )
            continue
        heading = _HEADING_RE.match(line)
        if heading:
            flush_paragraph()
            level = len(heading.group(1))
            blocks.append(f"<h{level}>{_inline(heading.group(2).strip())}</h{level}>")
            index += 1
            continue
        if _HR_RE.match(line):
            flush_paragraph()
            blocks.append("<hr>")
            index += 1
            continue
        if line.lstrip().startswith(">"):
            flush_paragraph()
            quote_lines: list[str] = []
            while index < total and lines[index].lstrip().startswith(">"):
                quote = re.sub(r"^\s*>\s?", "", lines[index])
                quote_lines.append(_inline(quote))
                index += 1
            blocks.append("<blockquote><p>" + "<br>\n".join(quote_lines) + "</p></blockquote>")
            continue
        if _is_table_start(lines, index):
            flush_paragraph()
            header = _split_table_row(lines[index])
            aligns: list[str] = []
            for cell in _split_table_row(lines[index + 1]):
                left = cell.startswith(":")
                right = cell.endswith(":")
                if left and right:
                    aligns.append("center")
                elif right:
                    aligns.append("right")
                elif left:
                    aligns.append("left")
                else:
                    aligns.append("")
            index += 2
            rows: list[list[str]] = []
            while index < total and "|" in lines[index] and lines[index].strip():
                if _FENCE_RE.match(lines[index]):
                    break
                rows.append(_split_table_row(lines[index]))
                index += 1
            out = ["<table><thead><tr>"]
            for pos, cell in enumerate(header):
                align = aligns[pos] if pos < len(aligns) else ""
                attr = f' style="text-align: {align};"' if align else ""
                out.append(f"<th{attr}>{_inline(cell)}</th>")
            out.append("</tr></thead><tbody>")
            for row in rows:
                out.append("<tr>")
                for pos in range(len(header)):
                    cell = row[pos] if pos < len(row) else ""
                    align = aligns[pos] if pos < len(aligns) else ""
                    attr = f' style="text-align: {align};"' if align else ""
                    out.append(f"<td{attr}>{_inline(cell)}</td>")
                out.append("</tr>")
            out.append("</tbody></table>")
            blocks.append("".join(out))
            continue
        ul = _UL_RE.match(line)
        ol = _OL_RE.match(line)
        if ul or ol:
            flush_paragraph()
            ordered = bool(ol)
            pattern = _OL_RE if ordered else _UL_RE
            items: list[str] = []
            while index < total:
                item = pattern.match(lines[index])
                if not item:
                    break
                items.append("<li>" + _inline(item.group(1).strip()) + "</li>")
                index += 1
            tag = "ol" if ordered else "ul"
            blocks.append(f"<{tag}>" + "".join(items) + f"</{tag}>")
            continue
        paragraph.append(_inline(line.strip()))
        index += 1
    flush_paragraph()
    return blocks, index


def markdown_to_html(text: str) -> str:
    body, _ = _block_html((text or "").replace("\r\n", "\n").split("\n"))
    return wrap_html("\n".join(body))


def render_mail_bodies(text: str, fmt: str = "plain") -> tuple[str, str]:
    """Return (plain_text, html_text) for one mail body."""
    normalized = normalize_format(fmt)
    raw = text if isinstance(text, str) else str(text)
    if normalized == "html":
        return html_to_plain(raw), wrap_html(raw)
    if normalized == "markdown":
        return raw, markdown_to_html(raw)
    return raw, plain_to_html(raw)
