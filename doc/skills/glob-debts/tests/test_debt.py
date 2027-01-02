"""TDD specification for the debt registry CLI and checker."""

from __future__ import annotations

import contextlib
import datetime
import fcntl
import importlib
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

debt = importlib.import_module("debt")
debt_check = importlib.import_module("debt_check")
debt_lib = importlib.import_module("debt_lib")

TODAY = datetime.date.today().strftime("%Y%m%d")


def debt_id(seq: int = 1) -> str:
    return f"D-dash-{TODAY}-{seq:02d}"


class RegistryTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "web").mkdir()
        (self.root / "web" / "x.html").write_text("<html></html>\n", encoding="utf-8")
        (self.root / "test").mkdir()
        (self.root / "test" / "x.py").write_text("pass\n", encoding="utf-8")
        self.registry = self.root / "data" / "registries" / "debts.md"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_cli(self, module, *args: str) -> tuple[int, str]:
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
            code = module.main(["--root", str(self.root), *args])
        return code, stream.getvalue()

    def open_debt(self, item: str = "Empty selection", seq: int = 1) -> tuple[int, str]:
        return self.run_cli(
            debt,
            "open",
            "--class",
            "defect",
            "--importance",
            "S2",
            "--area",
            "dash",
            "--item",
            item,
            "--evidence",
            "web/x.html:1",
        )

    def read_registry(self) -> str:
        return self.registry.read_text(encoding="utf-8")

    def todo_line(self) -> str:
        return "# " + "TODO(owner, " + "D-" + "dash-" + "20990101-01): later\n"

    def manifest_row(self, **overrides: str) -> str:
        values = {
            "repository": "repo",
            "source": "web/x.html",
            "locator": "1",
            "disposition": "imported",
            "new_id": debt_id(),
            "canonical": "-",
            "evidence": "web/x.html:1",
            "legacy": "-",
            "klass": "defect",
            "importance": "-",
            "area": "dash",
            "item": "Empty selection",
            "opened": "2026-12-08",
            "status": "-",
            "owner": "-",
            "acceptance": "-",
            "review": "-",
            "closed": "-",
            "proof": "-",
            "link": "-",
            "reason": "reason",
            "raw": "raw",
        }
        values.update(overrides)
        return (
            f"| {values['repository']} | `{values['source']}` | {values['locator']} | "
            f"{values['raw']} | "
            f"{values['disposition']} | {values['new_id']} | {values['canonical']} | "
            f"{values['reason']} | "
            f"{values['evidence']} | {values['legacy']} | {values['klass']} | "
            f"{values['importance']} | {values['area']} | {values['item']} | "
            f"{values['opened']} | "
            f"{values['status']} | {values['owner']} | {values['acceptance']} | "
            f"{values['review']} | "
            f"{values['closed']} | {values['proof']} | {values['link']} |"
        )

    def write_manifest(self, rows: list[str], summary: list[str] | None = None) -> Path:
        manifest = self.root / "data" / "registries" / "debts-migration-20261208.md"
        manifest.parent.mkdir(parents=True, exist_ok=True)
        header = (
            "<!-- debt-migration: schema=1 -->\n"
            "# Debt migration manifest: 2026-12-08\n\n"
            "| Repository | Source | Locator | Raw | Disposition | New ID | Canonical | "
            "Reason | Evidence | Legacy ID | Class | Importance | Area | Item | Opened | "
            "Status | Owner | Acceptance | Review | Closed | Closing proof | Link |\n"
            "| "
            + " | ".join("---" for _ in range(22))
            + " |\n"
        )
        body = "\n".join(rows)
        if summary is None:
            summary = [f"- Sources found: {len(rows)}", "- Pending: 0"]
        manifest.write_text(header + body + "\n\n" + "\n".join(summary) + "\n", encoding="utf-8")
        return manifest

    def init_git(self) -> None:
        """A repository with an identity: the proof and evidence checks read git."""
        subprocess.run(["git", "-C", str(self.root), "init", "-q"], check=True)
        subprocess.run(
            ["git", "-C", str(self.root), "config", "user.email", "test@example.com"], check=True
        )
        subprocess.run(
            ["git", "-C", str(self.root), "config", "user.name", "test"], check=True
        )

    def git_output(self, *args: str) -> str:
        result = subprocess.run(
            ["git", "-C", str(self.root), *args], check=True, capture_output=True, text=True
        )
        return result.stdout.strip()

    # --- CLI ---------------------------------------------------------------

    def test_open_creates_registry_with_marker_and_identity(self) -> None:
        code, output = self.open_debt()
        self.assertEqual(code, 0, output)
        text = self.read_registry()
        self.assertIn("<!-- debt-registry: schema=1 -->", text)
        self.assertIn(debt_id(), text)
        self.assertIn("| open |", text)
        self.assertIn("### " + debt_id(), text)

    def test_list_agent_and_porcelain(self) -> None:
        self.open_debt()
        code, output = self.run_cli(debt, "--format", "agent", "list")
        self.assertEqual(code, 0, output)
        self.assertIn(f"Debt: {debt_id()} - open - Empty selection", output)
        self.assertIn(
            "Debt list: 1 debt, 1 active, 1 open, 0 triaged, 0 in-work, 0 blocked", output
        )

        code, output = self.run_cli(debt, "--format", "porcelain", "list")
        self.assertEqual(code, 0, output)
        self.assertIn(
            f"id={debt_id()} status=open class=defect importance=S2 area=dash item=Empty selection",
            output,
        )

    def test_triage_requires_owner_and_acceptance(self) -> None:
        self.open_debt()
        code, _ = self.run_cli(debt, "triage", debt_id())
        self.assertNotEqual(code, 0)

        code, output = self.run_cli(
            debt,
            "triage",
            debt_id(),
            "--owner",
            "alice",
            "--acceptance",
            "An empty selection returns an empty result",
        )
        self.assertEqual(code, 0, output)
        text = self.read_registry()
        self.assertIn("| triaged |", text)
        self.assertIn("- Owner: alice", text)
        self.assertIn("An empty selection returns an empty result", text)

    def test_close_requires_proof(self) -> None:
        self.open_debt()
        code, _ = self.run_cli(debt, "close", debt_id())
        self.assertNotEqual(code, 0)

        code, output = self.run_cli(debt, "close", debt_id(), "--test", "test/x.py")
        self.assertEqual(code, 0, output)
        text = self.read_registry()
        self.assertIn("| closed |", text)
        self.assertIn("closed by test/x.py", text)

    def test_block_requires_owner(self) -> None:
        self.open_debt()
        code, _ = self.run_cli(
            debt, "block", debt_id(), "--reason", "external", "--review", "2027-01-01"
        )
        self.assertNotEqual(code, 0)

        code, output = self.run_cli(
            debt,
            "block",
            debt_id(),
            "--reason",
            "external",
            "--review",
            "2027-01-01",
            "--owner",
            "alice",
        )
        self.assertEqual(code, 0, output)
        self.assertIn("| blocked |", self.read_registry())

    def test_dry_run_does_not_write(self) -> None:
        code, output = self.run_cli(
            debt,
            "open",
            "--class",
            "defect",
            "--importance",
            "S2",
            "--area",
            "dash",
            "--item",
            "Empty selection",
            "--evidence",
            "web/x.html:1",
            "--dry-run",
        )
        self.assertEqual(code, 0, output)
        self.assertFalse(self.registry.exists())

    # --- Checker -----------------------------------------------------------

    def test_checker_accepts_valid_registry(self) -> None:
        self.open_debt()
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 0, output)

    def test_checker_rejects_duplicate_identity(self) -> None:
        self.open_debt()
        text = self.read_registry()
        row = (
            f"| {debt_id()} | defect | S2 | open | dash | Other | "
            "web/x.html:1 | 2026-12-08 | - | - |\n"
        )
        text = text.replace("\n\n## Detail blocks", "\n" + row + "\n\n## Detail blocks")
        self.registry.write_text(text, encoding="utf-8")
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 1, output)
        self.assertIn("duplicate identity", output.lower())

    def test_checker_rejects_closed_without_proof(self) -> None:
        self.open_debt()
        text = (
            self.read_registry()
            .replace("| open |", "| closed |")
            .replace("| - |\n", "| 2026-12-08 |\n", 1)
        )
        self.registry.write_text(text, encoding="utf-8")
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 1, output)
        self.assertIn("closed", output.lower())

    def test_checker_rejects_missing_evidence_path(self) -> None:
        self.open_debt()
        (self.root / "web" / "x.html").unlink()
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 1, output)
        self.assertIn("evidence", output.lower())

    def test_checker_rejects_unknown_todo_identity(self) -> None:
        self.open_debt()
        run_dir = self.root / "run"
        run_dir.mkdir()
        (run_dir / "x.py").write_text(self.todo_line(), encoding="utf-8")
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 1, output)
        self.assertIn("todo", output.lower())

    def test_checker_rejects_debt_todo_without_registry(self) -> None:
        run_dir = self.root / "run"
        run_dir.mkdir()
        (run_dir / "x.py").write_text(self.todo_line(), encoding="utf-8")
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 1, output)
        self.assertIn("todo", output.lower())

    def test_checker_rejects_second_debt_source(self) -> None:
        self.open_debt()
        specs = self.root / "doc" / "specs"
        specs.mkdir(parents=True)
        old = specs / "old-debts.md"
        old.write_text(f"## Debts\n\n- {debt_id()} - open - old copy\n", encoding="utf-8")
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 1, output)
        self.assertIn("second editable debt source", output.lower())

        historical = f"<!-- debts: historical -->\n## Debts\n\n- {debt_id()} - open - old copy\n"
        old.write_text(historical, encoding="utf-8")
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 0, output)

    # --- Legacy and migration ---------------------------------------------

    def test_first_open_declares_the_scope_on_a_template_registry(self) -> None:
        self.registry.parent.mkdir(parents=True)
        self.registry.write_text(
            "<!-- debt-registry: schema=1 -->\n"
            "# Registry: debts\n\n"
            "Project debt registry.\n\n"
            "| ID | Class | Importance | Status | Area | Item | Evidence | Opened | "
            "Review | Closed |\n"
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |\n\n"
            "## Detail blocks\n",
            encoding="utf-8",
        )
        code, output = self.open_debt()
        self.assertEqual(code, 0, output)
        self.assertIn("Scopes: dash.", self.read_registry())
        code, output = self.run_cli(
            debt,
            "open",
            "--class",
            "docs",
            "--area",
            "ops",
            "--item",
            "Other",
            "--evidence",
            "web/x.html:1",
        )
        self.assertEqual(code, 1, output)
        self.assertIn("not declared", output.lower())

    def test_migrate_import_declares_scopes_on_a_template_registry(self) -> None:
        self.registry.parent.mkdir(parents=True)
        self.registry.write_text(
            "<!-- debt-registry: schema=1 -->\n"
            "# Registry: debts\n\n"
            "Project debt registry.\n\n"
            "| ID | Class | Importance | Status | Area | Item | Evidence | Opened | "
            "Review | Closed |\n"
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |\n\n"
            "## Detail blocks\n",
            encoding="utf-8",
        )
        manifest = self.write_manifest([self.manifest_row()])
        code, output = self.run_cli(debt, "migrate", "import", "--manifest", str(manifest))
        self.assertEqual(code, 0, output)
        self.assertIn("Scopes: dash.", self.read_registry())

    def test_legacy_registry_is_read_only(self) -> None:
        self.registry.parent.mkdir(parents=True)
        self.registry.write_text(
            "<!-- generated-by: run-record -->\n"
            "# Registry: debts\n\n"
            "| ID | Class | Item | Reason | Removal condition | Opened | Opened by run | "
            "Status | Closed | Closed by run |\n"
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
            "| D-pchm01-20261130-01-01 | Defect | x | y | z | 2026-11-30 | R-1 | open | - | - |\n",
            encoding="utf-8",
        )
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 0, output)
        self.assertIn("legacy", output.lower())

        code, output = self.open_debt()
        self.assertEqual(code, 2, output)
        self.assertIn("legacy", output.lower())

    def write_legacy_registry(self, identities: list[str]) -> None:
        self.registry.parent.mkdir(parents=True)
        rows = "".join(
            f"| {identity} | Defect | item {number} | y | z | 2026-11-30 | R-1 | open | - | - |\n"
            for number, identity in enumerate(identities, start=1)
        )
        self.registry.write_text(
            "<!-- generated-by: run-record -->\n"
            "# Registry: debts\n\n"
            "| ID | Class | Item | Reason | Removal condition | Opened | Opened by run | "
            "Status | Closed | Closed by run |\n"
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
            + rows,
            encoding="utf-8",
        )

    def test_migrate_import_replaces_legacy_registry_in_place(self) -> None:
        self.write_legacy_registry(["D-pchm01-20261130-01-01"])
        row = self.manifest_row(
            legacy="D-pchm01-20261130-01-01",
            source="data/registries/debts.md",
            locator="1@pre-debts-migration",
        )
        manifest = self.write_manifest([row])
        code, output = self.run_cli(
            debt, "migrate", "import", "--manifest", str(manifest), "--dry-run"
        )
        self.assertEqual(code, 0, output)
        code, output = self.run_cli(debt, "migrate", "import", "--manifest", str(manifest))
        self.assertEqual(code, 0, output)
        text = self.read_registry()
        self.assertIn("<!-- debt-registry: schema=1 -->", text)
        self.assertNotIn("generated-by: run-record", text)
        self.assertIn("Legacy-ID: D-pchm01-20261130-01-01", text)
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 0, output)
        self.assertNotIn("legacy", output.lower())

    def test_migrate_import_refuses_uncovered_legacy_identity(self) -> None:
        self.write_legacy_registry(["D-pchm01-20261130-01-01", "D-pchm01-20261130-01-02"])
        row = self.manifest_row(
            legacy="D-pchm01-20261130-01-01",
            source="data/registries/debts.md",
            locator="1@pre-debts-migration",
        )
        manifest = self.write_manifest([row])
        code, output = self.run_cli(debt, "migrate", "import", "--manifest", str(manifest))
        self.assertEqual(code, 1, output)
        self.assertIn("not covered", output.lower())
        self.assertIn("D-pchm01-20261130-01-02", output)
        self.assertIn("generated-by: run-record", self.read_registry())

    def test_migrate_import_refuses_coverage_by_raw_mention(self) -> None:
        self.write_legacy_registry(["D-pchm01-20261130-01-01", "D-pchm01-20261130-01-02"])
        imported = self.manifest_row(
            legacy="D-pchm01-20261130-01-01",
            source="data/registries/debts.md",
            locator="1@pre-debts-migration",
        )
        mention = self.manifest_row(
            disposition="not-a-debt",
            locator="2",
            new_id="-",
            canonical="-",
            evidence="-",
            klass="-",
            importance="-",
            area="-",
            item="-",
            opened="-",
            reason="a note that quotes another identity",
            raw="mentions D-pchm01-20261130-01-02 in prose",
        )
        manifest = self.write_manifest([imported, mention])
        code, output = self.run_cli(debt, "migrate", "import", "--manifest", str(manifest))
        self.assertEqual(code, 1, output)
        self.assertIn("D-pchm01-20261130-01-02: legacy identity is not covered", output)
        self.assertIn("generated-by: run-record", self.read_registry())

    def test_migrate_import_covers_legacy_identity_through_merged_canonical(self) -> None:
        self.write_legacy_registry(["D-pchm01-20261130-01-01", "D-pchm01-20261130-01-02"])
        imported = self.manifest_row(
            legacy="D-pchm01-20261130-01-01",
            source="data/registries/debts.md",
            locator="1@pre-debts-migration",
        )
        merged = self.manifest_row(
            disposition="merged",
            locator="2@pre-debts-migration",
            new_id="-",
            legacy="-",
            canonical="D-pchm01-20261130-01-02",
            evidence="-",
            klass="-",
            importance="-",
            area="-",
            item="-",
            opened="-",
            source="data/registries/debts.md",
            reason="duplicate of the first row in the legacy table",
        )
        manifest = self.write_manifest([imported, merged])
        code, output = self.run_cli(debt, "migrate", "import", "--manifest", str(manifest))
        self.assertEqual(code, 0, output)

    def test_migrate_import_refuses_malformed_legacy_row(self) -> None:
        self.write_legacy_registry(["D-pchm01-20261130-01-01"])
        self.registry.write_text(
            self.read_registry()
            + "| D-pchm01-20261130-01-02 | Defect | short row | y | z | 2026-11-30 | open | - |\n",
            encoding="utf-8",
        )
        row = self.manifest_row(
            legacy="D-pchm01-20261130-01-01",
            source="data/registries/debts.md",
            locator="1@pre-debts-migration",
        )
        manifest = self.write_manifest([row])
        code, output = self.run_cli(debt, "migrate", "import", "--manifest", str(manifest))
        self.assertEqual(code, 1, output)
        self.assertIn("well-formed", output.lower())
        self.assertIn("generated-by: run-record", self.read_registry())

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_migrate_import_requires_tag_locator_for_replaced_registry(self) -> None:
        subprocess.run(["git", "-C", str(self.root), "init", "-q"], check=True)
        subprocess.run(
            ["git", "-C", str(self.root), "config", "user.email", "test@example.com"], check=True
        )
        subprocess.run(
            ["git", "-C", str(self.root), "config", "user.name", "test"], check=True
        )
        self.write_legacy_registry(["D-pchm01-20261130-01-01"])
        (self.root / "web" / "x.html").write_text("<html></html>\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.root), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(self.root), "commit", "-qm", "init"], check=True)
        subprocess.run(["git", "-C", str(self.root), "tag", "pre-debts-migration"], check=True)
        row = self.manifest_row(
            repository=self.root.name,
            legacy="D-pchm01-20261130-01-01",
            source="data/registries/debts.md",
            locator="2",
            raw="# Registry: debts",
        )
        manifest = self.write_manifest([row])
        code, output = self.run_cli(debt, "migrate", "import", "--manifest", str(manifest))
        self.assertEqual(code, 1, output)
        self.assertIn("plain locator", output.lower())
        self.assertIn("@", output)
        tagged = self.manifest_row(
            repository=self.root.name,
            legacy="D-pchm01-20261130-01-01",
            source="data/registries/debts.md",
            locator="2@pre-debts-migration",
            raw="# Registry: debts",
        )
        manifest = self.write_manifest([tagged])
        code, output = self.run_cli(
            debt, "migrate", "import", "--manifest", str(manifest), "--dry-run"
        )
        self.assertEqual(code, 0, output)
        self.assertIn("replace", output.lower())

    def test_migrate_import_replaces_fully_retired_legacy_registry(self) -> None:
        self.write_legacy_registry(["D-pchm01-20261130-01-01"])
        retired = self.manifest_row(
            disposition="superseded",
            source="data/registries/debts.md",
            locator="1@pre-debts-migration",
            legacy="D-pchm01-20261130-01-01",
            new_id="-",
            canonical="-",
            evidence="-",
            klass="-",
            importance="-",
            area="-",
            item="-",
            opened="-",
            reason="closed before the migration",
        )
        manifest = self.write_manifest([retired])
        code, output = self.run_cli(debt, "migrate", "import", "--manifest", str(manifest))
        self.assertEqual(code, 0, output)
        text = self.read_registry()
        self.assertIn("<!-- debt-registry: schema=1 -->", text)
        self.assertNotIn("generated-by: run-record", text)
        self.assertNotIn("Scopes: .", text)
        code, output = self.open_debt()
        self.assertEqual(code, 0, output)
        self.assertIn("Scopes: dash.", self.read_registry())

    def test_migrate_import_refuses_unreadable_legacy_table(self) -> None:
        self.registry.parent.mkdir(parents=True)
        self.registry.write_text(
            "<!-- generated-by: run-record -->\n"
            "# Registry: debts\n\n"
            "| Identity | Kind | Note |\n| --- | --- | --- |\n"
            "| D-pchm01-20261130-01-01 | defect | unreadable header |\n",
            encoding="utf-8",
        )
        retired = self.manifest_row(
            disposition="superseded",
            source="data/registries/debts.md",
            locator="1@pre-debts-migration",
            legacy="D-pchm01-20261130-01-01",
            new_id="-",
            canonical="-",
            evidence="-",
            klass="-",
            importance="-",
            area="-",
            item="-",
            opened="-",
            reason="closed before the migration",
        )
        manifest = self.write_manifest([retired])
        code, output = self.run_cli(debt, "migrate", "import", "--manifest", str(manifest))
        self.assertEqual(code, 1, output)
        self.assertIn("cannot read", output.lower())
        self.assertIn("generated-by: run-record", self.read_registry())

    def test_migrate_import_keeps_existing_areas_in_the_scope_line(self) -> None:
        self.registry.parent.mkdir(parents=True)
        self.registry.write_text(
            "<!-- debt-registry: schema=1 -->\n"
            "# Registry: debts\n\n"
            "| ID | Class | Importance | Status | Area | Item | Evidence | Opened | "
            "Review | Closed |\n"
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
            "| D-db-20261201-01 | defect | S3 | open | db | Old row | web/x.html:1 | "
            "2026-12-01 | - | - |\n",
            encoding="utf-8",
        )
        manifest = self.write_manifest([self.manifest_row(new_id=debt_id(2))])
        code, output = self.run_cli(debt, "migrate", "import", "--manifest", str(manifest))
        self.assertEqual(code, 0, output)
        self.assertIn("Scopes: db, dash.", self.read_registry())

    def test_migrate_import_dry_run_names_the_replacement_for_an_agent(self) -> None:
        self.write_legacy_registry(["D-pchm01-20261130-01-01"])
        row = self.manifest_row(
            legacy="D-pchm01-20261130-01-01",
            source="data/registries/debts.md",
            locator="1@pre-debts-migration",
        )
        manifest = self.write_manifest([row])
        code, output = self.run_cli(
            debt,
            "--format",
            "agent",
            "migrate",
            "import",
            "--manifest",
            str(manifest),
            "--dry-run",
        )
        self.assertEqual(code, 0, output)
        self.assertIn("replace the legacy registry (1 rows)", output)

    def test_first_open_declares_existing_areas_on_a_template_registry(self) -> None:
        self.registry.parent.mkdir(parents=True)
        self.registry.write_text(
            "<!-- debt-registry: schema=1 -->\n"
            "# Registry: debts\n\n"
            "| ID | Class | Importance | Status | Area | Item | Evidence | Opened | "
            "Review | Closed |\n"
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
            "| D-db-20261201-01 | defect | S3 | open | db | Old row | web/x.html:1 | "
            "2026-12-01 | - | - |\n",
            encoding="utf-8",
        )
        code, output = self.run_cli(
            debt,
            "open",
            "--class",
            "docs",
            "--area",
            "dash",
            "--item",
            "New",
            "--evidence",
            "web/x.html:1",
        )
        self.assertEqual(code, 0, output)
        self.assertIn("Scopes: db, dash.", self.read_registry())
        code, output = self.run_cli(
            debt,
            "open",
            "--class",
            "docs",
            "--area",
            "db",
            "--item",
            "Other",
            "--evidence",
            "web/x.html:1",
        )
        self.assertEqual(code, 0, output)

    def test_migrate_verify_requires_zero_pending(self) -> None:
        manifest = self.root / "data" / "registries" / "debts-migration-20261208.md"
        manifest.parent.mkdir(parents=True)
        manifest.write_text(
            "<!-- debt-migration: schema=1 -->\n"
            "# Debt migration manifest: 2026-12-08\n\n"
            "| Repository | Source | Locator | Raw | Disposition | New ID | Canonical | "
            "Reason | Evidence |\n"
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
            "| repo | `x.md` | 1 | raw | pending | - | - | - | - |\n\n"
            "- Pending: 1\n",
            encoding="utf-8",
        )
        code, output = self.run_cli(debt, "migrate", "verify", "--manifest", str(manifest))
        self.assertEqual(code, 1, output)

        text = (
            manifest.read_text(encoding="utf-8")
            .replace("| pending |", "| imported |")
            .replace("- Pending: 1", "- Pending: 0")
        )
        replacement = f"| repo | `x.md` | 1 | raw | imported | {debt_id()} |"
        text = text.replace("| repo | `x.md` | 1 | raw | imported | - |", replacement)
        manifest.write_text(text, encoding="utf-8")
        code, output = self.run_cli(debt, "migrate", "verify", "--manifest", str(manifest))
        self.assertEqual(code, 0, output)

    # --- Suspected status --------------------------------------------------

    def test_suspect_creates_suspected_row_without_importance(self) -> None:
        code, output = self.run_cli(
            debt,
            "suspect",
            "--class",
            "defect",
            "--area",
            "dash",
            "--item",
            "Unverified finding",
            "--evidence",
            "web/x.html:1",
        )
        self.assertEqual(code, 0, output)
        text = self.read_registry()
        self.assertIn("| suspected |", text)
        self.assertIn("registered as suspected", text)
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 0, output)

    def test_triage_from_suspected_requires_importance(self) -> None:
        self.run_cli(
            debt,
            "suspect",
            "--class",
            "defect",
            "--area",
            "dash",
            "--item",
            "Unverified finding",
            "--evidence",
            "web/x.html:1",
        )
        code, output = self.run_cli(
            debt, "triage", debt_id(), "--owner", "alice", "--acceptance", "A test proves it"
        )
        self.assertNotEqual(code, 0)
        self.assertIn("importance", output.lower())
        code, output = self.run_cli(
            debt,
            "triage",
            debt_id(),
            "--owner",
            "alice",
            "--acceptance",
            "A test proves it",
            "--importance",
            "S2",
        )
        self.assertEqual(code, 0, output)
        self.assertIn("| triaged |", self.read_registry())

    # --- Summary -----------------------------------------------------------

    def test_list_summary_breaks_down_active(self) -> None:
        self.open_debt()
        self.run_cli(
            debt,
            "suspect",
            "--class",
            "defect",
            "--area",
            "dash",
            "--item",
            "Second finding",
            "--evidence",
            "web/x.html:1",
        )
        code, output = self.run_cli(debt, "--format", "agent", "list", "--summary")
        self.assertEqual(code, 0, output)
        self.assertIn(
            "Debt list: 2 debts, 1 active, 1 open, 0 triaged, 0 in-work, 0 blocked", output
        )
        code, output = self.run_cli(debt, "--format", "porcelain", "list", "--summary")
        self.assertEqual(code, 0, output)
        self.assertIn(
            "summary debts=2 active=1 open=1 triaged=0 in_work=0 blocked=0", output
        )

    def test_ledger_pointer_with_backticks_is_checked(self) -> None:
        self.open_debt()
        memory = self.root / "data" / "memory"
        memory.mkdir(parents=True)
        (memory / "ledger-20261208.md").write_text(
            "## Debts\n\n- `D-dash-20990101-01` - open - next\n", encoding="utf-8"
        )
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 1, output)
        self.assertIn("unknown identity", output.lower())

    def write_memory(self, rows: str, files: tuple[str, ...]) -> None:
        memory = self.root / "data" / "memory"
        memory.mkdir(parents=True, exist_ok=True)
        (memory / "memory.md").write_text(
            "# Memory: t\n\n## File registry\n\n| File | Status |\n|---|---|\n" + rows,
            encoding="utf-8",
        )
        for name in files:
            (memory / name).write_text("# Session Ledger\n", encoding="utf-8")

    def test_ledger_registry_accepts_the_canon_statuses(self) -> None:
        self.open_debt()
        self.write_memory(
            "| ledger-20261201.md | closed |\n| ledger-20261208.md | superseded |\n"
            "| ledger-20261214.md | active |\n",
            ("ledger-20261201.md", "ledger-20261208.md", "ledger-20261214.md"),
        )
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 0, output)

    def test_ledger_status_description_after_a_comma_passes(self) -> None:
        self.write_memory(
            "| ledger-20261214.md | active, session ledger of 2026-12-14 |\n",
            ("ledger-20261214.md",),
        )
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 0, output)

    def test_ledger_registry_rejects_a_free_text_status(self) -> None:
        self.write_memory("| ledger-20261214.md | maintained |\n", ("ledger-20261214.md",))
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 1, output)
        self.assertIn("status 'maintained' is outside active, closed, superseded", output)

    def test_ledger_file_without_a_registry_row_is_reported(self) -> None:
        self.write_memory(
            "| ledger-20261214.md | active |\n", ("ledger-20261214.md", "ledger-20261215.md")
        )
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 1, output)
        self.assertIn("ledger-20261215.md: no row in the memory registry", output)

    def test_registry_row_for_an_absent_ledger_is_reported(self) -> None:
        self.write_memory("| ledger-20261214.md | active |\n", ())
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 1, output)
        self.assertIn("memory registry row has no file: ledger-20261214.md", output)

    def test_staged_memory_registry_is_checked(self) -> None:
        self.write_memory("| ledger-20261214.md | archived |\n", ("ledger-20261214.md",))
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(["git", "add", "data/memory"], cwd=self.root, check=True)
        code, output = self.run_cli(debt_check, "--staged", "--format", "agent")
        self.assertEqual(code, 1, output)
        self.assertIn("status 'archived' is outside", output)

    def test_legacy_registry_does_not_disable_the_check(self) -> None:
        self.write_legacy_registry(["D-pchm01-20261130-01-01"])
        self.write_memory("| ledger-20261214.md | maintained |\n", ("ledger-20261214.md",))
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 1, output)
        self.assertIn("status 'maintained' is outside", output)

    def test_unstaged_ledger_deletion_does_not_fail_a_memory_commit(self) -> None:
        self.write_memory(
            "| ledger-20261214.md | active |\n| ledger-20261215.md | active |\n",
            ("ledger-20261214.md", "ledger-20261215.md"),
        )
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(["git", "add", "data/memory"], cwd=self.root, check=True)
        (self.root / "data" / "memory" / "ledger-20261215.md").unlink()
        code, output = self.run_cli(debt_check, "--staged", "--format", "agent")
        self.assertEqual(code, 0, output)

    # --- Legacy identity resolution (canon 03.04, 06.01, 06.03) ------------

    def import_aliased_debt(self) -> None:
        """A registry row whose `Legacy-ID` alias is `D-old-20250101-01-01`."""
        manifest = self.write_manifest([self.manifest_row(legacy="D-old-20250101-01-01")])
        code, output = self.run_cli(debt, "migrate", "import", "--manifest", str(manifest))
        self.assertEqual(code, 0, output)

    def write_ledger(self, line: str) -> None:
        ledger = self.root / "data" / "memory" / "ledger-20261208.md"
        ledger.parent.mkdir(parents=True, exist_ok=True)
        ledger.write_text(f"## Debts\n\n{line}\n", encoding="utf-8")

    def alias_todo(self, alias: str) -> str:
        """A TODO line naming a legacy alias; split so this file names no identity."""
        return "# " + "TODO(owner, " + "D-" + alias + "): later\n"

    def test_ledger_line_naming_a_legacy_identity_passes(self) -> None:
        self.import_aliased_debt()
        self.write_ledger("- D-old-20250101-01-01 - open - next action")
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 0, output)
        self.assertNotIn("second editable debt source", output)

    def test_ledger_line_naming_a_legacy_identity_is_status_checked(self) -> None:
        self.import_aliased_debt()
        self.write_ledger("- D-old-20250101-01-01 - closed - next action")
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 0, output)
        self.assertIn(
            "ledger status closed differs from registry open for D-old-20250101-01-01", output
        )

    def test_ledger_line_naming_an_unknown_legacy_identity_is_an_error(self) -> None:
        self.import_aliased_debt()
        self.write_ledger("- D-old-20250101-09-09 - open - next action")
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 1, output)
        self.assertIn("ledger references unknown identity D-old-20250101-09-09", output)

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_staged_ledger_line_naming_a_legacy_identity_passes(self) -> None:
        self.import_aliased_debt()
        self.write_ledger("- D-old-20250101-01-01 - open - next action")
        self.init_git()
        # The evidence file must be tracked for the staged registry check.
        subprocess.run(["git", "-C", str(self.root), "add", "web/x.html", "data"], check=True)
        code, output = self.run_cli(debt_check, "--staged", "--format", "agent")
        self.assertEqual(code, 0, output)
        self.assertNotIn("second editable debt source", output)

    def test_todo_naming_a_legacy_identity_resolves(self) -> None:
        self.import_aliased_debt()
        todo = self.root / "run" / "x.py"
        todo.parent.mkdir(parents=True)
        todo.write_text(self.alias_todo("old-20250101-01-01"), encoding="utf-8")
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 0, output)
        # An alias that no row carries is reported with its full identity.
        todo.write_text(self.alias_todo("old-20250101-09-09"), encoding="utf-8")
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 1, output)
        self.assertIn("TODO references unknown identity D-old-20250101-09-09", output)

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_staged_todo_naming_a_legacy_identity_resolves(self) -> None:
        self.import_aliased_debt()
        todo = self.root / "run" / "x.py"
        todo.parent.mkdir(parents=True)
        todo.write_text(self.alias_todo("old-20250101-01-01"), encoding="utf-8")
        self.init_git()
        subprocess.run(
            ["git", "-C", str(self.root), "add", "web/x.html", "data", "run"], check=True
        )
        code, output = self.run_cli(debt_check, "--staged", "--format", "agent")
        self.assertEqual(code, 0, output)

    # --- Ledger status carriers and retirement (debt_standards.md 06.01) ----

    def close_only_debt(self) -> None:
        """A registry whose single row `D-dash-<TODAY>-01` is `closed`."""
        self.open_debt()
        code, output = self.run_cli(debt, "close", debt_id(), "--test", "test/x.py")
        self.assertEqual(code, 0, output)

    def commit_baseline(self) -> None:
        self.init_git()
        subprocess.run(["git", "-C", str(self.root), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(self.root), "commit", "-qm", "baseline"], check=True)

    def test_ledger_line_in_a_closed_ledger_is_not_status_checked(self) -> None:
        self.close_only_debt()
        self.write_memory("| ledger-20261208.md | closed |\n", ("ledger-20261208.md",))
        self.write_ledger(f"- {debt_id()} - open - act")
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 0, output)
        self.assertNotIn("differs from registry", output)

    def test_ledger_line_in_an_active_ledger_is_status_checked(self) -> None:
        self.close_only_debt()
        self.write_memory("| ledger-20261208.md | active |\n", ("ledger-20261208.md",))
        self.write_ledger(f"- {debt_id()} - open - act")
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 0, output)
        self.assertIn(
            f"ledger status open differs from registry closed for {debt_id()}", output
        )

    def test_ledger_short_form_line_is_status_checked(self) -> None:
        self.open_debt()
        self.write_memory("| ledger-20261208.md | active |\n", ("ledger-20261208.md",))
        self.write_ledger(f"- {debt_id()} - closed")
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 0, output)
        self.assertIn(
            f"ledger status closed differs from registry open for {debt_id()}", output
        )

    def test_ledger_line_broken_across_lines_is_not_a_pointer(self) -> None:
        self.close_only_debt()
        self.write_memory("| ledger-20261208.md | active |\n", ("ledger-20261208.md",))
        # No `## Debts` section: the duplicate-source gate stays out of this case.
        ledger = self.root / "data" / "memory" / "ledger-20261208.md"
        ledger.write_text(
            f"# Session Ledger\n\n- {debt_id()}\n  - open - act\n", encoding="utf-8"
        )
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 0, output)
        self.assertNotIn("differs from registry", output)

    def test_ledger_without_a_row_still_fails(self) -> None:
        self.open_debt()
        self.write_memory("| ledger-20261214.md | active |\n", ("ledger-20261214.md",))
        (self.root / "data" / "memory" / "ledger-20261215.md").write_text(
            f"## Debts\n\n- {debt_id()} - closed\n", encoding="utf-8"
        )
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 1, output)
        self.assertIn("ledger-20261215.md: no row in the memory registry", output)

    def test_ledger_without_carriers_is_checked_as_active(self) -> None:
        self.close_only_debt()
        self.write_ledger(f"- {debt_id()} - open - act")
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 0, output)
        self.assertIn(
            f"ledger status open differs from registry closed for {debt_id()}", output
        )

    def test_ledger_with_an_active_header_is_checked(self) -> None:
        self.close_only_debt()
        ledger = self.root / "data" / "memory" / "ledger-20261208.md"
        self.write_ledger(f"- {debt_id()} - open - act")
        header = ledger.read_text(encoding="utf-8")
        ledger.write_text(f"Status: active\n\n{header}", encoding="utf-8")
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 0, output)
        self.assertIn(
            f"ledger status open differs from registry closed for {debt_id()}", output
        )

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_staged_retirement_of_a_closed_ledger_passes(self) -> None:
        self.write_memory(
            "| ledger-20261231.md | closed, session ledger |\n", ("ledger-20261231.md",)
        )
        self.commit_baseline()
        memory = self.root / "data" / "memory" / "memory.md"
        memory.write_text(
            memory.read_text(encoding="utf-8").replace(
                "| ledger-20261231.md | closed, session ledger |\n", ""
            ),
            encoding="utf-8",
        )
        subprocess.run(["git", "-C", str(self.root), "add", "data/memory/memory.md"], check=True)
        subprocess.run(
            ["git", "-C", str(self.root), "rm", "-q", "data/memory/ledger-20261231.md"],
            check=True,
        )
        code, output = self.run_cli(debt_check, "--staged", "--format", "agent")
        self.assertEqual(code, 0, output)
        self.assertNotIn("ledger deleted in the staged tree", output)

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_staged_ledger_deletion_with_its_row_present_fails(self) -> None:
        self.write_memory(
            "| ledger-20261231.md | closed, session ledger |\n", ("ledger-20261231.md",)
        )
        self.commit_baseline()
        subprocess.run(
            ["git", "-C", str(self.root), "rm", "-q", "data/memory/ledger-20261231.md"],
            check=True,
        )
        code, output = self.run_cli(debt_check, "--staged", "--format", "agent")
        self.assertEqual(code, 1, output)
        self.assertIn("ledger deleted in the staged tree", output)

    def test_archived_ledger_on_disk_yields_no_finding(self) -> None:
        self.open_debt()
        self.write_memory("| ledger-20261214.md | active |\n", ("ledger-20261214.md",))
        archive = self.root / "data" / "memory" / ".arch"
        archive.mkdir()
        (archive / "ledger-20261120.md").write_text(
            "- D-dash-20990101-99 - open - act\n", encoding="utf-8"
        )
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 0, output)
        self.assertNotIn("unknown identity", output)
        # The same archive without the memory registry: no ledger finding either.
        (self.root / "data" / "memory" / "memory.md").unlink()
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 0, output)
        self.assertNotIn("unknown identity", output)

    # --- Manifest checks ---------------------------------------------------

    def test_manifest_rejects_duplicate_source_locator(self) -> None:
        row = self.manifest_row()
        manifest = self.write_manifest([row, row])
        code, output = self.run_cli(debt, "migrate", "verify", "--manifest", str(manifest))
        self.assertEqual(code, 1, output)
        self.assertIn("duplicate source/locator", output.lower())

    def test_manifest_rejects_summary_mismatch(self) -> None:
        row = self.manifest_row()
        manifest = self.write_manifest(
            [row], ["- Sources found: 5", "- Imported: 0", "- Pending: 0"]
        )
        code, output = self.run_cli(debt, "migrate", "verify", "--manifest", str(manifest))
        self.assertEqual(code, 1, output)
        self.assertIn("sources found", output.lower())

    def test_manifest_rejects_duplicate_imported_identity(self) -> None:
        first = self.manifest_row(locator="1")
        second = self.manifest_row(locator="2")
        manifest = self.write_manifest(
            [first, second], ["- Sources found: 2", "- Imported: 2", "- Pending: 0"]
        )
        code, output = self.run_cli(debt, "migrate", "verify", "--manifest", str(manifest))
        self.assertEqual(code, 1, output)
        self.assertIn("duplicate imported identity", output.lower())

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_manifest_resolves_line_at_tag(self) -> None:
        subprocess.run(["git", "-C", str(self.root), "init", "-q"], check=True)
        subprocess.run(
            ["git", "-C", str(self.root), "config", "user.email", "test@example.com"], check=True
        )
        subprocess.run(
            ["git", "-C", str(self.root), "config", "user.name", "test"], check=True
        )
        (self.root / "spec.md").write_text("one\ntwo\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.root), "add", "spec.md"], check=True)
        subprocess.run(["git", "-C", str(self.root), "commit", "-qm", "init"], check=True)
        subprocess.run(["git", "-C", str(self.root), "tag", "freeze"], check=True)
        (self.root / "spec.md").unlink()
        row = self.manifest_row(
            repository=self.root.name, source="spec.md", locator="2@freeze", evidence="-",
            raw="two",
        )
        manifest = self.write_manifest([row])
        code, output = self.run_cli(debt, "migrate", "verify", "--manifest", str(manifest))
        self.assertEqual(code, 0, output)
        drifting = self.manifest_row(
            repository=self.root.name, source="spec.md", locator="2@freeze", evidence="-",
            raw="- two",
        )
        manifest = self.write_manifest([drifting])
        code, output = self.run_cli(debt, "migrate", "verify", "--manifest", str(manifest))
        self.assertEqual(code, 0, output)
        wrong_raw = self.manifest_row(
            repository=self.root.name, source="spec.md", locator="2@freeze", evidence="-",
            raw="wrong",
        )
        manifest = self.write_manifest([wrong_raw])
        code, output = self.run_cli(debt, "migrate", "verify", "--manifest", str(manifest))
        self.assertEqual(code, 1, output)
        self.assertIn("raw cell", output.lower())
        bad = self.manifest_row(
            repository=self.root.name, source="spec.md", locator="9@freeze", evidence="-",
            raw="two",
        )
        manifest = self.write_manifest([bad])
        code, output = self.run_cli(debt, "migrate", "verify", "--manifest", str(manifest))
        self.assertEqual(code, 1, output)
        self.assertIn("exceeds", output.lower())

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_manifest_pinned_raw_keeps_edge_backticks(self) -> None:
        subprocess.run(["git", "-C", str(self.root), "init", "-q"], check=True)
        subprocess.run(
            ["git", "-C", str(self.root), "config", "user.email", "test@example.com"], check=True
        )
        subprocess.run(
            ["git", "-C", str(self.root), "config", "user.name", "test"], check=True
        )
        (self.root / "spec.md").write_text("one\n`two`\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.root), "add", "spec.md"], check=True)
        subprocess.run(["git", "-C", str(self.root), "commit", "-qm", "init"], check=True)
        subprocess.run(["git", "-C", str(self.root), "tag", "freeze"], check=True)
        (self.root / "spec.md").unlink()
        row = self.manifest_row(
            repository=self.root.name, source="spec.md", locator="2@freeze", evidence="-",
            raw="`two`",
        )
        manifest = self.write_manifest([row])
        code, output = self.run_cli(debt, "migrate", "verify", "--manifest", str(manifest))
        self.assertEqual(code, 0, output)

    # --- Batch import ------------------------------------------------------

    def test_migrate_import_writes_rows(self) -> None:
        row = self.manifest_row()
        manifest = self.write_manifest([row])
        code, output = self.run_cli(
            debt, "migrate", "import", "--manifest", str(manifest), "--dry-run"
        )
        self.assertEqual(code, 0, output)
        self.assertFalse(self.registry.exists())
        code, output = self.run_cli(debt, "migrate", "import", "--manifest", str(manifest))
        self.assertEqual(code, 0, output)
        text = self.read_registry()
        self.assertIn(debt_id(), text)
        self.assertIn("| open |", text)
        self.assertIn("# Registry: debts\n\nScopes: dash.\n\n| ID |", text)
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 0, output)

    def test_migrate_import_sets_review_for_risk(self) -> None:
        row = self.manifest_row(klass="risk", importance="S3", opened="2026-12-08")
        manifest = self.write_manifest([row])
        code, output = self.run_cli(debt, "migrate", "import", "--manifest", str(manifest))
        self.assertEqual(code, 0, output)
        self.assertIn("2027-03-08", self.read_registry())

    def test_migrate_import_rejects_duplicate_item(self) -> None:
        self.open_debt()
        row = self.manifest_row(new_id=debt_id(2), item="Empty selection")
        manifest = self.write_manifest([row])
        code, output = self.run_cli(debt, "migrate", "import", "--manifest", str(manifest))
        self.assertEqual(code, 1, output)
        self.assertIn("same item", output.lower())

    # --- Migration scan ----------------------------------------------------

    def test_migrate_scan_skips_archived_and_tmp_sources(self) -> None:
        for relative in ("doc/change_requests/.arch/old.md", "doc/specs/tmp/draft.md"):
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("## Debts\n\n- One old row\n", encoding="utf-8")
        code, output = self.run_cli(debt, "--format", "porcelain", "migrate", "scan")
        self.assertEqual(code, 0, output)
        self.assertNotIn(".arch", output)
        self.assertNotIn("tmp/", output)

    def test_migrate_scan_counts_heading_with_a_debt_word(self) -> None:
        specs = self.root / "doc" / "specs"
        specs.mkdir(parents=True)
        (specs / "spec_x.md").write_text(
            "## 14. Documentation debt included\n\nNo rows here.\n", encoding="utf-8"
        )
        code, output = self.run_cli(debt, "--format", "porcelain", "migrate", "scan")
        self.assertEqual(code, 0, output)
        self.assertIn("source=doc/specs/spec_x.md", output)
        self.assertIn("lines=1", output)

    def test_migrate_scan_finds_risk_table(self) -> None:
        specs = self.root / "doc" / "specs"
        specs.mkdir(parents=True)
        (specs / "spec_x.md").write_text(
            "## 13. Риски и снятие\n\n| Риск | Снятие |\n| --- | --- |\n| R1 | M1 |\n"
            "### 13.1. Принятые риски\n\n| Риск | Снятие |\n| --- | --- |\n| R2 | M2 |\n",
            encoding="utf-8",
        )
        code, output = self.run_cli(debt, "--format", "porcelain", "migrate", "scan")
        self.assertEqual(code, 0, output)
        self.assertIn("source=doc/specs/spec_x.md", output)


    # --- Gate gaps ---------------------------------------------------------

    def test_manifest_rejects_ghost_imported_identity(self) -> None:
        self.open_debt()
        row = self.manifest_row(new_id=debt_id(2))
        manifest = self.write_manifest([row])
        code, output = self.run_cli(
            debt, "migrate", "verify", "--manifest", str(manifest), "--post-import"
        )
        self.assertEqual(code, 1, output)
        self.assertIn("not in the registry", output.lower())

    def test_manifest_rejects_ghost_canonical(self) -> None:
        self.open_debt()
        row = self.manifest_row(disposition="merged", new_id="-", canonical=debt_id(9))
        manifest = self.write_manifest([row])
        code, output = self.run_cli(
            debt, "migrate", "verify", "--manifest", str(manifest), "--post-import"
        )
        self.assertEqual(code, 1, output)
        self.assertIn("canonical", output.lower())

    def test_manifest_closed_requires_proof(self) -> None:
        row = self.manifest_row(disposition="closed", status="closed", closed="2026-12-08")
        manifest = self.write_manifest([row])
        code, output = self.run_cli(debt, "migrate", "verify", "--manifest", str(manifest))
        self.assertEqual(code, 1, output)
        self.assertIn("closing proof", output.lower())

    def test_manifest_legacy_columns_warn_only(self) -> None:
        manifest = self.root / "data" / "registries" / "debts-migration-20261208.md"
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(
            "<!-- debt-migration: schema=1 -->\n"
            "# Debt migration manifest: 2026-12-08\n\n"
            "| Repository | Source | Locator | Raw | Disposition | New ID | Canonical | "
            "Reason | Evidence |\n"
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
            f"| repo | `web/x.html` | 1 | raw | imported | {debt_id()} | - | reason | "
            "web/x.html:1 |\n\n"
            "- Sources found: 1\n- Imported: 1\n- Pending: 0\n",
            encoding="utf-8",
        )
        code, output = self.run_cli(debt, "migrate", "verify", "--manifest", str(manifest))
        self.assertEqual(code, 0, output)
        self.assertIn("legacy", output.lower())

    def test_edit_updates_evidence_and_history(self) -> None:
        self.open_debt()
        (self.root / "web" / "y.html").write_text("<html></html>\n", encoding="utf-8")
        code, output = self.run_cli(debt, "edit", debt_id(), "--evidence", "web/y.html:1")
        self.assertEqual(code, 0, output)
        text = self.read_registry()
        self.assertIn("web/y.html:1", text)
        self.assertIn("edited: evidence", text)

    def test_edit_requires_a_field(self) -> None:
        self.open_debt()
        code, _ = self.run_cli(debt, "edit", debt_id())
        self.assertNotEqual(code, 0)

    def test_edit_dry_run_does_not_write(self) -> None:
        self.open_debt()
        (self.root / "web" / "y.html").write_text("<html></html>\n", encoding="utf-8")
        before = self.read_registry()
        code, output = self.run_cli(
            debt, "edit", debt_id(), "--evidence", "web/y.html:1", "--dry-run"
        )
        self.assertEqual(code, 0, output)
        self.assertEqual(before, self.read_registry())

    def test_confirm_moves_suspected_to_open(self) -> None:
        self.run_cli(
            debt,
            "suspect",
            "--class",
            "defect",
            "--area",
            "dash",
            "--item",
            "Unverified finding",
            "--evidence",
            "web/x.html:1",
        )
        code, output = self.run_cli(debt, "confirm", debt_id())
        self.assertEqual(code, 0, output)
        text = self.read_registry()
        self.assertIn("| open |", text)
        self.assertIn("confirmed", text)
        code, _ = self.run_cli(debt, "confirm", debt_id())
        self.assertNotEqual(code, 0)

    def test_migrate_import_closed_writes_proof(self) -> None:
        row = self.manifest_row(
            disposition="closed",
            status="closed",
            closed="2026-12-08",
            proof="test test/x.py",
            importance="S2",
        )
        manifest = self.write_manifest([row])
        code, output = self.run_cli(debt, "migrate", "import", "--manifest", str(manifest))
        self.assertEqual(code, 0, output)
        text = self.read_registry()
        self.assertIn("| closed |", text)
        self.assertIn("closed by test test/x.py", text)

    def test_migrate_import_applies_status_and_owner(self) -> None:
        row = self.manifest_row(
            status="triaged",
            owner="alice",
            acceptance="A test proves it",
            importance="S2",
        )
        manifest = self.write_manifest([row])
        code, output = self.run_cli(debt, "migrate", "import", "--manifest", str(manifest))
        self.assertEqual(code, 0, output)
        text = self.read_registry()
        self.assertIn("| triaged |", text)
        self.assertIn("- Owner: alice", text)

    def test_migrate_import_legacy_alias_resolves(self) -> None:
        row = self.manifest_row(legacy="D-old-20250101-01-01")
        manifest = self.write_manifest([row])
        code, output = self.run_cli(debt, "migrate", "import", "--manifest", str(manifest))
        self.assertEqual(code, 0, output)
        code, output = self.run_cli(debt, "show", "D-old-20250101-01-01")
        self.assertEqual(code, 0, output)
        self.assertIn(debt_id(), output)

    def test_scan_skips_registry_and_manifest(self) -> None:
        self.open_debt()
        manifest = self.write_manifest([self.manifest_row(new_id=debt_id(2))])
        code, output = self.run_cli(debt, "--format", "porcelain", "migrate", "scan")
        self.assertEqual(code, 0, output)
        self.assertNotIn("data/registries/debts.md", output)
        self.assertNotIn(manifest.name, output)

    def test_import_reports_all_conflicts(self) -> None:
        self.open_debt()
        (self.root / "web" / "y.html").write_text("<html></html>\n", encoding="utf-8")
        first = self.manifest_row(new_id=debt_id(2), locator="1")
        second = self.manifest_row(new_id=debt_id(3), locator="2", source="web/y.html")
        manifest = self.write_manifest(
            [first, second], ["- Sources found: 2", "- Imported: 2", "- Pending: 0"]
        )
        code, output = self.run_cli(debt, "migrate", "import", "--manifest", str(manifest))
        self.assertEqual(code, 1, output)
        self.assertIn(debt_id(2), output)
        self.assertIn(debt_id(3), output)

    def test_migrate_verify_pre_import_passes_with_registry(self) -> None:
        self.open_debt()
        row = self.manifest_row(new_id=debt_id(2))
        manifest = self.write_manifest([row])
        code, output = self.run_cli(debt, "migrate", "verify", "--manifest", str(manifest))
        self.assertEqual(code, 0, output)

    def test_manifest_rejects_ghost_suspected_identity(self) -> None:
        self.open_debt()
        row = self.manifest_row(disposition="suspected", new_id=debt_id(2))
        manifest = self.write_manifest([row])
        code, output = self.run_cli(
            debt, "migrate", "verify", "--manifest", str(manifest), "--post-import"
        )
        self.assertEqual(code, 1, output)
        self.assertIn("not in the registry", output.lower())

    def test_manifest_rejects_compact_header_proof(self) -> None:
        manifest = self.root / "data" / "registries" / "debts-migration-20261208.md"
        manifest.parent.mkdir(parents=True, exist_ok=True)
        columns = (
            "Repository|Source|Locator|Raw|Disposition|New ID|Canonical|Reason|Evidence|"
            "Legacy ID|Class|Importance|Area|Item|Opened|Status|Owner|Acceptance|Review|"
            "Closed|Closing proof|Link"
        )
        row = (
            f"{self.root.name}|web/x.html|1|raw|closed|{debt_id()}|-|reason|web/x.html:1|"
            "-|defect|S2|dash|Closed probe|2026-12-08|closed|-|-|-|2026-12-08|-|-"
        )
        manifest.write_text(
            "<!-- debt-migration: schema=1 -->\n# Debt migration manifest: 2026-12-08\n\n"
            f"|{columns}|\n|{'|'.join('---' for _ in range(22))}|\n|{row}|\n\n"
            "- Sources found: 1\n- Closed: 1\n- Pending: 0\n",
            encoding="utf-8",
        )
        code, output = self.run_cli(debt, "migrate", "verify", "--manifest", str(manifest))
        self.assertEqual(code, 1, output)
        self.assertIn("closing proof", output.lower())

    def test_registry_parse_error_is_reported(self) -> None:
        self.registry.parent.mkdir(parents=True)
        self.registry.write_text("not a registry\n", encoding="utf-8")
        row = self.manifest_row()
        manifest = self.write_manifest([row])
        code, output = self.run_cli(
            debt, "migrate", "verify", "--manifest", str(manifest), "--post-import"
        )
        self.assertEqual(code, 1, output)
        self.assertIn("cannot parse", output.lower())

    def test_import_rejects_in_work_without_acceptance(self) -> None:
        row = self.manifest_row(
            status="in-work", owner="alice", link="spec/x.md", importance="S2"
        )
        manifest = self.write_manifest([row])
        code, output = self.run_cli(debt, "migrate", "import", "--manifest", str(manifest))
        self.assertEqual(code, 1, output)
        self.assertIn("acceptance", output.lower())

    def test_manifest_rejects_duplicate_status(self) -> None:
        row = self.manifest_row(status="duplicate", canonical=debt_id())
        manifest = self.write_manifest([row])
        code, output = self.run_cli(debt, "migrate", "verify", "--manifest", str(manifest))
        self.assertEqual(code, 1, output)
        self.assertIn("not importable", output.lower())

    def test_manifest_rejects_blocked_without_reason(self) -> None:
        row = self.manifest_row(
            status="blocked", owner="alice", review="2027-01-01", reason="-"
        )
        manifest = self.write_manifest([row])
        code, output = self.run_cli(debt, "migrate", "verify", "--manifest", str(manifest))
        self.assertEqual(code, 1, output)
        self.assertIn("reason", output.lower())

    def test_alias_duplicate_across_manifests_is_reported(self) -> None:
        first = self.manifest_row(legacy="D-old-20250101-01-01")
        manifest = self.write_manifest([first])
        code, output = self.run_cli(debt, "migrate", "import", "--manifest", str(manifest))
        self.assertEqual(code, 0, output)
        second = self.manifest_row(
            new_id=debt_id(2), locator="2", legacy="D-old-20250101-01-01"
        )
        manifest = self.write_manifest([second])
        code, output = self.run_cli(
            debt, "migrate", "verify", "--manifest", str(manifest), "--post-import"
        )
        self.assertEqual(code, 1, output)
        self.assertIn("already stored", output.lower())

    def test_manifest_field_drift_after_import_is_allowed(self) -> None:
        self.open_debt()
        row = self.manifest_row(item="Different item", status="open")
        manifest = self.write_manifest([row])
        code, output = self.run_cli(
            debt, "migrate", "verify", "--manifest", str(manifest), "--post-import"
        )
        self.assertEqual(code, 0, output)

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_manifest_plain_locator_falls_back_to_migration_tag(self) -> None:
        subprocess.run(["git", "-C", str(self.root), "init", "-q"], check=True)
        subprocess.run(
            ["git", "-C", str(self.root), "config", "user.email", "test@example.com"], check=True
        )
        subprocess.run(
            ["git", "-C", str(self.root), "config", "user.name", "test"], check=True
        )
        (self.root / "old.md").write_text("one\ntwo\nthree\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.root), "add", "old.md"], check=True)
        subprocess.run(["git", "-C", str(self.root), "commit", "-qm", "init"], check=True)
        subprocess.run(["git", "-C", str(self.root), "tag", "pre-debts-migration"], check=True)
        (self.root / "old.md").write_text("short\n", encoding="utf-8")
        row = self.manifest_row(
            repository=self.root.name, source="old.md", locator="3", evidence="-"
        )
        manifest = self.write_manifest([row])
        code, output = self.run_cli(debt, "migrate", "verify", "--manifest", str(manifest))
        self.assertEqual(code, 0, output)
        bad = self.manifest_row(
            repository=self.root.name, source="old.md", locator="9", evidence="-"
        )
        manifest = self.write_manifest([bad])
        code, output = self.run_cli(debt, "migrate", "verify", "--manifest", str(manifest))
        self.assertEqual(code, 1, output)
        self.assertIn("exceeds", output.lower())

    def test_manifest_not_a_debt_legacy_alias_can_owner_a_registry_row(self) -> None:
        code, output = self.run_cli(
            debt,
            "open",
            "--class",
            "defect",
            "--importance",
            "S2",
            "--area",
            "dash",
            "--item",
            "Empty selection",
            "--evidence",
            "web/x.html:1",
            "--legacy-id",
            "D-old-20250101-01-01",
        )
        self.assertEqual(code, 0, output)
        row = self.manifest_row(
            disposition="not-a-debt",
            new_id="-",
            legacy="D-old-20250101-01-01",
            evidence="-",
            klass="-",
            importance="-",
            area="-",
            item="-",
            opened="-",
        )
        manifest = self.write_manifest([row])
        code, output = self.run_cli(
            debt, "migrate", "verify", "--manifest", str(manifest), "--post-import"
        )
        self.assertEqual(code, 0, output)

    def test_imported_closed_history_uses_closed_date(self) -> None:
        row = self.manifest_row(
            disposition="closed",
            status="closed",
            opened="2025-01-15",
            closed="2026-12-08",
            proof="test test/x.py",
            importance="S2",
        )
        manifest = self.write_manifest([row])
        code, output = self.run_cli(debt, "migrate", "import", "--manifest", str(manifest))
        self.assertEqual(code, 0, output)
        text = self.read_registry()
        self.assertIn("2026-12-08 - closed by test test/x.py", text)
        self.assertNotIn("2025-01-15 - closed by", text)

    def test_edit_rejects_lifecycle_flags(self) -> None:
        self.open_debt()
        with self.assertRaises(SystemExit):
            self.run_cli(debt, "edit", debt_id(), "--status", "closed")

    def test_old_legacy_label_resolves(self) -> None:
        row = self.manifest_row(legacy="D-old-20250101-01-01")
        manifest = self.write_manifest([row])
        code, output = self.run_cli(debt, "migrate", "import", "--manifest", str(manifest))
        self.assertEqual(code, 0, output)
        text = self.read_registry().replace(
            "- Legacy-ID: D-old-20250101-01-01",
            "- Legacy ID: D-old-20250101-01-01",
        )
        self.registry.write_text(text, encoding="utf-8")
        code, output = self.run_cli(debt, "show", "D-old-20250101-01-01")
        self.assertEqual(code, 0, output)

    def test_manifest_rejects_ghost_closed_identity(self) -> None:
        self.open_debt()
        row = self.manifest_row(
            disposition="closed",
            new_id=debt_id(2),
            status="closed",
            closed="2026-12-08",
            proof="test test/x.py",
            importance="S2",
        )
        manifest = self.write_manifest([row])
        code, output = self.run_cli(
            debt, "migrate", "verify", "--manifest", str(manifest), "--post-import"
        )
        self.assertEqual(code, 1, output)
        self.assertIn("not in the registry", output.lower())

    # --- Closing proofs resolve (canon 03.03, 04.03, 07.02) ------------------

    def closed_row(self, proof: str) -> str:
        """A closed manifest row of this repository, verifiable by the checker."""
        return self.manifest_row(
            disposition="closed",
            status="closed",
            closed="2026-12-08",
            proof=proof,
            importance="S2",
            repository=self.root.name,
        )

    def verify_manifest(self, row: str) -> tuple[int, str]:
        manifest = self.write_manifest([row])
        return self.run_cli(debt, "migrate", "verify", "--manifest", str(manifest))

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_manifest_closed_commit_proof_must_resolve(self) -> None:
        self.init_git()
        subprocess.run(["git", "-C", str(self.root), "add", "web/x.html"], check=True)
        subprocess.run(["git", "-C", str(self.root), "commit", "-qm", "init"], check=True)
        subprocess.run(
            ["git", "-C", str(self.root), "tag", "-a", "pinned", "-m", "pinned"], check=True
        )
        refused = {
            "an unknown hash": "1234567",
            "a blob": self.git_output("rev-parse", "HEAD:web/x.html"),
            "a tree": self.git_output("rev-parse", "HEAD^{tree}"),
        }
        for label, value in refused.items():
            with self.subTest(label):
                code, output = self.verify_manifest(self.closed_row(f"commit {value}"))
                self.assertEqual(code, 1, output)
                self.assertIn(f"commit {value} is not a commit of this repository", output)
        accepted = {
            "the head commit": self.git_output("rev-parse", "--short=7", "HEAD"),
            # An annotated tag hash peels to its commit.
            "an annotated tag": self.git_output("rev-parse", "pinned"),
        }
        for label, value in accepted.items():
            with self.subTest(label):
                code, output = self.verify_manifest(self.closed_row(f"commit {value}"))
                self.assertEqual(code, 0, output)

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_manifest_closed_path_proof_must_exist(self) -> None:
        self.init_git()
        reports = self.root / "data" / "reports"
        reports.mkdir(parents=True)
        (reports / "x.pdf").write_bytes(b"%PDF-1.4\n")
        for proof, message in (
            (
                "test test/missing.py",
                "path test/missing.py does not exist in the tree or at the "
                "pre-debts-migration tag",
            ),
            (
                "measurement data/reports/x.pdf",
                "path data/reports/x.pdf is in a forbidden zone or not repository-relative",
            ),
        ):
            with self.subTest(proof=proof):
                code, output = self.verify_manifest(self.closed_row(proof))
                self.assertEqual(code, 1, output)
                self.assertIn(message, output)

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_manifest_closed_path_proof_falls_back_to_the_migration_tag(self) -> None:
        self.init_git()
        (self.root / "test" / "old.py").write_text("pass\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.root), "add", "web/x.html", "test"], check=True)
        subprocess.run(["git", "-C", str(self.root), "commit", "-qm", "init"], check=True)
        subprocess.run(["git", "-C", str(self.root), "tag", "pre-debts-migration"], check=True)
        # The manifest is a read-only import snapshot: a test renamed later still proves.
        (self.root / "test" / "old.py").unlink()
        code, output = self.verify_manifest(self.closed_row("test test/old.py"))
        self.assertEqual(code, 0, output)

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_registry_history_proof_that_does_not_resolve_warns(self) -> None:
        self.init_git()
        subprocess.run(["git", "-C", str(self.root), "add", "web/x.html"], check=True)
        subprocess.run(["git", "-C", str(self.root), "commit", "-qm", "init"], check=True)
        head = self.git_output("rev-parse", "--short=7", "HEAD")
        self.open_debt("Unknown commit")
        self.run_cli(debt, "close", debt_id(1), "--commit", "1234567")
        self.open_debt("Missing test")
        self.run_cli(debt, "close", debt_id(2), "--test", "test/missing.py")
        self.open_debt("Resolved commit")
        self.run_cli(debt, "close", debt_id(3), "--commit", head)
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 0, output)
        self.assertIn(
            f"closing proof of {debt_id(1)}: commit 1234567 is not a commit of this "
            "repository",
            output,
        )
        self.assertIn(f"closing proof of {debt_id(2)}: path test/missing.py does not exist", output)
        self.assertNotIn(head, output)

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_registry_history_free_text_proof_is_not_judged(self) -> None:
        self.init_git()
        subprocess.run(["git", "-C", str(self.root), "add", "web/x.html"], check=True)
        subprocess.run(["git", "-C", str(self.root), "commit", "-qm", "init"], check=True)
        self.open_debt("Free text")
        self.run_cli(debt, "close", debt_id(), "--test", "uvx ruff check: 0 findings")
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 0, output)
        self.assertNotIn("warning", output)

    def test_manifest_rejects_accepted_without_reason(self) -> None:
        row = self.manifest_row(status="accepted", review="2027-01-01", reason="-")
        manifest = self.write_manifest([row])
        code, output = self.run_cli(debt, "migrate", "verify", "--manifest", str(manifest))
        self.assertEqual(code, 1, output)
        self.assertIn("reason", output.lower())

    def test_manifest_rejects_rejected_without_reason(self) -> None:
        row = self.manifest_row(status="rejected", closed="2026-12-08", reason="-")
        manifest = self.write_manifest([row])
        code, output = self.run_cli(debt, "migrate", "verify", "--manifest", str(manifest))
        self.assertEqual(code, 1, output)
        self.assertIn("reason", output.lower())

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_edit_rejects_untracked_evidence(self) -> None:
        subprocess.run(["git", "-C", str(self.root), "init", "-q"], check=True)
        subprocess.run(
            ["git", "-C", str(self.root), "config", "user.email", "t@example.com"], check=True
        )
        subprocess.run(
            ["git", "-C", str(self.root), "config", "user.name", "test"], check=True
        )
        subprocess.run(["git", "-C", str(self.root), "add", "web/x.html"], check=True)
        subprocess.run(["git", "-C", str(self.root), "commit", "-qm", "init"], check=True)
        self.open_debt()
        (self.root / "web" / "y.html").write_text("<html></html>\n", encoding="utf-8")
        code, output = self.run_cli(debt, "edit", debt_id(), "--evidence", "web/y.html:1")
        self.assertEqual(code, 1, output)
        self.assertIn("not tracked", output.lower())

    # --- Evidence zones (canon 03.03, 08.05) ---------------------------------

    def test_checker_rejects_evidence_in_a_forbidden_zone(self) -> None:
        self.open_debt()
        zones = ("tmp", ".arch", "data/reports", "data/cache", ".trash")
        for zone in zones:
            path = self.root / zone / "x.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("proof\n", encoding="utf-8")
        original = self.read_registry()
        for zone in zones:
            with self.subTest(zone=zone):
                self.registry.write_text(
                    original.replace("web/x.html:1", f"{zone}/x.md:1", 1), encoding="utf-8"
                )
                code, output = self.run_cli(debt_check, "--format", "agent")
                self.assertEqual(code, 1, output)
                self.assertIn(f"evidence path is in a forbidden zone: {zone}/x.md", output)

    def test_open_and_edit_refuse_a_forbidden_zone_evidence(self) -> None:
        (self.root / "tmp").mkdir()
        (self.root / "tmp" / "x.md").write_text("proof\n", encoding="utf-8")
        for command in ("open", "suspect"):
            with self.subTest(command=command):
                code, output = self.run_cli(
                    debt,
                    command,
                    "--class",
                    "defect",
                    "--area",
                    "dash",
                    "--item",
                    "Forbidden zone",
                    "--evidence",
                    "tmp/x.md:1",
                )
                self.assertEqual(code, 1, output)
                self.assertIn("error: evidence path is in a forbidden zone: tmp/x.md", output)
                self.assertFalse(self.registry.exists())
        self.open_debt()
        code, output = self.run_cli(debt, "edit", debt_id(), "--evidence", "tmp/x.md:1")
        self.assertEqual(code, 1, output)
        self.assertIn("error: evidence path is in a forbidden zone: tmp/x.md", output)
        self.assertIn("web/x.html:1", self.read_registry())

    def test_checker_rejects_an_absolute_evidence_path(self) -> None:
        self.open_debt()
        absolute = f"{self.root / 'web' / 'x.html'}:1"
        self.registry.write_text(
            self.read_registry().replace("web/x.html:1", absolute, 1), encoding="utf-8"
        )
        code, output = self.run_cli(debt_check, "--format", "agent")
        self.assertEqual(code, 1, output)
        self.assertIn("evidence path is not repository-relative:", output)

    def test_import_in_work_records_link(self) -> None:
        row = self.manifest_row(
            status="in-work",
            owner="alice",
            acceptance="A test proves it",
            link="spec/x.md",
            importance="S2",
        )
        manifest = self.write_manifest([row])
        code, output = self.run_cli(debt, "migrate", "import", "--manifest", str(manifest))
        self.assertEqual(code, 0, output)
        self.assertIn("in-work: spec/x.md", self.read_registry())

    def test_legacy_alias_resolves_for_triage(self) -> None:
        row = self.manifest_row(legacy="D-old-20250101-01-01")
        manifest = self.write_manifest([row])
        code, output = self.run_cli(debt, "migrate", "import", "--manifest", str(manifest))
        self.assertEqual(code, 0, output)
        code, output = self.run_cli(
            debt,
            "triage",
            "D-old-20250101-01-01",
            "--owner",
            "alice",
            "--acceptance",
            "A test proves it",
            "--importance",
            "S2",
        )
        self.assertEqual(code, 0, output)
        self.assertIn("| triaged |", self.read_registry())

    # --- Aggregate disposition (canon 08.03, 06.04) --------------------------

    def test_manifest_accepts_aggregate_disposition(self) -> None:
        row = self.manifest_row(
            disposition="aggregate",
            klass="risk",
            importance="S3",
            status="accepted",
            review="2027-03-08",
            link="SECURITY.md",
        )
        summary = [
            "- Sources found: 1",
            "- Imported: 0",
            "- Aggregate: 1",
            "- Pending: 0",
        ]
        manifest = self.write_manifest([row], summary)
        code, output = self.run_cli(debt, "migrate", "verify", "--manifest", str(manifest))
        self.assertEqual(code, 0, output)
        self.assertNotIn("invalid disposition", output.lower())

    def test_manifest_accepted_requires_importance(self) -> None:
        row = self.manifest_row(
            disposition="imported",
            klass="risk",
            status="accepted",
            review="2027-03-08",
        )
        manifest = self.write_manifest([row])
        code, output = self.run_cli(debt, "migrate", "verify", "--manifest", str(manifest))
        self.assertEqual(code, 1, output)
        self.assertIn("s1, s2 or s3", output.lower())

    def test_manifest_aggregate_summary_mismatch_is_reported(self) -> None:
        row = self.manifest_row(
            disposition="aggregate",
            klass="risk",
            importance="S3",
            status="accepted",
            review="2027-03-08",
            link="SECURITY.md",
        )
        summary = ["- Sources found: 1", "- Aggregate: 0", "- Pending: 0"]
        manifest = self.write_manifest([row], summary)
        code, output = self.run_cli(debt, "migrate", "verify", "--manifest", str(manifest))
        self.assertEqual(code, 1, output)
        self.assertIn("aggregate summary", output.lower())

    def test_manifest_aggregate_requires_risk_class_and_link(self) -> None:
        wrong_class = self.write_manifest(
            [self.manifest_row(disposition="aggregate", klass="defect")]
        )
        code, output = self.run_cli(debt, "migrate", "verify", "--manifest", str(wrong_class))
        self.assertEqual(code, 1, output)
        self.assertIn("class risk", output.lower())
        no_link = self.write_manifest(
            [self.manifest_row(disposition="aggregate", klass="risk", link="-")]
        )
        code, output = self.run_cli(debt, "migrate", "verify", "--manifest", str(no_link))
        self.assertEqual(code, 1, output)
        self.assertIn("requires a link", output.lower())

    def test_manifest_aggregate_accepts_closed_status(self) -> None:
        row = self.manifest_row(
            disposition="aggregate",
            klass="risk",
            importance="S3",
            status="closed",
            closed="2026-12-08",
            proof="test test/x.py",
            link="SECURITY.md",
        )
        manifest = self.write_manifest([row])
        code, output = self.run_cli(debt, "migrate", "verify", "--manifest", str(manifest))
        self.assertEqual(code, 0, output)
        code, output = self.run_cli(debt, "migrate", "import", "--manifest", str(manifest))
        self.assertEqual(code, 0, output)
        self.assertIn("| closed |", self.read_registry())

    def test_manifest_importing_row_requires_new_identity(self) -> None:
        for disposition in ("imported", "suspected", "closed", "aggregate"):
            row = self.manifest_row(disposition=disposition, new_id="-", klass="risk")
            manifest = self.write_manifest([row])
            code, output = self.run_cli(debt, "migrate", "verify", "--manifest", str(manifest))
            self.assertEqual(code, 1, f"{disposition}: {output}")
            self.assertIn("requires a new identity", output.lower())

    def test_migrate_import_aggregate_writes_risk_row(self) -> None:
        (self.root / "SECURITY.md").write_text("# Security\n", encoding="utf-8")
        row = self.manifest_row(
            disposition="aggregate",
            klass="risk",
            importance="S3",
            source="SECURITY.md",
            evidence="SECURITY.md:1",
            status="accepted",
            review="2027-03-08",
            link="SECURITY.md",
        )
        manifest = self.write_manifest([row])
        code, output = self.run_cli(
            debt, "migrate", "import", "--manifest", str(manifest), "--dry-run"
        )
        self.assertEqual(code, 0, output)
        code, output = self.run_cli(debt, "migrate", "import", "--manifest", str(manifest))
        self.assertEqual(code, 0, output)
        text = self.read_registry()
        self.assertIn(debt_id(), text)
        self.assertIn("| risk |", text)
        self.assertIn("| accepted |", text)

    def test_manifest_post_import_requires_aggregate_identity(self) -> None:
        self.open_debt()
        row = self.manifest_row(
            disposition="aggregate",
            klass="risk",
            importance="S3",
            new_id=debt_id(2),
            status="accepted",
            review="2027-03-08",
            link="SECURITY.md",
        )
        manifest = self.write_manifest([row])
        code, output = self.run_cli(
            debt, "migrate", "verify", "--manifest", str(manifest), "--post-import"
        )
        self.assertEqual(code, 1, output)
        self.assertIn("not in the registry", output.lower())

    # --- Duplicate gate (canon 08.05) ---------------------------------------

    def write_spec(self, body: str) -> None:
        specs = self.root / "doc" / "specs"
        specs.mkdir(parents=True, exist_ok=True)
        (specs / "spec_x.md").write_text(body, encoding="utf-8")

    def gate_findings(self) -> list[str]:
        return [str(finding) for finding in debt.debt_lib.check_duplicate_sources(self.root)]

    def test_duplicate_gate_rejects_unmarked_debt_section(self) -> None:
        self.write_spec("## Debts\n\n- One table row\n")
        self.assertEqual(len(self.gate_findings()), 1)

    def test_duplicate_gate_accepts_historical_marker(self) -> None:
        self.write_spec("## Debts\n\n<!-- debts: historical -->\n\n- One table row\n")
        self.assertEqual(self.gate_findings(), [])

    def test_duplicate_gate_accepts_pointer_with_identity(self) -> None:
        self.write_spec(f"## Debts\n\n<!-- debts: pointer -->\n\n- {debt_id()} - open\n")
        self.assertEqual(self.gate_findings(), [])

    def test_duplicate_gate_rejects_bare_pointer(self) -> None:
        self.write_spec("## Debts\n\n<!-- debts: pointer -->\n\nThe registry holds the debts\n")
        findings = self.gate_findings()
        self.assertEqual(len(findings), 1)
        self.assertIn("identity", findings[0].lower())

    def test_duplicate_gate_accepts_pointer_with_identity_before_marker(self) -> None:
        self.write_spec(f"## Debts\n\n- {debt_id()} - open\n\n<!-- debts: pointer -->\n")
        self.assertEqual(self.gate_findings(), [])

    def test_duplicate_gate_ignores_marker_quoted_in_a_fence(self) -> None:
        self.write_spec(
            "## Debts\n\n- One table row\n\n"
            "```markdown\n<!-- debts: pointer -->\n```\n"
        )
        findings = self.gate_findings()
        self.assertEqual(len(findings), 1)
        self.assertIn("second editable debt source", findings[0].lower())

    def test_duplicate_gate_ignores_prose_heading_that_starts_with_debt(self) -> None:
        self.write_spec("### Debt re-review result\n\n- Three rows were re-reviewed\n")
        self.assertEqual(self.gate_findings(), [])

    def test_duplicate_gate_ignores_closing_step_heading(self) -> None:
        self.write_spec("## Step 8. Debt closure\n\n- Step text\n")
        self.assertEqual(self.gate_findings(), [])

    def test_duplicate_gate_accepts_identifiers_only_ledger(self) -> None:
        ledger = self.root / "data" / "memory" / "ledger-20261208.md"
        ledger.parent.mkdir(parents=True, exist_ok=True)
        ledger.write_text(f"## Debts\n\n- {debt_id()} - open - next action\n", encoding="utf-8")
        self.assertEqual(self.gate_findings(), [])
        self.write_spec(f"## Debts\n\n- {debt_id()} - open - next action\n")
        self.assertEqual(len(self.gate_findings()), 1)
        self.write_spec("## Debts\n\nNone.\n")
        self.assertEqual(self.gate_findings(), [])

    def test_duplicate_gate_skips_archived_and_tmp_paths(self) -> None:
        for relative in ("doc/specs/.arch/old.md", "doc/specs/tmp/draft.md"):
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("## Debts\n\n- One table row\n", encoding="utf-8")
        self.write_spec("# Clean specification\n")
        self.assertEqual(self.gate_findings(), [])

    def test_duplicate_gate_requires_identity_inside_the_marked_section(self) -> None:
        self.write_spec(
            f"# Spec\n\n## Notes\n\n- {debt_id()} - open\n\n"
            "## Debts\n\n<!-- debts: pointer -->\n"
        )
        self.assertEqual(len(self.gate_findings()), 1)

    def test_duplicate_gate_ignores_identity_inside_another_comment(self) -> None:
        self.write_spec(f"## Debts\n\n<!-- debts: pointer -->\n\n<!-- {debt_id()} -->\n")
        self.assertEqual(len(self.gate_findings()), 1)

    def test_duplicate_gate_ignores_marker_two_fences_deep(self) -> None:
        self.write_spec(
            "## Debts\n\n- One table row\n\n"
            "````markdown\n```\n<!-- debts: pointer -->\n```\n````\n"
        )
        self.assertEqual(len(self.gate_findings()), 1)

    def test_duplicate_gate_accepts_closed_form_and_count_lines_in_a_ledger(self) -> None:
        ledger = self.root / "data" / "memory" / "ledger-20261208.md"
        ledger.parent.mkdir(parents=True, exist_ok=True)
        ledger.write_text(
            f"## Debts\n\nDebt list: 2 debts, 1 active, 1 open, 0 triaged\n\n"
            f"- {debt_id()} - open - next action\n- {debt_id(2)} - closed\n",
            encoding="utf-8",
        )
        self.assertEqual(self.gate_findings(), [])

    def test_duplicate_gate_keeps_memory_files_strict(self) -> None:
        memory = self.root / "data" / "memory" / "memory.md"
        memory.parent.mkdir(parents=True, exist_ok=True)
        memory.write_text(f"## Debts\n\n- {debt_id()} - open - next action\n", encoding="utf-8")
        self.assertEqual(len(self.gate_findings()), 1)

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_staged_duplicate_gate_skips_excluded_paths(self) -> None:
        subprocess.run(["git", "-C", str(self.root), "init", "-q"], check=True)
        subprocess.run(
            ["git", "-C", str(self.root), "config", "user.email", "test@example.com"], check=True
        )
        subprocess.run(
            ["git", "-C", str(self.root), "config", "user.name", "test"], check=True
        )
        self.registry.parent.mkdir(parents=True, exist_ok=True)
        self.registry.write_text(
            "<!-- debt-registry: schema=1 -->\n"
            "# Registry: debts\n\n"
            "| ID | Class | Importance | Status | Area | Item | Evidence | Opened | "
            "Review | Closed |\n"
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |\n",
            encoding="utf-8",
        )
        for relative in ("doc/specs/.arch/old.md", "doc/specs/tmp/draft.md", "data/reports/r.md"):
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("## Debts\n\n- One table row\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.root), "add", "-A"], check=True)
        code, output = self.run_cli(debt_check, "--staged", "--format", "agent")
        self.assertEqual(code, 0, output)

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_staged_duplicate_gate_runs_only_with_a_registry(self) -> None:
        subprocess.run(["git", "-C", str(self.root), "init", "-q"], check=True)
        subprocess.run(
            ["git", "-C", str(self.root), "config", "user.email", "test@example.com"], check=True
        )
        subprocess.run(
            ["git", "-C", str(self.root), "config", "user.name", "test"], check=True
        )
        self.write_spec("## Debts\n\n- One table row\n")
        subprocess.run(["git", "-C", str(self.root), "add", "-A"], check=True)
        code, output = self.run_cli(debt_check, "--staged", "--format", "agent")
        self.assertEqual(code, 0, output)
        self.registry.parent.mkdir(parents=True, exist_ok=True)
        self.registry.write_text(
            "<!-- debt-registry: schema=1 -->\n"
            "# Registry: debts\n\n"
            "| ID | Class | Importance | Status | Area | Item | Evidence | Opened | "
            "Review | Closed |\n"
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |\n",
            encoding="utf-8",
        )
        code, output = self.run_cli(debt_check, "--staged", "--format", "agent")
        self.assertEqual(code, 1, output)
        self.assertIn("second editable debt source", output.lower())



    def test_open_stores_the_legacy_identity(self) -> None:
        code, output = self.run_cli(
            debt,
            "open",
            "--class",
            "debt",
            "--importance",
            "S3",
            "--area",
            "dash",
            "--item",
            "Router side of a migrated debt",
            "--evidence",
            "web/x.html:1",
            "--legacy-id",
            "D-lphm09-20260101-01-01",
        )
        self.assertEqual(code, 0, output)
        text = self.read_registry()
        self.assertIn("Legacy-ID: D-lphm09-20260101-01-01", text)

    def test_open_rejects_a_malformed_legacy_identity(self) -> None:
        code, output = self.run_cli(
            debt,
            "open",
            "--class",
            "debt",
            "--importance",
            "S3",
            "--area",
            "dash",
            "--item",
            "Malformed alias",
            "--evidence",
            "web/x.html:1",
            "--legacy-id",
            "bogus",
        )
        self.assertEqual(code, 2, output)

    def test_edit_sets_and_clears_the_legacy_identity(self) -> None:
        self.open_debt()
        code, output = self.run_cli(
            debt, "edit", debt_id(), "--legacy-id", "D-lphm09-20260101-01-01"
        )
        self.assertEqual(code, 0, output)
        self.assertIn("Legacy-ID: D-lphm09-20260101-01-01", self.read_registry())
        code, output = self.run_cli(debt, "edit", debt_id(), "--legacy-id", "-")
        self.assertEqual(code, 0, output)
        self.assertNotIn("Legacy-ID: D-lphm09-20260101-01-01", self.read_registry())

    def test_edit_rejects_a_malformed_legacy_identity(self) -> None:
        self.open_debt()
        code, output = self.run_cli(
            debt, "edit", debt_id(), "--legacy-id", "not-an-identity"
        )
        self.assertEqual(code, 2, output)

    def test_close_requires_importance(self) -> None:
        code, output = self.run_cli(
            debt,
            "open",
            "--class",
            "debt",
            "--area",
            "dash",
            "--item",
            "No importance yet",
            "--evidence",
            "web/x.html:1",
        )
        self.assertEqual(code, 0, output)
        code, output = self.run_cli(debt, "close", debt_id(), "--test", "proven")
        self.assertEqual(code, 1, output)
        self.assertIn("close requires importance", output)

    def test_accept_requires_importance(self) -> None:
        code, output = self.run_cli(
            debt,
            "open",
            "--class",
            "debt",
            "--area",
            "dash",
            "--item",
            "Accept without importance",
            "--evidence",
            "web/x.html:1",
        )
        self.assertEqual(code, 0, output)
        code, output = self.run_cli(
            debt,
            "accept",
            debt_id(),
            "--reason",
            "accepted by the change",
            "--review",
            "2099-01-01",
        )
        self.assertEqual(code, 1, output)
        self.assertIn("accept requires importance", output)


if __name__ == "__main__":
    unittest.main()


class StagedTextEncodingTest(unittest.TestCase):
    """The staged reader must not decode git output with the locale.

    Found on 2026-12-14 on a cp1251 host: a staged UTF-8 file with Cyrillic
    raised UnicodeDecodeError inside `git show` and the gate still printed a
    clean result, so the TODO pass over every Cyrillic file was skipped.
    """

    def test_a_cyrillic_staged_file_is_read_as_utf8(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            target = root / "note.md"
            target.write_text("Запись реестра\n", encoding="utf-8")
            subprocess.run(["git", "add", "note.md"], cwd=root, check=True)
            body = debt_check.staged_text(root, "note.md")
            self.assertIsNotNone(body)
            self.assertIn("Запись реестра", body)

    def test_a_missing_staged_path_returns_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            self.assertIsNone(debt_check.staged_text(root, "absent.md"))


class RegistryLockTests(RegistryTestCase):
    """Two writers at the same time used to read one registry, to allocate one
    identity twice and to overwrite the row of each other.

    Every writing command now runs under an exclusive lock; the lock file
    lives under the git directory of the repository (`.git/locks/glob-debts.lock`).
    """

    WRITERS = 24

    def open_argv(self, item: str) -> list[str]:
        return [
            "--root", str(self.root), "open", "--class", "defect", "--importance", "S2",
            "--area", "dash", "--item", item, "--evidence", "web/x.html:1",
        ]

    def registry_ids(self) -> list[str]:
        return re.findall(r"^\| (D-dash-\d{8}-\d{2}) \|", self.read_registry(), re.MULTILINE)

    def test_the_registry_lock_is_exclusive_and_released(self) -> None:
        lock = debt_lib.registry_lock_path(self.root)
        with debt_lib.registry_lock(self.root):
            probe = lock.open("a+")
            try:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(probe.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                probe.close()
        probe = lock.open("a+")
        try:
            fcntl.flock(probe.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(probe.fileno(), fcntl.LOCK_UN)
        finally:
            probe.close()

    def test_a_repository_root_keeps_its_lock_under_the_git_directory(self) -> None:
        """A lock file next to the registry needs an ignore rule in every
        clone, and a commit that stages every untracked file commits it."""
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        # Inside a repository the evidence of a debt must be a tracked file.
        subprocess.run(["git", "add", "web/x.html"], cwd=self.root, check=True)
        self.assertEqual(debt_lib.registry_lock_path(self.root),
                         self.root / ".git" / "locks" / "glob-debts.lock")
        self.run_cli(debt, "open", "--class", "defect", "--importance", "S2",
                     "--area", "dash", "--item", "locked row", "--evidence", "web/x.html:1")
        self.assertTrue((self.root / ".git" / "locks" / "glob-debts.lock").is_file())
        self.assertEqual([path.name for path in self.registry.parent.iterdir()], ["debts.md"])

    def test_a_linked_worktree_keeps_its_lock_under_its_git_directory(self) -> None:
        git_dir = self.root / "main" / ".git" / "worktrees" / "wt"
        git_dir.mkdir(parents=True)
        (self.root / ".git").write_text(f"gitdir: {git_dir}\n", encoding="utf-8")
        self.assertEqual(debt_lib.registry_lock_path(self.root),
                         git_dir / "locks" / "glob-debts.lock")

    def test_a_root_without_git_keeps_its_lock_next_to_the_registry(self) -> None:
        self.assertEqual(debt_lib.registry_lock_path(self.root),
                         self.registry.with_name("debts.md.lock"))

    def test_a_second_writer_waits_for_the_first_and_keeps_both_rows(self) -> None:
        held = threading.Event()
        go = threading.Event()
        second_done = threading.Event()
        failures: list[str] = []
        acquisitions: list[Path] = []
        real_lock = debt_lib.registry_lock

        @contextlib.contextmanager
        def pausing_lock(root):
            with real_lock(root):
                if not acquisitions:
                    acquisitions.append(root)
                    held.set()
                    if not go.wait(10):
                        failures.append("the first writer was never released")
                yield

        def writer(item: str, done: threading.Event | None = None) -> None:
            try:
                if debt.main(self.open_argv(item)) != 0:
                    failures.append(f"writer {item} failed")
            except Exception as error:  # noqa: BLE001  # reported through `failures`
                failures.append(repr(error))
            finally:
                if done is not None:
                    done.set()

        # One redirect for every thread: nested redirects of the helper would
        # restore a stale stream and swallow the output of the later tests.
        with mock.patch.object(debt_lib, "registry_lock", pausing_lock), \
                contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            first = threading.Thread(target=writer, args=("first item",))
            first.start()
            self.assertTrue(held.wait(10), "the first writer never took the lock")
            second = threading.Thread(target=writer, args=("second item", second_done))
            second.start()
            self.assertFalse(second_done.wait(1.0),
                             "the second writer finished while the first held the lock")
            go.set()
            first.join(30)
            second.join(30)
        self.assertEqual(failures, [])
        self.assertFalse(first.is_alive() or second.is_alive())
        ids = self.registry_ids()
        self.assertEqual(len(ids), 2)
        self.assertEqual(len(set(ids)), 2)

    def test_concurrent_command_lines_keep_every_row(self) -> None:
        """Real command lines started together through one start barrier."""
        barrier = self.root / "go"
        waiter = (
            "import os, sys, time\n"
            "while not os.path.exists(sys.argv[1]):\n"
            "    time.sleep(0.001)\n"
            "os.execv(sys.executable, sys.argv[2:])\n"
        )
        processes = []
        for index in range(self.WRITERS):
            processes.append(subprocess.Popen(
                [sys.executable, "-c", waiter, str(barrier), sys.executable,
                 str(SCRIPTS / "debt.py"), *self.open_argv(f"item {index}")],
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE))
        time.sleep(0.3)
        barrier.touch()
        for process in processes:
            code = process.wait(timeout=120)
            self.assertEqual(code, 0, process.stderr.read().decode("utf-8", "replace"))
        ids = self.registry_ids()
        self.assertEqual(len(ids), self.WRITERS)
        self.assertEqual(len(set(ids)), self.WRITERS)


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class StagedDeletionTests(unittest.TestCase):
    """The staged checker sees deletions and type changes instead of skipping them."""

    REGISTRY = "data/registries/debts.md"
    MANIFEST = "data/registries/debts-migration-20261208.md"
    MEMORY = "data/memory/memory.md"
    LEDGER = "data/memory/ledger-20261231.md"
    SCHEMA = (
        "<!-- debt-registry: schema=1 -->\n"
        "# Registry: debts\n\n"
        "Scopes: dash.\n\n"
        "| ID | Class | Importance | Status | Area | Item | Evidence | Opened | Review | Closed |\n"
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
        "\n## Detail blocks\n"
    )
    MANIFEST_TEXT = (
        "<!-- debt-migration: schema=1 -->\n"
        "# Debt migration manifest: 2026-12-08\n\n"
        "Sources found: 0, pending: 0.\n"
    )
    MEMORY_TEXT = (
        "# Memory: test\n\n"
        "| File | Status |\n"
        "|------|--------|\n"
        "| memory.md | maintained |\n"
        "| ledger-20261231.md | active, session ledger |\n"
    )

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = self.build_repo(Path(self._tmp.name))

    def build_repo(self, root: Path) -> Path:
        for relative, content in (
            (self.REGISTRY, self.SCHEMA),
            (self.MANIFEST, self.MANIFEST_TEXT),
            (self.MEMORY, self.MEMORY_TEXT),
            (self.LEDGER, "# Ledger\n\nSession notes.\n"),
        ):
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        self.git(root, "init", "-q")
        self.git(root, "add", "-A")
        self.git(root, "commit", "-q", "-m", "baseline")
        return root

    def git(self, root: Path, *args: str) -> None:
        subprocess.run(
            ["git", "-C", str(root), "-c", "user.name=test",
             "-c", "user.email=test@example.test", *args],
            check=True, capture_output=True, text=True)

    def run_check(self, root: Path) -> tuple[int, str]:
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
            code = debt_check.main(["--root", str(root), "--staged", "--format", "agent"])
        return code, stream.getvalue()

    def test_deleted_registry_is_a_named_finding(self) -> None:
        self.git(self.root, "rm", "-q", self.REGISTRY)
        code, output = self.run_check(self.root)
        self.assertEqual(code, 1, output)
        self.assertIn(self.REGISTRY, output)
        self.assertIn("debt registry deleted in the staged tree", output)
        self.assertNotIn("Registry: absent", output)
        self.assertNotIn("Traceback", output)

    def test_deleted_manifest_is_a_named_finding(self) -> None:
        self.git(self.root, "rm", "-q", self.MANIFEST)
        code, output = self.run_check(self.root)
        self.assertEqual(code, 1, output)
        self.assertIn(self.MANIFEST, output)
        self.assertIn("deleted in the staged tree", output)
        self.assertNotIn("Traceback", output)

    def test_deleted_memory_registry_is_a_named_finding(self) -> None:
        self.git(self.root, "rm", "-q", self.MEMORY)
        code, output = self.run_check(self.root)
        self.assertEqual(code, 1, output)
        self.assertIn(self.MEMORY, output)
        self.assertIn("deleted in the staged tree", output)
        self.assertNotIn("Traceback", output)

    def test_deleted_listed_ledger_is_a_named_finding(self) -> None:
        self.git(self.root, "rm", "-q", self.LEDGER)
        code, output = self.run_check(self.root)
        self.assertEqual(code, 1, output)
        self.assertIn(self.LEDGER, output)
        self.assertIn("ledger deleted in the staged tree", output)
        self.assertNotIn("Traceback", output)

    def test_deleted_ledger_is_a_finding_even_when_its_memory_row_is_removed(self) -> None:
        memory = self.root / self.MEMORY
        memory.write_text(
            memory.read_text(encoding="utf-8").replace(
                "| ledger-20261231.md | active, session ledger |\n", ""),
            encoding="utf-8")
        self.git(self.root, "add", self.MEMORY)
        self.git(self.root, "rm", "-q", self.LEDGER)
        code, output = self.run_check(self.root)
        self.assertEqual(code, 1, output)
        self.assertIn(self.LEDGER, output)
        self.assertIn("ledger deleted in the staged tree", output)

    def test_a_non_regular_index_entry_is_a_named_finding(self) -> None:
        for relative in (self.REGISTRY, self.MANIFEST, self.MEMORY, self.LEDGER):
            with self.subTest(relative=relative):
                root = self.build_repo(Path(tempfile.mkdtemp()))
                self.addCleanup(shutil.rmtree, root, True)
                path = root / relative
                path.unlink()
                os.symlink("target.md", path)
                self.git(root, "add", relative)
                code, output = self.run_check(root)
                self.assertEqual(code, 1, output)
                self.assertIn(relative, output)
                self.assertIn("not a regular file", output)
                self.assertNotIn("Traceback", output)

    def test_git_mv_of_the_registry_out_of_path_is_a_deletion_finding(self) -> None:
        self.git(self.root, "mv", self.REGISTRY, "archived-registry.md")
        code, output = self.run_check(self.root)
        self.assertEqual(code, 1, output)
        self.assertIn("debt registry deleted in the staged tree", output)
        self.assertNotIn("Traceback", output)

    def test_deleting_code_or_non_contract_markdown_passes(self) -> None:
        spec = self.root / "doc" / "specs" / "old.md"
        spec.parent.mkdir(parents=True)
        spec.write_text("## Debts\n\n- one table row\n", encoding="utf-8")
        code_file = self.root / "tools" / "old.py"
        code_file.parent.mkdir(parents=True)
        code_file.write_text(
            "# " + "TODO(owner, " + "D-" + "dash-" + "20990101-01): later\n",
            encoding="utf-8")
        self.git(self.root, "add", "-A")
        self.git(self.root, "commit", "-q", "-m", "add files")
        self.git(self.root, "rm", "-q", "doc/specs/old.md", "tools/old.py")
        code, output = self.run_check(self.root)
        self.assertEqual(code, 0, output)
