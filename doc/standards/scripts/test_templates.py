#!/usr/bin/env python3
"""Unit tests for the templates in doc/standards/templates/.

The templates are copied into a scratch project (a `src` package with a stub
`dotenv`), so nothing is imported in place and nothing is written under
doc/standards/. The deploy templates run against a fake `uv` on PATH. The
scratch project lives in a temporary directory.
"""

import configparser
import contextlib
import importlib
import io
import json
import locale
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import types
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True

TEMPLATES = Path(__file__).resolve().parents[1] / "templates"
PYTHON_TEMPLATES = ("config.py", "exceptions.py", "logger.py", "localization.py", "progress.py")


class ScratchProject:
    """A temporary project with the templates copied into src/."""

    def __init__(self, tmp: str) -> None:
        self.root = Path(tmp) / "proj"
        (self.root / "src").mkdir(parents=True)
        (self.root / "src" / "__init__.py").write_text("", encoding="utf-8")
        (self.root / "config").mkdir()
        for name in PYTHON_TEMPLATES:
            shutil.copy(TEMPLATES / name, self.root / "src" / name)
        self._previous_path = list(sys.path)
        self._previous_dotenv = sys.modules.get("dotenv")

    def write_config(self, text: str) -> None:
        (self.root / "config" / "config.ini").write_text(text, encoding="utf-8")

    def write_catalog(self, table: dict, default_lang: str = "en") -> None:
        (self.root / "config" / "translations.json").write_text(
            json.dumps({"meta": {"default_lang": default_lang}, "translations": table}),
            encoding="utf-8",
        )

    def load(self, name: str):
        """Import src.<name> fresh: every cached src module is dropped first."""
        for key in [item for item in sys.modules if item == "src" or item.startswith("src.")]:
            del sys.modules[key]
        sys.path.insert(0, str(self.root))
        # python-dotenv is a project dependency; the template only needs load_dotenv to exist.
        sys.modules["dotenv"] = types.ModuleType("dotenv")
        sys.modules["dotenv"].load_dotenv = lambda *args, **kwargs: None
        return importlib.import_module(f"src.{name}")

    def close(self) -> None:
        for key in [item for item in sys.modules if item == "src" or item.startswith("src.")]:
            del sys.modules[key]
        sys.path[:] = self._previous_path
        if self._previous_dotenv is None:
            sys.modules.pop("dotenv", None)
        else:
            sys.modules["dotenv"] = self._previous_dotenv


class TemplateProjectCase(unittest.TestCase):
    """Base: one scratch project per test."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = ScratchProject(self._tmp.name)
        self.project.load("config")  # src.config is imported by the other templates

    def report_output(self, function, *args, **kwargs) -> str:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            function(*args, **kwargs)
        return out.getvalue()


class LoggerTemplateTests(TemplateProjectCase):
    """logger.py: traceback with masking, result classes, key column, file_level, rotation."""

    def setUp(self) -> None:
        super().setUp()
        self.logger_template = self.project.load("logger")

    def new_logger(self, name: str, mode: str = "report", color: str = "always"):
        log_dir = self.project.root / "log" / name
        return self.logger_template.get_logger(name, log_dir, mode=mode, color=color), log_dir

    def test_exception_appends_a_masked_traceback(self):
        logger, log_dir = self.new_logger("trace")
        try:
            raise ValueError("password=hunter2 rejected for user")
        except ValueError:
            logger.exception("Failed to process record %s", 7)
        text = next(log_dir.glob("log_trace_*.log")).read_text(encoding="utf-8")
        lines = text.splitlines()
        self.assertTrue(lines[0].endswith("[!] Failed to process record 7"), lines[0])
        self.assertTrue(
            any(line.startswith("Traceback (most recent call last)") for line in lines[1:]), text
        )
        self.assertTrue(
            any("ValueError: password=*** rejected for user" in line for line in lines[1:]), text
        )
        self.assertNotIn("hunter2", text)

    def test_result_color_follows_the_class_and_the_role_of_the_command(self):
        template = self.logger_template
        green = "\033[32m{0}\033[0m"
        red = "\033[31m{0}\033[0m"
        yellow = "\033[33m{0}\033[0m"
        label = "\033[2mResult          \033[0m"
        self.new_logger("color")
        cases = {
            "UP": f"  {label}{green.format('UP')}",
            "UP in 5 s": f"  {label}{green.format('UP')} in 5 s",
            "ALREADY": f"  {label}{green.format('ALREADY')}",
            "NOT RUNNING": f"  {label}{green.format('NOT RUNNING')}",
            "NOT RUNNING since boot": f"  {label}{green.format('NOT RUNNING')} since boot",
            "PLANNED": f"  {label}{green.format('PLANNED')}",
            "FAILED port closed": f"  {label}{red.format('FAILED')} port closed",
            "SKIPPED": f"  {label}{yellow.format('SKIPPED')}",
            "CUSTOM": f"  {label}CUSTOM",
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(
                    self.report_output(template.report_result, value).rstrip("\n"), expected
                )
        self.assertEqual(
            self.report_output(template.report_result, "DOWN").rstrip("\n"),
            f"  {label}{red.format('DOWN')}",
        )
        self.assertEqual(
            self.report_output(template.report_result, "DOWN", role="success").rstrip("\n"),
            f"  {label}{green.format('DOWN')}",
        )
        self.assertEqual(
            self.report_output(template.report_result, "DOWN", role="failure").rstrip("\n"),
            f"  {label}{red.format('DOWN')}",
        )
        self.assertEqual(
            self.report_output(template.report_result, "OK", role="neutral").rstrip("\n"),
            f"  {label}OK",
        )
        with self.assertRaises(ValueError):
            template.report_result("UP", role="unknown")

    def test_result_label_is_localizable(self):
        template = self.logger_template
        self.new_logger("label", color="never")
        self.assertEqual(
            self.report_output(template.report_result, "UP", label="Результат").rstrip("\n"),
            "  Результат       UP",
        )

    def test_key_column_width_and_long_keys(self):
        template = self.logger_template
        self.assertEqual(template.KEY_WIDTH, 16)
        self.new_logger("keys", color="always")
        dim = "\033[2m{0}\033[0m"
        self.assertEqual(
            self.report_output(template.report_kv, "Service", "up").rstrip("\n"),
            f"  {dim.format('Service         ')}up",
        )
        self.assertEqual(
            self.report_output(template.report_kv, "A very long label here", "x").rstrip("\n"),
            f"  {dim.format('A very long label here')}x",
        )
        self.assertEqual(
            self.report_output(template.report_step, 3, 12, "Step", "done").rstrip("\n"),
            f"  [03/12] {dim.format('Step            ')}done",
        )
        self.new_logger("plainkeys", mode="plain", color="never")
        self.assertEqual(self.report_output(template.report_kv, "Service", "up"), "")

    def test_log_file_only_obeys_file_level(self):
        self.project.write_config("[logging]\nfile_level = ERROR\n")
        logger_template = self.project.load("logger")
        logger, log_dir = self.new_logger("level")
        logger.info("hidden info")
        logger_template.log_file_only(logger, "hidden audit info", logger_template.logging.INFO)
        logger_template.log_file_only(logger, "kept audit error", logger_template.logging.ERROR)
        text = next(log_dir.glob("log_level_*.log")).read_text(encoding="utf-8")
        self.assertIn("kept audit error", text)
        self.assertNotIn("hidden", text)

    def test_keep_last_counts_the_new_file(self):
        self.project.write_config("[logging]\nkeep_last = 2\n")
        logger_template = self.project.load("logger")
        log_dir = self.project.root / "log" / "rotate"
        log_dir.mkdir(parents=True)
        for index in range(3):
            old = log_dir / f"log_rotate_2020-01-0{index + 1}_00-00-00.log"
            old.write_text("old", encoding="utf-8")
            os.utime(old, (1_600_000_000 + index, 1_600_000_000 + index))
        logger_template.get_logger("rotate", log_dir, mode="plain", color="never")
        files = sorted(path.name for path in log_dir.glob("log_rotate_*.log"))
        self.assertEqual(len(files), 2, files)
        self.assertNotIn("log_rotate_2020-01-01_00-00-00.log", files)

    def test_public_api_is_declared(self):
        self.assertEqual(
            set(self.logger_template.__all__),
            {
                "SECRET_KEYS",
                "console_message",
                "get_logger",
                "log_file_only",
                "report_error",
                "report_header",
                "report_kv",
                "report_result",
                "report_step",
            },
        )


class LocalizationTemplateTests(TemplateProjectCase):
    """localization.py: locale detection without a language, plural fallback, API."""

    def setUp(self) -> None:
        super().setUp()
        self.template = self.project.load("localization")
        self.config = importlib.import_module("src.config")

    def detect(self, app_language: str, env: str, getlocale) -> str:
        config_get = self.config.config.get
        environ = {k: v for k, v in os.environ.items() if k != "LANGUAGE"}
        if env:
            environ["LANGUAGE"] = env
        with (
            mock.patch.object(
                self.config.config,
                "get",
                side_effect=lambda s, o, **kw: (
                    app_language if (s, o) == ("app", "language") else config_get(s, o, **kw)
                ),
            ),
            mock.patch.dict(os.environ, environ, clear=True),
            mock.patch.object(locale, "getlocale", return_value=getlocale),
        ):
            return self.template._detect_language()

    def test_locale_without_a_language_falls_to_english(self):
        self.assertEqual(self.detect("", "", ("C", "UTF-8")), "en")
        self.assertEqual(self.detect("", "", ("C", None)), "en")
        self.assertEqual(self.detect("", "", ("POSIX", None)), "en")
        self.assertEqual(self.detect("", "", (None, None)), "en")
        self.assertEqual(
            self.detect("", "C.UTF-8", ("ru_RU", "UTF-8")), "ru"
        )  # a language-less LANGUAGE falls to the locale

    def test_language_part_of_a_locale_name(self):
        self.assertEqual(self.detect("", "", ("ru_RU", "UTF-8")), "ru")
        self.assertEqual(self.detect("", "ru_RU.UTF-8:en", ("C", "UTF-8")), "ru")
        self.assertEqual(self.detect("EN", "", ("ru_RU", "UTF-8")), "en")
        self.assertEqual(self.template._language_code("sr_RS.UTF-8@latin"), "sr")

    def test_plural_resolution_zero_suffix_base_key_and_missing(self):
        # Plural forms are separate keys of the catalog (project_standards.md, 04.01).
        self.project.write_catalog(
            {
                "msg.items": {"en": "{count} items", "ru": "{count} элементов"},
                "msg.items.one": {"en": "{count} item"},
                "msg.items.few": {"ru": "{count} элемента"},
                "msg.rows": {"en": "{count} rows"},
                "msg.rows.zero": {"en": "no rows"},
                "msg.en_only": {"en": "English only"},
            }
        )
        self.template.init("en")
        self.assertEqual(self.template.t("msg.items", count=3), "3 items")
        self.assertEqual(self.template.t("msg.items", count=1), "1 item")
        self.assertEqual(self.template.t("msg.rows", count=0), "no rows")
        self.assertEqual(self.template.t("msg.rows", count=4), "4 rows")
        self.template.init("ru")
        self.assertEqual(self.template.t("msg.items", count=3), "3 элемента")
        self.assertEqual(self.template.t("msg.items", count=5), "5 элементов")
        self.assertEqual(self.template.t("msg.en_only", count=3), "English only")
        self.assertEqual(self.template.t("msg.absent"), "!msg.absent!")
        self.assertEqual(self.template.t("msg.en_only"), "English only")

    def test_public_api_is_declared(self):
        self.assertEqual(set(self.template.__all__), {"init", "reload", "t"})


class ProgressTemplateTests(TemplateProjectCase):
    """progress.py: control sequences only on a terminal."""

    def setUp(self) -> None:
        super().setUp()
        self.template = self.project.load("progress")

    def run_with_stdout(self, isatty: bool, function, *args) -> str:
        stream = io.StringIO()
        stream.isatty = lambda: isatty  # type: ignore[method-assign]
        with contextlib.redirect_stdout(stream):
            function(*args)
        return stream.getvalue()

    def test_piped_stream_receives_nothing(self):
        self.assertEqual(self.run_with_stdout(False, self.template.update_progress, "50%"), "")
        self.assertEqual(self.run_with_stdout(False, self.template.clear_progress), "")

    def test_terminal_receives_the_progress_line_and_the_erase_sequence(self):
        self.assertEqual(self.run_with_stdout(True, self.template.update_progress, "50%"), "\r50%")
        self.assertEqual(self.run_with_stdout(True, self.template.clear_progress), "\r\033[K")

    def test_public_api_is_declared(self):
        self.assertEqual(set(self.template.__all__), {"clear_progress", "update_progress"})


class ConfigTemplateTests(TemplateProjectCase):
    """config.py: public API, root and parser contract without a config file."""

    def test_contract_without_config_and_env(self):
        config = importlib.import_module("src.config")
        self.assertEqual(
            set(config.__all__),
            {"APP_NAME", "APP_VERSION", "CONFIG_PATH", "ENV_PATH", "PROJECT_ROOT", "config"},
        )
        self.assertEqual(config.PROJECT_ROOT, self.project.root)
        self.assertEqual(config.APP_NAME, "")
        self.assertEqual(config.APP_VERSION, "dev")
        config.config.read_string("[x]\nk = v ; a semicolon comment\n")
        self.assertEqual(config.config.get("x", "k"), "v")
        self.assertFalse(config.ENV_PATH.exists())

    def test_ini_is_read_from_the_project_root(self):
        self.project.write_config("[app]\nname = demo\nversion = 1.2.3\n")
        config = self.project.load("config")
        self.assertEqual((config.APP_NAME, config.APP_VERSION), ("demo", "1.2.3"))
        self.assertIsInstance(config.config, configparser.ConfigParser)


class TemplateSourceTests(unittest.TestCase):
    """The template files themselves: every Python template parses and declares __all__."""

    def test_every_python_template_declares_all_and_parses(self):
        for name in PYTHON_TEMPLATES:
            with self.subTest(name=name):
                source = (TEMPLATES / name).read_text(encoding="utf-8")
                compile(source, name, "exec")
                self.assertIn("__all__ = [", source)
                self.assertLessEqual(max(len(line) for line in source.splitlines()), 100)

    def test_templates_are_untouched_by_the_tests(self):
        tracked = sorted(path.name for path in TEMPLATES.glob("*.py"))
        self.assertEqual(
            tracked,
            [
                "agent_output.py",
                "config.py",
                "exceptions.py",
                "install.py",
                "localization.py",
                "logger.py",
                "preflight.py",
                "progress.py",
                "update.py",
            ],
        )
        self.assertFalse((TEMPLATES / "__pycache__").exists())


if __name__ == "__main__":
    unittest.main()


class ExceptionsTemplateTests(TemplateProjectCase):
    """exceptions.py: one base class, subclasses that derive from it."""

    def test_hierarchy_and_public_api(self):
        template = self.project.load("exceptions")
        self.assertEqual(set(template.__all__), {"ConfigError", "ProjectError", "ValidationError"})
        for name in ("ConfigError", "ValidationError"):
            self.assertTrue(issubclass(getattr(template, name), template.ProjectError), name)
        self.assertTrue(issubclass(template.ProjectError, Exception))
        try:
            try:
                raise ValueError("cause")
            except ValueError as err:
                raise template.ConfigError("settings unusable") from err
        except template.ProjectError as err:
            self.assertEqual(str(err), "settings unusable")
            self.assertIsInstance(err.__cause__, ValueError)
        else:
            self.fail("a domain error is caught through the base class")


class IgnoreTemplateTests(unittest.TestCase):
    """gitignore.template and the hub .gitignore: zones, harness state, plugin code."""

    IGNORED = (
        "data/cache/x",
        ".opencode/settings.json",
        ".superpowers/sdd/x",
        ".opencode/plugins/x/node_modules/y/index.js",
        "web/var/a.log",
        "log/x.log",
        "tmp/a",
        ".trash/a",
        "doc/specs/.arch/x.md",
        "data/memory/.arch/ledger-20261120.md",
        "doc/agent_questions/q.md",
        "__pycache__/x.pyc",
        "sessions/2026-07-21_setup-db/data/mart.sqlite",
        "sessions/cli/u/2026-08-11_x/data/report.pdf",
        "doc/change_requests/2026-07-21_x/data/state.json",
        "sessions/2026-07-21_x/log/run_x.log",
        "sessions/2026-07-21_x/doc/agent_questions/questions_2026-07-21_10-00.md",
        "sessions/2026-07-21_x/data/cache/a.json",
        "2026-07-21_setup-db/data/mart.sqlite",
        "data/lessons.md",
        "data/knowledge/cache/x",
        "data/knowledge/other.md",
        "data/knowledge/sub/lessons.md",
        "sessions/2026-07-21_setup-db/data/knowledge/cache/x",
        "sessions/2026-07-21_setup-db/data/knowledge/other.md",
        "sessions/2026-07-21_setup-db/data/knowledge/sub/lessons.md",
    )
    TRACKED = (
        "data/memory/memory.md",
        "data/registries/debts.md",
        "data/skills/pl-x/SKILL.md",
        "data/state/x.json",
        ".opencode/plugins/x/tool.ts",
        "src/data/skills/x/SKILL.md",
        "log/.gitkeep",
        "doc/agent_questions/.gitkeep",
        "state/packaged-skills.json",
        "sessions/2026-07-21_x/SESSION.md",
        "sessions/2026-07-21_x/doc/specs/spec_x.md",
        "sessions/2026-07-21_x/data/memory/memory.md",
        "sessions/2026-07-21_x/data/registries/debts.md",
        "sessions/2026-07-21_x/data/state/s.json",
        "sessions/2026-07-21_x/data/skills/pl-x/SKILL.md",
        "sessions/2026-07-21_x/log/.gitkeep",
        "sessions/2026-07-21_x/doc/agent_questions/.gitkeep",
        "sessions/setup-db/data/mart.sqlite",
        "data/knowledge/lessons.md",
        "sessions/2026-07-21_setup-db/data/knowledge/lessons.md",
    )

    @unittest.skipUnless(shutil.which("git"), "git required for the ignore fixture")
    def test_template_rules_in_a_fresh_repository(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            shutil.copy(TEMPLATES / "gitignore.template", root / ".gitignore")
            for relative in self.IGNORED:
                with self.subTest(relative=relative):
                    result = subprocess.run(
                        ["git", "-C", str(root), "check-ignore", "-q", relative], check=False
                    )
                    self.assertEqual(result.returncode, 0, relative)
            for relative in self.TRACKED:
                with self.subTest(relative=relative):
                    result = subprocess.run(
                        ["git", "-C", str(root), "check-ignore", "-q", relative], check=False
                    )
                    self.assertEqual(result.returncode, 1, relative)

    def test_hub_mirror_follows_the_template(self):
        hub = Path(__file__).resolve().parents[3]
        if not (hub / "doc" / "skills" / "_index_skills_hub.md").is_file():
            self.skipTest("hub-only layout")
        self.assertEqual(
            (hub / ".gitignore").read_bytes(), (TEMPLATES / "gitignore.template").read_bytes()
        )


DEPLOY_TEMPLATES = ("install.py", "update.py")
FAKE_UV = """#!/usr/bin/env bash
echo "$*" >> "$FAKE_UV_LOG"
case "$1 $2" in
  "tool list")
    if [ -f "$FAKE_UV_INSTALLED" ]; then echo "demo-tool v0.1.0"; echo "- /x/demo-tool"; fi
    echo "other-tool v9.0.0"
    ;;
  "tool install") touch "$FAKE_UV_INSTALLED"; echo "installed $3" ;;
  "cache clean") ;;
  "lock --check")
    if [ -f "$FAKE_UV_LOCK_STALE" ]; then echo "the lockfile needs to be updated"; exit 1; fi
    exit 0 ;;
esac
"""

POSIX_BASH = unittest.skipUnless(
    os.name == "posix" and shutil.which("bash"), "deploy templates run with a bash fake uv on POSIX"
)


class DeployProject:
    """A scratch project with the deploy templates copied and their constants substituted."""

    def __init__(self, tmp: str) -> None:
        base = Path(tmp)
        self.root = base / "proj"
        self.home = base / "home"
        self.bin = base / "bin"
        self.log = base / "uv.log"
        self.installed_flag = base / "uv.installed"
        self.stale_lock_flag = base / "uv.lock.stale"
        for directory in (self.root / "run" / "deploy", self.root / "config", self.home, self.bin):
            directory.mkdir(parents=True)
        uv = self.bin / "uv"
        uv.write_text(FAKE_UV, encoding="utf-8")
        uv.chmod(0o755)
        for name in DEPLOY_TEMPLATES:
            text = (TEMPLATES / name).read_text(encoding="utf-8")
            text = text.replace('TOOL_NAME = "tool-name"', 'TOOL_NAME = "demo-tool"')
            text = text.replace(
                '"<OS_CONFIG_ENV>", "<OS_CONFIG_DEFAULT>"',
                f'"DEMO_CONFIG_HOME", "{self.home / ".config"}"',
            )
            text = text.replace(
                'UV_INSTALL_HINT = "<UV_INSTALL_HINT>"', 'UV_INSTALL_HINT = "Install uv."'
            )
            text = text.replace('PATH_HINT = "<PATH_HINT>"', 'PATH_HINT = "~/.local/bin"')
            (self.root / "run" / "deploy" / name).write_text(text, encoding="utf-8")
        (self.root / "pyproject.toml").write_text(
            '[project]\nname = "demo-tool"\nversion = "0.1.0"\n', encoding="utf-8"
        )
        (self.root / "config" / "config.ini.example").write_text(
            "[app]\nname =\nversion = 0.1.0\n\n[db]\nserver =\n", encoding="utf-8"
        )
        (self.root / ".env.example").write_text("SECRET=\n", encoding="utf-8")
        self.app_dir = self.home / ".config" / "demo-tool"
        self.skills_root = self.home / ".agents" / "skills"

    def add_skill(self, name: str = "demo-skill") -> None:
        skill = self.root / "src" / "data" / "skills" / name
        (skill / "scripts").mkdir(parents=True)
        (skill / "SKILL.md").write_text("demo\n", encoding="utf-8")
        (skill / "scripts" / "run.sh").write_text("#!/bin/sh\n", encoding="utf-8")
        (skill / "scripts" / "run.sh").chmod(0o755)
        (skill / "scripts" / "__pycache__").mkdir()
        (skill / "scripts" / "__pycache__" / "x.pyc").write_bytes(b"\x00")

    def run(
        self, script: str, *args: str, cwd: Path | None = None, scripts_dir: Path | None = None
    ) -> subprocess.CompletedProcess:
        env = dict(
            os.environ,
            PATH=f"{self.bin}{os.pathsep}{os.environ.get('PATH', '')}",
            HOME=str(self.home),
            DEMO_CONFIG_HOME=str(self.home / ".config"),
            FAKE_UV_LOG=str(self.log),
            FAKE_UV_INSTALLED=str(self.installed_flag),
            FAKE_UV_LOCK_STALE=str(self.stale_lock_flag),
        )
        return subprocess.run(
            [
                sys.executable,
                "-B",
                str((scripts_dir or self.root / "run" / "deploy") / script),
                *args,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
            cwd=str(cwd or self.root),
            check=False,
        )

    def uv_calls(self) -> list[str]:
        return self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []

    def manifest(self) -> dict:
        return json.loads(
            (self.app_dir / "state" / "packaged-skills.json").read_text(encoding="utf-8")
        )


@POSIX_BASH
class DeployTemplateTests(unittest.TestCase):
    """install.py and update.py: validation, stage 0, atomic writes, packaged skills, archive."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = DeployProject(self._tmp.name)

    def test_unsubstituted_constants_stop_before_any_work(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copy(TEMPLATES / "install.py", Path(tmp) / "install.py")
            env = dict(os.environ, HOME=tmp)
            result = subprocess.run(
                [sys.executable, "-B", str(Path(tmp) / "install.py"), "--dry-run"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                env=env,
                check=False,
            )
        self.assertEqual(result.returncode, 1)
        self.assertIn("Template constants not substituted: TOOL_NAME, APP_DIR", result.stdout)
        self.project.installed_flag.touch()
        result = self.project.run("install.py", "--bogus")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout.strip(), "Usage: python run/deploy/install.py [--dry-run]")

    def test_install_validates_sources_and_reports_an_installed_tool(self):
        self.project.installed_flag.touch()
        result = self.project.run("install.py", "--dry-run")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("already installed. To update: python run/deploy/update.py", result.stdout)
        (self.project.root / ".env.example").unlink()
        result = self.project.run("install.py")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Template not found:", result.stdout)
        self.assertIn(".env.example", result.stdout)
        self.assertEqual(self.project.uv_calls(), ["tool list"])

    def test_install_creates_private_dirs_and_materializes_packaged_skills(self):
        self.project.add_skill()
        dry = self.project.run("install.py", "--dry-run")
        self.assertEqual(dry.returncode, 0, dry.stdout)
        self.assertIn("would create", dry.stdout)
        self.assertIn(
            "dry-run: would materialize packaged skills: 1 skill(s), 2 file(s), 0 conflict(s)",
            dry.stdout,
        )
        self.assertIn("dry-run: no changes made", dry.stdout)
        self.assertFalse(self.project.app_dir.exists())
        result = self.project.run("install.py")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(stat.S_IMODE(self.project.app_dir.stat().st_mode), 0o700)
        env_file = self.project.app_dir / ".env"
        self.assertEqual(stat.S_IMODE(env_file.stat().st_mode), 0o600)
        self.assertFalse((self.project.app_dir / "config" / "translations.json").exists())
        self.assertNotIn("Template not found", result.stdout)
        skill = self.project.skills_root / "demo-skill"
        self.assertEqual((skill / "SKILL.md").read_text(encoding="utf-8"), "demo\n")
        self.assertEqual(stat.S_IMODE((skill / "scripts" / "run.sh").stat().st_mode), 0o755)
        self.assertFalse((skill / "scripts" / "__pycache__").exists())
        manifest = self.project.manifest()
        self.assertEqual(set(manifest), {"demo-skill"})
        self.assertEqual(
            {path: entry["mode"] for path, entry in manifest["demo-skill"].items()},
            {"SKILL.md": "0644", "scripts/run.sh": "0755"},
        )
        self.assertIn(
            "Packaged skills materialized: 1 skill(s), 2 file(s), 0 conflict(s)", result.stdout
        )

    def test_update_preserves_user_files_and_recreates_package_owned_ones(self):
        self.project.add_skill()
        result = self.project.run("install.py")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        skill = self.project.skills_root / "demo-skill"
        (skill / "SKILL.md").write_text("user edit\n", encoding="utf-8")
        (skill / "notes.md").write_text("user file\n", encoding="utf-8")
        (skill / "scripts" / "run.sh").unlink()
        result = self.project.run("update.py")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((skill / "SKILL.md").read_text(encoding="utf-8"), "user edit\n")
        self.assertEqual((skill / "notes.md").read_text(encoding="utf-8"), "user file\n")
        self.assertTrue((skill / "scripts" / "run.sh").is_file())
        self.assertIn("preserved (user-owned or modified): demo-skill/SKILL.md", result.stdout)
        self.assertIn("1 skill(s), 1 file(s), 1 conflict(s)", result.stdout)
        self.assertNotIn("notes.md", self.project.manifest()["demo-skill"])

    def test_stage_zero_skips_mixed_versions_and_writes_version_only(self):
        self.project.installed_flag.touch()
        (self.project.root / "pyproject.toml").write_text(
            '[project]\nname = "demo-tool"\nversion = "dev"\n', encoding="utf-8"
        )
        (self.project.root / "config" / "config.ini").write_text(
            "[app]\nname = demo-tool\nversion = 0.2.0\n", encoding="utf-8"
        )
        result = self.project.run("update.py")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(
            "Version synchronization skipped, non-numeric version: pyproject.toml (dev)",
            result.stdout,
        )
        self.assertIn(
            'version = "dev"', (self.project.root / "pyproject.toml").read_text(encoding="utf-8")
        )
        example = (self.project.root / "config" / "config.ini.example").read_text(encoding="utf-8")
        self.assertIn("name =\n", example)
        (self.project.root / "pyproject.toml").write_text(
            '[project]\nname = "demo-tool"\nversion = "0.3.0"\n', encoding="utf-8"
        )
        (self.project.root / "uv.lock").write_text("", encoding="utf-8")
        self.project.stale_lock_flag.touch()
        result = self.project.run("update.py")
        self.assertIn("Version synchronized: 0.3.0", result.stdout)
        self.assertIn("Lock file is stale after the version write, run: uv lock", result.stdout)
        self.assertIn("uv: the lockfile needs to be updated", result.stdout)
        example = (self.project.root / "config" / "config.ini.example").read_text(encoding="utf-8")
        self.assertIn("name =\nversion = 0.3.0\n", example)
        self.assertIn(
            "name = demo-tool\nversion = 0.3.0\n",
            (self.project.root / "config" / "config.ini").read_text(encoding="utf-8"),
        )
        self.assertIn("lock --check", self.project.uv_calls())
        self.assertNotIn(
            "lock ", " ".join(call for call in self.project.uv_calls() if call != "lock --check")
        )

    def test_env_migration_writes_a_private_file_without_a_temp_left_behind(self):
        result = self.project.run("install.py")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        env_file = self.project.app_dir / ".env"
        env_file.write_text("SECRET=keep-me\nOLD_KEY=1\n", encoding="utf-8")
        result = self.project.run("update.py")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(env_file.read_text(encoding="utf-8"), "SECRET=keep-me\n")
        self.assertEqual(stat.S_IMODE(env_file.stat().st_mode), 0o600)
        self.assertEqual([path.name for path in self.project.app_dir.glob("*.tmp")], [])
        self.assertEqual([path.name for path in self.project.app_dir.glob(".*.tmp")], [])
        backups = [path.name for path in self.project.app_dir.glob(".env.bak_*")]
        self.assertEqual(len(backups), 1)

    def test_archive_layout_uses_the_wheel_and_skips_stage_zero(self):
        base = Path(self._tmp.name)
        archive = base / "archive"
        (archive / "dist" / "x").mkdir(parents=True)
        (archive / "config").mkdir()
        for name in DEPLOY_TEMPLATES:
            shutil.copy(self.project.root / "run" / "deploy" / name, archive / name)
        shutil.copy(self.project.root / "config" / "config.ini.example", archive / "config")
        shutil.copy(self.project.root / ".env.example", archive)
        wheel = archive / "dist" / "demo_tool-1.0.0-py3-none-any.whl"
        with zipfile.ZipFile(wheel, "w") as bundle:
            bundle.writestr(zipfile.ZipInfo("src/__init__.py"), "")
            bundle.writestr(zipfile.ZipInfo("src/data/skills/wheel-skill/SKILL.md"), "wheel\n")
            script = zipfile.ZipInfo("src/data/skills/wheel-skill/scripts/run.sh")
            script.external_attr = 0o755 << 16
            bundle.writestr(script, "#!/bin/sh\n")
            bundle.writestr(zipfile.ZipInfo("src/data/skills/wheel-skill/scripts/x.pyc"), "x")
        result = self.project.run("install.py", cwd=archive, scripts_dir=archive)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(f"tool install {wheel}", self.project.uv_calls())
        dry = self.project.run("update.py", "--dry-run", cwd=archive, scripts_dir=archive)
        self.assertEqual(dry.returncode, 0, dry.stdout + dry.stderr)
        self.assertIn("dry-run: archive update, repository stage 0 is skipped", dry.stdout)
        self.assertIn(f"would reinstall with: uv tool install {wheel} --force", dry.stdout)
        self.assertIn(
            "would update packaged skills: 1 skill(s), 0 file(s), 0 conflict(s)", dry.stdout
        )
        installed = self.project.skills_root / "wheel-skill"
        self.assertEqual((installed / "SKILL.md").read_text(encoding="utf-8"), "wheel\n")
        self.assertFalse((installed / "scripts" / "x.pyc").exists())
        self.assertEqual(set(self.project.manifest()), {"wheel-skill"})
        usage = self.project.run("update.py", "--bogus", cwd=archive, scripts_dir=archive)
        self.assertEqual(usage.stdout.strip(), "Usage: python update.py [--dry-run]")
        self.assertFalse((archive / "config" / "config.ini").exists())

    def test_atomic_write_creates_a_hidden_private_temp_and_syncs_it(self):
        module_spec = importlib.util.spec_from_file_location(
            "deploy_update", self.project.root / "run" / "deploy" / "update.py"
        )
        module = importlib.util.module_from_spec(module_spec)
        module_spec.loader.exec_module(module)
        target = self.project.home / ".env"
        target.write_text("OLD=1\n", encoding="utf-8")
        target.chmod(0o644)
        stale = target.with_name(".env.tmp")
        stale.write_text("stale", encoding="utf-8")
        seen: list[str] = []
        real_replace = Path.replace

        def spy_replace(self_path: Path, self_target: Path) -> Path:
            seen.append(self_path.name)
            seen.append(oct(stat.S_IMODE(self_path.stat().st_mode)))
            return real_replace(self_path, self_target)

        with (
            mock.patch.object(module.os, "fsync") as fsync,
            mock.patch.object(Path, "replace", spy_replace),
        ):
            module._atomic_write(target, "SECRET=1\n", 0o600)
        self.assertEqual(seen, [".env.tmp", "0o600"])
        fsync.assert_called_once()
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
        module._atomic_write(target, "SECRET=2\n")
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
        public = self.project.home / "config.ini"
        module._atomic_write(public, "x\n")
        self.assertEqual(stat.S_IMODE(public.stat().st_mode), 0o644)
        self.assertFalse(stale.exists())
