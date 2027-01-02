#!/usr/bin/env python3
"""Validator for the debt registry.

Canon: doc/standards/debt_standards.md, 07.02 and 07.03.
Exit codes: 0 clean, 1 findings, 2 cannot evaluate.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import agent_output
import debt_lib


def fail(message: str, code: int = 2) -> int:
    print(f"error: {message}", file=sys.stderr)
    return code


def display_path(root: Path, path: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return str(path)


def emit(
    fmt: str, label: str, legacy: bool, absent: bool, findings: list[debt_lib.Finding]
) -> None:
    errors = [finding for finding in findings if finding.severity == "error"]
    if fmt == "agent":
        if absent:
            agent_output.say("Registry", "absent")
        elif legacy:
            agent_output.say("Registry", f"legacy ({label})")
        else:
            agent_output.say("Registry", label)
        for finding in findings:
            print(finding.render(label))
        agent_output.summary("Debt check", findings=len(findings))
    elif fmt == "porcelain":
        if absent:
            print("registry=absent")
        elif legacy:
            print("registry=legacy")
        else:
            print(f"registry={label}")
        for finding in findings:
            line = finding.line if finding.line is not None else "-"
            print(f"severity={finding.severity} line={line} message={finding.message}")
    else:
        print(f"Debt Registry: {label}")
        if absent:
            print("State: absent")
        elif legacy:
            print("State: legacy, migration pending")
        else:
            print("State: schema=1")
        print()
        for finding in findings:
            print(finding.render(label))
        print()
        print(f"Result: {len(findings)} findings, {len(errors)} errors")


def staged_changes(root: Path) -> dict[str, str] | None:
    """Return the staged status per path, including deletions and type changes."""
    result = subprocess.run(
        ["git", "-C", str(root), "diff", "--cached", "--name-status", "-z", "--no-renames"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    if result.returncode != 0:
        return None
    changes: dict[str, str] = {}
    parts = result.stdout.split("\0")
    for index in range(0, len(parts) - 1, 2):
        status = parts[index].strip()
        path = parts[index + 1]
        if status and path:
            changes[path] = status[:1]
    return changes


def staged_modes(root: Path) -> dict[str, str]:
    """Return the git index mode per stage-0 path."""
    result = subprocess.run(
        ["git", "-C", str(root), "ls-files", "--stage", "-z"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    modes: dict[str, str] = {}
    if result.returncode != 0:
        return modes
    for record in result.stdout.split("\0"):
        if not record:
            continue
        meta, _, path = record.partition("\t")
        fields = meta.split()
        if len(fields) >= 3 and fields[2] == "0":
            modes[path] = fields[0]
    return modes


REGULAR_MODES = ("100644", "100755")


def staged_text(root: Path, relative: str) -> str | None:
    result = subprocess.run(
        ["git", "-C", str(root), "show", f":{relative}"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return result.stdout if result.returncode == 0 else None


def head_text(root: Path, relative: str) -> str | None:
    result = subprocess.run(
        ["git", "-C", str(root), "show", f"HEAD:{relative}"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return result.stdout if result.returncode == 0 else None


def check_todo_text(
    text: str, registry: debt_lib.Registry | None, label: str
) -> list[debt_lib.Finding]:
    findings: list[debt_lib.Finding] = []
    if registry is not None and registry.legacy:
        return findings
    for match in debt_lib.TODO_RE.finditer(text):
        for identity in debt_lib.DEBT_ID_IN_TEXT_RE.findall(match.group(1)):
            row = debt_lib.find_row(registry, identity) if registry is not None else None
            if row is None:
                findings.append(
                    debt_lib.Finding(f"{label}: TODO references unknown identity {identity}")
                )
            elif row.get("Status") in {"closed", "rejected"}:
                findings.append(
                    debt_lib.Finding(
                        f"{label}: TODO references a {row.get('Status')} identity {identity}"
                    )
                )
    return findings


def check_ledger_text(
    text: str,
    registry: debt_lib.Registry | None,
    label: str,
    status: str = "active",
) -> list[debt_lib.Finding]:
    """The pointer lines of one ledger text against the registry.

    Only an `active` ledger is status-checked; a `closed` or `superseded`
    ledger is a dated record (debt_standards.md 06.01).
    """
    findings: list[debt_lib.Finding] = []
    if registry is None or registry.legacy or status != "active":
        return findings
    for match in debt_lib.LEDGER_RE.finditer(text):
        identity, line_status = match.group("id"), match.group("status")
        row = debt_lib.find_row(registry, identity)
        if row is None:
            findings.append(
                debt_lib.Finding(f"{label}: ledger references unknown identity {identity}")
            )
        elif row.get("Status") != line_status:
            findings.append(
                debt_lib.Finding(
                    f"{label}: ledger status {line_status} differs from "
                    f"registry {row.get('Status')} for {identity}",
                    None,
                    "warning",
                )
            )
    return findings


def newest_manifest(root: Path) -> Path | None:
    candidates = sorted((root / "data" / "registries").glob(debt_lib.MIGRATION_GLOB))
    return candidates[-1] if candidates else None


def run_full(root: Path) -> tuple[debt_lib.Registry | None, list[debt_lib.Finding], bool, bool]:
    registry = debt_lib.load_registry(root)
    findings: list[debt_lib.Finding] = []
    absent = registry is None
    legacy = bool(registry and registry.legacy)
    if registry is None or not registry.legacy:
        if registry is not None:
            findings.extend(debt_lib.validate_registry(registry, root))
        findings.extend(debt_lib.check_todos(root, registry))
        if registry is not None:
            findings.extend(debt_lib.check_ledger(root, registry))
            findings.extend(debt_lib.check_duplicate_sources(root))
    # The ledger statuses of the memory registry need no debt registry: they
    # are checked with an absent and with a legacy registry too.
    findings.extend(debt_lib.check_ledger_status(root))
    manifest = newest_manifest(root)
    if manifest is not None:
        findings.extend(
            debt_lib.check_manifest(manifest, root, require_registry=True, registry=registry)
        )
    return registry, findings, absent, legacy


def run_staged(root: Path) -> tuple[debt_lib.Registry | None, list[debt_lib.Finding], bool, bool]:
    changes = staged_changes(root)
    if changes is None:
        raise debt_lib.RegistryError("not a git repository")
    staged = list(changes)
    modes = staged_modes(root)
    findings: list[debt_lib.Finding] = []
    deleted = {relative for relative, status in changes.items() if status == "D"}
    non_regular = {
        relative for relative in staged
        if changes[relative] != "D"
        and modes.get(relative) is not None
        and modes[relative] not in REGULAR_MODES
    }

    relative_registry = debt_lib.REGISTRY_REL.as_posix()
    registry_deleted = relative_registry in deleted
    registry_non_regular = relative_registry in non_regular
    if registry_deleted:
        findings.append(debt_lib.Finding(
            "debt registry deleted in the staged tree", path=relative_registry))
    elif registry_non_regular:
        findings.append(debt_lib.Finding(
            "not a regular file in the staged tree", path=relative_registry))

    registry_text = None
    if registry_deleted or registry_non_regular:
        registry_text = None
    elif relative_registry in changes:
        registry_text = staged_text(root, relative_registry)
    else:
        registry_text = head_text(root, relative_registry)
        if registry_text is None:
            path = root / debt_lib.REGISTRY_REL
            registry_text = path.read_text(encoding="utf-8") if path.exists() else None
    registry = None
    if registry_text is not None:
        registry = debt_lib.parse_registry(registry_text, root / debt_lib.REGISTRY_REL)
    absent = registry is None and not registry_deleted and not registry_non_regular
    legacy = bool(registry and registry.legacy)

    memory_relative = debt_lib.MEMORY_INDEX
    memory_deleted = memory_relative in deleted
    memory_non_regular = memory_relative in non_regular
    if memory_deleted:
        findings.append(debt_lib.Finding(
            "memory registry deleted in the staged tree", path=memory_relative))
    elif memory_non_regular:
        findings.append(debt_lib.Finding(
            "not a regular file in the staged tree", path=memory_relative))

    memory_text = None
    if memory_deleted or memory_non_regular:
        memory_text = None
    elif memory_relative in changes:
        memory_text = staged_text(root, memory_relative)
    else:
        memory_text = head_text(root, memory_relative)
        if memory_text is None:
            memory_path = root / memory_relative
            memory_text = (
                memory_path.read_text(encoding="utf-8") if memory_path.exists() else None
            )

    manifests = [
        relative for relative in staged
        if relative.startswith("data/registries/debts-migration-") and relative.endswith(".md")
    ]
    for relative in manifests:
        if relative in deleted:
            findings.append(debt_lib.Finding(
                "debt migration manifest deleted in the staged tree", path=relative))
        elif relative in non_regular:
            findings.append(debt_lib.Finding(
                "not a regular file in the staged tree", path=relative))

    ledgers = [
        relative for relative in staged
        if relative.startswith("data/memory/ledger-") and relative.endswith(".md")
    ]
    for relative in ledgers:
        if relative in non_regular:
            findings.append(debt_lib.Finding(
                "not a regular file in the staged tree", path=relative))

    deleted_ledgers = [relative for relative in ledgers if relative in deleted]
    if deleted_ledgers:
        listed = set()
        if memory_text is not None:
            for match in debt_lib.MEMORY_LEDGER_ROW_RE.finditer(memory_text):
                listed.add(match.group("file"))
        head_memory = head_text(root, memory_relative)
        for relative in deleted_ledgers:
            name = Path(relative).name
            if name in listed:
                findings.append(debt_lib.Finding(
                    "ledger deleted in the staged tree", path=relative))
                continue
            # A retirement pairs the deletion with the row removal; the
            # pre-change status decides: a non-active ledger may go, an
            # active one may not.
            status = debt_lib.ledger_status(
                root, name, memory_text=head_memory, ledger_text=head_text(root, relative)
            )
            if status == "active":
                findings.append(debt_lib.Finding(
                    "ledger deleted in the staged tree", path=relative))

    ledger_related = memory_relative in changes or any(
        relative.startswith("data/memory/ledger-") for relative in changes)
    if ledger_related and memory_text is not None:
        findings.extend(debt_lib.check_ledger_status(
            root, staged=True, memory_text=memory_text))

    if registry is None or not registry.legacy:
        if registry is not None:
            findings.extend(debt_lib.validate_registry(registry, root))
        for relative in staged:
            if relative in deleted or relative in non_regular:
                continue
            path = Path(relative)
            if path.suffix in debt_lib.FILE_SUFFIXES:
                text = staged_text(root, relative)
                if text is not None:
                    findings.extend(check_todo_text(text, registry, relative))
            if relative.startswith("data/memory/ledger-") and relative.endswith(".md"):
                text = staged_text(root, relative)
                if text is not None:
                    status = debt_lib.ledger_status(
                        root,
                        Path(relative).name,
                        memory_text=memory_text,
                        ledger_text=text,
                    )
                    findings.extend(check_ledger_text(text, registry, relative, status))
        # Same condition as the full run: the duplicate gate needs a migrated registry.
        for relative in staged if registry is not None else ():
            if relative in deleted or relative in non_regular:
                continue
            if relative == "data/registries/debts.md" or relative.startswith(
                "data/registries/debts-migration-"
            ):
                continue
            if not relative.endswith(".md") or debt_lib._is_skipped(Path(relative)):
                continue
            in_active = (
                relative.startswith(
                    ("doc/specs/", "doc/change_requests/", "data/memory/", "diag/", "override/")
                )
                or relative == "SECURITY.md"
            )
            if not in_active:
                continue
            text = staged_text(root, relative)
            if text is None:
                continue
            finding = debt_lib.duplicate_source_finding(relative, text)
            if finding:
                findings.append(finding)
    for relative in manifests:
        if relative in deleted or relative in non_regular:
            continue
        text = staged_text(root, relative)
        if text is not None:
            findings.extend(
                debt_lib.check_manifest(
                    root / relative,
                    root,
                    require_registry=True,
                    text=text,
                    registry=registry,
                )
            )
    return registry, findings, absent, legacy


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="debt_check.py", description="Validate the debt registry")
    parser.add_argument(
        "--root", help="repository root; default: nearest parent with .git or the registry"
    )
    parser.add_argument("--format", choices=["report", "agent", "porcelain"], default="report")
    parser.add_argument("--agent", dest="format", action="store_const", const="agent")
    parser.add_argument("--porcelain", dest="format", action="store_const", const="porcelain")
    parser.add_argument("--staged", action="store_true", help="validate the staged tree")
    args = parser.parse_args(argv)
    root = debt_lib.find_root(Path(args.root)) if args.root else debt_lib.find_root(Path.cwd())
    label = debt_lib.REGISTRY_REL.as_posix()
    try:
        _registry, findings, absent, legacy = run_staged(root) if args.staged else run_full(root)
    except debt_lib.RegistryError as exc:
        return fail(str(exc), 2)
    except OSError as exc:
        return fail(str(exc), 2)
    emit(args.format, label, legacy, absent, findings)
    return 1 if any(finding.severity == "error" for finding in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
