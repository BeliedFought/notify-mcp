"""Unit tests for the package checker (H5, H7, H8).

Tests that depend on the hub layout (the `ext` aggregate, the `hub-update`
package, the standards dictionary) are skipped when the suite is copied into a
derived repository, where those paths do not exist.
"""

import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]
SCRIPTS = PACKAGE / "scripts"
SKILLS = PACKAGE.parent
DOC = SKILLS.parent
CHECKER = SCRIPTS / "check_package.py"
HUB_ONLY = unittest.skipUnless(
    (SKILLS / "_index_skills_hub.md").is_file(), "hub-only layout"
)
sys.path.insert(0, str(SCRIPTS))

import check_package  # noqa: E402


class FencedBlockTests(unittest.TestCase):
    """H5: a package-script call silences the body warning; a sibling command does not."""

    def test_raw_sibling_command_warns(self):
        text = "```bash\npython3 run/solutions/verify.py --all --porcelain\n```\n"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(check_package.check_fenced_blocks(text), 1)

    def test_package_script_call_passes(self):
        text = "```bash\npython3 ${CLAUDE_SKILL_DIR}/scripts/hub_update.py\n```\n"
        self.assertEqual(check_package.check_fenced_blocks(text), 0)

    @HUB_ONLY
    def test_hub_update_document_has_no_block_warning(self):
        text = (SKILLS / "hub-update" / "SKILL.md").read_text(encoding="utf-8")
        self.assertEqual(check_package.check_fenced_blocks(text), 0)


class ContainerTests(unittest.TestCase):
    """H7: a container is skipped; a real package without SKILL.md still fails."""

    def run_checker(self, target: Path) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(CHECKER), str(target)],
            capture_output=True,
            text=True,
        )

    def test_container_directory_is_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            container = Path(tmp) / "ext"
            child = container / "pg-child"
            child.mkdir(parents=True)
            (child / "SKILL.md").write_text("---\nname: pg-child\n---\n", encoding="utf-8")
            result = self.run_checker(container)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("Skipped:", result.stdout)

    @HUB_ONLY
    def test_hub_ext_aggregate_is_skipped(self):
        result = self.run_checker(SKILLS / "ext")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Skipped:", result.stdout)

    def test_empty_package_without_skill_md_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp) / "pg-empty"
            package.mkdir()
            result = self.run_checker(package)
            self.assertEqual(result.returncode, 1)
            self.assertIn("SKILL.md: missing", result.stdout)

    def test_flat_directory_without_skill_md_is_not_a_container(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp) / "pg-flat"
            package.mkdir()
            (package / "pg_one.md").write_text("---\nname: pg_one\n---\n", encoding="utf-8")
            result = self.run_checker(package)
            self.assertEqual(result.returncode, 1)

    def test_nested_skill_md_does_not_hide_a_broken_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp) / "pg-broken"
            example = package / "references" / "example"
            example.mkdir(parents=True)
            (example / "SKILL.md").write_text("---\nname: example\n---\n", encoding="utf-8")
            result = self.run_checker(package)
            self.assertEqual(result.returncode, 1)
            self.assertIn("SKILL.md: missing", result.stdout)
            self.assertNotIn("Skipped:", result.stdout)


class CategoryTests(unittest.TestCase):
    """H8: the diagnostics category is in the checker and the standard dictionary."""

    def test_checker_reference_has_diagnostics(self):
        self.assertEqual(check_package.CATEGORY_NAMES["diagnostics"], "Диагностика")
        self.assertEqual(check_package.CATEGORY_NAMES_EN["diagnostics"], "Diagnostics")

    @HUB_ONLY
    def test_standard_dictionary_has_diagnostics(self):
        text = (DOC / "standards" / "skill_anthropic_standards.md").read_text(encoding="utf-8")
        self.assertIn("| `diagnostics` | Diagnostics |", text)

    def test_checkup_win_style_category_passes(self):
        fm = "  category: diagnostics\n  category_name: Diagnostics\n"
        self.assertEqual(check_package.check_category(fm, Path("checkup-win")), 0)


if __name__ == "__main__":
    unittest.main()
