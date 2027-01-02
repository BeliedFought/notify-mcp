#!/usr/bin/env python3
"""Shared model, parser, and validator for the debt registry.

Canon: doc/standards/debt_standards.md.
The module is self-sufficient: standard library only, no project imports.
"""

from __future__ import annotations

import contextlib
import datetime
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows has no fcntl; msvcrt answers there
    fcntl = None
try:
    import msvcrt
except ImportError:  # POSIX has no msvcrt; fcntl answers there
    msvcrt = None

MARKER = "<!-- debt-registry: schema=1 -->"
MIGRATION_MARKER = "<!-- debt-migration: schema=1 -->"
REGISTRY_REL = Path("data/registries/debts.md")
MIGRATION_GLOB = "debts-migration-*.md"

COLUMNS = [
    "ID",
    "Class",
    "Importance",
    "Status",
    "Area",
    "Item",
    "Evidence",
    "Opened",
    "Review",
    "Closed",
]
CLASSES = {"defect", "data", "contract", "decision", "risk", "docs", "debt"}
STATUSES = {
    "suspected",
    "open",
    "triaged",
    "in-work",
    "blocked",
    "accepted",
    "closed",
    "rejected",
    "duplicate",
}
IMPORTANCE = {"S1", "S2", "S3"}
DISPOSITIONS = {
    "imported",
    "merged",
    "closed",
    "suspected",
    "not-a-debt",
    "superseded",
    "out-of-scope",
    "aggregate",
    "pending",
}
# Dispositions that carry a registry row written by `migrate import` (canon 08.03).
IMPORTING = frozenset({"imported", "suspected", "closed", "aggregate"})
ACTIVE = {"suspected", "open", "triaged", "in-work", "blocked", "accepted"}
# The active count a reader expects: work that is neither accepted nor unproven.
ACTIVE_WORK = {"open", "triaged", "in-work", "blocked"}
ID_RE = re.compile(r"^D-(?P<scope>[a-z][a-z0-9-]*)-(?P<date>\d{8})-(?P<seq>\d{2,})$")
LEGACY_ID_RE = re.compile(r"^D-[a-z0-9]+-\d{8}-\d{2}-\d{2}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
WINDOW_RE = re.compile(r"window=\d{4}-\d{2}-\d{2}\.\.\d{4}-\d{2}-\d{2}")
CLOSING_PROOF_RE = re.compile(r"^(commit [0-9a-f]{7,40}|test \S+|measurement \S+)$")
SECRET_RE = re.compile(r"(?i)\b(password|passwd|secret|token|api[_-]?key)\b\s*[:=]\s*\S+")
PRIVATE_KEY_RE = re.compile(r"BEGIN [A-Z ]*PRIVATE KEY")
AWS_KEY_RE = re.compile(r"\bAKIA[0-9A-Z]{16}\b")
TODO_RE = re.compile(r"TODO\(([^)]*)\)")
# A new identity or a `Legacy-ID` alias with its fourth segment (canon 03.04);
# shared by the ledger line patterns and by the identity quoted in a TODO or a pointer.
IDENTITY_RE_BODY = r"D-[a-z][a-z0-9-]*-\d{8}-\d{2,}(?:-\d{2})?"
DEBT_ID_IN_TEXT_RE = re.compile(IDENTITY_RE_BODY)
# One physical line: `[ \t]` separators keep a pointer spread over two lines
# from matching as one, and the action after the third dash is optional so the
# short form `- D-<...> - closed` is matched too (debt_standards.md 06.01).
LEDGER_RE = re.compile(
    rf"^-[ \t]+`?(?P<id>{IDENTITY_RE_BODY})`?[ \t]+-[ \t]+"
    rf"(?P<status>[a-z]+(?:-[a-z]+)*)(?:[ \t]+-[ \t]+\S.*)?$",
    re.MULTILINE,
)
# The lifecycle of a session ledger in the `memory.md` registry
# (memory_standards.md 04.01, 04.03): one word at the start of the status cell.
LEDGER_STATUSES = ("active", "closed", "superseded")
MEMORY_LEDGER_ROW_RE = re.compile(
    r"^\|\s*`?(?P<file>ledger-\d{8}\.md)`?\s*\|\s*(?P<status>[^|]*?)\s*\|",
    re.MULTILINE,
)
# The `Status:` header line of a ledger file: its first word carries the
# lifecycle status when the memory registry has no row for the file.
LEDGER_HEADER_STATUS_RE = re.compile(r"^Status:[ \t]+([A-Za-z-]+)", re.MULTILINE)
MEMORY_INDEX = "data/memory/memory.md"
SCAN_TEXT_RE = re.compile(r"(?i)\b(debt|долг|defect|риск|risk)\b")
SCAN_SECTION_RE = re.compile(
    r"^#{2,4}\s+(?:\d+(?:\.\d+)*\.?\s+)?"
    r"(Debts?|Долги|Risks?|Риски|Принятые риски|Accepted risks|"
    r"Осознанно не делаем|Out of scope)\b",
    re.IGNORECASE,
)
SCAN_TABLE_HEAD_RE = re.compile(r"^\|\s*(Debt|Долг|Risk|Риск|Пункт)\s*\|", re.IGNORECASE)
MANIFEST_COLUMNS = [
    "Repository",
    "Source",
    "Locator",
    "Raw",
    "Disposition",
    "New ID",
    "Canonical",
    "Reason",
    "Evidence",
    "Legacy ID",
    "Class",
    "Importance",
    "Area",
    "Item",
    "Opened",
    "Status",
    "Owner",
    "Acceptance",
    "Review",
    "Closed",
    "Closing proof",
    "Link",
]
FILE_SUFFIXES = {".py", ".js", ".ts", ".sh", ".html", ".css"}
SKIP_DIRS = {
    ".git",
    ".venv",
    "node_modules",
    ".trash",
    ".backup",
    ".arch",
    "tmp",
    "__pycache__",
}
SKIP_PREFIXES = {("data", "reports"), ("data", "cache")}

BLOCK_LABELS = {
    "context": "Context",
    "impact": "Impact",
    "acceptance": "Acceptance",
    "owner": "Owner",
    "link": "Link",
    "legacy-id": "Legacy-ID",
    "measurement": "Measurement",
    "options and decision": "Options and decision",
    "canonical": "Canonical",
    "blocked reason": "Blocked reason",
    "accepted reason": "Accepted reason",
    "history": "History",
}


class RegistryError(Exception):
    """The registry cannot be parsed or written."""


@dataclass
class Finding:
    message: str
    line: int | None = None
    severity: str = "error"
    path: str | None = None

    def render(self, path: str) -> str:
        label = self.path or path
        prefix = (
            f"- {label}:{self.line} - {self.message}"
            if self.line
            else f"- {label} - {self.message}"
        )
        return f"warning: {prefix}" if self.severity == "warning" else prefix


@dataclass
class Registry:
    preamble: list[str] = field(default_factory=list)
    rows: list[dict] = field(default_factory=list)
    blocks: dict[str, dict[str, str]] = field(default_factory=dict)
    block_lines: dict[str, int] = field(default_factory=dict)
    extra: list[str] = field(default_factory=list)
    legacy: bool = False
    path: Path | None = None

    def row(self, identity: str) -> dict | None:
        for row in self.rows:
            if row["ID"] == identity:
                return row
        return None

    def block(self, identity: str) -> dict[str, str]:
        return self.blocks.setdefault(identity, {})

    @property
    def scopes(self) -> list[str]:
        for line in self.preamble:
            match = re.match(r"^Scopes:\s*(.+?)\s*\.?\s*$", line)
            if match:
                return [part.strip() for part in match.group(1).split(",") if part.strip()]
        return []

    def render(self) -> str:
        lines = list(self.preamble)
        if not any(line.strip() for line in lines):
            lines = [MARKER, "# Registry: debts", ""]
        if MARKER not in lines:
            lines.insert(0, MARKER)
        if not any(line.startswith("# ") for line in lines):
            insert_at = 1 if lines and lines[0] == MARKER else 0
            lines.insert(insert_at, "# Registry: debts")
        while lines and not lines[-1].strip():
            lines.pop()
        lines.append("")
        lines.append("| " + " | ".join(COLUMNS) + " |")
        lines.append("| " + " | ".join("---" for _ in COLUMNS) + " |")
        ordered = sorted(self.rows, key=lambda row: row.get("ID", ""))
        for row in ordered:
            lines.append(render_row(row))
        block_ids = [row["ID"] for row in ordered if row["ID"] in self.blocks]
        block_ids += [identity for identity in self.blocks if identity not in block_ids]
        if block_ids:
            lines.append("")
            lines.append("## Detail blocks")
            for identity in block_ids:
                lines.append("")
                lines.append(f"### {identity}")
                lines.extend(render_block(self.blocks[identity]))
        if self.extra:
            while lines and not lines[-1].strip():
                lines.pop()
            lines.append("")
            lines.extend(self.extra)
        return "\n".join(lines).rstrip() + "\n"


def split_row(line: str) -> list[str]:
    body = line.strip().removeprefix("|").removesuffix("|")
    cells = re.split(r"(?<!\\)\|", body)
    return [cell.replace("\\|", "|").strip() for cell in cells]


def legacy_body_row_count(text: str) -> int:
    """Count the table body rows of a legacy registry text, well-formed or not."""
    lines = text.splitlines()
    header_index = None
    for index, line in enumerate(lines):
        if line.strip().startswith("| ID | Class | Item |"):
            header_index = index
            break
    if header_index is None:
        return 0
    count = 0
    for line in lines[header_index + 2 :]:
        if not line.strip().startswith("|"):
            break
        count += 1
    return count


def ensure_scopes(registry: Registry, areas: list[str]) -> None:
    """Declare the scope list on a registry that carries no `Scopes:` line yet.

    A registry created from the template without a scope list gets its line at the
    first write, as the template promises; a registry that already has one is untouched.
    """
    areas = list(dict.fromkeys(areas))
    if registry.scopes or not areas:
        return
    insert_at = len(registry.preamble)
    while insert_at > 0 and not registry.preamble[insert_at - 1].strip():
        insert_at -= 1
    line = f"Scopes: {', '.join(areas)}."
    if insert_at == 0:
        registry.preamble.insert(0, line)
        return
    separated = not registry.preamble[insert_at - 1].strip() or (
        registry.preamble[insert_at - 1].startswith("# ")
    )
    registry.preamble[insert_at:insert_at] = ([""] if separated else []) + [line]


def render_row(row: dict) -> str:
    values = [escape_cell(row.get(column, "-")) for column in COLUMNS]
    return "| " + " | ".join(values) + " |"


def escape_cell(value: object) -> str:
    text = "-" if value is None or str(value) == "" else str(value)
    return text.replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def parse_registry(text: str, path: Path | None = None) -> Registry:
    lines = text.splitlines()
    if MARKER not in lines[:6]:
        legacy_header = any("| ID | Class | Item | Reason |" in line for line in lines[:6])
        if legacy_header or "generated-by: run-record" in "\n".join(lines[:3]):
            return parse_legacy(lines, path)
        raise RegistryError("missing debt-registry schema marker")
    header_index = None
    for index, line in enumerate(lines):
        if not line.strip().startswith("|"):
            continue
        cells = split_row(line)
        if cells[: len(COLUMNS)] == COLUMNS:
            header_index = index
            break
    if header_index is None:
        raise RegistryError("debt table header not found")
    registry = Registry(preamble=lines[:header_index], path=path)
    index = header_index + 2
    while index < len(lines) and lines[index].strip().startswith("|"):
        cells = split_row(lines[index])
        if len(cells) < len(COLUMNS):
            raise RegistryError(
                f"row has {len(cells)} cells, expected {len(COLUMNS)}: {lines[index]}"
            )
        row = dict(zip(COLUMNS, cells[: len(COLUMNS)], strict=True))
        row["_line"] = index + 1
        registry.rows.append(row)
        index += 1
    tail = lines[index:]
    block_id = None
    block_body: list[str] = []
    block_start = 0
    extra: list[str] = []
    for offset, line in enumerate(tail):
        match = re.match(r"^###\s+(D-\S+)\s*$", line)
        if match:
            if block_id:
                registry.blocks[block_id] = parse_block(block_body)
                registry.block_lines[block_id] = block_start + 1
            block_id = match.group(1)
            block_body = []
            block_start = index + offset + 1
            continue
        if line.startswith("## ") and block_id:
            registry.blocks[block_id] = parse_block(block_body)
            registry.block_lines[block_id] = block_start + 1
            block_id = None
            block_body = []
        if block_id:
            block_body.append(line)
        elif line.strip() and line.strip() != "## Detail blocks":
            extra.append(line)
    if block_id:
        registry.blocks[block_id] = parse_block(block_body)
        registry.block_lines[block_id] = block_start + 1
    registry.extra = extra
    return registry


def parse_legacy(lines: list[str], path: Path | None) -> Registry:
    registry = Registry(legacy=True, path=path)
    header_index = None
    for index, line in enumerate(lines):
        if line.strip().startswith("| ID | Class | Item |"):
            header_index = index
            break
    if header_index is None:
        return registry
    index = header_index + 2
    while index < len(lines) and lines[index].strip().startswith("|"):
        cells = split_row(lines[index])
        if len(cells) >= 10:
            registry.rows.append(
                {
                    "ID": cells[0],
                    "Class": cells[1].lower(),
                    "Importance": "S3",
                    "Status": cells[7],
                    "Area": "legacy",
                    "Item": cells[2],
                    "Evidence": "-",
                    "Opened": cells[5],
                    "Review": "-",
                    "Closed": cells[8] if cells[8] != "-" else "-",
                    "_line": index + 1,
                }
            )
        index += 1
    return registry


def parse_block(lines: list[str]) -> dict[str, str]:
    fields: dict[str, str] = {}
    for line in lines:
        match = re.match(r"^-\s+([^:]+):\s*(.*)$", line)
        if not match:
            continue
        key = match.group(1).strip().lower()
        if key == "legacy id":
            key = "legacy-id"
        value = match.group(2).strip()
        if not value:
            value = "-"
        if key in fields and fields[key] != "-":
            fields[key] = f"{fields[key]}; {value}"
        else:
            fields[key] = value
    return fields


def render_block(fields: dict[str, str]) -> list[str]:
    lines = []
    known = set(BLOCK_LABELS)
    for key, label in BLOCK_LABELS.items():
        lines.append(f"- {label}: {fields.get(key, '-')}")
    for key, value in fields.items():
        if key not in known:
            lines.append(f"- {key[:1].upper() + key[1:]}: {value}")
    return lines


def add_history(fields: dict[str, str], date: str, action: str) -> None:
    entry = f"`{date} - {action}`"
    current = fields.get("history", "-")
    fields["history"] = entry if current in ("", "-") else f"{current}; {entry}"


def normalize_item(item: str) -> str:
    return " ".join(item.lower().replace("`", "").split())


def today() -> str:
    return datetime.date.today().isoformat()


def id_date() -> str:
    return datetime.date.today().strftime("%Y%m%d")


def next_identity(rows: list[dict], scope: str, date: str) -> str:
    highest = 0
    for row in rows:
        match = ID_RE.match(str(row.get("ID", "")))
        if match and match.group("scope") == scope and match.group("date") == date:
            highest = max(highest, int(match.group("seq")))
    return f"D-{scope}-{date}-{highest + 1:02d}"


def find_root(start: Path) -> Path:
    current = start.resolve()
    for candidate in [current, *current.parents]:
        if (candidate / ".git").exists() or (candidate / REGISTRY_REL).exists():
            return candidate
    return current


def registry_path(root: Path) -> Path:
    return root / REGISTRY_REL


def load_registry(root: Path, path: Path | None = None) -> Registry | None:
    target = path or registry_path(root)
    if not target.exists():
        return None
    return parse_registry(target.read_text(encoding="utf-8"), target)


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        if path.exists():
            os.chmod(temp_name, path.stat().st_mode & 0o777)
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def lock_path(root: Path, name: str, fallback: Path) -> Path:
    """The lock file of a repository object: under the git directory.

    A lock file next to the data file needs an ignore rule in every clone,
    and a commit that stages every untracked file commits it. The git
    directory is never committed and exists in every clone. `root/.git` is
    read without walking up: a directory is the git directory of a main
    worktree, a file names the git directory of a linked worktree
    (`gitdir: <path>`). A root with neither is not a repository - a sandbox
    of the tests - and keeps its lock next to the data file (`fallback`).
    """
    git = root / ".git"
    if git.is_dir():
        return git / "locks" / name
    if git.is_file():
        for line in git.read_text(encoding="utf-8").splitlines():
            if line.startswith("gitdir:"):
                target = Path(line[len("gitdir:"):].strip())
                if not target.is_absolute():
                    target = root / target
                return target / "locks" / name
    return fallback


def registry_lock_path(root: Path) -> Path:
    """The lock file of the registry."""
    registry = registry_path(root)
    return lock_path(root, "glob-debts.lock", registry.with_name(registry.name + ".lock"))


@contextlib.contextmanager
def exclusive_lock(path: Path):
    """Hold an exclusive advisory lock on `path` for the block.

    The lock stands on a separate file, never on the data file itself: that
    file is written through a temporary file and `os.replace`, which gives
    it a new inode, so a lock on it would not survive one write and a third
    writer could pass a writer that waits. POSIX takes `flock`, Windows
    `msvcrt.locking`; both are released when the holder closes the file or
    exits, so a crashed writer leaves no stale lock. The run journal of
    `run-record` uses the same scheme.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a+")
    locked = False
    try:
        if fcntl is not None:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        elif msvcrt is not None:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            raise RuntimeError(f"no file lock on this platform: {path}")
        locked = True
        yield path
    finally:
        try:
            if locked:
                if fcntl is not None:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                else:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        finally:
            handle.close()


def registry_lock(root: Path):
    """The exclusive lock every writing command of the CLI holds.

    A command reads the registry, allocates the next identity of the day from
    what it read and writes the whole file back. `atomic_write` keeps one
    file intact but does not pair the reads: two commands that ran at the
    same time used to read one state, to allocate one identity twice and to
    overwrite the row of each other.
    """
    return exclusive_lock(registry_lock_path(root))


def _date_error(value: str) -> bool:
    if value == "-":
        return False
    if not DATE_RE.match(value):
        return True
    try:
        datetime.date.fromisoformat(value)
    except ValueError:
        return True
    return False


def evidence_path(evidence: str) -> str | None:
    value = evidence.strip().strip("`")
    if not value or value == "-":
        return None
    if value.startswith(("http://", "https://")):
        return None
    match = re.match(r"^(?P<path>.+?):(?P<line>\d+(?:-\d+)?)$", value)
    return match.group("path") if match else None


def evidence_problem(root: Path, evidence: str) -> str | None:
    """Return the finding text of an invalid evidence locator, else None.

    Canon 03.03: `path:line` relative to the repository root, the file tracked,
    never `tmp/`, `data/reports/`, `data/cache/`, `.arch/`, `~` or an absolute
    host path. One rule for the CLI (`open`, `suspect`, `edit`) and the checker.
    """
    path = evidence_path(evidence)
    if path is None:
        return "evidence must be a repository path with a line, path:line"
    if path.startswith(("/", "~")) or re.match(r"^[A-Za-z]:[\\/]", path):
        return f"evidence path is not repository-relative: {path}"
    if _is_skipped(Path(path)):
        return f"evidence path is in a forbidden zone: {path}"
    if not (root / path).exists():
        return f"evidence path does not exist: {path}"
    if is_tracked(root, path) is False:
        return f"evidence path is not tracked: {path}"
    return None


CLOSING_COMMIT_RE = re.compile(r"^(?:commit\s+)?([0-9a-f]{7,40})$")
CLOSING_ARTIFACT_RE = re.compile(r"^(?:test|measurement)\s+(\S+)$")


def _names_this_repository(root: Path, repository: str) -> bool:
    """True when a manifest row belongs to this repository.

    A foreign row is not verifiable here.
    """
    return strip_cell(repository) in ("", "-", root.name)


def closing_proof_problem(
    root: Path, proof: str, repository: str = "-", fallback_tag: str = ""
) -> str | None:
    """Return the finding text of a closing proof that does not resolve, else None.

    Canon 03.03 and 04.03, read-only: `commit <hash>` is a commit of this
    repository (`git cat-file -e <hash>^{commit}`, so an annotated tag peels to
    its commit and a blob or a tree is refused); `test <path>` and
    `measurement <path>` name a tracked file of the current tree, else a file
    of the migration tag, because the manifest is a read-only import snapshot.
    A foreign row and a root without a git directory are not verifiable here.
    """
    text = strip_cell(proof)
    if text in ("", "-") or not _names_this_repository(root, repository):
        return None
    match = CLOSING_COMMIT_RE.match(text)
    if match is not None:
        if not (root / ".git").exists():
            return None
        result = subprocess.run(
            ["git", "-C", str(root), "cat-file", "-e", match.group(1) + "^{commit}"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if result.returncode == 0:
            return None
        return f"commit {match.group(1)} is not a commit of this repository"
    match = CLOSING_ARTIFACT_RE.match(text)
    if match is None:
        return None
    path = match.group(1)
    if path.startswith(("/", "~")) or _is_skipped(Path(path)):
        return f"path {path} is in a forbidden zone or not repository-relative"
    if (root / path).is_file() and is_tracked(root, path) is not False:
        return None
    if fallback_tag and (root / ".git").exists():
        result = subprocess.run(
            ["git", "-C", str(root), "cat-file", "-e", f"{fallback_tag}:{path}"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if result.returncode == 0:
            return None
        return f"path {path} does not exist in the tree or at the {fallback_tag} tag"
    if (root / path).is_file():
        return f"path {path} is not a tracked file of the tree"
    return f"path {path} does not exist"


def history_proof_problem(root: Path, history: str) -> str | None:
    """The problem of the closing proof in a history field; free text is not judged.

    The proof is the text after the last `closed by`, up to the end of that
    entry. A commit hash and a `test` or `measurement` path are structured; the
    CLI records a bare test or measurement path, which counts as a test path.
    """
    index = history.lower().rfind("closed by")
    if index < 0:
        return None
    rest = history[index + len("closed by") :]
    proof = strip_cell(re.split(r"[`;\n]", rest, maxsplit=1)[0])
    if not proof:
        return None
    if not CLOSING_COMMIT_RE.match(proof) and not CLOSING_ARTIFACT_RE.match(proof):
        if re.search(r"\s", proof):
            return None
        proof = f"test {proof}"
    return closing_proof_problem(root, proof)


def validate_registry(registry: Registry, root: Path) -> list[Finding]:
    findings: list[Finding] = []
    if registry.legacy:
        return findings
    seen: dict[str, int] = {}
    active_items: dict[str, str] = {}
    duplicate_targets: list[tuple[str, str, int | None]] = []
    for row in registry.rows:
        identity = row.get("ID", "")
        line = row.get("_line")
        match = ID_RE.match(identity)
        if not match:
            findings.append(Finding(f"invalid identity {identity!r}", line))
        else:
            if match.group("scope").endswith("-"):
                findings.append(Finding(f"identity scope ends with a hyphen: {identity}", line))
        if identity in seen:
            findings.append(Finding(f"duplicate identity {identity}", line))
        else:
            seen[identity] = line or 0
        if row.get("Class") not in CLASSES:
            findings.append(Finding(f"invalid class {row.get('Class')!r}", line))
        importance = row.get("Importance")
        if importance not in IMPORTANCE and not (
            importance == "-" and row.get("Status") in {"suspected", "open"}
        ):
            findings.append(Finding(f"invalid importance {importance!r}", line))
        if row.get("Status") not in STATUSES:
            findings.append(Finding(f"invalid status {row.get('Status')!r}", line))
        if not re.match(r"^[a-z][a-z0-9-]*$", row.get("Area", "")):
            findings.append(Finding(f"invalid area {row.get('Area')!r}", line))
        if not row.get("Item", "").strip() or row.get("Item") == "-":
            findings.append(Finding("item is empty", line))
        for column in ("Opened", "Review", "Closed"):
            if _date_error(row.get(column, "-")):
                findings.append(Finding(f"invalid {column.lower()} date {row.get(column)!r}", line))
        if row.get("Opened") == "-":
            findings.append(Finding("opened date is required", line))
        evidence = row.get("Evidence", "-")
        problem = evidence_problem(root, evidence)
        if problem is not None:
            findings.append(Finding(problem, line))
        status = row.get("Status")
        fields = registry.blocks.get(identity, {})
        block_text = " ".join(f"{key}={value}" for key, value in fields.items())
        if status in {"triaged", "in-work"}:
            if fields.get("owner", "-") in ("", "-"):
                findings.append(Finding(f"{status} requires an owner", line))
            if fields.get("acceptance", "-") in ("", "-"):
                findings.append(Finding(f"{status} requires acceptance", line))
            if identity not in registry.blocks:
                findings.append(Finding(f"{status} requires a detail block", line))
        if status == "in-work" and fields.get("link", "-") in ("", "-"):
            findings.append(Finding("in-work requires a spec or CR link", line))
        if status == "blocked" and fields.get("owner", "-") in ("", "-"):
            findings.append(Finding("blocked requires an owner", line))
        if status == "blocked" and fields.get("blocked reason", "-") in ("", "-"):
            findings.append(Finding("blocked requires a reason", line))
        if status == "accepted" and fields.get("accepted reason", "-") in ("", "-"):
            findings.append(Finding("accepted requires a reason", line))
        if status == "rejected":
            history = fields.get("history", "").lower()
            if not re.search(r"rejected:\s*[^\s-]", history):
                findings.append(Finding("rejected requires a reason", line))
        if status in {"blocked", "accepted"} or row.get("Class") == "risk":
            if row.get("Review") == "-":
                findings.append(Finding(f"{status} or risk requires a review date", line))
            else:
                try:
                    if datetime.date.fromisoformat(row["Review"]) < datetime.date.today():
                        findings.append(Finding("review date is overdue", line, "warning"))
                except ValueError:
                    pass
        if status == "closed":
            if row.get("Closed") == "-":
                findings.append(Finding("closed debt requires a closed date", line))
            history = fields.get("history", "")
            if "closed by" not in history.lower():
                findings.append(Finding("closed debt requires a closing proof", line))
            else:
                # A warning until a cross-repository proof can be expressed: such a
                # proof reads as stale here, and free text is not judged.
                problem = history_proof_problem(root, history)
                if problem is not None:
                    findings.append(
                        Finding(f"closing proof of {identity}: {problem}", line, "warning")
                    )
        elif status in {"rejected", "duplicate"} and row.get("Closed") == "-":
            findings.append(Finding(f"{status} requires a decision date in Closed", line))
        if status == "duplicate":
            duplicate_targets.append((identity, fields.get("canonical", "-"), line))
        if (
            row.get("Importance") == "S1"
            and status != "suspected"
            and not WINDOW_RE.search(f"{evidence} {block_text}")
        ):
            findings.append(
                Finding("S1 requires a measurement window=YYYY-MM-DD..YYYY-MM-DD", line)
            )
        if status in ACTIVE:
            key = normalize_item(row.get("Item", ""))
            if key in active_items:
                findings.append(Finding(f"duplicate active item, also {active_items[key]}", line))
            else:
                active_items[key] = identity
    for _identity, canonical, line in duplicate_targets:
        if canonical in ("", "-") or canonical not in seen:
            findings.append(Finding("duplicate requires an existing canonical identity", line))
    for identity, block_line in registry.block_lines.items():
        if registry.row(identity) is None:
            findings.append(Finding(f"detail block has no table row: {identity}", block_line))
    aliases: dict[str, str] = {}
    for row in registry.rows:
        identity = row.get("ID", "")
        fields = registry.blocks.get(identity, {})
        alias = fields.get("legacy-id", "-")
        if alias in ("", "-"):
            continue
        if not LEGACY_ID_RE.match(alias):
            findings.append(Finding(f"invalid legacy identity {alias!r}", row.get("_line")))
        elif alias in aliases and aliases[alias] != identity:
            findings.append(Finding(f"duplicate legacy identity {alias}", row.get("_line")))
        else:
            aliases[alias] = identity
    text = "\n".join(render_row(row) for row in registry.rows)
    text += "\n" + "\n".join(" ".join(fields.values()) for fields in registry.blocks.values())
    if SECRET_RE.search(text) or PRIVATE_KEY_RE.search(text) or AWS_KEY_RE.search(text):
        findings.append(Finding("possible secret in the debt registry"))
    return findings


def find_row(registry: Registry, identity: str) -> dict | None:
    """Resolve a new identity or its `Legacy-ID` alias to the registry row (canon 03.04)."""
    row = registry.row(identity)
    if row is not None:
        return row
    for candidate in registry.rows:
        if registry.blocks.get(candidate["ID"], {}).get("legacy-id") == identity:
            return candidate
    return None


def check_todos(root: Path, registry: Registry | None) -> list[Finding]:
    findings: list[Finding] = []
    if registry is not None and registry.legacy:
        return findings
    for path in iter_source_files(root):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        for match in TODO_RE.finditer(text):
            inner = match.group(1)
            for identity in DEBT_ID_IN_TEXT_RE.findall(inner):
                row = find_row(registry, identity) if registry is not None else None
                if row is None:
                    findings.append(
                        Finding(f"TODO references unknown identity {identity}", path=str(path))
                    )
                elif row.get("Status") in {"closed", "rejected"}:
                    findings.append(
                        Finding(
                            f"TODO references a {row.get('Status')} identity {identity}",
                            path=str(path),
                        )
                    )
    return findings


def ledger_row_status(cell: str) -> str:
    """The status word of a `memory.md` status cell: the text before the comma."""
    return cell.split(",")[0].strip().split(" ")[0].lower()


def ledger_status(
    root: Path, name: str, memory_text: str | None = None, ledger_text: str | None = None
) -> str:
    """The lifecycle status of one ledger file (memory_standards.md 04.03).

    The carrier is the `memory.md` row first, then the ledger's own
    `Status:` header line; without either carrier the ledger counts as
    `active` and is checked. `memory_text` and `ledger_text` override the
    working-tree files, so a staged or a deleted blob carries its own status.
    """
    if memory_text is None:
        path = root / "data" / "memory" / "memory.md"
        if path.is_file():
            try:
                memory_text = path.read_text(encoding="utf-8")
            except OSError:
                memory_text = None
    if memory_text is not None:
        for match in MEMORY_LEDGER_ROW_RE.finditer(memory_text):
            if match.group("file") == name:
                word = ledger_row_status(match.group("status"))
                if word in LEDGER_STATUSES:
                    return word
    if ledger_text is None:
        path = root / "data" / "memory" / name
        if path.is_file():
            try:
                ledger_text = path.read_text(encoding="utf-8")
            except OSError:
                ledger_text = None
    if ledger_text is not None:
        match = LEDGER_HEADER_STATUS_RE.search(ledger_text)
        word = match.group(1).lower() if match else ""
        if word in LEDGER_STATUSES:
            return word
    return "active"


def check_ledger(root: Path, registry: Registry | None) -> list[Finding]:
    findings: list[Finding] = []
    memory = root / "data" / "memory"
    if not memory.exists() or registry is None or registry.legacy:
        return findings
    memory_text = None
    memory_path = memory / "memory.md"
    if memory_path.is_file():
        try:
            memory_text = memory_path.read_text(encoding="utf-8")
        except OSError:
            memory_text = None
    for path in sorted(memory.glob("ledger-*.md")):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        # A `closed` or `superseded` ledger is a dated record (06.01): its
        # pointer lines are not compared with the registry.
        if ledger_status(
            root, path.name, memory_text=memory_text, ledger_text=text
        ) != "active":
            continue
        for match in LEDGER_RE.finditer(text):
            identity, status = match.group("id"), match.group("status")
            row = find_row(registry, identity)
            if row is None:
                findings.append(
                    Finding(f"ledger references unknown identity {identity}", path=str(path))
                )
            elif row.get("Status") != status:
                findings.append(
                    Finding(
                        f"ledger status {status} differs from "
                        f"registry {row.get('Status')} for {identity}",
                        None,
                        "warning",
                        path=str(path),
                    )
                )
    return findings


def ledger_status_findings(
    memory_text: str, ledger_names: list[str], path: str | None = None
) -> list[Finding]:
    """The ledger statuses and the ledger file set of the `memory.md` registry.

    Canon `memory_standards.md` 04.01 and 04.03: the status cell of every
    ledger row starts with one of LEDGER_STATUSES (a description may follow
    after a comma), every ledger file has a row and every row has a file.
    The check needs no debt registry.
    """
    findings: list[Finding] = []
    listed: set[str] = set()
    for match in MEMORY_LEDGER_ROW_RE.finditer(memory_text):
        name = match.group("file")
        listed.add(name)
        word = ledger_row_status(match.group("status"))
        if word not in LEDGER_STATUSES:
            findings.append(
                Finding(
                    f"{name}: status '{word}' is outside "
                    + ", ".join(LEDGER_STATUSES),
                    path=path,
                )
            )
    for name in sorted(ledger_names):
        if name not in listed:
            findings.append(
                Finding(f"{name}: no row in the memory registry", path=path)
            )
    for name in sorted(listed):
        if name not in ledger_names:
            findings.append(
                Finding(f"memory registry row has no file: {name}", path=path)
            )
    return findings


def disk_ledger_names(root: Path) -> list[str]:
    """Ledger file names under `data/memory/` in the working tree."""
    memory = root / "data" / "memory"
    if not memory.is_dir():
        return []
    return sorted(path.name for path in memory.glob("ledger-*.md"))


def index_ledger_names(root: Path) -> list[str]:
    """Ledger file names that the git index knows under `data/memory/`.

    The index, not the working tree: a ledger deleted but not staged must
    fail no commit that stages something else. Without a git answer the
    working tree is read.
    """
    result = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z", "--", "data/memory"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return disk_ledger_names(root)
    names = []
    for part in result.stdout.split("\0"):
        path = Path(part)
        if path.parent == Path("data/memory") and path.name.startswith("ledger-"):
            names.append(path.name)
    return sorted(names)


def check_ledger_status(
    root: Path, staged: bool = False, memory_text: str | None = None
) -> list[Finding]:
    """Run `ledger_status_findings` over the repository memory registry."""
    index = root / "data" / "memory"
    if memory_text is None:
        if not (index / "memory.md").is_file():
            return []
        try:
            memory_text = (index / "memory.md").read_text(encoding="utf-8")
        except OSError:
            return []
    names = index_ledger_names(root) if staged else disk_ledger_names(root)
    return ledger_status_findings(memory_text, names, path=MEMORY_INDEX)


ACTIVE_DIRS = ("doc/specs", "doc/change_requests", "data/memory", "diag", "override")
# Canon 08.05: `.arch/`, `tmp/`, `data/reports/` are neither a migration target nor evidence.
MARKER_HISTORICAL = "<!-- debts: historical -->"
MARKER_GENERATED = "<!-- debts: generated -->"
MARKER_POINTER = "<!-- debts: pointer -->"
# A debt section is titled exactly `Debts` or `Debt`; `### Debt re-review result` is prose.
DEBT_HEADING_RE = re.compile(
    r"^(?P<marks>#{2,4})\s+(?:\d+(?:\.\d+)*\.?\s+)?(?P<title>Debts?|Долги)\s*(?:\(|:|$)",
    re.MULTILINE | re.IGNORECASE,
)


def _is_skipped(relative: Path) -> bool:
    """True for a path the canon excludes from the duplicate gate."""
    parts = relative.parts
    return any(part in SKIP_DIRS for part in parts) or parts[:2] in SKIP_PREFIXES


def blank_fenced_and_comments(text: str) -> str:
    """Blank fenced code blocks and HTML comments, keeping the line count.

    A marker or an identity quoted as an example is not a marker or an identity.
    """
    out: list[str] = []
    fence_char = ""
    fence_len = 0
    for line in text.splitlines():
        match = re.match(r"^\s*(`{3,}|~{3,})(.*)$", line)
        if match:
            run, info = match.group(1), match.group(2).strip()
            if not fence_char:
                fence_char, fence_len = run[0], len(run)
                out.append("")
                continue
            # A closing fence: the same character, at least as long, no info string.
            if run[0] == fence_char and len(run) >= fence_len and not info:
                fence_char, fence_len = "", 0
                out.append("")
                continue
        out.append("" if fence_char else line)
    # A debt marker is an HTML comment too; it stays.
    return re.sub(
        r"<!--(?!\s*debts:).*?-->",
        lambda match: "\n" * match.group(0).count("\n"),
        "\n".join(out),
        flags=re.DOTALL,
    )


LEDGER_CLOSED_RE = re.compile(
    rf"^-\s+`?(?P<id>{IDENTITY_RE_BODY})`?\s+-\s+(?P<status>[a-z-]+)\s*$"
)
# Canon 06.01: the section also carries the open count computed by the CLI.
LEDGER_COUNT_RE = re.compile(r"(?i)^\W*(debt list|active|open|result|debts?)\b[^|]*:\s*\d")


def _ledger_only(body: str) -> bool:
    """True when a debt section holds only identities, counts, markers, or `None`."""
    for line in body.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("<!-- debts:"):
            continue
        if stripped in {"None.", "Нет.", "none", "None", "-"}:
            continue
        if LEDGER_RE.match(stripped) or LEDGER_CLOSED_RE.match(stripped):
            continue
        if LEDGER_COUNT_RE.match(stripped):
            continue
        return False
    return True


def debt_sections(clean: str) -> list[tuple[str, str]]:
    """Return `(title, body)` of every debt-titled section of a blanked text."""
    sections: list[tuple[str, str]] = []
    for match in DEBT_HEADING_RE.finditer(clean):
        level = len(match.group("marks"))
        rest = clean[match.end() :]
        following = re.search(rf"^#{{1,{level}}}\s", rest, re.MULTILINE)
        body = rest[: following.start()] if following else rest
        sections.append((match.group("title").lower(), body))
    return sections


def _is_ledger(path: Path) -> bool:
    """Canon 06.01: a ledger section carries identities and the next action only."""
    parts = path.parts
    return (
        len(parts) >= 3
        and parts[-2] == "memory"
        and parts[-3] == "data"
        and parts[-1].startswith("ledger-")
    )


def _debt_like(path: Path, text: str) -> bool:
    if re.search(r"^\|\s*(Debt|Долг)\s*\|", text, re.MULTILINE | re.IGNORECASE):
        return True
    if "debt" in path.name.lower() and re.search(r"^\|\s*(Class|Класс)\s*\|", text, re.MULTILINE):
        return True
    for _, body in debt_sections(text):
        # A pointer marker makes the section a pointer: it must name an identity.
        if MARKER_POINTER in body:
            return True
        if not body.strip() or re.fullmatch(r"\s*(None\.|Нет\.)\s*", body):
            continue
        if _ledger_only(body) and _is_ledger(path):
            continue
        return True
    return False


def duplicate_source_finding(relative: str, text: str) -> Finding | None:
    clean = blank_fenced_and_comments(text)
    if not _debt_like(Path(relative), clean):
        return None
    if MARKER_HISTORICAL in clean or MARKER_GENERATED in clean:
        return None
    if MARKER_POINTER in clean:
        # Canon 08.05: a pointer names the registry with a concrete identity.
        sections = debt_sections(clean)
        marked = [body for _, body in sections if MARKER_POINTER in body]
        pools = marked or [body for _, body in sections if not _ledger_only(body)] or [clean]
        strong = all(DEBT_ID_IN_TEXT_RE.search(body) for body in pools)
        if strong:
            return None
        return Finding(
            "pointer marker without a concrete debt identity; name the registry row",
            path=relative,
        )
    return Finding(
        "second editable debt source; add a historical, generated, or pointer marker or migrate it",
        path=relative,
    )


def check_duplicate_sources(root: Path) -> list[Finding]:
    """Fail on a second editable debt source without a historical/generated/pointer marker."""
    findings: list[Finding] = []
    registry = (root / REGISTRY_REL).resolve()
    paths: list[Path] = []
    for relative in ACTIVE_DIRS:
        base = root / relative
        if base.is_dir():
            paths.extend(sorted(base.rglob("*.md")))
    security = root / "SECURITY.md"
    if security.exists():
        paths.append(security)
    for path in paths:
        try:
            resolved = path.resolve()
            resolved.relative_to(root.resolve())
            relative = path.relative_to(root)
        except ValueError:
            continue
        if resolved == registry or _is_skipped(relative):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        finding = duplicate_source_finding(str(relative), text)
        if finding:
            findings.append(finding)
    return findings


MANIFEST_SUMMARY = {
    "sources found": None,
    "imported": "imported",
    "merged": "merged",
    "closed": "closed",
    "suspected": "suspected",
    "not a debt": "not-a-debt",
    "superseded": "superseded",
    "out of scope": "out-of-scope",
    "aggregate": "aggregate",
    "pending": "pending",
}


def strip_cell(value: str) -> str:
    return value.strip().strip("`").strip()


def load_manifest_text(text: str) -> list[dict]:
    """Read manifest table rows from text into a column dictionary; trailing columns optional."""
    rows: list[dict] = []
    for line in text.splitlines():
        if not line.strip().startswith("|"):
            continue
        cells = split_row(line)
        if len(cells) < 9 or cells[0] in ("Repository", "---") or cells[4] == "Disposition":
            continue
        rows.append(
            {
                name: (cells[index] if index < len(cells) else "-")
                for index, name in enumerate(MANIFEST_COLUMNS)
            }
        )
    return rows


def load_manifest(path: Path) -> list[dict]:
    """Read manifest table rows into a column dictionary; trailing columns optional."""
    return load_manifest_text(path.read_text(encoding="utf-8"))


def _manifest_line_matches(raw: str, line: str) -> bool:
    """Compare a manifest Raw cell with a source line, ignoring a list bullet."""
    return raw.strip().removeprefix("- ").strip() == line.strip().removeprefix("- ").strip()


def _resolve_locator(
    root: Path,
    repository: str,
    source: str,
    locator: str,
    fallback_tag: str = "",
    raw: str = "",
) -> str | None:
    """Return an error text when a manifest locator does not resolve, else None.

    A plain locator points into the current tree; when the source changed or
    disappeared after the migration, the manifest is a read-only import snapshot,
    so the locator falls back to the same source at the migration tag. A pinned
    locator (`line@<ref>`) also verifies that the line text matches the Raw cell
    of the manifest row.
    """
    if not source or source == "-" or not locator or locator == "-":
        return None
    if not (root / ".git").exists():
        return None
    if not _names_this_repository(root, repository):
        return None
    if "@" in locator:
        number, tag = locator.rsplit("@", 1)
    else:
        number, tag = locator.split("-", 1)[0], ""
    if not number.isdigit():
        return f"invalid locator {locator!r}"
    problem: str | None = None
    if tag:
        result = subprocess.run(
            ["git", "-C", str(root), "show", f"{tag}:{source}"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if result.returncode != 0:
            return f"locator source {source!r} is not found at tag {tag!r}"
        lines = result.stdout.splitlines()
        line_count = len(lines)
        if int(number) > line_count:
            problem = f"locator line {number} exceeds {source!r} ({line_count} lines)"
        elif raw not in ("", "-") and not _manifest_line_matches(raw, lines[int(number) - 1]):
            problem = (
                f"locator line {number} of {source!r} at {tag!r} "
                "does not match the Raw cell"
            )
    else:
        target = root / source
        if not target.is_file():
            problem = f"locator source {source!r} does not exist"
        else:
            try:
                line_count = len(target.read_text(encoding="utf-8", errors="replace").splitlines())
            except OSError:
                problem = f"locator source {source!r} cannot be read"
            else:
                if int(number) > line_count:
                    problem = f"locator line {number} exceeds {source!r} ({line_count} lines)"
    if problem and not tag and fallback_tag:
        result = subprocess.run(
            ["git", "-C", str(root), "show", f"{fallback_tag}:{source}"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if result.returncode == 0 and int(number) <= len(result.stdout.splitlines()):
            return None
    return problem


def scan_line_count(text: str) -> int:
    """Count debt-like and risk-like candidate lines for the migration inventory."""
    count = 0
    in_section = False
    in_table = False
    for line in text.splitlines():
        heading = re.match(r"^(#{1,6})\s+", line)
        if heading:
            in_section = bool(SCAN_SECTION_RE.match(line))
            in_table = False
            # A debt-titled section counts; so does a heading that names a debt word.
            if in_section or SCAN_TEXT_RE.search(line):
                count += 1
            continue
        if in_table:
            if line.strip().startswith("|"):
                count += 1
                continue
            in_table = False
        if SCAN_TEXT_RE.search(line):
            count += 1
            continue
        if SCAN_TABLE_HEAD_RE.match(line):
            in_table = True
            count += 1
            continue
        if in_section and line.strip():
            count += 1
    return count


def manifest_width_text(text: str) -> int:
    """Return the manifest header width from its parsed first cell; zero when absent."""
    for line in text.splitlines():
        if not line.strip().startswith("|"):
            continue
        cells = split_row(line)
        if cells and cells[0].strip() == "Repository":
            return len(cells)
    return 0


def manifest_width(path: Path) -> int:
    """Return the manifest header width; zero when the table header is absent."""
    try:
        return manifest_width_text(path.read_text(encoding="utf-8"))
    except OSError:
        return 0


def _manifest_status(row: dict) -> str:
    """Return the explicit status, or the default implied by the disposition."""
    status = strip_cell(row.get("Status", "-"))
    if status in ("", "-"):
        return {
            "imported": "open",
            "suspected": "suspected",
            "closed": "closed",
            "aggregate": "open",
        }.get(row.get("Disposition", ""), "open")
    return status


def _check_manifest_row(row: dict, findings: list[Finding]) -> None:
    """Validate identity fields and lifecycle fields of one imported manifest row."""
    disposition = row["Disposition"]
    if disposition not in IMPORTING:
        return
    klass = strip_cell(row["Class"])
    if klass not in CLASSES:
        findings.append(Finding(f"invalid class {klass!r} in manifest"))
    if disposition == "aggregate" and klass != "risk":
        findings.append(Finding("aggregate row must carry the class risk"))
    if disposition == "aggregate" and strip_cell(row["Link"]) in ("", "-"):
        findings.append(Finding("aggregate row requires a link to the register or baseline"))
    area = strip_cell(row["Area"])
    if not re.match(r"^[a-z][a-z0-9-]*$", area) or area.endswith("-"):
        findings.append(Finding(f"invalid area {area!r} in manifest"))
    item = strip_cell(row["Item"])
    if item in ("", "-"):
        findings.append(Finding("manifest row has no item"))
    opened = strip_cell(row["Opened"])
    if opened in ("", "-") or _date_error(opened):
        findings.append(Finding(f"invalid opened date {opened!r} in manifest"))
    status = _manifest_status(row)
    if status == "duplicate":
        findings.append(Finding("duplicate is not importable; use disposition merged"))
        return
    if status not in STATUSES:
        findings.append(Finding(f"invalid status {status!r} in manifest"))
        return
    owner = strip_cell(row["Owner"])
    acceptance = strip_cell(row["Acceptance"])
    review = strip_cell(row["Review"])
    closed = strip_cell(row["Closed"])
    proof = strip_cell(row["Closing proof"])
    link = strip_cell(row["Link"])
    reason = strip_cell(row["Reason"])
    importance = strip_cell(row["Importance"])
    if importance not in IMPORTANCE and importance != "-":
        findings.append(Finding(f"invalid importance {importance!r} in manifest"))
    # Same rule as the registry: importance is optional only before triage.
    if importance not in IMPORTANCE and status not in {"suspected", "open"}:
        findings.append(Finding(f"{status} manifest row requires S1, S2 or S3"))
    if status in {"triaged", "in-work"}:
        if owner in ("", "-"):
            findings.append(Finding(f"{status} manifest row requires an owner"))
        if acceptance in ("", "-"):
            findings.append(Finding(f"{status} manifest row requires acceptance"))
    if status == "in-work" and link in ("", "-"):
        findings.append(Finding("in-work manifest row requires a link"))
    if status == "blocked" and (owner in ("", "-") or review in ("", "-") or reason in ("", "-")):
        findings.append(Finding("blocked manifest row requires owner, review date and reason"))
    if status == "accepted" and (review in ("", "-") or reason in ("", "-")):
        findings.append(Finding("accepted manifest row requires a review date and reason"))
    if status == "closed":
        if closed in ("", "-") or _date_error(closed):
            findings.append(Finding("closed manifest row requires a closed date"))
        if proof in ("", "-") or not CLOSING_PROOF_RE.match(proof):
            findings.append(
                Finding("closed manifest row requires a closing proof: commit, test or measurement")
            )
    if status == "rejected" and (closed in ("", "-") or _date_error(closed) or reason in ("", "-")):
        findings.append(Finding("rejected manifest row requires a closed date and reason"))
    for label, value in (("review", review), ("closed", closed)):
        if value not in ("", "-") and _date_error(value):
            findings.append(Finding(f"invalid {label} date {value!r} in manifest"))


def check_manifest(
    path: Path,
    root: Path | None = None,
    require_registry: bool = False,
    text: str | None = None,
    registry: Registry | None = None,
) -> list[Finding]:
    findings: list[Finding] = []
    if text is None:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            return [Finding(f"cannot read manifest: {exc}")]
    lines = text.splitlines()
    if MIGRATION_MARKER not in lines[:6]:
        findings.append(Finding("missing debt-migration schema marker"))
    width = manifest_width_text(text)
    if 0 < width < 15:
        findings.append(
            Finding(
                "manifest uses the legacy column set; field equality and lifecycle fields "
                "are not checked and import needs at least Class, Importance, Area, Item "
                "and Opened",
                None,
                "warning",
            )
        )
    rows = load_manifest_text(text)
    if not rows:
        findings.append(Finding("manifest has no disposition rows"))
    registry_map: dict[str, dict] | None = None
    registry_aliases: dict[str, str] = {}
    if require_registry and root is not None:
        if registry is None:
            registry_path_value = registry_path(root)
            if not registry_path_value.exists():
                findings.append(
                    Finding(
                        "registry not found; imported identities are not verified",
                        None,
                        "warning",
                    )
                )
            else:
                try:
                    registry = load_registry(root)
                except RegistryError as exc:
                    findings.append(Finding(f"cannot parse the registry: {exc}"))
                    registry = None
                if registry is None:
                    pass
                elif registry.legacy:
                    findings.append(
                        Finding(
                            "legacy registry; imported identities are not verified",
                            None,
                            "warning",
                        )
                    )
                    registry = None
        elif registry.legacy:
            findings.append(
                Finding("legacy registry; imported identities are not verified", None, "warning")
            )
            registry = None
        if registry is not None:
            registry_map = {row["ID"]: row for row in registry.rows}
            for identity, fields in registry.blocks.items():
                alias = fields.get("legacy-id", "-")
                if alias not in ("", "-"):
                    registry_aliases[alias] = identity
    counts = dict.fromkeys(DISPOSITIONS, 0)
    pairs: set[tuple[str, str]] = set()
    imported_ids: set[str] = set()
    aliases: set[str] = set()
    for row in rows:
        disposition = row["Disposition"]
        if disposition not in DISPOSITIONS:
            findings.append(Finding(f"invalid disposition {disposition!r} in manifest"))
            continue
        counts[disposition] += 1
        source = strip_cell(row["Source"])
        locator = strip_cell(row["Locator"])
        pair = (source, locator)
        if pair in pairs:
            findings.append(Finding(f"duplicate source/locator pair {source!r}:{locator!r}"))
        pairs.add(pair)
        new_id = strip_cell(row["New ID"])
        if disposition in IMPORTING:
            if new_id in ("", "-"):
                findings.append(Finding(f"{disposition} row requires a new identity"))
            elif not ID_RE.match(new_id):
                findings.append(Finding(f"imported row has no valid new identity: {new_id!r}"))
            elif new_id in imported_ids:
                findings.append(Finding(f"duplicate imported identity {new_id}"))
            else:
                imported_ids.add(new_id)
                if registry_map is not None and registry_map.get(new_id) is None:
                    findings.append(
                        Finding(f"imported identity {new_id} is not in the registry")
                    )
        if disposition == "merged":
            canonical = strip_cell(row["Canonical"])
            if canonical in ("", "-"):
                findings.append(Finding("merged row has no canonical identity"))
            elif registry_map is not None and canonical not in registry_map:
                findings.append(
                    Finding(f"merged canonical identity {canonical} is not in the registry")
                )
        legacy = strip_cell(row["Legacy ID"])
        if legacy not in ("", "-"):
            if not LEGACY_ID_RE.match(legacy):
                findings.append(Finding(f"invalid legacy identity {legacy!r} in manifest"))
            elif legacy in aliases:
                findings.append(Finding(f"duplicate legacy identity {legacy} in manifest"))
            else:
                if disposition in IMPORTING:
                    owner = registry_aliases.get(legacy)
                    if owner is not None and owner != new_id:
                        findings.append(
                            Finding(f"legacy identity {legacy} is already stored on {owner}")
                        )
                aliases.add(legacy)
        if width >= 15:
            _check_manifest_row(row, findings)
        if root is not None:
            problem = _resolve_locator(
                root,
                row["Repository"],
                source,
                locator,
                fallback_tag="pre-debts-migration",
                raw=strip_cell(row.get("Raw", "-")),
            )
            if problem:
                findings.append(Finding(problem))
            # The shape finding above stays; this one asks whether the proof resolves.
            if width >= 15 and disposition in IMPORTING and _manifest_status(row) == "closed":
                problem = closing_proof_problem(
                    root,
                    row["Closing proof"],
                    row["Repository"],
                    fallback_tag="pre-debts-migration",
                )
                if problem:
                    findings.append(Finding(f"closing proof of {new_id}: {problem}"))
    summary: dict[str, int] = {}
    for line in lines:
        match = re.match(r"^-\s+([^:]+):\s*(\d+)\b", line)
        if not match:
            continue
        label = match.group(1).strip().lower()
        if label in MANIFEST_SUMMARY:
            summary[label] = int(match.group(2))
    if "pending" not in summary:
        findings.append(Finding("manifest has no Pending summary"))
    if "sources found" not in summary:
        findings.append(Finding("manifest has no Sources found summary", None, "warning"))
    elif summary["sources found"] != len(rows):
        findings.append(
            Finding(f"Sources found {summary['sources found']} differs from {len(rows)} rows")
        )
    for label, disposition in MANIFEST_SUMMARY.items():
        if disposition is None or label not in summary:
            continue
        if summary[label] != counts[disposition]:
            findings.append(
                Finding(
                    f"{label.title()} summary {summary[label]} differs from "
                    f"{counts[disposition]} rows"
                )
            )
    if counts["pending"]:
        findings.append(Finding("pending rows remain; the migration is not complete"))
    return findings


def is_tracked(root: Path, relative: str) -> bool | None:
    if not (root / ".git").exists():
        return None
    result = subprocess.run(
        ["git", "-C", str(root), "ls-files", "--error-unmatch", relative],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return result.returncode == 0


def iter_source_files(root: Path):
    tracked = None
    if (root / ".git").exists():
        result = subprocess.run(
            ["git", "-C", str(root), "ls-files"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if result.returncode == 0:
            tracked = [root / name for name in result.stdout.splitlines() if name]
    if tracked is None:
        tracked = list(root.rglob("*"))
    for path in tracked:
        if not path.is_file() or path.suffix not in FILE_SUFFIXES:
            continue
        try:
            relative = path.relative_to(root)
        except ValueError:
            relative = Path(path.name)
        if set(relative.parts) & SKIP_DIRS:
            continue
        if tuple(relative.parts[:2]) in SKIP_PREFIXES:
            continue
        yield path
