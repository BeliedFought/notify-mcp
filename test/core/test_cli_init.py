import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src import cli, config


class CliTest(unittest.TestCase):
    def _env(self, tmp: Path) -> dict[str, str]:
        return {
            "NOTIFY_MCP_CONFIG_DIR": str(tmp / "config"),
            "NOTIFY_MCP_STATE_DIR": str(tmp / "state"),
            "NOTIFY_MCP_DATA_DIR": str(tmp / "data"),
            "HOME": str(tmp / "home"),
        }

    def test_init_creates_layout_and_default_config(self):
        with tempfile.TemporaryDirectory() as tmp_name:
            tmp = Path(tmp_name)
            with mock.patch.dict(os.environ, self._env(tmp), clear=True):
                with redirect_stdout(io.StringIO()):
                    rc = cli.main(["init"])
            self.assertEqual(rc, 0)
            config_root = tmp / "config"
            ini = (config_root / "config" / "config.ini").read_text(encoding="utf-8")
            self.assertIn("[counters]", ini)
            self.assertIn("mail = 0", ini)
            self.assertNotIn("[channels.", ini)
            self.assertEqual(config.load_config(config_root), config.default_config())
            for sub in ("directory/recipients", "directory/targets", "directory/lists",
                        "templates", "secrets"):
                self.assertTrue((config_root / sub).is_dir(), sub)
            self.assertTrue((tmp / "state").is_dir())
            if os.name != "nt":
                for path in (config_root / "secrets", tmp / "state"):
                    self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o700)

    def test_init_is_idempotent_and_preserves_existing_config(self):
        with tempfile.TemporaryDirectory() as tmp_name:
            tmp = Path(tmp_name)
            config_root = tmp / "config"
            config_root.mkdir(parents=True)
            existing = b'[channels.telegram-01]\nenabled = false\n'
            (config_root / "config").mkdir(parents=True)
            (config_root / "config" / "config.ini").write_bytes(existing)
            with mock.patch.dict(os.environ, self._env(tmp), clear=True):
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(cli.main(["init"]), 0)
                    self.assertEqual(cli.main(["init"]), 0)
            self.assertEqual((config_root / "config" / "config.ini").read_bytes(), existing)
            self.assertTrue((config_root / "directory" / "recipients").is_dir())
            self.assertTrue((config_root / "secrets").is_dir())
            self.assertTrue((tmp / "state").is_dir())

    def test_version_output(self):
        with tempfile.TemporaryDirectory() as tmp_name:
            tmp = Path(tmp_name)
            with mock.patch.dict(os.environ, self._env(tmp), clear=True):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = cli.main(["version"])
            self.assertEqual(rc, 0)
            self.assertEqual(buf.getvalue().strip(), "notify-mcp 0.1.0 (dev)")

    def test_version_reports_installed_sha(self):
        with tempfile.TemporaryDirectory() as tmp_name:
            tmp = Path(tmp_name)
            (tmp / "state").mkdir(parents=True)
            (tmp / "state" / "state.json").write_text(
                '{"source_commit": "abc123"}', encoding="utf-8"
            )
            with mock.patch.dict(os.environ, self._env(tmp), clear=True):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = cli.main(["version"])
            self.assertEqual(rc, 0)
            self.assertEqual(buf.getvalue().strip(), "notify-mcp 0.1.0 (sha abc123)")

    def test_module_entry_version(self):
        with tempfile.TemporaryDirectory() as tmp_name:
            tmp = Path(tmp_name)
            env = dict(os.environ)
            env.update(self._env(tmp))
            env["PYTHONPATH"] = str(ROOT)
            result = subprocess.run(
                [sys.executable, "-m", "src", "version"],
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "notify-mcp 0.1.0 (dev)")

    def test_json_output_is_utf8_under_ascii_io_encoding(self):
        with tempfile.TemporaryDirectory() as tmp_name:
            tmp = Path(tmp_name)
            recipient = (
                tmp / "config" / "directory" / "recipients" / "owner.json"
            )
            recipient.parent.mkdir(parents=True)
            recipient.write_text(
                json.dumps(
                    {
                        "name": "Владелец",
                        "addresses": [{"channel": "telegram-01", "chat_id": "12345"}],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            env = dict(os.environ)
            env.update(self._env(tmp))
            env["PYTHONPATH"] = str(ROOT)
            env["PYTHONIOENCODING"] = "ascii"
            env["PYTHONUTF8"] = "0"
            result = subprocess.run(
                [sys.executable, "-m", "src", "list-directory"],
                capture_output=True,
                env=env,
                check=False,
            )
        self.assertEqual(
            result.returncode, 0, result.stderr.decode("utf-8", "replace")
        )
        payload = json.loads(result.stdout.decode("utf-8"))
        self.assertEqual(payload["recipients"][0]["name"], "Владелец")

    def test_source_tree_has_no_runtime_dependencies(self):
        import tomllib

        data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertEqual(data["project"]["requires-python"], ">=3.11")
        self.assertEqual(data["project"].get("dependencies", []), [])

    def test_unknown_command_exits_2(self):
        with self.assertRaises(SystemExit) as ctx:
            cli.main(["does-not-exist"])
        self.assertEqual(ctx.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
