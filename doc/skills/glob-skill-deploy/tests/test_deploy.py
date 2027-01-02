"""Unit tests for deploy.sh: copy and symlink modes, replacement, and the guards."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "deploy.sh"
BASH_REQUIRED = unittest.skipUnless(shutil.which("bash"), "bash required for the deploy script")


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def make_skill(root: Path, name: str = "pg-demo") -> Path:
    skill = root / "doc" / "skills" / name
    (skill / "scripts").mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: pg-demo\n---\n", encoding="utf-8")
    (skill / "scripts" / "run.py").write_text("print('run')\n", encoding="utf-8")
    (skill / "scripts" / "__pycache__").mkdir()
    (skill / "scripts" / "__pycache__" / "run.cpython-314.pyc").write_bytes(b"\x00")
    return skill


@BASH_REQUIRED
class CopyModeTests(unittest.TestCase):
    """Copy mode replaces the target as a whole and leaves bytecode artifacts out."""

    def test_copy_excludes_pycache_and_replaces_whole_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill = make_skill(root)
            target = root / "live" / "skills" / "pg-demo"
            result = run(str(skill), str(target))
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn(f"Skill: copied {skill} -> {target}", result.stdout)
            self.assertTrue((target / "SKILL.md").is_file())
            self.assertTrue((target / "scripts" / "run.py").is_file())
            self.assertFalse((target / "scripts" / "__pycache__").exists())
            (target / "stale.txt").write_text("old", encoding="utf-8")
            result = run(str(skill), str(target))
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("Skill: replaced", result.stdout)
            self.assertFalse((target / "stale.txt").exists())


@BASH_REQUIRED
class LinkModeTests(unittest.TestCase):
    """Link mode points the target at the source and is idempotent."""

    def test_symlink_is_created_and_replaced(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill = make_skill(root)
            target = root / "live" / "skills" / "pg-demo"
            result = run("--link", str(skill), str(target))
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("deployed as a symlink", result.stdout)
            self.assertTrue(target.is_symlink())
            self.assertEqual(os.path.realpath(target), os.path.realpath(skill))
            result = run("--link", str(skill), str(target))
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("replaced with a symlink", result.stdout)
            self.assertTrue(target.is_symlink())


@BASH_REQUIRED
class GuardTests(unittest.TestCase):
    """A target equal to, inside, or around the source is refused before any deletion."""

    def test_target_equal_to_source_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            skill = make_skill(Path(tmp))
            result = run(str(skill) + "/", str(skill))
            self.assertEqual(result.returncode, 2)
            self.assertIn("equals the source, refusing", result.stderr)
            self.assertTrue((skill / "SKILL.md").is_file())

    def test_target_inside_source_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            skill = make_skill(Path(tmp))
            result = run(str(skill), str(skill / "nested"))
            self.assertEqual(result.returncode, 2)
            self.assertIn("inside the source, refusing", result.stderr)
            self.assertFalse((skill / "nested").exists())

    def test_source_inside_target_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            skill = make_skill(Path(tmp))
            result = run(str(skill), str(skill.parent))
            self.assertEqual(result.returncode, 2)
            self.assertIn("source is inside the target directory, refusing", result.stderr)
            self.assertTrue((skill / "SKILL.md").is_file())

    def test_usage_and_missing_skill_md_exit_two(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = run(str(Path(tmp)))
            self.assertEqual(result.returncode, 2)
            empty = Path(tmp) / "empty"
            empty.mkdir()
            result = run(str(empty), str(Path(tmp) / "live" / "x"))
            self.assertEqual(result.returncode, 2)
            self.assertIn("SKILL.md is missing", result.stderr)


if __name__ == "__main__":
    unittest.main()
