#!/usr/bin/env python3
"""Shared constants and helpers for skill checkers (check_all_skills.py, check_package.py).

A single source of truth for the type taxonomy, name prefixes, category
reference, and frontmatter parsing. Duplicating these rules between checkers is
a source of check drift, so they are moved into a shared module. The module
only provides constants and pure functions; it performs no checks itself.
"""

import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True

EXIT_OK = 0
EXIT_FAIL = 1
EXIT_USAGE = 2

VALID_SLUGS = ("hub_loc", "hub_glob", "pr_glob", "pr_loc")
LOCAL_SLUG = "pr_loc"
FLAT_PREFIX_TO_SLUG = {"hub_": "hub_loc", "glob_": "hub_glob", "pg_": "pr_glob", "pl_": "pr_loc"}
DIR_PREFIX_TO_SLUG = {"hub-": "hub_loc", "glob-": "hub_glob", "pg-": "pr_glob", "pl-": "pr_loc"}
CATEGORY_NAMES = {
    "sync": "Синхронизация",
    "update": "Актуализация",
    "audit": "Аудит",
    "skill": "Навыки",
    "cfg": "Конфигурация",
    "rules": "Правила агентов",
    "shell": "Настройки терминала",
    "git": "Настройки GIT",
    "ssh": "Настройки SSH",
    "mine": "Добыча знаний",
    "diagnostics": "Диагностика",
}
CATEGORY_NAMES_EN = {
    "sync": "Sync",
    "update": "Update",
    "audit": "Audit",
    "skill": "Skills",
    "cfg": "Configuration",
    "rules": "Agent Rules",
    "shell": "Terminal Settings",
    "git": "Git Settings",
    "ssh": "SSH Settings",
    "mine": "Knowledge Mining",
    "diagnostics": "Diagnostics",
}


def file_text(path: Path) -> str:
    """Read the file; return an empty string on a read error."""
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _frontmatter_bounds(text: str) -> tuple[int, int] | None:
    """Indices of frontmatter separator lines (opening, closing) or None.

    A separator is a standalone line of three hyphens; the opening one is looked
    for only at the start of the file. Hyphens inside lines (tables, ASCII
    separators, nested blocks) do not count as separators.
    """
    lines = text.splitlines()
    if not lines or lines[0].strip().lstrip("\ufeff") != "---":
        return None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            return 0, index
    return None


def frontmatter_block(text: str) -> str:
    """Return the frontmatter text (between --- separator lines) or an empty string."""
    bounds = _frontmatter_bounds(text)
    if bounds is None:
        return ""
    return "\n".join(text.splitlines()[bounds[0] + 1:bounds[1]])


def body_text(text: str) -> str:
    """Return the document body (text after frontmatter) or the whole text when absent."""
    bounds = _frontmatter_bounds(text)
    if bounds is None:
        return text
    return "\n".join(text.splitlines()[bounds[1] + 1:])


def flat_value(fm: str, key: str) -> str:
    match = re.search(rf"^{key}:\s*(\S.*)$", fm, re.MULTILINE)
    return match.group(1).strip() if match else ""


def metadata_value(fm: str, key: str) -> str:
    match = re.search(rf"^\s+{key}:\s*(\S.*)$", fm, re.MULTILINE)
    return match.group(1).strip() if match else ""


def has_top_level_type(fm: str) -> bool:
    return bool(re.search(r"^type:\s*\S", fm, re.MULTILINE))


# Agent Skills specification allowlist plus the repository extension (02.01).
FRONTMATTER_KEYS = ("name", "description", "allowed-tools", "license", "metadata", "compatibility")
EXTENSION_KEYS = ("disable-model-invocation",)
SKILL_STATUSES = ("draft", "optional", "stable")
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
TOP_LEVEL_KEY_RE = re.compile(r"^([A-Za-z0-9_-]+):")


def top_level_keys(fm: str) -> list[str]:
    """Keys declared at the top level of the frontmatter, in order.

    Indented lines belong to the key above them (a nested block or a folded
    scalar), so only column-zero keys count.
    """
    keys: list[str] = []
    for line in fm.splitlines():
        match = TOP_LEVEL_KEY_RE.match(line)
        if match:
            keys.append(match.group(1))
    return keys


def metadata_block(fm: str) -> str:
    """Lines of the `metadata` block (indented children of the key), without the key."""
    lines: list[str] = []
    inside = False
    for line in fm.splitlines():
        if TOP_LEVEL_KEY_RE.match(line):
            inside = line.startswith("metadata:")
            continue
        if inside and (line.startswith((" ", "\t"))):
            lines.append(line)
    return "\n".join(lines)


def is_packaged_skill(skill_dir: Path) -> bool:
    """True for a skill shipped inside an installed tool: `src/data/skills/<name>/` (03.07).

    A packaged skill omits `metadata.type`, the type prefix and the category
    segment; the rest of the frontmatter rules apply unchanged.
    """
    parts = skill_dir.resolve().parts
    return len(parts) >= 4 and parts[-4:-1] == ("src", "data", "skills")


def frontmatter_findings(fm: str) -> list[str]:
    """Frontmatter rules shared by both checkers (02.01); each finding is a sentence.

    Allowlist of top-level keys, `metadata.version` as X.Y.Z and
    `metadata.status` from the closed vocabulary. The type, the category and
    the name are checked by the caller because they need the directory name.
    """
    findings: list[str] = []
    allowed = FRONTMATTER_KEYS + EXTENSION_KEYS
    for key in top_level_keys(fm):
        if key not in allowed:
            findings.append(
                f"frontmatter key `{key}` is not allowed - allowed: {', '.join(allowed)}"
            )
    meta = metadata_block(fm)
    version = metadata_value(meta, "version")
    if not version:
        findings.append("metadata.version not found - required as X.Y.Z")
    elif not VERSION_RE.match(version):
        findings.append(f"metadata.version ({version}) is not X.Y.Z")
    status = metadata_value(meta, "status")
    if not status:
        findings.append(f"metadata.status not found - allowed: {', '.join(SKILL_STATUSES)}")
    elif status not in SKILL_STATUSES:
        findings.append(
            f"metadata.status ({status}) is invalid - allowed: {', '.join(SKILL_STATUSES)}"
        )
    return findings


def name_category(name: str, prefix: str) -> str:
    """Second name segment after the type prefix (without extension)."""
    return re.split(r"[_\-]", name[len(prefix):], maxsplit=1)[0]


def is_index_name(name: str) -> bool:
    """Skills directory index file (not a skill, excluded from the check)."""
    return name.startswith("_index")


def is_prefix_optional(mtype: str) -> bool:
    """For a local skill (pr_loc) the type name prefix is optional."""
    return mtype == LOCAL_SLUG
