#!/usr/bin/env python3
"""Unit tests for standards_find.py."""

import contextlib
import importlib.util
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT = Path(__file__).resolve().parent / "standards_find.py"
SPEC = importlib.util.spec_from_file_location("standards_find", SCRIPT)
standards_find = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(standards_find)


def build_doc(
    name, body, summary="Summary sentence.", triggers="sample topic", always="false", budget=None
):
    lines = [
        f"# {name}. Version 1.0.0",
        "",
        "<!-- standard-meta",
        f"summary: {summary}",
        f"triggers: {triggers}",
        f"always: {always}",
        "budget_lines: 999",
        "-->",
        "",
    ]
    lines.extend(body.splitlines())
    if budget is None:
        budget = len(lines)
    lines[6] = f"budget_lines: {budget}"
    return "\n".join(lines) + "\n"


ALPHA_BODY = """Intro text about checking.
# 01. Section One
## 01.01. Sub
Body mentions --dry-run and deployment checks.
### 01.01.01. Nested
Nested content.
## 01.02. Other
Unrelated content.
## Deployment Variants
Variant text with zebra wording.
```markdown
## Fake Heading
body inside fence
```
Tail text."""

BETA_BODY = """Only introduction for the second document."""


class StandardsFindTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.standards_dir = self.root / "doc" / "standards"
        self.standards_dir.mkdir(parents=True)
        (self.standards_dir / "alpha.md").write_text(
            build_doc("alpha", ALPHA_BODY, triggers="quokka topic; dry run"), encoding="utf-8"
        )
        (self.standards_dir / "beta.md").write_text(
            build_doc("beta", BETA_BODY, triggers="second topic", always="true"), encoding="utf-8"
        )
        (self.root / "AGENTS.md").write_text("# AGENTS.md\n", encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def run_cli(self, args):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = standards_find.main(args, standards_dir=self.standards_dir)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_find_matches_hyphenated_body(self):
        code, out, _ = self.run_cli(["find", "dry", "run"])
        self.assertEqual(code, 0)
        self.assertIn("alpha.md#01.01", out)
        self.assertIn("Matched: dry, run", out)

    def test_find_heading_only_returns_unnumbered_slug(self):
        code, out, _ = self.run_cli(["find", "deployment"])
        self.assertEqual(code, 0)
        self.assertIn("alpha.md#deployment-variants", out)

    def test_find_trigger_only_returns_outline(self):
        code, out, _ = self.run_cli(["find", "quokka"])
        self.assertEqual(code, 0)
        self.assertIn("Document matches", out)
        self.assertIn("alpha.md", out)
        self.assertIn("Outline:", out)
        self.assertIn("Section One", out)

    def test_find_no_match_exit_one(self):
        code, _, err = self.run_cli(["find", "unfindableterm"])
        self.assertEqual(code, 1)
        self.assertIn("No matches", err)

    def test_find_empty_query_exit_two(self):
        code, _, err = self.run_cli(["find", "   "])
        self.assertEqual(code, 2)
        self.assertIn("empty query", err)

    def test_find_russian_query_is_safe(self):
        code, _, _ = self.run_cli(["find", "настройка"])
        self.assertIn(code, (0, 1))

    def test_show_section_stops_at_sibling_and_includes_child(self):
        code, out, _ = self.run_cli(["show", "alpha.md#01.01"])
        self.assertEqual(code, 0)
        self.assertIn("## 01.01. Sub", out)
        self.assertIn("### 01.01.01. Nested", out)
        self.assertNotIn("## 01.02. Other", out)

    def test_show_unnumbered_slug(self):
        code, out, _ = self.run_cli(["show", "alpha.md#deployment-variants"])
        self.assertEqual(code, 0)
        self.assertIn("Variant text", out)
        self.assertIn("Tail text.", out)

    def test_fenced_heading_is_not_an_outline_entry(self):
        code, out, _ = self.run_cli(["show", "alpha.md"])
        self.assertEqual(code, 0)
        self.assertNotIn("Fake Heading", out)
        code, out, _ = self.run_cli(["show", "alpha.md#deployment-variants"])
        self.assertEqual(code, 0)
        self.assertIn("## Fake Heading", out)

    def test_show_full_contains_metadata_and_body(self):
        code, out, _ = self.run_cli(["show", "--full", "alpha.md"])
        self.assertEqual(code, 0)
        self.assertIn("standard-meta", out)
        self.assertIn("Tail text.", out)

    def test_show_rejects_traversal_and_unknown(self):
        for target in ("../AGENTS.md", "/etc/passwd", "missing.md", "alpha.md#missing"):
            code, _, _ = self.run_cli(["show", target])
            self.assertEqual(code, 2 if target != "alpha.md#missing" else 1, target)

    def test_tokens_output_is_deterministic(self):
        code, out, _ = self.run_cli(["tokens"])
        self.assertEqual(code, 0)
        self.assertIn("Standards total: 2 documents", out)
        self.assertIn("AGENTS.md:", out)
        self.assertIn("Cold-start total:", out)
        code2, out2, _ = self.run_cli(["tokens"])
        self.assertEqual(code, code2)
        self.assertEqual(out, out2)

    def test_tokens_sections_lists_sections(self):
        code, out, _ = self.run_cli(["tokens", "--sections"])
        self.assertEqual(code, 0)
        self.assertIn("Section: 01.01", out)
        self.assertIn("Section: deployment-variants", out)

    def test_check_passes_for_valid_documents(self):
        code, out, _ = self.run_cli(["--check"])
        self.assertEqual(code, 0)
        self.assertIn("Metadata check passed: 2 documents", out)

    def test_check_fails_on_budget_boundary(self):
        text = (self.standards_dir / "alpha.md").read_text(encoding="utf-8")
        lines = text.splitlines()
        lines[6] = f"budget_lines: {len(lines) - 1}"
        (self.standards_dir / "alpha.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        code, _, err = self.run_cli(["--check"])
        self.assertEqual(code, 1)
        self.assertIn("exceed budget_lines", err)

    def test_check_fails_on_missing_and_malformed_metadata(self):
        cases = [
            build_doc("bad", "Body.", summary="Русский текст"),
            build_doc("bad", "Body.", triggers="see 04.03"),
            build_doc("bad", "Body.", triggers="one; one"),
            "# bad. Version 1.0.0\n\nNo metadata block.\n",
        ]
        for index, content in enumerate(cases):
            (self.standards_dir / "alpha.md").write_text(content, encoding="utf-8")
            code, _, err = self.run_cli(["--check"])
            self.assertEqual(code, 1, f"case {index}")
            self.assertTrue(err.strip(), f"case {index}")

    def test_no_files_are_written_by_find_show_check_tokens(self):
        before = sorted(path.relative_to(self.root) for path in self.root.rglob("*"))
        for args in (["find", "dry"], ["show", "alpha.md"], ["tokens"], ["--check"]):
            self.run_cli(args)
        after = sorted(path.relative_to(self.root) for path in self.root.rglob("*"))
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
