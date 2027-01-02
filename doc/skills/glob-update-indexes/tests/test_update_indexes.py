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
            with mock.patch.object(
                update_indexes, "STD_INDEX", root / "doc/standards/_index_standards.md"
            ):
                self.assertEqual(update_indexes.get_index_version(existing), "2.1.0")
                self.assertEqual(
                    update_indexes.get_index_version(root / "doc/skills/absent.md"),
                    "1.0.0",
                )


class DryRunInstallTests(unittest.TestCase):
    """A dry run installs nothing: the prerequisite gate runs without the install route."""

    def run_main(self, *argv: str) -> mock.Mock:
        with contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(update_indexes, "ensure") as ensure, \
                mock.patch.object(update_indexes, "rebuild_skills_index", return_value=(0, 0)), \
                mock.patch.object(update_indexes, "rebuild_specs_index", return_value=(0, 0, 0)), \
                mock.patch.object(
                    update_indexes, "rebuild_local_skills_index", return_value=(0, 0)
                ), \
                mock.patch.object(
                    update_indexes.Path, "cwd", return_value=Path("/nonexistent-repo")
                ), \
                mock.patch.object(sys, "argv", ["update_indexes.py", *argv]):
            self.assertEqual(update_indexes.main(), update_indexes.EXIT_OK)
        return ensure

    def test_dry_run_passes_allow_install_false(self):
        ensure = self.run_main("--dry-run")
        ensure.assert_called_once_with("glob-update-indexes", allow_install=False)

    def test_apply_keeps_the_install_route(self):
        ensure = self.run_main()
        ensure.assert_called_once_with("glob-update-indexes", allow_install=True)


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
                          "---\nname: clean\n"
                          "description: Rebuilds the indexes - skills and specs\n"
                          "---\n\n# Clean\n")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                update_indexes.frontmatter(clean)
            self.assertEqual(out.getvalue(), "")


OLD_SKILLS_INDEX = """# Repository Skills Index. Version 1.0.0

## Anthropic Agent Skills (SKILL.md)

| Skill (dir) | Class | Scope | Version | Purpose |
|-------------|-------|-------|---------|---------|
| `pg-demo` | project | - | 1.0.0 | Рендерит диаграмму по данным |
| `pg-explicit` | project | - | 1.0.0 | Old purpose that must not survive |

## Routing Map

| Task topic | File |
|------------|------|
| Старая тема диаграммы | `pg-demo` |
| Old explicit topic | `pg-explicit` |
"""

DEMO_SKILL = (
    "---\nname: pg-demo\n"
    "description: Renders a chart: from a table. Use when the user asks to draw a chart\n"
    "metadata:\n  version: 1.0.0\n  status: stable\n  type: pr_glob\n---\n\n# Demo\n"
)
EXPLICIT_SKILL = (
    "---\nname: pg-explicit\ndescription: Syncs the index. Use when the user asks to sync\n"
    "metadata:\n  version: 1.0.0\n  status: stable\n  type: pr_glob\n"
    "  purpose: Keeps the index in step with the sources.\n"
    "  topic: refresh the index after a sync\n---\n\n# Explicit\n"
)


class CarryForwardTests(unittest.TestCase):
    """A generated index cell is not a storage: the skills indexes derive every cell."""

    def rebuild(self, root: Path, function, names: tuple[str, ...]) -> str:
        values = {
            "SKILLS_DIR": root / "doc/skills",
            "SKILLS_INDEX": root / "doc/skills/_index_skills_repo.md",
            "SPECS_DIR": root / "doc/specs",
            "SPECS_INDEX": root / "doc/specs/_index_specs.md",
            "INIT_DIR": root / "doc/specs/init",
            "LOCAL_SKILLS_DIR": root / "data/skills",
            "LOCAL_SKILLS_INDEX": root / "data/skills/_index_skills_pl.md",
            "STD_INDEX": root / "doc/standards/_index_standards.md",
        }
        from contextlib import ExitStack
        with ExitStack() as stack:
            for name in names:
                stack.enter_context(mock.patch.object(update_indexes, name, values[name]))
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            function(root)
        is_skills = function is update_indexes.rebuild_skills_index
        index_name = "SKILLS_INDEX" if is_skills else "LOCAL_SKILLS_INDEX"
        return values[index_name].read_text(encoding="utf-8")

    def test_skills_index_does_not_carry_old_purpose_or_topic(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            index = write(root / "doc/skills/_index_skills_repo.md", OLD_SKILLS_INDEX)
            write(root / "doc/skills/pg-demo/SKILL.md", DEMO_SKILL)
            write(root / "doc/skills/pg-explicit/SKILL.md", EXPLICIT_SKILL)
            text = self.rebuild(
                root, update_indexes.rebuild_skills_index,
                ("SKILLS_DIR", "SKILLS_INDEX", "STD_INDEX"),
            )
            self.assertNotIn("Рендерит", text)
            self.assertNotIn("Old purpose that must not survive", text)
            self.assertNotIn("Старая тема", text)
            self.assertIn(
                "| `pg-demo` | project | - | 1.0.0 | Renders a chart: from a table |", text
            )
            self.assertIn("| Renders a chart | `pg-demo` |", text)
            self.assertIn(
                "| `pg-explicit` | project | - | 1.0.0 | "
                "Keeps the index in step with the sources. |",
                text,
            )
            self.assertIn("| refresh the index after a sync | `pg-explicit` |", text)
            self.assertTrue(index.exists())

    def test_local_skills_index_derives_cells_the_same_way(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = OLD_SKILLS_INDEX.replace("pg-demo", "pl-demo")
            old = old.replace("pg-explicit", "pl-explicit")
            write(root / "data/skills/_index_skills_pl.md", old)
            write(root / "data/skills/pl-demo/SKILL.md", DEMO_SKILL.replace("pg-demo", "pl-demo"))
            write(
                root / "data/skills/pl-explicit/SKILL.md",
                EXPLICIT_SKILL.replace("pg-explicit", "pl-explicit"),
            )
            text = self.rebuild(
                root, update_indexes.rebuild_local_skills_index,
                ("LOCAL_SKILLS_DIR", "LOCAL_SKILLS_INDEX"),
            )
            self.assertNotIn("Рендерит", text)
            self.assertIn("| `pl-demo` | local | - | 1.0.0 | Renders a chart: from a table |", text)
            self.assertIn("| Renders a chart | `pl-demo` |", text)

    def test_vendored_payloads_under_assets_are_not_indexed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            host = DEMO_SKILL.replace("pg-demo", "pg-host")
            write(root / "doc/skills/pg-host/SKILL.md", host)
            write(
                root / "doc/skills/pg-host/assets/kit/payload/vendor/SKILL.md",
                "---\nname: vendor\nuser-invocable: true\n---\n\n# Vendor\n",
            )
            blank = root / "doc/skills/pg-host/templates/blank/SKILL.md"
            write(blank, "---\nname: blank\n---\n")
            names = ("SKILLS_DIR", "SKILLS_INDEX", "STD_INDEX")
            self.rebuild(root, update_indexes.rebuild_skills_index, names)
            index = root / "doc/skills/_index_skills_repo.md"
            text = index.read_text(encoding="utf-8")
            row = "| `pg-host` | project | - | 1.0.0 | Renders a chart: from a table |"
            self.assertIn(row, text)
            self.assertNotIn("vendor", text)
            self.assertNotIn("blank", text)

    def test_specs_index_keeps_hand_maintained_purposes_and_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root / "doc/specs/_index_specs.md", (
                "# Specifications Index\n\n## Root Files Registry\n\n"
                "| File | Type | Purpose |\n|------|------|---------|\n"
                "| `spec_demo.md` | Module or task specification | Hand-written purpose kept |\n\n"
                "## Routing Map\n\n| Task topic | File |\n|------------|------|\n"
                "| Deploy a demo | `spec_demo.md` |\n"
            ))
            write(root / "doc/specs/spec_demo.md", "# Demo spec\n")
            from contextlib import ExitStack
            with ExitStack() as stack:
                for name, value in (
                    ("SPECS_DIR", root / "doc/specs"),
                    ("SPECS_INDEX", root / "doc/specs/_index_specs.md"),
                    ("INIT_DIR", root / "doc/specs/init"),
                ):
                    stack.enter_context(mock.patch.object(update_indexes, name, value))
                stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                update_indexes.rebuild_specs_index(root)
            text = (root / "doc/specs/_index_specs.md").read_text(encoding="utf-8")
            self.assertIn("| `spec_demo.md` | Module/task spec | Hand-written purpose kept |", text)
            self.assertIn("| Deploy a demo | `spec_demo.md` |", text)


class CompactCellTests(unittest.TestCase):
    """A generated purpose cell is a pointer: the first sentence whole, no mid-phrase cut."""

    def test_two_sentence_purpose_yields_first_sentence_whole(self):
        self.assertEqual(
            update_indexes.compact_cell("Renders a chart from a table. Use when asked to draw."),
            "Renders a chart from a table.",
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root / "doc/skills/pg-two/SKILL.md", (
                "---\nname: pg-two\ndescription: Falls back to the description.\n"
                "metadata:\n  version: 1.0.0\n  type: pr_glob\n"
                "  purpose: Keeps the index current. Also carries a second sentence.\n"
                "---\n\n# Two\n"
            ))
            index = root / "doc/skills/_index_skills_repo.md"
            with mock.patch.object(update_indexes, "SKILLS_DIR", root / "doc/skills"), \
                    mock.patch.object(update_indexes, "SKILLS_INDEX", index), \
                    mock.patch.object(
                        update_indexes, "STD_INDEX", root / "doc/standards/_index_standards.md"
                    ), \
                    contextlib.redirect_stdout(io.StringIO()):
                update_indexes.rebuild_skills_index(root)
            text = index.read_text(encoding="utf-8")
            self.assertIn("| `pg-two` | project | - | 1.0.0 | Keeps the index current. |", text)
            self.assertNotIn("second sentence", text)

    def test_single_sentence_longer_than_120_characters_is_unchanged(self):
        long_sentence = (
            "Inspect a local machine for signs of external management or observation - domain "
            "and MDM membership, remote access tools, EDR and DLP, TLS interception, persistence "
            "and hidden processes, on Linux and Windows."
        )
        self.assertGreater(len(long_sentence), 120)
        self.assertEqual(update_indexes.compact_cell(long_sentence), long_sentence)

    def test_short_purpose_is_unchanged(self):
        self.assertEqual(update_indexes.compact_cell("Rebuild local indexes"),
                         "Rebuild local indexes")
        self.assertEqual(update_indexes.compact_cell("Checks the index."), "Checks the index.")

    def test_specs_index_carried_forward_cell_stays_byte_identical(self):
        long_purpose = (
            "Hand-written purpose that spans more than one sentence. The second sentence "
            "stays in the specification document and not in the index cell. A third sentence "
            "makes it longer than 120 characters as well."
        )
        self.assertGreater(len(long_purpose), 120)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            index = write(root / "doc/specs/_index_specs.md", (
                "# Specifications Index\n\n## Root Files Registry\n\n"
                "| File | Type | Purpose |\n|------|------|---------|\n"
                f"| `spec_demo.md` | Module or task specification | {long_purpose} |\n\n"
                "## Routing Map\n\n| Task topic | File |\n|------------|------|\n"
                "| Deploy a demo | `spec_demo.md` |\n"
            ))
            write(root / "doc/specs/spec_demo.md", "# Demo spec\n")
            with mock.patch.object(update_indexes, "SPECS_DIR", root / "doc/specs"), \
                    mock.patch.object(update_indexes, "SPECS_INDEX", index), \
                    mock.patch.object(
                        update_indexes, "INIT_DIR", root / "doc/specs/init"
                    ), \
                    contextlib.redirect_stdout(io.StringIO()):
                update_indexes.rebuild_specs_index(root)
            text = index.read_text(encoding="utf-8")
            self.assertIn(f"| `spec_demo.md` | Module/task spec | {long_purpose} |", text)


if __name__ == "__main__":
    unittest.main()
