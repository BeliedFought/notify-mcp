"""Unit tests for the glob-update-indexes builder: package index version and frontmatter scalars."""

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import update_indexes  # noqa: E402


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class IndexVersionTests(unittest.TestCase):
    """A package index carries the standards package version, never a stale copy of its own H1."""

    def test_package_index_follows_the_standards_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            standards = write(root / "doc/standards/_index_standards.md",
                              "# Standards Package Index. Version 5.4.3\n")
            stale = write(root / "doc/skills/_index_skills_repo.md",
                          "# Repository Skills Index. Version 5.0.0\n")
            with mock.patch.object(update_indexes, "STD_INDEX", standards), \
                    mock.patch.object(update_indexes, "SKILLS_INDEX", stale):
                self.assertEqual(update_indexes.get_index_version(stale), "5.4.3")

    def test_falls_back_to_the_existing_index_without_a_standards_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            existing = write(root / "doc/skills/_index_skills_repo.md",
                             "# Repository Skills Index. Version 2.1.0\n")
            with mock.patch.object(update_indexes, "STD_INDEX", root / "doc/standards/_index_standards.md"):
                self.assertEqual(update_indexes.get_index_version(existing), "2.1.0")
                self.assertEqual(update_indexes.get_index_version(root / "doc/skills/absent.md"), "1.0.0")


class PlainScalarTests(unittest.TestCase):
    """A frontmatter value with a colon and a space is not a plain YAML scalar."""

    def test_problematic_values(self):
        self.assertIsNotNone(update_indexes.plain_scalar_problem("Setup: do the thing"))
        self.assertIsNotNone(update_indexes.plain_scalar_problem("value with a # comment"))
        self.assertIsNotNone(update_indexes.plain_scalar_problem("[a, b]"))
        self.assertIsNotNone(update_indexes.plain_scalar_problem("{a: b}"))
        self.assertIsNotNone(update_indexes.plain_scalar_problem("ends with a colon:"))

    def test_plain_values(self):
        for value in ("Rebuilds the repository indexes - skills, specs, local skills",
                      "2026-12-31", "yes", "a:b", "0.1.5", ""):
            self.assertIsNone(update_indexes.plain_scalar_problem(value), value)

    def test_frontmatter_warns_on_an_unparsable_value(self):
        with tempfile.TemporaryDirectory() as tmp:
            broken = write(Path(tmp) / "broken" / "SKILL.md",
                           "---\nname: broken\ndescription: Setup: do the thing\n---\n\n# Broken\n")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                meta = update_indexes.frontmatter(broken)
            self.assertEqual(meta["description"], "Setup: do the thing")
            self.assertIn("Warning", out.getvalue())
            self.assertIn("description", out.getvalue())
            self.assertIn("plain YAML scalar", out.getvalue())

    def test_frontmatter_is_silent_on_plain_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            clean = write(Path(tmp) / "clean" / "SKILL.md",
                          "---\nname: clean\ndescription: Rebuilds the indexes - skills and specs\n---\n\n# Clean\n")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                update_indexes.frontmatter(clean)
            self.assertEqual(out.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
