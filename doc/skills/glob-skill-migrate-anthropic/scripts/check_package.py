#!/usr/bin/env python3
"""Check an Anthropic-format skill package after assembly or migration.

Checks the package structure, the frontmatter rules (key allowlist,
metadata.version as X.Y.Z, metadata.status from the closed vocabulary), the
name field, the skill type (metadata.type - a valid slug, conformance to the
name prefix; a packaged skill under src/data/skills/ omits the type and the
category), the category (metadata.category / metadata.category_name - against
the closed reference, conformance to the second segment of the directory name,
filled as a pair), script executability and shebang, compiles scripts/*.py
(removes __pycache__ artifacts), warns about executable fenced blocks in the
SKILL.md body without calls to package scripts, and enforces the shared
helpers: a script that imports agent_output or preflight, or sources
agent_output.sh, must ship a byte-identical copy of
doc/standards/templates/<name>, and a skill shipping preflight.py must also
ship a byte-identical sudo-askpass.sh (the PACKAGED askpass route of
preflight.py). Changes nothing except removing __pycache__.

Usage:
    check_package.py <skill-dir>
"""

import ast
import compileall
import os
import re
import shutil
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # no __pycache__ in the package: the check changes nothing

from agent_output import error, say, summary  # noqa: E402  # local helper, path set above
from skill_common import (  # noqa: E402
    CATEGORY_NAMES,
    CATEGORY_NAMES_EN,
    DIR_PREFIX_TO_SLUG,
    EXIT_FAIL,
    EXIT_OK,
    EXIT_USAGE,
    body_text,
    frontmatter_block,
    frontmatter_findings,
    is_packaged_skill,
    is_prefix_optional,
    metadata_value,
    name_category,
)

EXECUTABLE_LANGS = {"bash", "sh", "shell", "python", "python3", "py"}
SCRIPT_SUFFIXES = {".py", ".sh", ".bash"}
# Imported or sourced by other scripts and never launched directly.
LIBRARY_SCRIPTS = {"preflight.py", "agent_output.py", "agent_output.sh"}
FENCE_OPEN_RE = re.compile(r"^\s*(`{3,}|~{3,})\s*(\S*)")
FENCE_CLOSE_RE = re.compile(r"^\s*(`{3,}|~{3,})\s*$")
HELPER_PY_RE = re.compile(
    r"^\s*(?:from\s+agent_output\s+import|import\s+agent_output)\b", re.MULTILINE
)
HELPER_SH_RE = re.compile(r"^\s*(?:source|\.)\s+.*agent_output\.sh", re.MULTILINE)
PREFLIGHT_PY_RE = re.compile(
    r"^\s*(?:from\s+preflight\s+import|import\s+preflight)\b", re.MULTILINE
)


def finding(obj: object, reason: str) -> None:
    """Print one validation finding as an agent fact line."""
    say("Finding", f"{obj}: {reason}")


def check_category(fm: str, skill_dir: Path) -> int:
    """Check the category: metadata.category / category_name against the reference
    and directory name."""
    errors = 0
    if is_packaged_skill(skill_dir):
        return 0
    category = metadata_value(fm, "category")
    category_name = metadata_value(fm, "category_name")
    if not category and not category_name:
        return 0
    if not category or not category_name:
        finding("category", "category and category_name must be filled as a pair")
        return 1
    if category not in CATEGORY_NAMES:
        finding(
            "metadata.category",
            f"{category} is not in the reference - allowed: {', '.join(CATEGORY_NAMES)}",
        )
        errors += 1
    elif category_name not in (CATEGORY_NAMES[category], CATEGORY_NAMES_EN[category]):
        finding(
            "metadata.category_name",
            f"{category_name} does not match the reference for {category} "
            f"({CATEGORY_NAMES_EN[category]} / {CATEGORY_NAMES[category]})",
        )
        errors += 1
    prefix = next((p for p in DIR_PREFIX_TO_SLUG if skill_dir.name.startswith(p)), "")
    if prefix:
        segment = name_category(skill_dir.name, prefix)
        if segment != category:
            finding(
                "category",
                f"second segment of the directory name ({segment}) "
                f"does not match metadata.category ({category})",
            )
            errors += 1
    return errors


def check_type(fm: str, skill_dir: Path) -> int:
    """Check the skill type: metadata.type - a valid slug matching the prefix.

    A packaged skill (src/data/skills/<name>/, 03.07) is outside the repository
    taxonomy: it omits metadata.type and the prefix, and only the ban on a
    top-level `type` applies.
    """
    errors = 0
    if re.search(r"^type:\s*\S", fm, re.MULTILINE):
        finding(
            "frontmatter",
            "top-level field type is not allowed - the type belongs in metadata.type",
        )
        errors += 1
    if is_packaged_skill(skill_dir):
        return errors
    match_type = re.search(r"^\s+type:\s*(\S+)", fm, re.MULTILINE)
    if not match_type:
        finding(
            "frontmatter",
            "metadata.type not found - the type field is required "
            "(hub_loc, hub_glob, pr_glob, pr_loc)",
        )
        return errors + 1
    mtype = match_type.group(1)
    valid = ", ".join(DIR_PREFIX_TO_SLUG.values())
    if mtype not in DIR_PREFIX_TO_SLUG.values():
        finding("metadata.type", f"{mtype} is invalid - allowed: {valid}")
        return errors + 1
    prefix_slug = next(
        (slug for prefix, slug in DIR_PREFIX_TO_SLUG.items() if skill_dir.name.startswith(prefix)),
        "",
    )
    if not prefix_slug:
        if not is_prefix_optional(mtype):  # for local skills (pr_loc) the prefix is optional
            finding(
                "name",
                f"directory name without a type prefix ({', '.join(DIR_PREFIX_TO_SLUG)})",
            )
            errors += 1
    elif prefix_slug != mtype:
        finding("name", f"prefix ({prefix_slug}) does not match metadata.type ({mtype})")
        errors += 1
    return errors


def check_name(skill_dir: Path) -> tuple[int, str]:
    """Check SKILL.md: name, type; return errors and text."""
    errors = 0
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.is_file():
        finding("SKILL.md", "missing in the package root")
        return 1, ""
    text = skill_md.read_text(encoding="utf-8")
    match = re.search(r"^name:\s*(\S+)", text, re.MULTILINE)
    if not match:
        finding("frontmatter", "field name not found")
        errors += 1
    elif match.group(1) != skill_dir.name:
        finding(
            "frontmatter",
            f"name ({match.group(1)}) does not match the directory name ({skill_dir.name})",
        )
        errors += 1
    fm = frontmatter_block(text)
    for item in frontmatter_findings(fm):
        finding("frontmatter", item)
        errors += 1
    errors += check_type(fm, skill_dir)
    errors += check_category(fm, skill_dir)
    return errors, text


def check_fenced_blocks(text: str) -> int:
    """Warn about executable fenced blocks in the body without package script calls.

    The body is taken after frontmatter; the fence is tracked line by line by
    character and length (``` or ~~~); only a line of the same character at
    least as long as the opening one counts as a close. Hyphens in tables and
    ASCII separators do not affect parsing.
    """
    warnings = 0
    fence = ""
    fence_len = 0
    lang = None
    lines: list[str] = []
    for line in body_text(text).splitlines():
        if lang is None:
            match = FENCE_OPEN_RE.match(line)
            if not match:
                continue
            fence = match.group(1)[0]
            fence_len = len(match.group(1))
            lang = match.group(2).lower() or "text"
            lines = []
            continue
        match = FENCE_CLOSE_RE.match(line)
        if match and match.group(1)[0] == fence and len(match.group(1)) >= fence_len:
            content = "\n".join(lines)
            if (
                lang in EXECUTABLE_LANGS
                and content.strip()
                and "${CLAUDE_SKILL_DIR}" not in content
            ):
                preview = next((item for item in lines if item.strip()), "")
                say(
                    "Warning",
                    f"body: {lang} block without a package script call - check: {preview.strip()}",
                )
                warnings += 1
            lang = None
            continue
        lines.append(line)
    return warnings


def check_scripts(skill_dir: Path) -> tuple[int, int]:
    """Check scripts/: executability, shebang, python compilation; return errors and warnings."""
    errors = 0
    scripts_dir = skill_dir / "scripts"
    if not scripts_dir.is_dir():
        return 0, 0
    # The execute bit exists on POSIX only: on Windows os.stat derives st_mode
    # from the file attributes and no file carries 0o111, so the test would
    # report every script. The reference there is the git index mode 100755.
    posix = os.name == "posix"
    if not posix:
        say(
            "Skipped",
            f"executable bit: no POSIX mode bit on this platform (os.name {os.name}); "
            "the git index mode 100755 is the reference",
        )
    py_files: list[Path] = []
    for path in sorted(scripts_dir.iterdir()):
        if not path.is_file() or path.suffix not in SCRIPT_SUFFIXES:
            continue
        if path.suffix == ".py":
            py_files.append(path)
        if path.name in LIBRARY_SCRIPTS:
            continue
        if posix and not path.stat().st_mode & 0o111:
            finding(f"scripts/{path.name}", "not executable (chmod +x)")
            errors += 1
        first_line = path.read_text(encoding="utf-8", errors="replace").splitlines()[:1]
        if not first_line or not first_line[0].startswith("#!"):
            finding(f"scripts/{path.name}", "no shebang")
            errors += 1
    for path in py_files:
        if not compileall.compile_file(str(path), quiet=2):
            finding(f"scripts/{path.name}", "compilation failed")
            errors += 1
    cache = scripts_dir / "__pycache__"
    if cache.is_dir():
        try:
            shutil.rmtree(cache)
        except OSError:
            finding("scripts/__pycache__", "cannot remove the cache directory (check permissions)")
            errors += 1
    return errors, 0


def package_root(skill_dir: Path) -> Path | None:
    """Return the first parent with a standards template directory."""
    for parent in (skill_dir, *skill_dir.parents):
        if (parent / "doc" / "standards" / "templates").is_dir():
            return parent
    return None


def helper_names(path: Path) -> list[str]:
    """Return the shared helpers a script references: agent_output, preflight."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    names: list[str] = []
    if path.suffix == ".py":
        for helper, module_re in (
            ("agent_output.py", HELPER_PY_RE),
            ("preflight.py", PREFLIGHT_PY_RE),
        ):
            if not module_re.search(text):
                continue
            try:
                tree = ast.parse(text)
            except SyntaxError:
                names.append(helper)
                continue
            module = helper[:-3]
            for node in ast.walk(tree):
                if isinstance(node, ast.Import) and any(
                    alias.name == module for alias in node.names
                ):
                    names.append(helper)
                    break
                if isinstance(node, ast.ImportFrom) and node.module == module:
                    names.append(helper)
                    break
        return names
    if path.suffix in (".sh", ".bash") and HELPER_SH_RE.search(text):
        return ["agent_output.sh"]
    return []


def locate_helper(start: Path, scripts_dir: Path, name: str) -> Path | None:
    """Find the helper from a script directory up to the package scripts/ root."""
    current = start
    while True:
        candidate = current / name
        if candidate.is_file():
            return candidate
        if current == scripts_dir or current == current.parent:
            return None
        current = current.parent


HELPER_NAMES = ("agent_output.py", "agent_output.sh", "preflight.py", "sudo-askpass.sh")


def check_helpers(skill_dir: Path) -> int:
    """A script that uses a shared helper must ship a canonical copy."""
    errors = 0
    scripts_dir = skill_dir / "scripts"
    if not scripts_dir.is_dir():
        return 0
    needs: dict[str, list[tuple[str, Path]]] = {}
    for path in sorted(scripts_dir.rglob("*")):
        if not path.is_file() or path.suffix not in SCRIPT_SUFFIXES:
            continue
        for name in helper_names(path):
            needs.setdefault(name, []).append((str(path.relative_to(skill_dir)), path.parent))
    found: set[Path] = set()
    for name in HELPER_NAMES:
        found.update(scripts_dir.rglob(name))
    if not needs and not found:
        return 0
    root = package_root(skill_dir.resolve())
    for name, users in sorted(needs.items()):
        missing = []
        for relative, start in users:
            helper = locate_helper(start, scripts_dir, name)
            if helper is None:
                missing.append(relative)
            else:
                found.add(helper)
        if missing:
            finding(f"scripts/{name}", f"missing - required by {', '.join(missing)}")
            errors += 1
    # The PACKAGED route of preflight.py resolves sudo-askpass.sh in the same
    # directory: a skill shipping the gate must ship the wrapper too.
    shipped = {helper.name for helper in found}
    if "preflight.py" in shipped and "sudo-askpass.sh" not in shipped:
        finding(
            "scripts/sudo-askpass.sh",
            "missing - required alongside scripts/preflight.py (PACKAGED askpass route)",
        )
        errors += 1
    for helper in sorted(found):
        relative = helper.relative_to(skill_dir)
        if root is None:
            finding(str(relative), "cannot locate doc/standards/templates for comparison")
            errors += 1
            continue
        canonical = root / "doc" / "standards" / "templates" / helper.name
        if not canonical.is_file():
            finding(
                str(relative),
                f"canonical template missing: doc/standards/templates/{helper.name}",
            )
            errors += 1
            continue
        if helper.read_bytes() != canonical.read_bytes():
            finding(str(relative), f"differs from doc/standards/templates/{helper.name}")
            errors += 1
    return errors


def is_container(skill_dir: Path) -> bool:
    """True for an aggregate directory that holds packages but is not a package itself.

    The `ext/` aggregate and a repository folder under it carry no SKILL.md of their
    own and have direct child packages. A deeper SKILL.md is not evidence of a
    container: a broken package with `references/example/SKILL.md` keeps its
    missing-file error. An empty directory is not a container either.
    """
    if (skill_dir / "SKILL.md").is_file():
        return False
    if skill_dir.name == "ext":
        return True
    return any(
        child.is_dir() and (child / "SKILL.md").is_file()
        for child in skill_dir.iterdir()
    )


def main() -> int:
    if len(sys.argv) != 2:
        error(f"usage: {Path(sys.argv[0]).name} <skill-dir>", EXIT_USAGE)

    skill_dir = Path(sys.argv[1])
    if not skill_dir.is_dir():
        error(f"package directory not found: {skill_dir}", EXIT_FAIL)

    if is_container(skill_dir):
        say("Skipped", f"{skill_dir}: skill container, checked in the source repositories")
        return EXIT_OK

    errors, text = check_name(skill_dir)
    if text:
        warnings = check_fenced_blocks(text)
        if warnings:
            say("Warning", f"SKILL.md body warnings: {warnings}")
    script_errors, _ = check_scripts(skill_dir)
    errors += script_errors
    errors += check_helpers(skill_dir)

    say("Package", skill_dir)
    summary("Package check", errors=errors)
    return EXIT_FAIL if errors else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
