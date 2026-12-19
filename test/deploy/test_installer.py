import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from run.deploy import install as install_local
from src import cli, config


class InstallerTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.config = self.base / "config"
        self.state = self.base / "state"
        self.data = self.base / "data"
        self.bin = self.home / ".local" / "bin"
        self._override = {
            "config_dir": self.config,
            "state_dir": self.state,
            "data_dir": self.data,
            "bin_dir": self.bin,
        }

    def tearDown(self):
        self._tmp.cleanup()


class RegistrationTest(InstallerTestBase):
    def test_opencode_absent_creates_config(self):
        server = {"type": "local", "command": ["/bin/notify-mcp", "mcp"], "disabled": False}
        result = install_local.register_opencode(self.home, server)
        path = self.home / ".config" / "opencode" / "opencode.jsonc"
        self.assertEqual(result["status"], "created")
        self.assertEqual(result["path"], str(path))
        self.assertEqual(
            json.loads(path.read_text(encoding="utf-8")),
            {"mcp": {"servers": {"notify": server}}},
        )

    def test_opencode_merges_pure_json_and_preserves_mode(self):
        path = self.home / ".config" / "opencode" / "opencode.jsonc"
        path.parent.mkdir(parents=True)
        path.write_text(
            json.dumps(
                {
                    "theme": "dark",
                    "mcp": {"servers": {"other": {"type": "local"}}},
                }
            ),
            encoding="utf-8",
        )
        os.chmod(path, 0o640)
        server = {"type": "local", "command": ["/bin/notify-mcp", "mcp"], "disabled": False}
        result = install_local.register_opencode(self.home, server)
        self.assertEqual(result["status"], "updated")
        document = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(document["theme"], "dark")
        self.assertEqual(document["mcp"]["servers"]["other"], {"type": "local"})
        self.assertEqual(document["mcp"]["servers"]["notify"], server)
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o640)
        leftovers = [p.name for p in path.parent.iterdir() if p.name != path.name]
        self.assertEqual(leftovers, [])
        again = install_local.register_opencode(self.home, server)
        self.assertEqual(again["status"], "unchanged")

    def test_opencode_skips_commented_and_invalid_json_untouched(self):
        path = self.home / ".config" / "opencode" / "opencode.jsonc"
        path.parent.mkdir(parents=True)
        cases = [
            b'// a comment\n{"mcp": {"servers": {}}}\n',
            b'{ "mcp": { "servers": {} }, /* block */ }\n',
            b'{"mcp": {"servers": ',
            b'{"mcp": {"servers": []}}\n',
        ]
        server = {"type": "local", "command": ["/bin/notify-mcp", "mcp"], "disabled": False}
        for index, raw in enumerate(cases):
            with self.subTest(index=index):
                path.write_bytes(raw)
                result = install_local.register_opencode(self.home, server)
                self.assertEqual(result["status"], "skipped")
                self.assertTrue(result.get("reason"))
                self.assertIn("Manual update required", result.get("manual", ""))
                self.assertIn(str(path), result["manual"])
                self.assertEqual(path.read_bytes(), raw)
                self.assertEqual(
                    sorted(p.name for p in path.parent.iterdir()), [path.name]
                )

    def test_claude_creates_merges_and_skips_invalid(self):
        command = ["/bin/notify-mcp", "mcp"]
        path = self.home / ".claude.json"
        result = install_local.register_claude(self.home, command)
        self.assertEqual(result["status"], "created")
        self.assertEqual(
            json.loads(path.read_text(encoding="utf-8")),
            {"mcpServers": {"notify": {"command": "/bin/notify-mcp", "args": ["mcp"]}}},
        )
        path.write_text(
            json.dumps(
                {
                    "theme": "x",
                    "mcpServers": {"other": {"command": "x", "args": []}},
                }
            ),
            encoding="utf-8",
        )
        os.chmod(path, 0o600)
        result = install_local.register_claude(self.home, command)
        self.assertEqual(result["status"], "updated")
        document = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(document["theme"], "x")
        self.assertIn("other", document["mcpServers"])
        self.assertEqual(
            document["mcpServers"]["notify"],
            {"command": "/bin/notify-mcp", "args": ["mcp"]},
        )
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(
            install_local.register_claude(self.home, command)["status"], "unchanged"
        )

        raw = b'{"mcpServers": {"broken": }}\n'
        path.write_bytes(raw)
        result = install_local.register_claude(self.home, command)
        self.assertEqual(result["status"], "skipped")
        self.assertEqual(path.read_bytes(), raw)

    def test_codex_creates_exact_block_and_is_idempotent(self):
        command = ["/bin/notify-mcp", "mcp"]
        path = self.home / ".codex" / "config.toml"
        result = install_local.register_codex(self.home, command)
        self.assertEqual(result["status"], "created")
        expected = '[mcp_servers.notify]\ncommand = "/bin/notify-mcp"\nargs = ["mcp"]\n'
        self.assertEqual(path.read_text(encoding="utf-8"), expected)
        raw = path.read_bytes()
        again = install_local.register_codex(self.home, command)
        self.assertEqual(again["status"], "unchanged")
        self.assertEqual(path.read_bytes(), raw)
        self.assertEqual(path.read_text(encoding="utf-8").count("[mcp_servers.notify]"), 1)

    def test_codex_appends_preserving_existing_and_escaping_quotes(self):
        path = self.home / ".codex" / "config.toml"
        path.parent.mkdir(parents=True)
        path.write_text(
            '# user config\nmodel = "gpt"\n\n[mcp_servers.other]\ncommand = "x"\n',
            encoding="utf-8",
        )
        command = ['C:\\Tools\\notify "x"\\notify-mcp.cmd', "mcp"]
        result = install_local.register_codex(self.home, command)
        self.assertEqual(result["status"], "updated")
        text = path.read_text(encoding="utf-8")
        self.assertIn('# user config\nmodel = "gpt"', text)
        parsed = tomllib.loads(text)
        self.assertEqual(parsed["model"], "gpt")
        self.assertEqual(parsed["mcp_servers"]["notify"]["command"], command[0])
        self.assertEqual(parsed["mcp_servers"]["notify"]["args"], ["mcp"])
        self.assertEqual(parsed["mcp_servers"]["other"]["command"], "x")
        raw = path.read_bytes()
        self.assertEqual(install_local.register_codex(self.home, command)["status"], "unchanged")
        self.assertEqual(path.read_bytes(), raw)

    def test_codex_skips_invalid_toml_untouched(self):
        path = self.home / ".codex" / "config.toml"
        path.parent.mkdir(parents=True)
        raw = b'[broken\ncommand = "\n'
        path.write_bytes(raw)
        result = install_local.register_codex(self.home, ["/bin/notify-mcp", "mcp"])
        self.assertEqual(result["status"], "skipped")
        self.assertTrue(result.get("reason"))
        self.assertEqual(path.read_bytes(), raw)


class InstallTest(InstallerTestBase):
    def _source_with_skill(self, skill_text="skill v1\n"):
        root = self.base / "source-repo"
        package = root / "src"
        (package / "data" / "skills" / "notify-mcp").mkdir(parents=True)
        (package / "__init__.py").write_text(
            '__version__ = "0.1.0"\n', encoding="utf-8"
        )
        (package / "data" / "skills" / "notify-mcp" / "SKILL.md").write_text(
            skill_text, encoding="utf-8"
        )
        (root / "pyproject.toml").write_text(
            '[project]\nname = "notify-mcp"\nversion = "0.1.0"\n', encoding="utf-8"
        )
        return root

    def test_install_creates_layout_launcher_skill_and_registrations(self):
        with mock.patch.object(install_local, "_is_windows", return_value=False):
            summary = install_local.install(
                ROOT,
                "abc123",
                sys.executable,
                home=self.home,
                paths_override=self._override,
            )
        self.assertTrue(summary["ok"])
        self.assertEqual(summary["sha"], "abc123")
        self.assertEqual(summary["version"], "0.1.0")
        self.assertEqual(summary["current"], "abc123")
        launcher = Path(summary["launcher"])
        self.assertEqual(launcher, self.bin / "notify-mcp")
        self.assertTrue(launcher.is_file())
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(launcher.stat().st_mode), 0o755)
        text = launcher.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("#!/usr/bin/env python3\n"))
        self.assertIn("DATA_DIR = Path(", text)
        self.assertIn("current", text)
        self.assertIn("versions", text)
        self.assertIn("src.cli", text)

        self.assertEqual((self.data / "current").read_text(encoding="utf-8").strip(), "abc123")
        meta = json.loads((self.state / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["source_commit"], "abc123")
        self.assertEqual(meta["version"], "0.1.0")
        self.assertEqual(meta["name"], "notify-mcp")
        self.assertIn("files", meta)
        self.assertIn("skill_files", meta)
        installed = self.data / "versions" / "abc123" / "src"
        self.assertTrue((installed / "__init__.py").is_file())
        self.assertFalse((installed / "__pycache__").exists())

        for sub in (
            "directory/recipients",
            "directory/targets",
            "directory/lists",
            "templates",
            "secrets",
        ):
            self.assertTrue((self.config / sub).is_dir(), sub)
        self.assertTrue((self.state).is_dir())
        self.assertTrue((self.config / "config" / "config.ini").is_file())
        self.assertEqual(config.load_config(self.config), config.default_config())

        skill = self.home / ".agents" / "skills" / "notify-mcp" / "SKILL.md"
        self.assertEqual(Path(summary["skill"]), skill)
        self.assertEqual(
            skill.read_text(encoding="utf-8"),
            (ROOT / "src" / "data" / "skills" / "notify-mcp" / "SKILL.md").read_text(
                encoding="utf-8"
            ),
        )
        regs = summary["registrations"]
        self.assertEqual(regs["opencode"]["status"], "created")
        self.assertEqual(regs["claude"]["status"], "created")
        self.assertEqual(regs["codex"]["status"], "created")
        opencode = json.loads(
            (self.home / ".config" / "opencode" / "opencode.jsonc").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(
            opencode["mcp"]["servers"]["notify"],
            {"type": "local", "command": [str(launcher), "mcp"], "disabled": False},
        )
        claude_doc = json.loads((self.home / ".claude.json").read_text(encoding="utf-8"))
        self.assertEqual(
            claude_doc["mcpServers"]["notify"],
            {"command": str(launcher), "args": ["mcp"]},
        )
        codex_doc = tomllib.loads(
            (self.home / ".codex" / "config.toml").read_text(encoding="utf-8")
        )
        self.assertEqual(codex_doc["mcp_servers"]["notify"]["command"], str(launcher))
        self.assertEqual(codex_doc["mcp_servers"]["notify"]["args"], ["mcp"])

        env = dict(os.environ)
        env.update(
            {
                "PATH": os.environ.get("PATH", ""),
                "HOME": str(self.home),
                "USERPROFILE": str(self.home),
                "LOCALAPPDATA": str(self.base / "localappdata"),
                "NOTIFY_MCP_CONFIG_DIR": str(self.base / "launcher-config"),
                "NOTIFY_MCP_STATE_DIR": str(self.base / "launcher-state"),
                "NOTIFY_MCP_DATA_DIR": str(self.base / "launcher-data"),
            }
        )
        if os.name != "nt":
            result = subprocess.run(
                [str(launcher), "--version"],
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), "notify-mcp 0.1.0 (dev)")
            result = subprocess.run(
                [str(launcher), "version"],
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("notify-mcp 0.1.0", result.stdout)

    def test_install_preserves_commented_opencode_and_reports_manual(self):
        opencode = self.home / ".config" / "opencode" / "opencode.jsonc"
        opencode.parent.mkdir(parents=True)
        raw = b"// keep me\n{mcp: {}}\n"
        opencode.write_bytes(raw)
        with mock.patch.object(install_local, "_is_windows", return_value=False):
            summary = install_local.install(
                ROOT,
                "abc123",
                sys.executable,
                home=self.home,
                paths_override=self._override,
            )
        self.assertTrue(summary["ok"])
        self.assertEqual(opencode.read_bytes(), raw)
        registration = summary["registrations"]["opencode"]
        self.assertEqual(registration["status"], "skipped")
        self.assertIn("Manual update required", registration["manual"])
        self.assertTrue(summary.get("manual"))
        self.assertEqual(summary["registrations"]["claude"]["status"], "created")

    def test_install_windows_launcher_and_cmd_crlf(self):
        with mock.patch.object(install_local, "_is_windows", return_value=True):
            summary = install_local.install(
                ROOT,
                "abc123",
                r"C:\Python311\python.exe",
                home=self.home,
                paths_override=self._override,
            )
        cmd_path = self.bin / "notify-mcp.cmd"
        launcher_py = self.data / "launcher.py"
        self.assertEqual(Path(summary["launcher"]), cmd_path)
        self.assertTrue(cmd_path.is_file())
        self.assertTrue(launcher_py.is_file())
        raw = cmd_path.read_bytes()
        self.assertIn(b"\r\n", raw)
        self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))
        self.assertNotIn(b"\r", raw.replace(b"\r\n", b""))
        text = raw.decode("utf-8")
        self.assertEqual(
            text,
            f'@echo off\r\n"C:\\Python311\\python.exe" "{launcher_py}" %*\r\n',
        )
        env = dict(os.environ)
        env.update(
            {
                "PATH": os.environ.get("PATH", ""),
                "HOME": str(self.home),
                "USERPROFILE": str(self.home),
                "LOCALAPPDATA": str(self.base / "localappdata"),
                "NOTIFY_MCP_CONFIG_DIR": str(self.config),
                "NOTIFY_MCP_STATE_DIR": str(self.state),
                "NOTIFY_MCP_DATA_DIR": str(self.data),
            }
        )
        result = subprocess.run(
            [sys.executable, str(launcher_py), "--version"],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("notify-mcp 0.1.0", result.stdout)
        opencode = json.loads(
            (self.home / ".config" / "opencode" / "opencode.jsonc").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(
            opencode["mcp"]["servers"]["notify"]["command"],
            [str(cmd_path), "mcp"],
        )

    def test_install_refreshes_skill_and_preserves_existing_config(self):
        source = self._source_with_skill("skill v1\n")
        with mock.patch.object(install_local, "_is_windows", return_value=False):
            install_local.install(
                source,
                "sha1",
                sys.executable,
                home=self.home,
                paths_override=self._override,
            )
        skill = self.home / ".agents" / "skills" / "notify-mcp" / "SKILL.md"
        self.assertEqual(skill.read_text(encoding="utf-8"), "skill v1\n")
        (source / "src" / "data" / "skills" / "notify-mcp" / "SKILL.md").write_text(
            "skill v2\n", encoding="utf-8"
        )
        config_file = self.config / "config" / "config.ini"
        config_file.parent.mkdir(parents=True, exist_ok=True)
        config_file.write_text("# custom\n", encoding="utf-8")
        claude_path = self.home / ".claude.json"
        claude_path.write_text(
            json.dumps({"mcpServers": {"other": {"command": "x"}}}),
            encoding="utf-8",
        )
        with mock.patch.object(install_local, "_is_windows", return_value=False):
            summary = install_local.install(
                source,
                "sha2",
                sys.executable,
                home=self.home,
                paths_override=self._override,
            )
        self.assertEqual(skill.read_text(encoding="utf-8"), "skill v2\n")
        self.assertEqual(config_file.read_text(encoding="utf-8"), "# custom\n")
        self.assertEqual(summary["registrations"]["claude"]["status"], "updated")
        claude_doc = json.loads(claude_path.read_text(encoding="utf-8"))
        self.assertIn("other", claude_doc["mcpServers"])
        self.assertEqual(
            (self.data / "current").read_text(encoding="utf-8").strip(), "sha2"
        )
        self.assertTrue((self.data / "versions" / "sha1").is_dir())

    def test_register_best_effort_on_unexpected_error(self):
        with mock.patch.object(
            install_local,
            "register_codex",
            side_effect=RuntimeError(
                "boom token=secret-value https://user:secretpass@example.invalid"
            ),
        ), mock.patch.object(install_local, "_is_windows", return_value=False):
            summary = install_local.install(
                ROOT,
                "abc123",
                sys.executable,
                home=self.home,
                paths_override=self._override,
            )
        self.assertTrue(summary["ok"])
        self.assertEqual(summary["registrations"]["codex"]["status"], "error")
        reason = summary["registrations"]["codex"]["reason"]
        self.assertIn("boom", reason)
        self.assertIn("***", reason)
        self.assertNotIn("secret-value", reason)
        self.assertNotIn("secretpass", reason)

    def test_install_rejects_missing_source(self):
        with self.assertRaises(FileNotFoundError):
            install_local.install(
                self.base / "missing",
                "abc123",
                sys.executable,
                home=self.home,
                paths_override=self._override,
            )

    def test_install_script_cli_prints_summary_json_in_temp_home(self):
        cli_home = self.base / "cli-home"
        cli_home.mkdir()
        env = dict(os.environ)
        env.update(
            {
                "PATH": os.environ.get("PATH", ""),
                "HOME": str(cli_home),
                "USERPROFILE": str(cli_home),
                "LOCALAPPDATA": str(self.base / "localappdata"),
                "NOTIFY_MCP_CONFIG_DIR": str(self.base / "cli-config"),
                "NOTIFY_MCP_STATE_DIR": str(self.base / "cli-state"),
                "NOTIFY_MCP_DATA_DIR": str(self.base / "cli-data"),
            }
        )
        result = subprocess.run(
            [
                sys.executable,
                str(ROOT / "run" / "deploy" / "install.py"),
                "--source",
                str(ROOT),
                "--sha",
                "clisha123",
                "--home",
                str(cli_home),
            ],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        summary = json.loads(result.stdout)
        self.assertTrue(summary["ok"])
        self.assertEqual(summary["sha"], "clisha123")
        self.assertTrue((self.base / "cli-data" / "current").is_file())
        self.assertEqual(
            (self.base / "cli-data" / "current").read_text(encoding="utf-8").strip(),
            "clisha123",
        )
        self.assertTrue(
            (cli_home / ".agents" / "skills" / "notify-mcp" / "SKILL.md").is_file()
        )

    def test_install_script_json_output_is_utf8_under_ascii_io_encoding(self):
        cli_home = self.base / "cli-home-Владелец"
        cli_home.mkdir()
        env = dict(os.environ)
        env.update(
            {
                "PATH": os.environ.get("PATH", ""),
                "HOME": str(cli_home),
                "USERPROFILE": str(cli_home),
                "LOCALAPPDATA": str(self.base / "localappdata"),
                "NOTIFY_MCP_CONFIG_DIR": str(self.base / "cli-config-utf8"),
                "NOTIFY_MCP_STATE_DIR": str(self.base / "cli-state-utf8"),
                "NOTIFY_MCP_DATA_DIR": str(self.base / "cli-data-utf8"),
                "PYTHONIOENCODING": "ascii",
                "PYTHONUTF8": "0",
            }
        )
        result = subprocess.run(
            [
                sys.executable,
                str(ROOT / "run" / "deploy" / "install.py"),
                "--source",
                str(ROOT),
                "--sha",
                "utf8sha123",
                "--home",
                str(cli_home),
            ],
            capture_output=True,
            env=env,
            check=False,
        )
        self.assertEqual(
            result.returncode, 0, result.stderr.decode("utf-8", "replace")
        )
        summary = json.loads(result.stdout.decode("utf-8"))
        self.assertTrue(summary["ok"])
        self.assertEqual(summary["home"], str(cli_home))


class InstallScriptTest(unittest.TestCase):
    def test_install_script_files_exist_and_bash_syntax(self):
        bash = shutil.which("bash")
        self.assertTrue((ROOT / "run" / "deploy" / "bootstrap.sh").is_file())
        self.assertTrue((ROOT / "run" / "deploy" / "bootstrap.ps1").is_file())
        if os.name == "nt":
            self.skipTest("bash syntax check runs on POSIX")
        if bash:
            result = subprocess.run(
                [bash, "-n", str(ROOT / "run" / "deploy" / "bootstrap.sh")],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.skipTest("bash is not available")

    def test_install_scripts_contain_required_urls_and_commands(self):
        shell = (ROOT / "run" / "deploy" / "bootstrap.sh").read_text(encoding="utf-8")
        self.assertIn("set -euo pipefail", shell)
        self.assertIn('REPO_URL="https://github.com/BeliedFought/notify-mcp.git"', shell)
        self.assertIn('REF="refs/heads/master"', shell)
        self.assertIn("git ls-remote", shell)
        self.assertIn("archive/${SHA}.tar.gz", shell)
        self.assertIn("run/deploy/install.py", shell)
        for cmd in ("git", "python3", "curl", "tar"):
            self.assertIn(cmd, shell)
        powershell = (ROOT / "run" / "deploy" / "bootstrap.ps1").read_text(encoding="utf-8")
        self.assertIn("git ls-remote", powershell)
        self.assertIn("Invoke-WebRequest", powershell)
        self.assertIn("Expand-Archive", powershell)
        self.assertIn("run\\deploy\\install.py", powershell)
        self.assertIn("-UseBasicParsing", powershell)

    def test_skill_frontmatter(self):
        skill = (
            ROOT
            / "src"
            / "data"
            / "skills"
            / "notify-mcp"
            / "SKILL.md"
        ).read_text(encoding="utf-8")
        self.assertTrue(skill.startswith("---\n"))
        head = skill.split("---\n", 2)[1]
        self.assertIn("name: notify-mcp", head)
        self.assertIn("description:", head)
        self.assertIn("status: stable", head)


if __name__ == "__main__":
    unittest.main()
