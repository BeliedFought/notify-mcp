#!/usr/bin/env python3
"""Search, extract and measure the standards package without loading whole documents."""

import argparse
import io
import re
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True

STATUS_OK = 0
STATUS_NOT_FOUND = 1
STATUS_USAGE = 2

META_START = "<!-- standard-meta"
META_END = "-->"
META_FIELDS = ("summary", "triggers", "always", "budget_lines")
CYRILLIC_RE = re.compile(r"[\u0400-\u04FF]")
SECTION_NUMBER_RE = re.compile(r"^(\d{2}(?:\.\d{2})*)\.?\s+(.*)$")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
LEDGER_STATUSES = ("active", "closed", "superseded")
LEDGER_NAME_RE = re.compile(r"^ledger-\d{8}\.md$")
MEMORY_LEDGER_ROW_RE = re.compile(
    r"^\|\s*`?(?P<file>ledger-\d{8}\.md)`?\s*\|\s*(?P<status>[^|]*?)\s*\|",
    re.MULTILINE,
)
LEDGER_HEADER_STATUS_RE = re.compile(r"^Status:[ \t]+([A-Za-z-]+)", re.MULTILINE)
DECISIONS_RECORD_LIMIT = 30
DECISIONS_BYTE_LIMIT = 12 * 1024
DEBT_SCRIPT = Path("doc/skills/glob-debts/scripts/debt.py")
DEBT_REGISTRY = Path("data/registries/debts.md")
DEBT_LIST_ARGS = (
    "--format",
    "agent",
    "list",
    "--status",
    "open",
    "--status",
    "triaged",
    "--status",
    "in-work",
    "--status",
    "blocked",
)


def estimate_tokens(text):
    """Approximate tokens as ceil(characters / 4); deterministic and stdlib-only."""
    return (len(text) + 3) // 4


def tokenize(text):
    return re.findall(r"[^\W_]+", text.casefold(), re.UNICODE)


def token_matches(query_token, word):
    if query_token == word:
        return True
    if len(query_token) < 4 or len(word) < 4:
        return False
    if query_token.startswith(word) or word.startswith(query_token):
        return True
    common = 0
    for a, b in zip(query_token, word, strict=False):
        if a != b:
            break
        common += 1
    return common >= 4


def _value_problem(value):
    if not value:
        return "empty value"
    if "--" in value or META_END in value:
        return "value must not contain -- or -->"
    if CYRILLIC_RE.search(value):
        return "value must be English (Cyrillic found)"
    if re.search(r"(?<!\d)\d{2}\.\d{2}(?:\.\d{2})?(?!\d)", value):
        return "value must not contain a section reference"
    return None


def parse_metadata(lines):
    """Return (metadata, error, (start, end)) where start/end are 0-based line indexes."""
    index = 1
    while index < len(lines) and not lines[index].strip():
        index += 1
    if index >= len(lines) or lines[index].strip() != META_START:
        return None, "metadata block must follow the H1 as the first non-empty content", None
    start = index
    index += 1
    values = {}
    while index < len(lines) and lines[index].strip() != META_END:
        line = lines[index].strip()
        if not line:
            index += 1
            continue
        if ":" not in line:
            return None, f"metadata line {index + 1} has no ':'", None
        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip()
        if key not in META_FIELDS:
            return None, f"unknown metadata field {key!r}", None
        if key in values:
            return None, f"duplicate metadata field {key!r}", None
        values[key] = value
        index += 1
    if index >= len(lines) or lines[index].strip() != META_END:
        return None, "metadata block is not closed by -->", None
    end = index
    for field in META_FIELDS:
        if field not in values:
            return None, f"missing metadata field {field!r}", None
    problem = _value_problem(values["summary"])
    if problem:
        return None, f"summary: {problem}", None
    triggers = [part.strip() for part in values["triggers"].split(";")]
    if not triggers or any(not part for part in triggers):
        return None, "triggers must be non-empty semicolon-separated phrases", None
    seen_triggers = set()
    for part in triggers:
        problem = _value_problem(part)
        if problem:
            return None, f"trigger {part!r}: {problem}", None
        folded = part.casefold()
        if folded in seen_triggers:
            return None, f"duplicate trigger {part!r}", None
        seen_triggers.add(folded)
    always_raw = values["always"]
    if always_raw not in ("true", "false"):
        return None, "always must be true or false", None
    try:
        budget = int(values["budget_lines"])
    except ValueError:
        return None, "budget_lines must be an integer", None
    if budget <= 0:
        return None, "budget_lines must be positive", None
    return {
        "summary": values["summary"],
        "triggers": triggers,
        "always": always_raw == "true",
        "budget_lines": budget,
    }, None, (start, end)


def _heading_id(title, level, used):
    match = SECTION_NUMBER_RE.match(title)
    if match:
        heading_id = match.group(1)
        clean_title = match.group(2).strip()
    else:
        clean_title = title.strip()
        slug = re.sub(r"[^a-z0-9]+", "-", clean_title.lower()).strip("-")
        heading_id = slug or f"section-{level}"
    if heading_id in used:
        suffix = 2
        while f"{heading_id}-{suffix}" in used:
            suffix += 1
        heading_id = f"{heading_id}-{suffix}"
    used.add(heading_id)
    return heading_id, clean_title


def parse_headings(lines, metadata_range):
    headings = []
    fence_char = ""
    fence_len = 0
    in_comment = False
    used_ids = set()
    meta_start, meta_end = metadata_range if metadata_range else (-1, -1)
    for index, line in enumerate(lines):
        if index == 0 or meta_start <= index <= meta_end:
            continue
        stripped = line.lstrip()
        if in_comment:
            if META_END in line:
                in_comment = False
            continue
        if stripped.startswith("<!--") and META_END not in line:
            in_comment = True
            continue
        fence = FENCE_RE.match(line)
        if fence:
            marker = fence.group(1)
            if not fence_char:
                fence_char = marker[0]
                fence_len = len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len:
                fence_char = ""
                fence_len = 0
            continue
        if fence_char:
            continue
        heading = HEADING_RE.match(line)
        if not heading:
            continue
        level = len(heading.group(1))
        title = heading.group(2).strip()
        heading_id, clean_title = _heading_id(title, level, used_ids)
        headings.append(
            {
                "id": heading_id,
                "title": clean_title,
                "level": level,
                "start": index,
            }
        )
    for pos, heading in enumerate(headings):
        end = len(lines)
        for later in headings[pos + 1 :]:
            if later["level"] <= heading["level"]:
                end = later["start"]
                break
        heading["end"] = end
    return headings


def load_documents(standards_dir):
    documents = []
    for path in sorted(standards_dir.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        lines = text.splitlines()
        meta, error, meta_range = parse_metadata(lines) if lines else (None, "empty file", None)
        headings = []
        if lines:
            headings = parse_headings(lines, meta_range)
        intro_end = headings[0]["start"] if headings else len(lines)
        intro_start = (meta_range[1] + 1) if meta_range else 1
        intro_text = "\n".join(lines[intro_start:intro_end]).strip()
        documents.append(
            {
                "name": path.name,
                "path": path,
                "text": text,
                "lines": lines,
                "meta": meta,
                "meta_error": error,
                "meta_range": meta_range,
                "headings": headings,
                "intro": intro_text,
            }
        )
    return documents


def _section_text(document, start, end):
    return "\n".join(document["lines"][start:end])


def _outline(document):
    if not document["headings"]:
        return []
    min_level = min(heading["level"] for heading in document["headings"])
    return [heading for heading in document["headings"] if heading["level"] == min_level]


def _score_section(document, heading, query_tokens):
    heading_tokens = set(tokenize(heading["title"]))
    body_tokens = set(tokenize(_section_text(document, heading["start"], heading["end"])))
    matched = []
    heading_hits = 0
    body_hits = 0
    for query_token in query_tokens:
        heading_hit = any(token_matches(query_token, word) for word in heading_tokens)
        body_hit = any(token_matches(query_token, word) for word in body_tokens)
        if heading_hit or body_hit:
            matched.append(query_token)
            heading_hits += 1 if heading_hit else 0
            body_hits += 1 if body_hit else 0
    score = len(matched) * 10 + heading_hits * 2 + body_hits
    return score, matched


def _intro_section(document, query_tokens):
    if not document["intro"]:
        return None
    heading = {
        "id": "intro",
        "title": "Introduction",
        "level": 0,
        "start": (document["meta_range"][1] + 1) if document["meta_range"] else 1,
        "end": document["headings"][0]["start"] if document["headings"] else len(document["lines"]),
    }
    score, matched = _score_section(document, heading, query_tokens)
    if score:
        return heading, score, matched
    return None


def _print_outline(document, out):
    for heading in _outline(document):
        text = _section_text(document, heading["start"], heading["end"])
        start_line = heading["start"] + 1
        end_line = heading["end"]
        out.write(
            f"    - {heading['id']}  {heading['title']}  "
            f"(lines {start_line}-{end_line}, ~{estimate_tokens(text)} tokens)\n"
        )


def command_find(arguments, standards_dir):
    query = " ".join(arguments.query)
    query_tokens = list(dict.fromkeys(tokenize(query)))
    if not query_tokens:
        sys.stderr.write("Error: empty query\n")
        return STATUS_USAGE
    limit = arguments.limit
    if limit <= 0:
        sys.stderr.write("Error: --limit must be positive\n")
        return STATUS_USAGE
    documents = load_documents(standards_dir)
    section_matches = []
    trigger_matches = []
    for document in documents:
        meta = document["meta"] or {"triggers": [], "summary": ""}
        trigger_text = " ".join(meta["triggers"]) + " " + meta["summary"]
        trigger_tokens = set(tokenize(trigger_text))
        trigger_hit = [
            token
            for token in query_tokens
            if any(token_matches(token, word) for word in trigger_tokens)
        ]
        doc_section_matches = 0
        for heading in document["headings"]:
            score, matched = _score_section(document, heading, query_tokens)
            if score:
                doc_section_matches += 1
                section_matches.append(
                    {
                        "document": document,
                        "heading": heading,
                        "score": score + (1 if trigger_hit else 0),
                        "matched": matched,
                    }
                )
        intro = _intro_section(document, query_tokens)
        if intro:
            heading, score, matched = intro
            doc_section_matches += 1
            section_matches.append(
                {
                    "document": document,
                    "heading": heading,
                    "score": score + (1 if trigger_hit else 0),
                    "matched": matched,
                }
            )
        if trigger_hit and doc_section_matches == 0:
            trigger_matches.append({"document": document, "matched": trigger_hit})
    section_matches.sort(
        key=lambda item: (
            -item["score"],
            item["document"]["name"],
            item["heading"]["start"],
            item["heading"]["id"],
        )
    )
    trigger_matches.sort(key=lambda item: item["document"]["name"])
    out = io.StringIO()
    if section_matches:
        selected = section_matches[:limit]
        out.write(
            f"Section candidates: {len(selected)} of {len(section_matches)} (limit {limit})\n",
        )
        for position, item in enumerate(selected, 1):
            document = item["document"]
            heading = item["heading"]
            text = _section_text(document, heading["start"], heading["end"])
            out.write(
                f"{position}. {document['name']}#{heading['id']}  {heading['title']}\n"
                f"   Lines: {heading['start'] + 1}-{heading['end']} "
                f"({heading['end'] - heading['start']} lines, ~{estimate_tokens(text)} tokens)\n"
                f"   Matched: {', '.join(item['matched'])}\n"
            )
    if trigger_matches:
        out.write(f"Document matches (outline): {len(trigger_matches)}\n")
        for item in trigger_matches:
            document = item["document"]
            meta = document["meta"]
            out.write(
                f"- {document['name']}  ({len(document['lines'])} lines, "
                f"~{estimate_tokens(document['text'])} tokens)\n"
                f"  Summary: {meta['summary']}\n"
                f"  Matched: {', '.join(item['matched'])}\n"
                "  Outline:\n"
            )
            _print_outline(document, out)
    if not section_matches and not trigger_matches:
        sys.stderr.write(
            "No matches. Broaden the query, try a synonym, or list documents with --check/--help.\n"
        )
        return STATUS_NOT_FOUND
    sys.stdout.write(out.getvalue())
    return STATUS_OK


def _resolve_document(documents, name, standards_dir):
    if not name or any(char in name for char in ("/", "\\", "\x00")) or ".." in name:
        return None, "invalid document name"
    if Path(name).is_absolute():
        return None, "invalid document name"
    for document in documents:
        if document["name"] == name:
            resolved = document["path"].resolve()
            try:
                resolved.relative_to(standards_dir.resolve())
            except ValueError:
                return None, "document path escapes the standards directory"
            if document["path"].is_symlink():
                return None, "symlinks are not allowed"
            return document, None
    return None, f"unknown document {name!r}"


def command_show(arguments, standards_dir):
    target = arguments.target
    if "#" in target:
        name, section_id = target.split("#", 1)
    else:
        name, section_id = target, ""
    documents = load_documents(standards_dir)
    document, error = _resolve_document(documents, name, standards_dir)
    if error:
        sys.stderr.write(f"Error: {error}\n")
        return STATUS_USAGE
    if arguments.full:
        if section_id:
            sys.stderr.write("Error: --full does not accept a section\n")
            return STATUS_USAGE
        sys.stdout.write(document["text"])
        if not document["text"].endswith("\n"):
            sys.stdout.write("\n")
        return STATUS_OK
    meta = document["meta"]
    if not section_id:
        if meta:
            sys.stdout.write(
                f"Document: {document['name']}\n"
                f"Lines: {len(document['lines'])} (~{estimate_tokens(document['text'])} tokens, "
                f"budget {meta['budget_lines']})\n"
                f"Summary: {meta['summary']}\n"
                f"Triggers: {'; '.join(meta['triggers'])}\n"
                f"Always: {'true' if meta['always'] else 'false'}\n"
                "Outline:\n"
            )
        else:
            sys.stdout.write(
                f"Document: {document['name']}\n"
                f"Lines: {len(document['lines'])} (~{estimate_tokens(document['text'])} tokens)\n"
                "Outline:\n"
            )
        _print_outline(document, sys.stdout)
        return STATUS_OK
    for heading in document["headings"]:
        if heading["id"] == section_id:
            text = _section_text(document, heading["start"], heading["end"])
            sys.stdout.write(text)
            if not text.endswith("\n"):
                sys.stdout.write("\n")
            return STATUS_OK
    sys.stderr.write(
        f"Error: section {section_id!r} not found in {document['name']}; "
        f"available: {', '.join(h['id'] for h in document['headings']) or 'none'}\n"
    )
    return STATUS_NOT_FOUND


def _read_text(path):
    if not path.is_file():
        return None
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return None


def _ledger_row_status(cell):
    """The status word of a `memory.md` status cell: the text before the comma."""
    return cell.split(",")[0].strip().split(" ")[0].lower()


def ledger_status(root, name):
    """Lifecycle status of a ledger: memory.md row, ledger Status: line, else active."""
    memory_text = _read_text(root / "data" / "memory" / "memory.md")
    if memory_text is not None:
        for match in MEMORY_LEDGER_ROW_RE.finditer(memory_text):
            if match.group("file") == name:
                word = _ledger_row_status(match.group("status"))
                if word in LEDGER_STATUSES:
                    return word
    ledger_text = _read_text(root / "data" / "memory" / name)
    if ledger_text is not None:
        match = LEDGER_HEADER_STATUS_RE.search(ledger_text)
        word = match.group(1).lower() if match else ""
        if word in LEDGER_STATUSES:
            return word
    return "active"


def _decisions_top(text):
    """The top of decisions.md: up to 30 records or 12 KB of record bytes."""
    lines = text.splitlines(keepends=True)
    starts = [index for index, line in enumerate(lines) if line.startswith("## ")]
    if not starts:
        data = text.encode("utf-8")[:DECISIONS_BYTE_LIMIT]
        return data.decode("utf-8", errors="ignore")
    selected = ["".join(lines[: starts[0]])]
    record_bytes = 0
    for position, start in enumerate(starts[:DECISIONS_RECORD_LIMIT]):
        end = starts[position + 1] if position + 1 < len(starts) else len(lines)
        record = "".join(lines[start:end])
        size = len(record.encode("utf-8"))
        if record_bytes + size > DECISIONS_BYTE_LIMIT:
            break
        selected.append(record)
        record_bytes += size
    return "".join(selected)


def _active_debt_output(root):
    """Agent-format output of the active debt list, or empty when unavailable."""
    script = root / DEBT_SCRIPT
    if not script.is_file() or not (root / DEBT_REGISTRY).is_file():
        return ""
    try:
        result = subprocess.run(
            [sys.executable, "-B", str(script), *DEBT_LIST_ARGS],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    if result.returncode != 0:
        return ""
    return result.stdout


def cold_start(root):
    """Measure the mandatory session entry set as (label, lines, tokens) tuples."""
    entries = []

    def add_text(label, text):
        text = text or ""
        entries.append((label, len(text.splitlines()), estimate_tokens(text)))

    add_text("AGENTS.md", _read_text(root / "AGENTS.md"))
    add_text(
        "doc/standards/_index_standards.md",
        _read_text(root / "doc" / "standards" / "_index_standards.md"),
    )
    hub_index = "doc/skills/_index_skills_hub.md"
    repo_index = "doc/skills/_index_skills_repo.md"
    if (root / hub_index).is_file():
        skills_index = hub_index
    elif (root / repo_index).is_file():
        skills_index = repo_index
    else:
        skills_index = hub_index
    add_text(skills_index, _read_text(root / skills_index))
    add_text(
        "doc/specs/_index_specs.md",
        _read_text(root / "doc" / "specs" / "_index_specs.md"),
    )
    add_text("data/memory/memory.md", _read_text(root / "data" / "memory" / "memory.md"))
    add_text("data/memory/env.md", _read_text(root / "data" / "memory" / "env.md"))
    decisions = _read_text(root / "data" / "memory" / "decisions.md")
    add_text("data/memory/decisions.md", _decisions_top(decisions) if decisions else "")
    memory_dir = root / "data" / "memory"
    if memory_dir.is_dir():
        names = sorted(
            path.name
            for path in memory_dir.glob("ledger-*.md")
            if LEDGER_NAME_RE.match(path.name)
        )
        for name in names:
            if ledger_status(root, name) != "active":
                continue
            add_text(f"data/memory/{name}", _read_text(memory_dir / name))
    add_text("data/registries/debts.md", _active_debt_output(root))
    return entries


def command_tokens(arguments, standards_dir):
    documents = load_documents(standards_dir)
    out = io.StringIO()
    total = 0
    for document in documents:
        tokens = estimate_tokens(document["text"])
        total += tokens
        budget = document["meta"]["budget_lines"] if document["meta"] else "-"
        out.write(
            f"Document: {document['name']}  lines={len(document['lines'])}  "
            f"tokens=~{tokens}  budget={budget}\n"
        )
        if arguments.sections:
            for heading in document["headings"]:
                text = _section_text(document, heading["start"], heading["end"])
                out.write(
                    f"  Section: {heading['id']}  {heading['title']}  "
                    f"lines={heading['start'] + 1}-{heading['end']}  "
                    f"tokens=~{estimate_tokens(text)}\n"
                )
    out.write(f"Standards total: {len(documents)} documents, ~{total} tokens\n")
    root = standards_dir.parent.parent
    out.write("Cold start:\n")
    cold_total = 0
    for label, lines, tokens in cold_start(root):
        cold_total += tokens
        out.write(f"  {label}: lines={lines} tokens=~{tokens}\n")
    out.write(f"Cold-start total: ~{cold_total} tokens\n")
    sys.stdout.write(out.getvalue())
    return STATUS_OK


def command_check(standards_dir):
    documents = load_documents(standards_dir)
    errors = []
    for document in documents:
        name = document["name"]
        if document["meta_error"]:
            errors.append(f"{name}: {document['meta_error']}")
            continue
        actual = len(document["lines"])
        budget = document["meta"]["budget_lines"]
        if actual > budget:
            errors.append(f"{name}: {actual} lines exceed budget_lines {budget}")
        seen_ids = {}
        for heading in document["headings"]:
            if heading["id"] in seen_ids:
                errors.append(f"{name}: duplicate section id {heading['id']!r}")
            seen_ids[heading["id"]] = heading["title"]
    if errors:
        for error in errors:
            sys.stderr.write(f"Error: {error}\n")
        sys.stderr.write(
            f"Metadata check failed: {len(errors)} findings in {len(documents)} documents\n",
        )
        return STATUS_NOT_FOUND
    sys.stdout.write(f"Metadata check passed: {len(documents)} documents\n")
    return STATUS_OK


def build_parser():
    parser = argparse.ArgumentParser(
        prog="standards_find.py",
        description="Search, extract and measure standards sections "
        "without loading whole documents.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="validate metadata blocks and line budgets",
    )
    subparsers = parser.add_subparsers(dest="command")
    find_parser = subparsers.add_parser("find", help="find candidate sections by query words")
    find_parser.add_argument(
        "--limit",
        type=int,
        default=8,
        help="maximum section candidates (default 8)",
    )
    find_parser.add_argument(
        "query",
        nargs="+",
        help="query words; use -- before a leading-dash term",
    )
    show_parser = subparsers.add_parser("show", help="show a document outline or one section")
    show_parser.add_argument("--full", action="store_true", help="print the whole document")
    show_parser.add_argument("target", help="document.md or document.md#section-id")
    tokens_parser = subparsers.add_parser("tokens", help="report approximate token counts")
    tokens_parser.add_argument("--sections", action="store_true", help="include every section")
    return parser


def resolve_standards_dir():
    return Path(__file__).resolve().parent.parent


def main(argv=None, standards_dir=None):
    arguments_list = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    if arguments_list and arguments_list[0] == "--check":
        if len(arguments_list) > 1:
            sys.stderr.write("Error: --check takes no arguments\n")
            return STATUS_USAGE
        arguments = parser.parse_args([])
        if arguments.command:
            return STATUS_USAGE
        return command_check(standards_dir or resolve_standards_dir())
    arguments = parser.parse_args(arguments_list)
    target_dir = standards_dir or resolve_standards_dir()
    if arguments.check:
        return command_check(target_dir)
    if arguments.command == "find":
        return command_find(arguments, target_dir)
    if arguments.command == "show":
        return command_show(arguments, target_dir)
    if arguments.command == "tokens":
        return command_tokens(arguments, target_dir)
    parser.print_help()
    return STATUS_USAGE


if __name__ == "__main__":
    raise SystemExit(main())
