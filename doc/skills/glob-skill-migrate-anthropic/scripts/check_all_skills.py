#!/usr/bin/env python3
"""Completeness check: all repository skills against the standard requirements.

Compares skills of both formats in all canonical storage locations with the
requirements of skill_anthropic_standards.md: required frontmatter fields, the
frontmatter key allowlist, metadata.version and metadata.status, a valid type
slug, application area category (slug and name from the closed reference, the
second name segment matches the slug, fields come as a pair), prefix conformance
of the name to type and location (for local data/skills/ skills - both formats,
the prefix is optional), no references to concrete skills of other repositories
(ext/<repo-name>/ paths instead of placeholders), no Cyrillic placeholders in
angle and square brackets. The `doc/skills/ext/` aggregate is skipped by
default; `--ext` checks its copies with the same rules. Aggregates listed in
ARCHIVED_EXT originate from archived repositories that the owner never
modifies (ruling 2027-01-01): their findings are reported as Info and do not
fail the run.
Resource files inside a package (references/, assets/, templates/) are not
skills and are not checked.
Changes nothing - report only.

Usage:
    check_all_skills.py [--ext] [repo-root]
"""

import argparse
import re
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
    FLAT_PREFIX_TO_SLUG,
    VALID_SLUGS,
    file_text,
    flat_value,
    frontmatter_block,
    frontmatter_findings,
    has_top_level_type,
    is_index_name,
    is_packaged_skill,
    is_prefix_optional,
    metadata_value,
    name_category,
)

FLAT_SLUG_TO_LOCATION = {
    "hub_loc": "doc/skills/ root",
    "hub_glob": "doc/skills/ root",
    "pr_glob": "doc/skills/<repo-name>/",
}
CONCRETE_EXT_RE = re.compile(
    r"(?<![A-Za-z0-9_-])ext/(?!<)(?!\{)[A-Za-z0-9_][A-Za-z0-9_-]*"
)
CYRILLIC_PLACEHOLDER_RE = re.compile(
    # angle brackets: <repo-name>, <dir-name>; a digit right after "<" is a
    # comparison in prose (a version pin like av<19), not a placeholder;
    # an HTML comment or doctype ("<!") is not a placeholder either, and a
    # placeholder never spans a line break
    r"<(?![!\d])[^<>\n]*[А-Яа-яЁё][^<>\n]*>"
    # square brackets: [marker], [marker]; not a markdown link
    r"|\[[^\[\]\n]*[А-Яа-яЁё][^\[\]\n]*\](?!\s*[(:\[])"
)
# Aggregates whose source repositories are archived and never modified
# (owner ruling 2027-01-01): their --ext findings are informational only.
ARCHIVED_EXT = frozenset({"superset_migration"})
# Label of the next finding: "Finding" normally, "Info" inside a frozen aggregate.
FINDING_LABEL = "Finding"


def finding(obj: object, reason: str) -> None:
    """Print one validation finding as an agent fact line."""
    say(FINDING_LABEL, f"{obj}: {reason}")


def check_category(fm: str, name: str, prefix: str, anthropic: bool, rel: Path) -> int:
    """Check the application area category against the closed reference and the name.

    The category is optional; when present - both fields, slug and name from the
    reference, the slug matches the second name segment. Without a category the second
    name segment must not match a reference slug (unambiguous parsing).
    """
    if anthropic:
        category = metadata_value(fm, "category")
        category_name = metadata_value(fm, "category_name")
    else:
        category = flat_value(fm, "category")
        category_name = flat_value(fm, "category_name")
    if not category and not category_name:
        if prefix and name_category(name, prefix) in CATEGORY_NAMES:
            finding(rel, f"category not set, but the second name segment matches a reference slug "
                        f"({name_category(name, prefix)}) - set category / category_name or rename")
            return 1
        return 0
    if not category or not category_name:
        finding(rel, "category and category_name must be filled as a pair")
        return 1
    errors = 0
    if category not in CATEGORY_NAMES:
        finding(
            rel,
            f"category ({category}) is not in the reference - allowed: {', '.join(CATEGORY_NAMES)}",
        )
        errors += 1
    elif category_name not in (CATEGORY_NAMES[category], CATEGORY_NAMES_EN[category]):
        finding(rel, f"category_name ({category_name}) does not match the reference for {category} "
                    f"({CATEGORY_NAMES_EN[category]} / {CATEGORY_NAMES[category]})")
        errors += 1
    if prefix:
        segment = name_category(name, prefix)
        if segment != category:
            finding(
                rel,
                f"second name segment ({segment}) does not match the category ({category})",
            )
            errors += 1
    return errors


def check_concrete_ext_refs(path: Path, rel: Path) -> int:
    """Forbid references to concrete skills of other repositories (ext/<repo-name>/ paths)."""
    errors = 0
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return 0
    for match in CONCRETE_EXT_RE.finditer(text):
        finding(
            rel,
            f"reference to a concrete skill of a foreign repository "
            f"(starts with {match.group(0)}) "
            "- replace with placeholders (<repo-name>, <name>)",
        )
        errors += 1
    for match in CYRILLIC_PLACEHOLDER_RE.finditer(text):
        finding(
            rel,
            f"Cyrillic placeholder ({match.group(0)}) "
            f"- Latin only (<repo-name>, <name>, <dir-name>, [repo-root])",
        )
        errors += 1
    return errors


def check_internal(
    path: Path, root: Path, in_repo_subfolder: bool, place: str = "doc/skills"
) -> int:
    """Check a plain-format flat skill; return the number of errors."""
    rel = path.relative_to(root)
    errors = 0
    errors += check_concrete_ext_refs(path, rel)
    fm = frontmatter_block(file_text(path))
    if not fm:
        finding(rel, "frontmatter is missing")
        return 1

    fid = flat_value(fm, "id")
    if not fid:
        finding(rel, "field id not found")
        errors += 1
    elif fid != path.stem:
        finding(rel, f"id ({fid}) does not match the file name ({path.stem})")
        errors += 1

    if not flat_value(fm, "description"):
        finding(rel, "field description not found")
        errors += 1
    if not flat_value(fm, "auto_apply"):
        finding(rel, "field auto_apply not found")
        errors += 1

    ftype = flat_value(fm, "type")
    if not ftype:
        finding(rel, f"field type not found - the type slug is required ({', '.join(VALID_SLUGS)})")
        errors += 1
        return errors
    if ftype not in VALID_SLUGS:
        finding(rel, f"type ({ftype}) is invalid - allowed: {', '.join(VALID_SLUGS)}")
        errors += 1
        return errors

    if ftype == "pr_loc" and place != "data/skills":
        finding(rel, "a local skill (pr_loc) must live in data/skills/")
        errors += 1
        return errors
    if ftype != "pr_loc" and place == "data/skills":
        finding(rel, "only local skills (pr_loc) are allowed in data/skills/")
        errors += 1
        return errors

    prefix = next((p for p in FLAT_PREFIX_TO_SLUG if path.name.startswith(p)), "")
    prefix_slug = FLAT_PREFIX_TO_SLUG.get(prefix, "")
    if not prefix_slug:
        if not is_prefix_optional(ftype):  # for local skills (pr_loc) the prefix is optional
            finding(rel, f"no type prefix (hub_, glob_, pg_, pl_) - rename to pg_{path.stem}")
            errors += 1
            return errors
    elif prefix_slug != ftype:
        finding(rel, f"name prefix ({prefix_slug}) does not match type ({ftype})")
        errors += 1

    errors += check_category(fm, path.name, prefix, anthropic=False, rel=rel)

    if ftype in ("hub_loc", "hub_glob") and in_repo_subfolder:
        finding(rel, f"a skill of type {ftype} must live in the doc/skills/ root")
        errors += 1
    if ftype == "pr_glob" and not in_repo_subfolder:
        finding(rel, "a project internal skill must live in doc/skills/<repo-name>/")
        errors += 1
    return errors


def check_anthropic(skill_dir: Path, root: Path, place: str) -> int:
    """Check an Anthropic-format package; return the number of errors."""
    rel = skill_dir.relative_to(root)
    errors = 0
    errors += check_concrete_ext_refs(skill_dir / "SKILL.md", rel)
    skill_md = skill_dir / "SKILL.md"
    fm = frontmatter_block(file_text(skill_md))
    if not fm:
        finding(rel, "SKILL.md is missing or has no frontmatter")
        return 1

    fname = flat_value(fm, "name")
    if not fname:
        finding(rel, "field name not found")
        errors += 1
    elif fname != skill_dir.name:
        finding(rel, f"name ({fname}) does not match the directory name ({skill_dir.name})")
        errors += 1
    if not flat_value(fm, "description"):
        finding(rel, "field description not found")
        errors += 1
    for item in frontmatter_findings(fm):
        finding(rel, item)
        errors += 1
    if has_top_level_type(fm):
        finding(rel, "top-level field type is not allowed - the type belongs in metadata.type")
        errors += 1

    mtype = metadata_value(fm, "type")
    packaged = is_packaged_skill(skill_dir)
    if not mtype and not packaged:
        finding(
            rel,
            f"metadata.type not found - the type slug is required ({', '.join(VALID_SLUGS)})",
        )
        errors += 1
        return errors
    if mtype and mtype not in VALID_SLUGS:
        finding(rel, f"metadata.type ({mtype}) is invalid - allowed: {', '.join(VALID_SLUGS)}")
        errors += 1
        return errors
    if packaged:
        return errors

    prefix = next((p for p in DIR_PREFIX_TO_SLUG if skill_dir.name.startswith(p)), "")
    prefix_slug = DIR_PREFIX_TO_SLUG.get(prefix, "")
    if not prefix_slug:
        if not is_prefix_optional(mtype):  # for local skills (pr_loc) the prefix is optional
            finding(
                rel,
                f"no type prefix ({', '.join(DIR_PREFIX_TO_SLUG)}) "
                f"- rename to pg-{skill_dir.name}/",
            )
            errors += 1
            return errors
    elif prefix_slug != mtype:
        finding(rel, f"name prefix ({prefix_slug}) does not match metadata.type ({mtype})")
        errors += 1

    errors += check_category(fm, skill_dir.name, prefix, anthropic=True, rel=rel)

    if mtype == "pr_loc" and place != "data/skills":
        finding(rel, "a local skill (pl-) must live in data/skills/")
        errors += 1
    if mtype != "pr_loc" and place == "data/skills":
        finding(rel, "only local skills (pl-) are allowed in data/skills/")
        errors += 1
    return errors


def walk_skills(root: Path, include_ext: bool = False) -> tuple[int, int]:
    """Walk the canonical locations and check every skill; return (checked, errors)."""
    global FINDING_LABEL
    checked = 0
    errors = 0

    doc_skills = root / "doc" / "skills"
    if doc_skills.is_dir():
        for entry in sorted(doc_skills.iterdir()):
            if is_index_name(entry.name):
                continue
            if entry.is_file() and entry.name.startswith("_"):
                continue
            if entry.is_file() and entry.suffix == ".md":
                checked += 1
                errors += check_internal(entry, root, in_repo_subfolder=False)
            elif entry.is_dir() and (entry / "SKILL.md").is_file():
                checked += 1
                errors += check_anthropic(entry, root, place="doc/skills")
            elif entry.is_dir():
                if entry.name == "ext" and not include_ext:
                    say(
                        "Skipped",
                        "doc/skills/ext: sync aggregate, checked in the source repositories",
                    )
                    continue
                # A repository folder (or the ext aggregate) holds pg-<name>/ packages and
                # pg_<name>.md legacy files at most two levels down; files deeper inside a
                # package, a resource next to its SKILL.md and payloads under assets/ are
                # not skills.
                for skill_md in sorted(entry.rglob("SKILL.md")):
                    parts = skill_md.parent.relative_to(entry).parts
                    if "assets" in parts or len(parts) > 2:
                        continue
                    frozen = entry.name == "ext" and parts[0] in ARCHIVED_EXT
                    checked += 1
                    FINDING_LABEL = "Info" if frozen else "Finding"
                    skill_errors = check_anthropic(skill_md.parent, root, place="doc/skills")
                    FINDING_LABEL = "Finding"
                    if not frozen:
                        errors += skill_errors
                for md in sorted(entry.rglob("*.md")):
                    parts = md.relative_to(entry).parts
                    if md.name == "SKILL.md" or is_index_name(md.name) or len(parts) > 2:
                        continue
                    if "assets" in parts or "templates" in parts:
                        continue
                    inside_package = (md.parent / "SKILL.md").is_file()
                    beside_package = (md.parent.parent / "SKILL.md").is_file()
                    if inside_package or beside_package:
                        continue
                    frozen = entry.name == "ext" and parts[0] in ARCHIVED_EXT
                    checked += 1
                    FINDING_LABEL = "Info" if frozen else "Finding"
                    md_errors = check_internal(md, root, in_repo_subfolder=True)
                    FINDING_LABEL = "Finding"
                    if not frozen:
                        errors += md_errors

    data_skills = root / "data" / "skills"
    if data_skills.is_dir():
        for entry in sorted(data_skills.iterdir()):
            if is_index_name(entry.name):
                continue
            if entry.is_file() and entry.name.startswith("_"):
                continue
            if entry.is_dir() and (entry / "SKILL.md").is_file():
                checked += 1
                errors += check_anthropic(entry, root, place="data/skills")
            elif entry.is_file() and entry.suffix == ".md":
                checked += 1
                errors += check_internal(entry, root, in_repo_subfolder=False, place="data/skills")
    return checked, errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Completeness check of all repository skills (report only)",
    )
    parser.add_argument(
        "repo_root", nargs="?", help="repository root (default: the current directory)"
    )
    parser.add_argument(
        "--ext",
        action="store_true",
        help=(
            "also check the doc/skills/ext/ aggregate; "
            "the findings are fixed in the source repositories"
        ),
    )
    args = parser.parse_args(argv)

    root = Path(args.repo_root).resolve() if args.repo_root else Path.cwd().resolve()
    if not (root / "doc" / "skills").is_dir():
        error(f"skills directory not found: {root / 'doc' / 'skills'}", EXIT_FAIL)

    say("Root", root)
    checked, errors = walk_skills(root, include_ext=args.ext)
    if not checked:
        say("Skills", "none found")
    summary("Skills check", checked=checked, errors=errors)
    return EXIT_FAIL if errors else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
