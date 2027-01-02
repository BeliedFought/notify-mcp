"""Unit tests for the package checker (H5, H7, H8).

Tests that depend on the hub layout (the `ext` aggregate, the `hub-update`
package, the standards dictionary) are skipped when the suite is copied into a
derived repository, where those paths do not exist.
"""

import contextlib
import io
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PACKAGE = Path(__file__).resolve().parents[1]
SCRIPTS = PACKAGE / "scripts"
SKILLS = PACKAGE.parent
DOC = SKILLS.parent
CHECKER = SCRIPTS / "check_package.py"
STANDARDS_TEMPLATES = DOC / "standards" / "templates"
HUB_ONLY = unittest.skipUnless(
    (SKILLS / "_index_skills_hub.md").is_file(), "hub-only layout"
)
TEMPLATES_READY = unittest.skipUnless(
    (STANDARDS_TEMPLATES / "preflight.py").is_file(), "standards templates not synced"
)
sys.path.insert(0, str(SCRIPTS))

import check_all_skills  # noqa: E402
import check_package  # noqa: E402
import skill_common  # noqa: E402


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
            check=False,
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

    def test_mismatched_second_segment_reports_without_crashing(self):
        fm = "  category: cfg\n  category_name: Configuration\n"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            errors = check_package.check_category(fm, Path("pg-skill-doctor"))
        self.assertEqual(errors, 1)
        self.assertIn("second segment of the directory name (skill)", out.getvalue())
        self.assertIn("does not match metadata.category (cfg)", out.getvalue())


VALID_FM = (
    "name: pg-valid\n"
    "description: Fills a form. Use when the user asks to fill a form\n"
    "metadata:\n"
    "  version: 1.0.0\n"
    "  status: stable\n"
    "  type: pr_glob\n"
)

BETA_SKILL_MD = "---\n" + VALID_FM.replace("status: stable", "status: beta") + "---\n"


def run_all(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPTS / "check_all_skills.py"), *args],
        capture_output=True,
        text=True,
        check=False,
    )


class FrontmatterRuleTests(unittest.TestCase):
    """The shared frontmatter rules: key allowlist, version, status (02.01)."""

    def test_valid_frontmatter_has_no_finding(self):
        self.assertEqual(check_package.frontmatter_findings(VALID_FM), [])

    def test_repository_extension_key_is_allowed(self):
        with_extension = "disable-model-invocation: true\n" + VALID_FM
        self.assertEqual(check_package.frontmatter_findings(with_extension), [])

    def test_legacy_keys_are_rejected_by_name(self):
        for key in ("id", "auto_apply", "argument-hint"):
            with self.subTest(key=key):
                findings = check_package.frontmatter_findings(f"{key}: pg-valid\n" + VALID_FM)
                self.assertEqual(len(findings), 1)
                self.assertIn(f"frontmatter key `{key}` is not allowed", findings[0])

    def test_version_must_be_three_part(self):
        for version in ("1.0", "no version", "dev"):
            with self.subTest(version=version):
                fm = VALID_FM.replace("version: 1.0.0", f"version: {version}")
                findings = "\n".join(check_package.frontmatter_findings(fm))
                self.assertIn(f"metadata.version ({version}) is not X.Y.Z", findings)
        without_version = VALID_FM.replace("  version: 1.0.0\n", "")
        finding_text = check_package.frontmatter_findings(without_version)[0]
        self.assertIn("metadata.version not found", finding_text)

    def test_status_comes_from_the_closed_vocabulary(self):
        for status in ("beta", "deprecated", "Stable"):
            with self.subTest(status=status):
                fm = VALID_FM.replace("status: stable", f"status: {status}")
                findings = "\n".join(check_package.frontmatter_findings(fm))
                self.assertIn(f"metadata.status ({status}) is invalid", findings)
        without_status = VALID_FM.replace("  status: stable\n", "")
        finding_text = check_package.frontmatter_findings(without_status)[0]
        self.assertIn("metadata.status not found", finding_text)

    def test_nested_keys_of_other_blocks_are_not_top_level(self):
        fm = (
            "name: pg-valid\n"
            "description: >\n"
            "  A folded description\n"
            "  with two lines\n"
            "allowed-tools:\n"
            "  - Bash(python3 x.py *)\n"
            "metadata:\n"
            "  version: 1.0.0\n"
            "  status: draft\n"
            "  type: pr_glob\n"
        )
        self.assertEqual(check_package.frontmatter_findings(fm), [])
        self.assertEqual(
            skill_common.top_level_keys(fm),
            ["name", "description", "allowed-tools", "metadata"],
        )

    def test_packaged_skill_omits_type_and_category(self):
        with tempfile.TemporaryDirectory() as tmp:
            packaged = Path(tmp) / "src" / "data" / "skills" / "pdf-fill"
            packaged.mkdir(parents=True)
            text = (
                "---\nname: pdf-fill\ndescription: Fills a PDF form\n"
                "metadata:\n  version: 1.0.0\n  status: stable\n---\n"
            )
            (packaged / "SKILL.md").write_text(text, encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()) as out:
                errors, _ = check_package.check_name(packaged)
            self.assertEqual(errors, 0, out.getvalue())
            self.assertTrue(skill_common.is_packaged_skill(packaged))
            # The same directory outside src/data/skills/ is a repository skill and needs the type.
            repository = Path(tmp) / "doc" / "skills" / "pdf-fill"
            shutil.copytree(packaged, repository)
            with contextlib.redirect_stdout(io.StringIO()) as out:
                errors, _ = check_package.check_name(repository)
            self.assertEqual(errors, 1)
            self.assertIn("metadata.type not found", out.getvalue())

    def test_checker_rejects_a_legacy_key_with_exit_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp) / "pg-valid"
            package.mkdir()
            (package / "SKILL.md").write_text(
                "---\nid: pg_valid\n" + VALID_FM + "---\n", encoding="utf-8"
            )
            result = subprocess.run(
                [sys.executable, str(CHECKER), str(package)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("frontmatter key `id` is not allowed", result.stdout)


@TEMPLATES_READY
class CyrillicPlaceholderTests(unittest.TestCase):
    """The placeholder scan: a version pin like av<19 is prose, not a placeholder."""

    def test_digit_first_angle_span_is_not_a_placeholder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill = root / "doc" / "skills" / "pg-valid"
            skill.mkdir(parents=True)
            body = (
                "---\n" + VALID_FM + "---\n\n"
                "# Title\n\n"
                "Стоит пин `av<19`; без него `decode_audio` падает. "
                "См. <repo-name> и [ссылка](x.md)\n"
            )
            (skill / "SKILL.md").write_text(body, encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                checked, errors = check_all_skills.walk_skills(root)
            self.assertEqual((checked, errors), (1, 0), out.getvalue())

    def test_cyrillic_placeholders_are_still_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill = root / "doc" / "skills" / "pg-valid"
            skill.mkdir(parents=True)
            body = (
                "---\n" + VALID_FM + "---\n\n"
                "# Title\n\n"
                "Печатает `Check: <имя>, <значение>` и итог `Checks: <n> run`\n"
            )
            (skill / "SKILL.md").write_text(body, encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                checked, errors = check_all_skills.walk_skills(root)
            self.assertEqual((checked, errors), (1, 2), out.getvalue())
            self.assertIn("Cyrillic placeholder", out.getvalue())

    def test_html_comment_span_is_not_a_placeholder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill = root / "doc" / "skills" / "pg-valid"
            skill.mkdir(parents=True)
            body = (
                "---\n" + VALID_FM + "---\n\n"
                "# Title\n\n"
                "The report starts with `<!-- [i] Обновлено: дата >` and prose follows.\n"
            )
            (skill / "SKILL.md").write_text(body, encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                checked, errors = check_all_skills.walk_skills(root)
            self.assertEqual((checked, errors), (1, 0), out.getvalue())

    def test_underscore_mapping_doc_in_data_skills_is_not_a_skill(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill = root / "doc" / "skills" / "pg-valid"
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_text(
                "---\n" + VALID_FM + "---\n\n# Title\n", encoding="utf-8"
            )
            data_skills = root / "data" / "skills"
            data_skills.mkdir(parents=True)
            (data_skills / "_cfg_language_mapping.md").write_text(
                "---\nid: cfg-mapping\ndescription: Mapping document\n---\n\n# Mapping\n",
                encoding="utf-8",
            )
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                checked, errors = check_all_skills.walk_skills(root)
            self.assertEqual((checked, errors), (1, 0), out.getvalue())

    def test_flat_mapping_file_in_doc_skills_is_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill = root / "doc" / "skills" / "pg-valid"
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_text(
                "---\n" + VALID_FM + "---\n\n# Title\n", encoding="utf-8"
            )
            (root / "doc" / "skills" / "_mapping.md").write_text("# Mapping\n", encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                checked, errors = check_all_skills.walk_skills(root)
            self.assertEqual((checked, errors), (1, 0), out.getvalue())


class ConcreteExtRefTests(unittest.TestCase):
    """The foreign ext/ reference scan: only a path component ext/<name> counts."""

    def walk_body(self, body: str) -> tuple[int, int, str]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill = root / "doc" / "skills" / "pg-valid"
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_text("---\n" + VALID_FM + "---\n\n" + body, encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                checked, errors = check_all_skills.walk_skills(root)
            return checked, errors, out.getvalue()

    def test_hyphenated_local_name_and_mime_type_are_not_foreign_ext(self):
        checked, errors, output = self.walk_body(
            "Run `data/skills/cfg-disk-ext/scripts/apply.py` and read `text/plain`.\n"
        )
        self.assertEqual((checked, errors), (1, 0), output)

    def test_real_ext_repository_reference_is_flagged(self):
        checked, errors, output = self.walk_body(
            "See `doc/skills/ext/other-repo/pg-tool/SKILL.md`.\n"
        )
        self.assertEqual((checked, errors), (1, 1), output)
        self.assertIn("foreign repository", output)


class HelperTests(unittest.TestCase):
    """check_package.py: byte-identical copies of the shared helpers (agent_output, preflight)."""

    def make_gate_repo(self, tmp: str) -> Path:
        root = Path(tmp)
        templates = root / "doc" / "standards" / "templates"
        templates.mkdir(parents=True)
        for name in ("agent_output.py", "preflight.py", "sudo-askpass.sh"):
            shutil.copy(STANDARDS_TEMPLATES / name, templates / name)
        skill = root / "doc" / "skills" / "pg-gate"
        scripts = skill / "scripts"
        scripts.mkdir(parents=True)
        for name in ("agent_output.py", "preflight.py", "sudo-askpass.sh"):
            shutil.copy(STANDARDS_TEMPLATES / name, scripts / name)
        sync = scripts / "sync.py"
        sync.write_text(
            "#!/usr/bin/env python3\n"
            "from agent_output import say\n"
            "from preflight import ensure\n"
            "\n"
            "\n"
            "def main():\n"
            "    ensure('pg-gate')\n"
            "    say('Done', 'ok')\n",
            encoding="utf-8",
        )
        sync.chmod(0o755)
        (skill / "SKILL.md").write_text(
            "---\n" + VALID_FM.replace("name: pg-valid", "name: pg-gate") + "---\n",
            encoding="utf-8",
        )
        return skill

    def run_check(self, skill: Path) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(CHECKER), str(skill)],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_preflight_and_askpass_copies_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            skill = self.make_gate_repo(tmp)
            result = self.run_check(skill)
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn("Package check: 0 errors", result.stdout)

    def test_modified_preflight_copy_is_caught(self):
        with tempfile.TemporaryDirectory() as tmp:
            skill = self.make_gate_repo(tmp)
            with open(skill / "scripts" / "preflight.py", "a", encoding="utf-8") as fh:
                fh.write("# local drift\n")
            result = self.run_check(skill)
            self.assertEqual(result.returncode, 1, result.stdout)
            self.assertIn("differs from doc/standards/templates/preflight.py", result.stdout)

    def test_preflight_without_askpass_is_caught(self):
        with tempfile.TemporaryDirectory() as tmp:
            skill = self.make_gate_repo(tmp)
            (skill / "scripts" / "sudo-askpass.sh").unlink()
            result = self.run_check(skill)
            self.assertEqual(result.returncode, 1, result.stdout)
            self.assertIn("scripts/sudo-askpass.sh", result.stdout)
            self.assertIn("PACKAGED askpass route", result.stdout)

    def test_agent_output_only_skill_stays_unaffected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            templates = root / "doc" / "standards" / "templates"
            templates.mkdir(parents=True)
            shutil.copy(SCRIPTS / "agent_output.py", templates / "agent_output.py")
            skill = root / "doc" / "skills" / "pg-plain"
            scripts = skill / "scripts"
            scripts.mkdir(parents=True)
            shutil.copy(SCRIPTS / "agent_output.py", scripts / "agent_output.py")
            (scripts / "tool.py").write_text(
                "#!/usr/bin/env python3\nfrom agent_output import say\n\nsay('Done', 'ok')\n",
                encoding="utf-8",
            )
            (scripts / "tool.py").chmod(0o755)
            (skill / "SKILL.md").write_text(
                "---\n" + VALID_FM.replace("name: pg-valid", "name: pg-plain") + "---\n",
                encoding="utf-8",
            )
            result = self.run_check(skill)
            self.assertEqual(result.returncode, 0, result.stdout)


SHEBANG = Path(check_package.__file__).read_text(encoding="utf-8").splitlines()[0]


class ExecutableBitTests(unittest.TestCase):
    """The execute-bit test runs on POSIX only; Windows has no mode bit to test."""

    def run_scripts(self, skill: Path) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            errors, _ = check_package.check_scripts(skill)
        return errors, out.getvalue()

    def make_package(self, tmp: str, mode: int) -> Path:
        scripts = Path(tmp) / "pg-mode" / "scripts"
        scripts.mkdir(parents=True)
        tool = scripts / "tool.py"
        tool.write_text(SHEBANG + "\npass\n", encoding="utf-8")
        tool.chmod(mode)
        return scripts.parent

    def test_posix_reports_a_script_without_the_execute_bit(self):
        with tempfile.TemporaryDirectory() as tmp:
            errors, out = self.run_scripts(self.make_package(tmp, 0o644))
            self.assertEqual(errors, 1, out)
            self.assertIn("scripts/tool.py: not executable (chmod +x)", out)
            self.assertNotIn("Skipped:", out)

    def test_a_non_posix_platform_skips_the_bit_and_prints_a_note(self):
        with tempfile.TemporaryDirectory() as tmp:
            skill = self.make_package(tmp, 0o644)
            with mock.patch.object(check_package.os, "name", "nt"):
                errors, out = self.run_scripts(skill)
            self.assertEqual(errors, 0, out)
            self.assertNotIn("not executable", out)
            self.assertIn("Skipped: executable bit: no POSIX mode bit", out)
            self.assertIn("(os.name nt)", out)


class CompletenessWalkTests(unittest.TestCase):
    """check_all_skills.py: repository folders, assets payloads, and the ext aggregate."""

    def make_repo(self, tmp: str) -> Path:
        root = Path(tmp)
        repo = root / "doc" / "skills" / "demo"
        package = repo / "pg-valid"
        package.mkdir(parents=True)
        (package / "SKILL.md").write_text("---\n" + VALID_FM + "---\n", encoding="utf-8")
        nested = package / "references" / "example"
        nested.mkdir(parents=True)
        (nested / "SKILL.md").write_text("---\nid: broken\n---\n", encoding="utf-8")
        payload = package / "assets" / "kit" / "payload" / "vendor"
        payload.mkdir(parents=True)
        (payload / "SKILL.md").write_text(
            "---\nname: vendor\nuser-invocable: true\n---\n", encoding="utf-8"
        )
        (package / "references" / "notes.md").write_text("notes\n", encoding="utf-8")
        (repo / "pg_legacy.md").write_text(
            "---\nid: pg_legacy\ntype: pr_glob\ndescription: Legacy\nauto_apply: true\n---\n",
            encoding="utf-8",
        )
        return root

    def test_only_packages_and_root_legacy_files_are_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self.make_repo(tmp)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                checked, errors = check_all_skills.walk_skills(root)
            self.assertEqual((checked, errors), (2, 0), out.getvalue())

    def test_ext_is_skipped_by_default_and_checked_with_the_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ext = root / "doc" / "skills" / "ext"
            package = ext / "demo" / "pg-valid"
            package.mkdir(parents=True)
            (package / "SKILL.md").write_text(BETA_SKILL_MD, encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                checked, errors = check_all_skills.walk_skills(root)
            self.assertEqual((checked, errors), (0, 0))
            self.assertIn("Skipped:", out.getvalue())
            with contextlib.redirect_stdout(io.StringIO()) as out:
                checked, errors = check_all_skills.walk_skills(root, include_ext=True)
            self.assertEqual((checked, errors), (1, 1))
            self.assertIn("metadata.status (beta) is invalid", out.getvalue())

    def test_flag_changes_the_exit_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            package = root / "doc" / "skills" / "ext" / "demo" / "pg-valid"
            package.mkdir(parents=True)
            (package / "SKILL.md").write_text(BETA_SKILL_MD, encoding="utf-8")
            default = run_all(str(root))
            self.assertEqual(default.returncode, 0, default.stdout)
            with_ext = run_all("--ext", str(root))
            self.assertEqual(with_ext.returncode, 1)
            self.assertIn("beta) is invalid", with_ext.stdout)

    def test_bad_usage_exits_two(self):
        result = subprocess.run(
            [sys.executable, str(SCRIPTS / "check_all_skills.py"), "a", "b"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 2)

    def test_frozen_aggregate_reports_info_and_does_not_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ext = root / "doc" / "skills" / "ext"

            def beta_fm(name: str) -> str:
                return (
                    "---\n"
                    + VALID_FM.replace("name: pg-valid", f"name: {name}").replace(
                        "status: stable", "status: beta"
                    )
                    + "---\n"
                )

            frozen_pkg = ext / "superset_migration" / "pg-frozen"
            frozen_pkg.mkdir(parents=True)
            (frozen_pkg / "SKILL.md").write_text(beta_fm("pg-frozen"), encoding="utf-8")
            live_pkg = ext / "demo" / "pg-live"
            live_pkg.mkdir(parents=True)
            (live_pkg / "SKILL.md").write_text(beta_fm("pg-live"), encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                checked, errors = check_all_skills.walk_skills(root, include_ext=True)
            self.assertEqual((checked, errors), (2, 1), out.getvalue())
            text = out.getvalue()
            self.assertIn(
                "Info: doc/skills/ext/superset_migration/pg-frozen: "
                "metadata.status (beta) is invalid",
                text,
            )
            self.assertIn(
                "Finding: doc/skills/ext/demo/pg-live: metadata.status (beta) is invalid",
                text,
            )
            self.assertEqual(text.count("Info:"), 1, text)

    @HUB_ONLY
    def test_hub_ext_copies_report_the_frozen_finding_as_info(self):
        result = run_all("--ext", str(DOC.parent))
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn(
            "Info: doc/skills/ext/superset_migration/pg-superset-migration: "
            "metadata.status (beta) is invalid",
            result.stdout,
        )
        self.assertNotIn("Finding:", result.stdout)
        self.assertIn("Skills check: 20 checked, 0 errors", result.stdout)
        default = run_all(str(DOC.parent))
        self.assertEqual(default.returncode, 0, default.stdout)
        self.assertIn("Skills check: 15 checked, 0 errors", default.stdout)


if __name__ == "__main__":
    unittest.main()
