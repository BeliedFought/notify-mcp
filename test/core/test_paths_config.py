import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from src import config, paths


class PathsTest(unittest.TestCase):
    def test_linux_defaults(self):
        env = {"HOME": "/home/tester"}
        expected_home = Path("/home/tester")
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(paths, "_is_windows", return_value=False), \
                mock.patch.object(paths._PATH_CLASS, "home", return_value=expected_home):
            self.assertEqual(paths.config_dir(), expected_home / ".config" / "notify-mcp")
            self.assertEqual(paths.state_dir(), expected_home / ".local" / "state" / "notify-mcp")
            self.assertEqual(paths.data_dir(), expected_home / ".local" / "share" / "notify-mcp")
            self.assertEqual(paths.bin_dir(), expected_home / ".local" / "bin")

    def test_linux_xdg_vars(self):
        env = {
            "HOME": "/home/tester",
            "XDG_CONFIG_HOME": "/xdg/config",
            "XDG_STATE_HOME": "/xdg/state",
            "XDG_DATA_HOME": "/xdg/data",
        }
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(paths, "_is_windows", return_value=False):
            self.assertEqual(paths.config_dir(), Path("/xdg/config/notify-mcp"))
            self.assertEqual(paths.state_dir(), Path("/xdg/state/notify-mcp"))
            self.assertEqual(paths.data_dir(), Path("/xdg/data/notify-mcp"))
            self.assertEqual(paths.bin_dir(), Path("/home/tester") / ".local" / "bin")

    def test_explicit_overrides_win(self):
        env = {
            "HOME": "/home/tester",
            "XDG_CONFIG_HOME": "/xdg/config",
            "NOTIFY_MCP_CONFIG_DIR": "/override/config",
            "NOTIFY_MCP_STATE_DIR": "/override/state",
            "NOTIFY_MCP_DATA_DIR": "/override/data",
        }
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(paths, "_is_windows", return_value=False):
            self.assertEqual(paths.config_dir(), Path("/override/config"))
            self.assertEqual(paths.state_dir(), Path("/override/state"))
            self.assertEqual(paths.data_dir(), Path("/override/data"))
            self.assertEqual(paths.bin_dir(), Path("/home/tester/.local/bin"))

    def test_windows_paths_via_os_name(self):
        env = {"APPDATA": "/roaming", "LOCALAPPDATA": "/locals", "HOME": "/home/tester"}
        expected_config = Path("/roaming/notify-mcp")
        expected_state = Path("/locals/notify-mcp/state")
        expected_data = Path("/locals/notify-mcp")
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(os, "name", "nt"):
            self.assertTrue(paths._is_windows())
            self.assertEqual(str(paths.config_dir()), str(expected_config))
            self.assertEqual(str(paths.state_dir()), str(expected_state))
            self.assertEqual(str(paths.data_dir()), str(expected_data))
            self.assertEqual(paths.bin_dir().as_posix(), "/home/tester/.local/bin")

    def test_windows_paths_via_sys_platform(self):
        env = {"APPDATA": "/roaming", "LOCALAPPDATA": "/locals", "HOME": "/home/tester"}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(sys, "platform", "win32"):
            self.assertTrue(paths._is_windows())
            self.assertEqual(paths.config_dir(), Path("/roaming/notify-mcp"))
            self.assertEqual(paths.state_dir(), Path("/locals/notify-mcp/state"))
            self.assertEqual(paths.data_dir(), Path("/locals/notify-mcp"))
            self.assertEqual(paths.bin_dir(), Path("/home/tester/.local/bin"))

    def test_windows_local_app_data_falls_back_when_home_unavailable(self):
        with mock.patch.dict(os.environ, {"HOME": "/home/tester"}, clear=True), \
                mock.patch.object(paths, "_is_windows", return_value=True), \
                mock.patch.object(
                    paths._PATH_CLASS,
                    "home",
                    side_effect=RuntimeError("Could not determine home directory."),
                ):
            self.assertEqual(
                paths.config_dir(),
                Path("/home/tester/AppData/Roaming/notify-mcp"),
            )
            self.assertEqual(
                paths.data_dir(), Path("/home/tester/AppData/Local/notify-mcp")
            )
            self.assertEqual(
                paths.state_dir(), Path("/home/tester/AppData/Local/notify-mcp/state")
            )

    def test_explicit_overrides_win_on_windows(self):
        env = {
            "LOCALAPPDATA": "/locals",
            "NOTIFY_MCP_CONFIG_DIR": "/override/config",
            "NOTIFY_MCP_STATE_DIR": "/override/state",
            "NOTIFY_MCP_DATA_DIR": "/override/data",
        }
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(paths, "_is_windows", return_value=True):
            self.assertEqual(paths.config_dir(), Path("/override/config"))
            self.assertEqual(paths.state_dir(), Path("/override/state"))
            self.assertEqual(paths.data_dir(), Path("/override/data"))

    def test_ensure_dir_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "nested" / "dir"
            paths.ensure_dir(target)
            self.assertTrue(target.is_dir())
            if os.name != "nt":
                self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o700)
                os.chmod(target, 0o755)
                paths.secure_dir(target)
                self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o700)

    def test_ensure_private_file_and_problem(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "secret"
            paths.ensure_private_file(target, "value\n")
            self.assertEqual(target.read_text(encoding="utf-8"), "value\n")
            self.assertIsNone(paths.private_file_problem(target))
            if os.name != "nt":
                self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
                os.chmod(target, 0o644)
                problem = paths.private_file_problem(target)
                self.assertIsNotNone(problem)
                self.assertIn(str(target), problem)

    def test_private_file_problem_missing_directory_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing = root / "missing"
            self.assertIsNotNone(paths.private_file_problem(missing))
            real = root / "real"
            paths.ensure_private_file(real, "x")
            self.assertIsNotNone(paths.private_file_problem(root))
            link = root / "link"
            try:
                link.symlink_to(real)
            except (OSError, NotImplementedError):
                return
            self.assertIsNotNone(paths.private_file_problem(link))


class ConfigTest(unittest.TestCase):
    def test_default_config_exact(self):
        self.assertEqual(
            config.default_config(),
            {
                "channels": {
                    "telegram": {
                        "enabled": True,
                        "token_file": "secrets/telegram-token",
                    },
                    "mail": {
                        "enabled": True,
                        "host": "smtp.yandex.ru",
                        "port": 465,
                        "security": "ssl",
                        "username": "",
                        "from": "",
                        "password_file": "secrets/yandex-password",
                    },
                    "bitrix24": {
                        "enabled": True,
                        "webhook_file": "secrets/bitrix24-webhook",
                        "rate_limit_per_sec": 1.0,
                        "upload_folder_id": "",
                    },
                    "firefox": {
                        "enabled": True,
                        "profiles_root": "",
                        "timeout_seconds": 5,
                    },
                },
                "attachments": {
                    "allowed_roots": [],
                    "max_file_bytes": 26214400,
                    "max_total_bytes": 26214400,
                },
                "broadcast": {"rate_limit_per_sec": 1.0},
                "update": {
                    "auto": True,
                    "check_interval_hours": 6,
                    "repo_url": "https://github.com/BeliedFought/notify-mcp.git",
                    "ref": "refs/heads/master",
                },
            },
        )

    def test_default_config_is_fresh_copy(self):
        first = config.default_config()
        first["channels"]["telegram"]["enabled"] = False
        second = config.default_config()
        self.assertTrue(second["channels"]["telegram"]["enabled"])

    def test_missing_config_returns_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(config.load_config(Path(tmp)), config.default_config())

    def test_load_config_reads_canonical_ini(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_dir = root / "config"
            config_dir.mkdir()
            (config_dir / "config.ini").write_text(
                "[channels.telegram]\n"
                "enabled = false\n"
                "[channels.mail]\n"
                "port = 2525\n"
                "username = owner@yandex.ru\n"
                "[attachments]\n"
                "allowed_roots = /tmp/files, /tmp/more\n"
                "max_file_bytes = 1024\n"
                "[broadcast]\n"
                "rate_limit_per_sec = 2.5\n"
                "[update]\n"
                "auto = false\n"
                "check_interval_hours = 12\n",
                encoding="utf-8",
            )
            loaded = config.load_config(root)
            self.assertFalse(loaded["channels"]["telegram"]["enabled"])
            self.assertEqual(loaded["channels"]["mail"]["port"], 2525)
            self.assertEqual(loaded["channels"]["mail"]["host"], "smtp.yandex.ru")
            self.assertEqual(loaded["channels"]["bitrix24"]["rate_limit_per_sec"], 1.0)
            self.assertEqual(loaded["attachments"]["allowed_roots"], ["/tmp/files", "/tmp/more"])
            self.assertEqual(loaded["attachments"]["max_file_bytes"], 1024)
            self.assertEqual(loaded["attachments"]["max_total_bytes"], 26214400)
            self.assertEqual(loaded["broadcast"]["rate_limit_per_sec"], 2.5)
            self.assertFalse(loaded["update"]["auto"])
            self.assertEqual(loaded["update"]["check_interval_hours"], 12.0)
            self.assertEqual(loaded["update"]["ref"], "refs/heads/master")

    def test_load_config_rejects_bad_ini_values_and_syntax(self):
        cases = [
            ("[channels.telegram]\nenabled = yes\n", "channels.telegram.enabled"),
            ("[channels.mail]\nport = 70000\n", "channels.mail.port"),
            ("[channels.mail]\nport = abc\n", "channels.mail.port"),
            ("[broadcast]\nrate_limit_per_sec = 0\n", "broadcast.rate_limit_per_sec"),
            ("[update]\ncheck_interval_hours = 0\n", "update.check_interval_hours"),
            ("[update]\nauto = trueish\n", "update.auto"),
        ]
        for content, expected_field in cases:
            with self.subTest(content=content):
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    (root / "config").mkdir()
                    (root / "config" / "config.ini").write_text(content, encoding="utf-8")
                    with self.assertRaises(config.ConfigError) as ctx:
                        config.load_config(root)
                    self.assertIn(expected_field, str(ctx.exception))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "config.ini").write_text("[broken\n", encoding="utf-8")
            with self.assertRaises(config.ConfigError) as ctx:
                config.load_config(root)
            self.assertIn("config.ini", str(ctx.exception))

    def test_load_config_keeps_legacy_config_json_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config.json").write_text(
                json.dumps({"channels": {"telegram": {"enabled": False}}}),
                encoding="utf-8",
            )
            self.assertFalse(config.load_config(root)["channels"]["telegram"]["enabled"])

    def test_load_config_merges_per_channel(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config.json").write_text(
                json.dumps({
                    "channels": {
                        "telegram": {"enabled": False},
                        "mail": {"port": 2525, "username": "owner@yandex.ru"},
                    },
                    "attachments": {"allowed_roots": ["/tmp/files"]},
                    "update": {"auto": False},
                }),
                encoding="utf-8",
            )
            loaded = config.load_config(root)
            self.assertFalse(loaded["channels"]["telegram"]["enabled"])
            self.assertEqual(
                loaded["channels"]["telegram"]["token_file"],
                "secrets/telegram-token",
            )
            self.assertEqual(loaded["channels"]["mail"]["port"], 2525)
            self.assertEqual(loaded["channels"]["mail"]["username"], "owner@yandex.ru")
            self.assertEqual(loaded["channels"]["mail"]["host"], "smtp.yandex.ru")
            self.assertEqual(loaded["channels"]["bitrix24"]["rate_limit_per_sec"], 1.0)
            self.assertEqual(loaded["attachments"]["allowed_roots"], ["/tmp/files"])
            self.assertEqual(loaded["attachments"]["max_file_bytes"], 26214400)
            self.assertFalse(loaded["update"]["auto"])
            self.assertEqual(loaded["update"]["ref"], "refs/heads/master")

    def test_load_config_rejects_bad_shapes_and_types(self):
        cases = [
            ([], "root"),
            ({"channels": []}, "channels"),
            ({"channels": {"telegram": {"enabled": "yes"}}}, "channels.telegram.enabled"),
            ({"channels": {"mail": {"port": "465"}}}, "channels.mail.port"),
            ({"channels": {"mail": {"port": 70000}}}, "channels.mail.port"),
            ({"channels": {"bitrix24": {"rate_limit_per_sec": -1}}}, "channels.bitrix24.rate_limit_per_sec"),
            ({"attachments": {"allowed_roots": "x"}}, "attachments.allowed_roots"),
            ({"attachments": {"max_file_bytes": 1.5}}, "attachments.max_file_bytes"),
            ({"broadcast": {"rate_limit_per_sec": 0}}, "broadcast.rate_limit_per_sec"),
            ({"update": {"check_interval_hours": 0}}, "update.check_interval_hours"),
            ({"update": {"auto": "true"}}, "update.auto"),
        ]
        for payload, expected_field in cases:
            with self.subTest(payload=payload):
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    (root / "config.json").write_text(json.dumps(payload), encoding="utf-8")
                    with self.assertRaises(config.ConfigError) as ctx:
                        config.load_config(root)
                    self.assertIn(expected_field, str(ctx.exception))

    def test_bad_json_raises_config_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config.json").write_text("{bad", encoding="utf-8")
            with self.assertRaises(config.ConfigError):
                config.load_config(root)


class SecretTest(unittest.TestCase):
    def _write_secret(self, root: Path, text: str, mode: int = 0o600) -> Path:
        target = root / "secrets" / "token"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        os.chmod(target, mode)
        return target

    def test_secret_file_0600_accepted_and_trimmed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_secret(root, "  top-secret-value \n")
            value = config.resolve_secret(
                {"token_file": "secrets/token"}, "token_file", root
            )
            self.assertEqual(value, "top-secret-value")

    def test_secret_file_0644_rejected_without_value_leak(self):
        if os.name == "nt":
            self.skipTest("POSIX mode bits only")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_secret(root, "super-secret-123", 0o644)
            with self.assertRaises(config.SecretError) as ctx:
                config.resolve_secret({"token_file": "secrets/token"}, "token_file", root)
            text = str(ctx.exception)
            self.assertIn("secrets/token", text)
            self.assertNotIn("super-secret-123", text)

    def test_env_override_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_secret(root, "file-value")
            with mock.patch.dict(os.environ, {"TEST_SECRET_ENV": " env-value "}):
                value = config.resolve_secret(
                    {"token_file": "secrets/token"},
                    "token_file",
                    root,
                    env_var="TEST_SECRET_ENV",
                )
            self.assertEqual(value, "env-value")

    def test_env_override_without_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"TEST_SECRET_ENV": "env-only"}):
                value = config.resolve_secret(
                    {"token_file": "secrets/missing"},
                    "token_file",
                    Path(tmp),
                    env_var="TEST_SECRET_ENV",
                )
            self.assertEqual(value, "env-only")

    def test_missing_file_error_names_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(config.SecretError) as ctx:
                config.resolve_secret(
                    {"token_file": "secrets/missing"}, "token_file", root
                )
            self.assertIn(
                str(root / "secrets" / "missing"), str(ctx.exception)
            )

    def test_empty_secret_rejected_without_value_leak(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_secret(root, " \n\t ")
            with self.assertRaises(config.SecretError) as ctx:
                config.resolve_secret({"token_file": "secrets/token"}, "token_file", root)
            self.assertIn(str(root / "secrets" / "token"), str(ctx.exception))

    def test_directory_and_symlink_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            secret_dir = root / "secrets" / "dir"
            secret_dir.mkdir(parents=True)
            with self.assertRaises(config.SecretError):
                config.resolve_secret({"token_file": "secrets/dir"}, "token_file", root)

            real = self._write_secret(root, "value")
            link = root / "secrets" / "link"
            try:
                link.symlink_to(real)
            except (OSError, NotImplementedError):
                return
            with self.assertRaises(config.SecretError):
                config.resolve_secret({"token_file": "secrets/link"}, "token_file", root)

    def test_missing_setting_key_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(config.SecretError) as ctx:
                config.resolve_secret({}, "token_file", Path(tmp))
            self.assertIn("token_file", str(ctx.exception))

    def test_absolute_secret_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            secret = root / "abs-token"
            paths.ensure_private_file(secret, "absolute-value")
            value = config.resolve_secret(
                {"token_file": str(secret)}, "token_file", root / "other"
            )
            self.assertEqual(value, "absolute-value")


if __name__ == "__main__":
    unittest.main()
