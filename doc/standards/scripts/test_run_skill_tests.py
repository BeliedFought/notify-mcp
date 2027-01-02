#!/usr/bin/env python3
"""Unit tests for run_skill_tests.py: discovery, subprocess isolation and the exit codes."""

import contextlib
import importlib.util
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

SCRIPT = Path(__file__).resolve().parent / "run_skill_tests.py"
SPEC = importlib.util.spec_from_file_location("run_skill_tests", SCRIPT)
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def suite(root: Path, skill: str, base: str, body: str, helper: str = "") -> Path:
    tests = root / base / skill / "tests"
    write(tests / "test_case.py", body)
    if helper:
        write(root / base / skill / "scripts" / "agent_output.py", helper)
    return tests


def run_main(*argv: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = runner.main(list(argv))
    return code, out.getvalue()


PASSING = (
    "import unittest\n\n\n"
    "class T(unittest.TestCase):\n"
    "    def test_ok(self):\n"
    "        self.assertTrue(True)\n"
)
FAILING = (
    "import unittest\n\n\n"
    "class T(unittest.TestCase):\n"
    "    def test_bad(self):\n"
    "        self.fail('broken on purpose')\n"
)
SKIPPING = (
    "import unittest\n\n\n"
    "@unittest.skip('no fixture here')\n"
    "class T(unittest.TestCase):\n"
    "    def test_skipped(self):\n"
    "        pass\n"
)


class DiscoveryTests(unittest.TestCase):
    """Only directories with test files are discovered, in a stable order."""

    def test_directories_under_both_bases_and_the_scripts_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = suite(root, "glob-a", "doc/skills", PASSING)
            b = suite(root, "pl-b", "data/skills", PASSING)
            (root / "doc/skills/glob-empty/tests").mkdir(parents=True)  # no test file
            scripts = write(root / "doc/standards/scripts/test_x.py", PASSING).parent
            self.assertEqual(runner.test_directories(root), [a, b, scripts])
            write(root / "doc/skills/glob-a/references/test_not_a_suite.py", PASSING)
            self.assertEqual(runner.test_directories(root), [a, b, scripts])


class ExitCodeTests(unittest.TestCase):
    """Zero when every suite passes; one on a failure, on all-skipped and on an empty tree."""

    def test_all_passing_suites_exit_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            suite(root, "glob-a", "doc/skills", PASSING)
            suite(root, "pl-b", "data/skills", PASSING)
            code, out = run_main(str(root))
            self.assertEqual(code, 0, out)
            self.assertIn("Skill tests: 2 directories, 2 tests, 0 skipped, 0 failed", out)

    def test_one_failing_suite_fails_the_run_and_shows_its_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            suite(root, "glob-good", "doc/skills", PASSING)
            suite(root, "glob-bad", "doc/skills", FAILING)
            code, out = run_main(str(root))
            self.assertEqual(code, 1)
            self.assertIn("doc/skills/glob-bad/tests: 1 tests, 0 skipped, failed", out)
            self.assertIn("FAILED (failures=1)", out)
            self.assertIn("1 failed", out)

    def test_only_skipped_tests_count_as_nothing_executed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            suite(root, "glob-skip", "doc/skills", SKIPPING)
            code, out = run_main(str(root))
            self.assertEqual(code, 1)
            self.assertIn("Error: no test was executed", out)

    def test_a_tree_without_tests_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out = run_main(tmp)
            self.assertEqual(code, 1)
            self.assertIn("Test directories: none found", out)
            code, out = run_main(str(Path(tmp) / "absent"))
            self.assertEqual(code, 1)
            self.assertIn("repository root not found", out)


class IsolationTests(unittest.TestCase):
    """Every suite runs in its own interpreter, so two helper copies do not collide."""

    def test_two_skills_with_different_helpers_keep_their_own_module(self):
        body = (
            "import sys, unittest\nfrom pathlib import Path\n"
            "sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))\n"
            "import agent_output\n\n\n"
            "class T(unittest.TestCase):\n"
            "    def test_helper(self):\n"
            "        self.assertEqual(agent_output.WORD, %r)\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            suite(root, "glob-first", "doc/skills", body % "first", "WORD = 'first'\n")
            suite(root, "glob-second", "doc/skills", body % "second", "WORD = 'second'\n")
            code, out = run_main(str(root))
            self.assertEqual(code, 0, out)
            self.assertIn("2 tests, 0 skipped, 0 failed", out)

    def test_bytecode_is_not_written_into_the_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tests = suite(root, "glob-clean", "doc/skills", PASSING)
            code, _ = run_main(str(root))
            self.assertEqual(code, 0)
            self.assertEqual(list(tests.rglob("__pycache__")), [])


if __name__ == "__main__":
    unittest.main()
