#!/usr/bin/env python3
"""Debt registry CLI.

Canon: doc/standards/debt_standards.md. Commands read and write
`data/registries/debts.md`; the script is the only table writer.
"""

from __future__ import annotations

import argparse
import datetime
import re
import sys
from pathlib import Path

import agent_output
import debt_lib

ACTION_WORDS = {
    "suspect": "suspected",
    "open": "opened",
    "triage": "triaged",
    "take": "taken",
    "block": "blocked",
    "accept": "accepted",
    "close": "closed",
    "reject": "rejected",
    "duplicate": "merged",
    "review": "reviewed",
    "edit": "edited",
    "confirm": "confirmed",
}


def fail(message: str, code: int = 1) -> int:
    print(f"error: {message}", file=sys.stderr)
    return code


def display_path(root: Path, path: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return str(path)


def load(root: Path) -> debt_lib.Registry | None:
    return debt_lib.load_registry(root)


def write(root: Path, registry: debt_lib.Registry) -> str:
    path = debt_lib.registry_path(root)
    debt_lib.atomic_write(path, registry.render())
    registry.path = path
    return display_path(root, path)


def find_row(registry: debt_lib.Registry, identity: str) -> dict | None:
    row = registry.row(identity)
    if row is not None:
        return row
    for candidate in registry.rows:
        fields = registry.blocks.get(candidate["ID"], {})
        if fields.get("legacy-id") == identity:
            return candidate
    return None


def emit_list(
    rows: list[dict], root: Path, registry: debt_lib.Registry | None, fmt: str, summary_only: bool
) -> None:
    path = debt_lib.registry_path(root)
    label = display_path(root, path)
    total = len(rows)
    counts = dict.fromkeys(("open", "triaged", "in-work", "blocked"), 0)
    for row in rows:
        status = row.get("Status")
        if status in counts:
            counts[status] += 1
    active = sum(counts.values())
    if fmt == "porcelain":
        if summary_only:
            print(
                f"summary debts={total} active={active} open={counts['open']} "
                f"triaged={counts['triaged']} in_work={counts['in-work']} "
                f"blocked={counts['blocked']}"
            )
            return
        for row in rows:
            print(
                f"id={row.get('ID')} status={row.get('Status')} class={row.get('Class')} "
                f"importance={row.get('Importance')} area={row.get('Area')} item={row.get('Item')}"
            )
        return
    if fmt == "agent":
        if registry is None:
            agent_output.say("Registry", "absent")
        else:
            agent_output.say("Registry", label)
        if not summary_only:
            for row in rows:
                agent_output.say(
                    "Debt", f"{row.get('ID')} - {row.get('Status')} - {row.get('Item')}"
                )
        agent_output.summary(
            "Debt list",
            **{
                ("debt" if total == 1 else "debts"): total,
                "active": active,
                "open": counts["open"],
                "triaged": counts["triaged"],
                "in-work": counts["in-work"],
                "blocked": counts["blocked"],
            },
        )
        return
    print(f"Debt Registry: {label}")
    if registry is None:
        print()
        print("Result: 0 debts, 0 active")
        return
    if not summary_only:
        print()
        print("| ID | Status | Class | Importance | Area | Item |")
        print("| --- | --- | --- | --- | --- | --- |")
        for row in rows:
            print(
                f"| {row.get('ID')} | {row.get('Status')} | {row.get('Class')} | "
                f"{row.get('Importance')} | {row.get('Area')} | "
                f"{debt_lib.escape_cell(row.get('Item'))} |"
            )
    print()
    print(
        f"Result: {total} {'debt' if total == 1 else 'debts'}, {active} active "
        f"({counts['open']} open, {counts['triaged']} triaged, "
        f"{counts['in-work']} in-work, {counts['blocked']} blocked)"
    )


def emit_item(row: dict, registry: debt_lib.Registry, root: Path, fmt: str) -> None:
    identity = row.get("ID", "-")
    if fmt == "agent":
        agent_output.say("Debt", identity)
        agent_output.say("Status", row.get("Status"))
        agent_output.say("Class", row.get("Class"))
        agent_output.say("Importance", row.get("Importance"))
        agent_output.say("Area", row.get("Area"))
        agent_output.say("Item", row.get("Item"))
        agent_output.say("Evidence", row.get("Evidence"))
        agent_output.say("Opened", row.get("Opened"))
        agent_output.say("Review", row.get("Review"))
        fields = registry.blocks.get(identity, {})
        for key in ("owner", "acceptance", "link", "history"):
            if fields.get(key) not in (None, "", "-"):
                agent_output.say(key.capitalize(), fields[key])
        if fields.get("legacy-id") not in (None, "", "-"):
            agent_output.say("Legacy ID", fields["legacy-id"])
        agent_output.summary("Debt show", **{("debt" if identity else "debts"): 1})
        return
    if fmt == "porcelain":
        print(
            f"id={row.get('ID')} status={row.get('Status')} class={row.get('Class')} "
            f"importance={row.get('Importance')} area={row.get('Area')} item={row.get('Item')}"
        )
        return
    print(f"Debt Registry: {display_path(root, debt_lib.registry_path(root))}")
    print()
    for column in debt_lib.COLUMNS:
        print(f"{column}: {row.get(column, '-')}")
    fields = registry.blocks.get(identity, {})
    for key in (
        "context",
        "impact",
        "acceptance",
        "owner",
        "link",
        "measurement",
        "canonical",
        "history",
    ):
        if fields.get(key) not in (None, "", "-"):
            print(f"{key.capitalize()}: {fields[key]}")
    if fields.get("legacy-id") not in (None, "", "-"):
        print(f"Legacy ID: {fields['legacy-id']}")
    print()
    print(f"Result: {row.get('Status')}")


def emit_action(action: str, identity: str, status: str, root: Path, fmt: str) -> None:
    if fmt == "agent":
        agent_output.say("Debt", identity)
        agent_output.say("Status", status)
        agent_output.summary(f"Debt {ACTION_WORDS.get(action, action)}", debt=1)
        return
    if fmt == "porcelain":
        print(f"id={identity} status={status}")
        return
    print(f"Debt Registry: {display_path(root, debt_lib.registry_path(root))}")
    print()
    print(f"Action: {ACTION_WORDS.get(action, action)}")
    print(f"ID: {identity}")
    print(f"Status: {status}")
    print()
    print(f"Result: {ACTION_WORDS.get(action, action)}")


def cmd_list(args: argparse.Namespace, root: Path) -> int:
    registry = load(root)
    rows = registry.rows if registry else []
    if args.status:
        rows = [row for row in rows if row.get("Status") in args.status]
    if args.klass:
        rows = [row for row in rows if row.get("Class") in args.klass]
    if args.area:
        rows = [row for row in rows if row.get("Area") in args.area]
    if args.importance:
        rows = [row for row in rows if row.get("Importance") in args.importance]
    emit_list(rows, root, registry, args.format, args.summary)
    return 0


def cmd_show(args: argparse.Namespace, root: Path) -> int:
    registry = load(root)
    if registry is None:
        return fail("registry not found", 1)
    row = find_row(registry, args.identity)
    if row is None:
        return fail(f"debt not found: {args.identity}", 1)
    emit_item(row, registry, root, args.format)
    return 0


def cmd_edit(args: argparse.Namespace, root: Path) -> int:
    registry, row, code = require_row(args, root)
    if code:
        return code
    assert registry is not None and row is not None
    fields = registry.block(row["ID"])
    changes: list[str] = []
    if args.item is not None:
        if not args.item.strip():
            return fail("item is required", 2)
        row["Item"] = args.item
        changes.append("item")
    if args.evidence is not None:
        path = debt_lib.evidence_path(args.evidence)
        if path is None:
            return fail("evidence must be path:line", 2)
        if not (root / path).exists():
            return fail(f"evidence path does not exist: {path}", 1)
        if debt_lib.is_tracked(root, path) is False:
            return fail(f"evidence path is not tracked: {path}", 1)
        row["Evidence"] = args.evidence
        changes.append("evidence")
    if args.klass is not None:
        if args.klass not in debt_lib.CLASSES:
            return fail(f"invalid class: {args.klass}", 2)
        row["Class"] = args.klass
        changes.append("class")
    if args.importance is not None:
        if args.importance not in debt_lib.IMPORTANCE and args.importance != "-":
            return fail(f"invalid importance: {args.importance}", 2)
        row["Importance"] = args.importance
        changes.append("importance")
    if args.area is not None:
        if not re.match(r"^[a-z][a-z0-9-]*$", args.area) or args.area.endswith("-"):
            return fail(f"invalid area slug: {args.area}", 2)
        if registry.scopes and args.area not in registry.scopes:
            return fail(f"area {args.area} is not declared", 1)
        row["Area"] = args.area
        changes.append("area")
    if args.review is not None:
        if debt_lib._date_error(args.review):
            return fail(f"invalid review date: {args.review}", 2)
        row["Review"] = args.review
        changes.append("review")
    if getattr(args, "legacy_id", None) is not None:
        if args.legacy_id != "-" and not debt_lib.LEGACY_ID_RE.match(args.legacy_id):
            return fail(
                f"invalid legacy identity: {args.legacy_id} "
                "(expected D-<host>-<YYYYMMDD>-<NN>-<NN>)",
                2,
            )
        fields["legacy-id"] = args.legacy_id
        changes.append("legacy-id")
    for name in ("context", "impact", "acceptance", "owner", "link", "measurement"):
        value = getattr(args, name)
        if value is not None:
            fields[name] = value
            changes.append(name)
    if not changes:
        return fail("edit requires at least one field", 2)
    status = row.get("Status", "")
    if status in {"triaged", "in-work"}:
        if fields.get("owner", "-") in ("", "-"):
            return fail(f"{status} requires an owner", 1)
        if fields.get("acceptance", "-") in ("", "-"):
            return fail(f"{status} requires acceptance", 1)
        if row.get("Importance") not in debt_lib.IMPORTANCE:
            return fail(f"{status} requires importance", 1)
    if status == "in-work" and fields.get("link", "-") in ("", "-"):
        return fail("in-work requires a link", 1)
    debt_lib.add_history(fields, debt_lib.today(), "edited: " + ", ".join(changes))
    if args.dry_run:
        print(f"Dry run: would edit {row['ID']}: {', '.join(changes)}")
        return 0
    write(root, registry)
    emit_action("edit", row["ID"], row["Status"], root, args.format)
    return 0


def cmd_confirm(args: argparse.Namespace, root: Path) -> int:
    registry, row, code = require_row(args, root)
    if code:
        return code
    assert registry is not None and row is not None
    if row.get("Status") != "suspected":
        return fail("confirm requires a suspected row", 1)
    row["Status"] = "open"
    fields = registry.block(row["ID"])
    debt_lib.add_history(fields, debt_lib.today(), "confirmed")
    if args.dry_run:
        print(f"Dry run: would confirm {row['ID']}")
        return 0
    write(root, registry)
    emit_action("confirm", row["ID"], row["Status"], root, args.format)
    return 0


def create_debt(args: argparse.Namespace, root: Path, status: str) -> int:
    if not args.item.strip():
        return fail("item is required", 2)
    if not re.match(r"^[a-z][a-z0-9-]*$", args.area) or args.area.endswith("-"):
        return fail(f"invalid area slug: {args.area}", 2)
    path = debt_lib.evidence_path(args.evidence)
    if path is None:
        return fail("evidence must be path:line", 2)
    if not (root / path).exists():
        return fail(f"evidence path does not exist: {path}", 1)
    if debt_lib.is_tracked(root, path) is False:
        return fail(f"evidence path is not tracked: {path}", 1)
    legacy_id = getattr(args, "legacy_id", None)
    if legacy_id not in (None, "", "-") and not debt_lib.LEGACY_ID_RE.match(legacy_id):
        return fail(
            f"invalid legacy identity: {legacy_id} "
            "(expected D-<host>-<YYYYMMDD>-<NN>-<NN>)",
            2,
        )
    registry = load(root)
    if registry is not None and registry.legacy:
        return fail("legacy registry; run migrate before writing", 2)
    if registry is None:
        registry = debt_lib.Registry(
            preamble=[debt_lib.MARKER, "# Registry: debts", "", f"Scopes: {args.area}.", ""]
        )
    scopes = registry.scopes
    if scopes and args.area not in scopes:
        return fail(f"area {args.area} is not declared; add it to the Scopes line", 1)
    existing_areas: list[str] = []
    for row in registry.rows:
        area_cell = row.get("Area", "")
        if area_cell and area_cell not in existing_areas:
            existing_areas.append(area_cell)
    debt_lib.ensure_scopes(registry, existing_areas + [args.area])
    item_key = debt_lib.normalize_item(args.item)
    for row in registry.rows:
        if (
            row.get("Status") in debt_lib.ACTIVE
            and debt_lib.normalize_item(row.get("Item", "")) == item_key
        ):
            return fail(f"active debt with the same item exists: {row.get('ID')}", 1)
    identity = debt_lib.next_identity(registry.rows, args.area, debt_lib.id_date())
    opened = args.opened or debt_lib.today()
    if debt_lib._date_error(opened):
        return fail(f"invalid opened date: {opened}", 2)
    action = "suspect" if status == "suspected" else "open"
    row = {
        "ID": identity,
        "Class": args.klass,
        "Importance": getattr(args, "importance", None) or "-",
        "Status": status,
        "Area": args.area,
        "Item": args.item,
        "Evidence": args.evidence,
        "Opened": opened,
        "Review": args.review or "-",
        "Closed": "-",
    }
    fields = {
        "context": args.context or args.item,
        "impact": args.impact or "-",
        "acceptance": getattr(args, "acceptance", None) or "-",
        "owner": getattr(args, "owner", None) or "-",
        "link": getattr(args, "link", None) or "-",
        "legacy-id": legacy_id or "-",
        "history": "",
    }
    history = "registered as suspected" if status == "suspected" else "registered"
    debt_lib.add_history(fields, opened, history)
    registry.rows.append(row)
    registry.blocks[identity] = fields
    if args.dry_run:
        print(f"Dry run: would {ACTION_WORDS.get(action, action)} {identity}")
        return 0
    write(root, registry)
    emit_action(action, identity, status, root, args.format)
    return 0


def cmd_open(args: argparse.Namespace, root: Path) -> int:
    return create_debt(args, root, "open")


def cmd_suspect(args: argparse.Namespace, root: Path) -> int:
    return create_debt(args, root, "suspected")


def require_row(
    args: argparse.Namespace, root: Path
) -> tuple[debt_lib.Registry | None, dict | None, int]:
    registry = load(root)
    if registry is None:
        return None, None, fail("registry not found", 1)
    if registry.legacy:
        return registry, None, fail("legacy registry; run migrate before writing", 2)
    row = find_row(registry, args.identity)
    if row is None:
        return registry, None, fail(f"debt not found: {args.identity}", 1)
    return registry, row, 0


def cmd_triage(args: argparse.Namespace, root: Path) -> int:
    registry, row, code = require_row(args, root)
    if code:
        return code
    assert registry is not None and row is not None
    fields = registry.block(row["ID"])
    owner = args.owner or fields.get("owner", "-")
    acceptance = args.acceptance or fields.get("acceptance", "-")
    if owner in ("", "-") or acceptance in ("", "-"):
        return fail("triage requires owner and acceptance", 1)
    importance = args.importance or row.get("Importance", "-")
    if importance in ("", "-"):
        return fail("triage requires importance", 1)
    row["Status"] = "triaged"
    row["Importance"] = importance
    if args.review:
        row["Review"] = args.review
    fields["owner"] = owner
    fields["acceptance"] = acceptance
    debt_lib.add_history(fields, debt_lib.today(), "triaged")
    if args.dry_run:
        print(f"Dry run: would triage {row['ID']}")
        return 0
    write(root, registry)
    emit_action("triage", row["ID"], row["Status"], root, args.format)
    return 0


def cmd_take(args: argparse.Namespace, root: Path) -> int:
    registry, row, code = require_row(args, root)
    if code:
        return code
    assert registry is not None and row is not None
    if not args.link.strip():
        return fail("take requires a spec or CR link", 2)
    row["Status"] = "in-work"
    fields = registry.block(row["ID"])
    fields["link"] = args.link
    debt_lib.add_history(fields, debt_lib.today(), f"in-work: {args.link}")
    if args.dry_run:
        print(f"Dry run: would take {row['ID']}")
        return 0
    write(root, registry)
    emit_action("take", row["ID"], row["Status"], root, args.format)
    return 0


def cmd_block(args: argparse.Namespace, root: Path) -> int:
    registry, row, code = require_row(args, root)
    if code:
        return code
    assert registry is not None and row is not None
    if not args.reason.strip():
        return fail("block requires a reason", 2)
    row["Status"] = "blocked"
    row["Review"] = args.review
    fields = registry.block(row["ID"])
    owner = args.owner or fields.get("owner", "-")
    if owner in ("", "-"):
        return fail("block requires an owner", 1)
    fields["owner"] = owner
    fields["blocked reason"] = args.reason
    debt_lib.add_history(fields, debt_lib.today(), f"blocked: {args.reason}")
    if args.dry_run:
        print(f"Dry run: would block {row['ID']}")
        return 0
    write(root, registry)
    emit_action("block", row["ID"], row["Status"], root, args.format)
    return 0


def cmd_accept(args: argparse.Namespace, root: Path) -> int:
    registry, row, code = require_row(args, root)
    if code:
        return code
    assert registry is not None and row is not None
    if not args.reason.strip():
        return fail("accept requires a reason", 2)
    if row.get("Importance") not in debt_lib.IMPORTANCE:
        return fail("accept requires importance: set it with edit --importance", 1)
    row["Status"] = "accepted"
    row["Review"] = args.review
    fields = registry.block(row["ID"])
    fields["accepted reason"] = args.reason
    debt_lib.add_history(fields, debt_lib.today(), f"accepted: {args.reason}")
    if args.dry_run:
        print(f"Dry run: would accept {row['ID']}")
        return 0
    write(root, registry)
    emit_action("accept", row["ID"], row["Status"], root, args.format)
    return 0


def cmd_close(args: argparse.Namespace, root: Path) -> int:
    registry, row, code = require_row(args, root)
    if code:
        return code
    assert registry is not None and row is not None
    proof = args.commit or args.test or args.measurement
    if not proof:
        return fail("close requires --commit, --test, or --measurement", 2)
    if row.get("Importance") not in debt_lib.IMPORTANCE:
        return fail("close requires importance: set it with edit --importance", 1)
    row["Status"] = "closed"
    row["Closed"] = args.date or debt_lib.today()
    fields = registry.block(row["ID"])
    debt_lib.add_history(fields, row["Closed"], f"closed by {proof}")
    if args.dry_run:
        print(f"Dry run: would close {row['ID']}")
        return 0
    write(root, registry)
    emit_action("close", row["ID"], row["Status"], root, args.format)
    return 0


def cmd_reject(args: argparse.Namespace, root: Path) -> int:
    registry, row, code = require_row(args, root)
    if code:
        return code
    assert registry is not None and row is not None
    if not args.reason.strip():
        return fail("reject requires a reason", 2)
    row["Status"] = "rejected"
    row["Closed"] = args.date or debt_lib.today()
    fields = registry.block(row["ID"])
    debt_lib.add_history(fields, row["Closed"], f"rejected: {args.reason}")
    if args.dry_run:
        print(f"Dry run: would reject {row['ID']}")
        return 0
    write(root, registry)
    emit_action("reject", row["ID"], row["Status"], root, args.format)
    return 0


def cmd_duplicate(args: argparse.Namespace, root: Path) -> int:
    registry, row, code = require_row(args, root)
    if code:
        return code
    assert registry is not None and row is not None
    if args.canonical == row["ID"]:
        return fail("duplicate cannot point to itself", 2)
    if find_row(registry, args.canonical) is None:
        return fail(f"canonical debt not found: {args.canonical}", 1)
    row["Status"] = "duplicate"
    row["Closed"] = args.date or debt_lib.today()
    fields = registry.block(row["ID"])
    fields["canonical"] = args.canonical
    debt_lib.add_history(fields, row["Closed"], f"duplicate of {args.canonical}")
    if args.dry_run:
        print(f"Dry run: would merge {row['ID']}")
        return 0
    write(root, registry)
    emit_action("duplicate", row["ID"], row["Status"], root, args.format)
    return 0


def cmd_review(args: argparse.Namespace, root: Path) -> int:
    registry, row, code = require_row(args, root)
    if code:
        return code
    assert registry is not None and row is not None
    row["Review"] = args.date or debt_lib.today()
    fields = registry.block(row["ID"])
    debt_lib.add_history(fields, row["Review"], "reviewed")
    if args.dry_run:
        print(f"Dry run: would review {row['ID']}")
        return 0
    write(root, registry)
    emit_action("review", row["ID"], row["Status"], root, args.format)
    return 0


def creditor_sources(root: Path) -> list[Path]:
    candidates: list[Path] = []
    for path in [
        root / "data/registries",
        root / "data/memory",
        root / "doc/specs",
        root / "doc/change_requests",
        root / "diag",
    ]:
        if path.is_dir():
            candidates.extend(
                sorted(p for p in path.rglob("*.md") if not _is_excluded(p, root))
            )
    security = root / "SECURITY.md"
    if security.exists():
        candidates.append(security)
    return candidates


def _is_excluded(path: Path, root: Path) -> bool:
    """Canon 08.05: `.arch/`, `tmp/`, and the other skipped paths are not a migration target."""
    parts = path.relative_to(root).parts
    return any(part in debt_lib.SKIP_DIRS for part in parts) or parts[:2] in debt_lib.SKIP_PREFIXES


def cmd_migrate_scan(args: argparse.Namespace, root: Path) -> int:
    sources = []
    registry_file = debt_lib.registry_path(root).resolve()
    for path in creditor_sources(root):
        if path.resolve() == registry_file:
            continue
        if path.name.startswith("debts-migration-"):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        count = debt_lib.scan_line_count(text)
        if count:
            sources.append((path, count))
    if args.format == "agent":
        for path, count in sources:
            agent_output.say("Source", f"{display_path(root, path)} - {count} lines")
        agent_output.summary("Debt scan", sources=len(sources))
    elif args.format == "porcelain":
        for path, count in sources:
            print(f"source={display_path(root, path)} lines={count}")
    else:
        print(f"Debt Registry: {display_path(root, debt_lib.registry_path(root))}")
        print()
        for path, count in sources:
            print(f"Source: {display_path(root, path)} - {count} lines")
        print()
        print(f"Result: {len(sources)} sources")
    return 0


def cmd_migrate_verify(args: argparse.Namespace, root: Path) -> int:
    if args.manifest:
        manifest = Path(args.manifest)
        if not manifest.is_absolute():
            manifest = root / manifest
    else:
        candidates = sorted((root / "data/registries").glob(debt_lib.MIGRATION_GLOB))
        if not candidates:
            return fail("no migration manifest found", 1)
        manifest = candidates[-1]
    if not manifest.exists():
        return fail(f"manifest not found: {manifest}", 1)
    findings = debt_lib.check_manifest(
        manifest, root, require_registry=getattr(args, "post_import", False)
    )
    label = display_path(root, manifest)
    errors = [finding for finding in findings if finding.severity == "error"]
    if args.format == "agent":
        agent_output.say("Manifest", label)
        for finding in findings:
            print(finding.render(label))
        agent_output.summary("Debt manifest", findings=len(findings))
    else:
        print(f"Manifest: {label}")
        for finding in findings:
            print(finding.render(label))
        print(f"Result: {len(findings)} findings")
    return 1 if errors else 0


def cmd_migrate_import(args: argparse.Namespace, root: Path) -> int:
    manifest = Path(args.manifest)
    if not manifest.is_absolute():
        manifest = root / manifest
    if not manifest.exists():
        return fail(f"manifest not found: {manifest}", 1)
    if debt_lib.manifest_width(manifest) < 15:
        return fail(
            "manifest uses the legacy column set; import needs Class, Importance, Area, Item "
            "and Opened",
            1,
        )
    findings = debt_lib.check_manifest(manifest, root)
    errors = [finding for finding in findings if finding.severity == "error"]
    if errors:
        for finding in errors:
            print(finding.render(display_path(root, manifest)))
        return fail("manifest has errors; fix them before import", 1)
    registry = load(root)
    # A legacy registry is migrated in place (canon 08.05): every legacy identity
    # must be named by a manifest row before the file is replaced.
    legacy_ids: set[str] = set()
    if registry is not None and registry.legacy:
        legacy_ids = {str(row.get("ID", "")) for row in registry.rows}
        legacy_text = debt_lib.registry_path(root).read_text(encoding="utf-8")
        body_rows = debt_lib.legacy_body_row_count(legacy_text)
        table_lines = sum(1 for line in legacy_text.splitlines() if line.strip().startswith("|"))
        if not registry.rows and table_lines > 2:
            return fail(
                "legacy registry has a table the tool cannot read; repair its header "
                "before the import",
                1,
            )
        if body_rows != len(registry.rows):
            return fail(
                f"legacy registry has {body_rows} table rows and only {len(registry.rows)} "
                "are well-formed; repair the malformed rows before the import",
                1,
            )
        registry = None
    rows = debt_lib.load_manifest(manifest)
    registry_source = debt_lib.REGISTRY_REL.as_posix()
    if legacy_ids:
        covered: set[str] = set()
        plain_locators = 0
        for row in rows:
            if debt_lib.strip_cell(row["Disposition"]) == "merged":
                covered.add(debt_lib.strip_cell(row["Canonical"]))
            legacy_cell = debt_lib.strip_cell(row["Legacy ID"])
            covered.add(legacy_cell)
            source = debt_lib.strip_cell(row["Source"]).strip("`")
            if source == registry_source and "@" not in debt_lib.strip_cell(row["Locator"]):
                plain_locators += 1
        if plain_locators:
            return fail(
                f"{plain_locators} rows of the registry source carry a plain locator; write "
                "<line>@<tag> because the import replaces that file (canon 08.02)",
                1,
            )
        missing = sorted(legacy_ids - covered)
        if missing:
            for identity in missing[:20]:
                print(f"- {identity}: legacy identity is not covered by the manifest")
            return fail(f"{len(missing)} legacy identities are not covered by the manifest", 1)
    planned: list[dict] = []
    areas: list[str] = []
    seen_ids = {row["ID"] for row in registry.rows} if registry else set()
    active_items = (
        {
            debt_lib.normalize_item(row.get("Item", ""))
            for row in registry.rows
            if row.get("Status") in debt_lib.ACTIVE
        }
        if registry
        else set()
    )
    problems: list[str] = []
    for row in rows:
        disposition = row["Disposition"]
        if disposition not in debt_lib.IMPORTING:
            continue
        identity = debt_lib.strip_cell(row["New ID"])
        if not debt_lib.ID_RE.match(identity):
            problems.append(f"{identity or '-'}: invalid new identity")
            continue
        if identity in seen_ids:
            problems.append(f"{identity}: identity already exists")
            continue
        klass = debt_lib.strip_cell(row["Class"])
        if klass not in debt_lib.CLASSES:
            problems.append(f"{identity}: invalid class {klass!r}")
            continue
        area = debt_lib.strip_cell(row["Area"])
        if not re.match(r"^[a-z][a-z0-9-]*$", area) or area.endswith("-"):
            problems.append(f"{identity}: invalid area {area!r}")
            continue
        if registry is not None and registry.scopes and area not in registry.scopes:
            problems.append(f"{identity}: area {area} is not declared")
            continue
        item = debt_lib.strip_cell(row["Item"])
        if item in ("", "-"):
            problems.append(f"{identity}: missing item")
            continue
        evidence = debt_lib.strip_cell(row["Evidence"])
        evidence_file = debt_lib.evidence_path(evidence)
        if evidence_file is None or not (root / evidence_file).exists():
            problems.append(f"{identity}: invalid evidence {evidence!r}")
            continue
        status = debt_lib._manifest_status(row)
        if status not in debt_lib.STATUSES:
            problems.append(f"{identity}: invalid status {status!r}")
            continue
        opened = debt_lib.strip_cell(row["Opened"])
        if opened in ("", "-"):
            opened = debt_lib.today()
        if debt_lib._date_error(opened):
            problems.append(f"{identity}: invalid opened date {opened!r}")
            continue
        importance = debt_lib.strip_cell(row["Importance"])
        if importance not in debt_lib.IMPORTANCE and importance != "-":
            problems.append(f"{identity}: invalid importance {importance!r}")
            continue
        key = debt_lib.normalize_item(item)
        if key in active_items:
            problems.append(f"{identity}: active debt with the same item exists")
            continue
        review = debt_lib.strip_cell(row["Review"])
        if klass == "risk" and review in ("", "-"):
            review = (
                datetime.date.fromisoformat(opened) + datetime.timedelta(days=90)
            ).isoformat()
        closed = debt_lib.strip_cell(row["Closed"])
        proof = debt_lib.strip_cell(row["Closing proof"])
        planned.append(
            {
                "ID": identity,
                "Class": klass,
                "Importance": importance,
                "Status": status,
                "Area": area,
                "Item": item,
                "Evidence": evidence,
                "Opened": opened,
                "Review": review if review not in ("", "-") else "-",
                "Closed": closed if status in {"closed", "rejected"} else "-",
                "_owner": debt_lib.strip_cell(row["Owner"]),
                "_acceptance": debt_lib.strip_cell(row["Acceptance"]),
                "_link": debt_lib.strip_cell(row["Link"]),
                "_legacy": debt_lib.strip_cell(row["Legacy ID"]),
                "_reason": debt_lib.strip_cell(row["Reason"]),
                "_proof": proof,
            }
        )
        seen_ids.add(identity)
        active_items.add(key)
        if area not in areas:
            areas.append(area)
    if problems:
        for problem in problems:
            print(f"- {problem}")
        return fail(f"{len(problems)} rows cannot be imported", 1)
    if not planned and not legacy_ids:
        return fail("no imported rows in the manifest", 1)
    if registry is None:
        candidate = debt_lib.Registry(
            preamble=[debt_lib.MARKER, "# Registry: debts", ""]
        )
    else:
        candidate = debt_lib.Registry(
            preamble=list(registry.preamble),
            rows=[dict(row) for row in registry.rows],
            blocks={key: dict(value) for key, value in registry.blocks.items()},
            block_lines=dict(registry.block_lines),
            extra=list(registry.extra),
        )
    existing_areas: list[str] = []
    for row in candidate.rows:
        area_cell = row.get("Area", "")
        if area_cell and area_cell not in existing_areas:
            existing_areas.append(area_cell)
    debt_lib.ensure_scopes(candidate, existing_areas + areas)
    for row in planned:
        owner = row.pop("_owner")
        acceptance = row.pop("_acceptance")
        link = row.pop("_link")
        legacy = row.pop("_legacy")
        reason = row.pop("_reason")
        proof = row.pop("_proof")
        candidate.rows.append(row)
        fields = {
            "context": reason if reason not in ("", "-") else row["Item"],
            "impact": "-",
            "acceptance": acceptance if acceptance not in ("", "-") else "-",
            "owner": owner if owner not in ("", "-") else "-",
            "link": link if link not in ("", "-") else "-",
            "history": "",
        }
        if legacy not in ("", "-"):
            fields["legacy-id"] = legacy
        if row["Status"] == "closed":
            history = f"closed by {proof}"
        elif row["Status"] == "rejected":
            history = f"rejected: {reason}"
        elif row["Status"] == "suspected":
            history = "registered as suspected by migration"
        elif row["Status"] == "triaged":
            history = "triaged by migration"
        elif row["Status"] == "in-work":
            history = f"in-work: {link}"
        elif row["Status"] == "blocked":
            fields["blocked reason"] = reason
            history = f"blocked: {reason}"
        elif row["Status"] == "accepted":
            fields["accepted reason"] = reason
            history = f"accepted: {reason}"
        else:
            history = "registered by migration"
        if row["Status"] in {"open", "suspected"}:
            debt_lib.add_history(fields, row["Opened"], history)
        else:
            debt_lib.add_history(fields, row["Opened"], "registered by migration")
            transition = (
                row["Closed"] if row["Status"] in {"closed", "rejected"} else debt_lib.today()
            )
            debt_lib.add_history(fields, transition, history)
        candidate.blocks[row["ID"]] = fields
    findings = debt_lib.validate_registry(candidate, root)
    errors = [finding for finding in findings if finding.severity == "error"]
    if errors:
        for finding in errors:
            print(finding.render(display_path(root, debt_lib.registry_path(root))))
        return fail("the imported registry would be invalid; nothing written", 1)
    if args.dry_run:
        for row in planned:
            print(f"Dry run: would import {row['ID']} as {row['Status']}")
        if legacy_ids:
            print(f"Dry run: would replace the legacy registry ({len(legacy_ids)} rows)")
        print(f"Result: {len(planned)} rows, not written")
        return 0

    write(root, candidate)
    replaced = f", replaced {len(legacy_ids)} legacy rows" if legacy_ids else ""
    if args.format == "agent":
        agent_output.summary("Debt import", rows=len(planned), replaced=len(legacy_ids))
    elif args.format == "porcelain":
        print(f"imported={len(planned)} replaced={len(legacy_ids)}")
    else:
        print(f"Debt Registry: {display_path(root, debt_lib.registry_path(root))}")
        print()
        print(f"Result: imported {len(planned)} rows{replaced}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="debt.py", description="Manage the repository debt registry"
    )
    parser.add_argument(
        "--root", help="repository root; default: nearest parent with .git or the registry"
    )
    parser.add_argument("--format", choices=["report", "agent", "porcelain"], default="report")
    parser.add_argument("--porcelain", dest="format", action="store_const", const="porcelain")
    parser.add_argument("--agent", dest="format", action="store_const", const="agent")
    sub = parser.add_subparsers(dest="command", required=True)

    list_parser = sub.add_parser("list")
    list_parser.add_argument("--status", action="append")
    list_parser.add_argument("--class", dest="klass", action="append")
    list_parser.add_argument("--area", action="append")
    list_parser.add_argument("--importance", action="append")
    list_parser.add_argument("--summary", action="store_true")
    list_parser.set_defaults(func=cmd_list)

    show = sub.add_parser("show")
    show.add_argument("identity")
    show.set_defaults(func=cmd_show)

    edit_parser = sub.add_parser("edit")
    edit_parser.add_argument("identity")
    edit_parser.add_argument("--item")
    edit_parser.add_argument("--evidence")
    edit_parser.add_argument("--class", dest="klass", choices=sorted(debt_lib.CLASSES))
    edit_parser.add_argument(
        "--importance", choices=sorted(debt_lib.IMPORTANCE | {"-"})
    )
    edit_parser.add_argument("--area")
    edit_parser.add_argument("--context")
    edit_parser.add_argument("--impact")
    edit_parser.add_argument("--acceptance")
    edit_parser.add_argument("--owner")
    edit_parser.add_argument("--review")
    edit_parser.add_argument("--link")
    edit_parser.add_argument("--measurement")
    edit_parser.add_argument("--legacy-id")
    edit_parser.add_argument("--dry-run", action="store_true")
    edit_parser.set_defaults(func=cmd_edit)

    confirm_parser = sub.add_parser("confirm")
    confirm_parser.add_argument("identity")
    confirm_parser.add_argument("--dry-run", action="store_true")
    confirm_parser.set_defaults(func=cmd_confirm)

    open_parser = sub.add_parser("open")
    open_parser.add_argument(
        "--class", dest="klass", required=True, choices=sorted(debt_lib.CLASSES)
    )
    open_parser.add_argument("--importance", choices=sorted(debt_lib.IMPORTANCE), default="-")
    open_parser.add_argument("--area", required=True)
    open_parser.add_argument("--item", required=True)
    open_parser.add_argument("--evidence", required=True)
    open_parser.add_argument("--context")
    open_parser.add_argument("--impact")
    open_parser.add_argument("--acceptance")
    open_parser.add_argument("--owner")
    open_parser.add_argument("--link")
    open_parser.add_argument("--opened")
    open_parser.add_argument("--review")
    open_parser.add_argument("--legacy-id")
    open_parser.add_argument("--dry-run", action="store_true")
    open_parser.set_defaults(func=cmd_open)

    suspect_parser = sub.add_parser("suspect")
    suspect_parser.add_argument(
        "--class", dest="klass", required=True, choices=sorted(debt_lib.CLASSES)
    )
    suspect_parser.add_argument("--importance", choices=sorted(debt_lib.IMPORTANCE), default="-")
    suspect_parser.add_argument("--area", required=True)
    suspect_parser.add_argument("--item", required=True)
    suspect_parser.add_argument("--evidence", required=True)
    suspect_parser.add_argument("--context")
    suspect_parser.add_argument("--impact")
    suspect_parser.add_argument("--acceptance")
    suspect_parser.add_argument("--owner")
    suspect_parser.add_argument("--link")
    suspect_parser.add_argument("--opened")
    suspect_parser.add_argument("--review")
    suspect_parser.add_argument("--legacy-id")
    suspect_parser.add_argument("--dry-run", action="store_true")
    suspect_parser.set_defaults(func=cmd_suspect)

    triage = sub.add_parser("triage")
    triage.add_argument("identity")
    triage.add_argument("--importance", choices=sorted(debt_lib.IMPORTANCE))
    triage.add_argument("--owner")
    triage.add_argument("--acceptance")
    triage.add_argument("--review")
    triage.add_argument("--dry-run", action="store_true")
    triage.set_defaults(func=cmd_triage)

    take = sub.add_parser("take")
    take.add_argument("identity")
    take.add_argument("--link", required=True)
    take.add_argument("--dry-run", action="store_true")
    take.set_defaults(func=cmd_take)

    block = sub.add_parser("block")
    block.add_argument("identity")
    block.add_argument("--reason", required=True)
    block.add_argument("--review", required=True)
    block.add_argument("--owner")
    block.add_argument("--dry-run", action="store_true")
    block.set_defaults(func=cmd_block)

    accept = sub.add_parser("accept")
    accept.add_argument("identity")
    accept.add_argument("--reason", required=True)
    accept.add_argument("--review", required=True)
    accept.add_argument("--dry-run", action="store_true")
    accept.set_defaults(func=cmd_accept)

    close = sub.add_parser("close")
    close.add_argument("identity")
    close.add_argument("--commit")
    close.add_argument("--test")
    close.add_argument("--measurement")
    close.add_argument("--date")
    close.add_argument("--dry-run", action="store_true")
    close.set_defaults(func=cmd_close)

    reject = sub.add_parser("reject")
    reject.add_argument("identity")
    reject.add_argument("--reason", required=True)
    reject.add_argument("--date")
    reject.add_argument("--dry-run", action="store_true")
    reject.set_defaults(func=cmd_reject)

    duplicate = sub.add_parser("duplicate")
    duplicate.add_argument("identity")
    duplicate.add_argument("--canonical", required=True)
    duplicate.add_argument("--date")
    duplicate.add_argument("--dry-run", action="store_true")
    duplicate.set_defaults(func=cmd_duplicate)

    review = sub.add_parser("review")
    review.add_argument("identity")
    review.add_argument("--date")
    review.add_argument("--dry-run", action="store_true")
    review.set_defaults(func=cmd_review)

    migrate = sub.add_parser("migrate")
    migrate_sub = migrate.add_subparsers(dest="migrate_command", required=True)
    scan = migrate_sub.add_parser("scan")
    scan.set_defaults(func=cmd_migrate_scan)
    verify = migrate_sub.add_parser("verify")
    verify.add_argument("--manifest")
    verify.add_argument("--post-import", action="store_true")
    verify.set_defaults(func=cmd_migrate_verify)
    import_parser = migrate_sub.add_parser("import")
    import_parser.add_argument("--manifest", required=True)
    import_parser.add_argument("--dry-run", action="store_true")
    import_parser.set_defaults(func=cmd_migrate_import)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    root = debt_lib.find_root(Path(args.root)) if args.root else debt_lib.find_root(Path.cwd())
    try:
        if args.func in (cmd_list, cmd_show):
            return args.func(args, root)
        # Every other command writes the registry: the read, the allocation of
        # an identity and the write run as one block under the registry lock.
        with debt_lib.registry_lock(root):
            return args.func(args, root)
    except debt_lib.RegistryError as exc:
        return fail(str(exc), 1)
    except OSError as exc:
        return fail(str(exc), 1)


if __name__ == "__main__":
    sys.exit(main())
