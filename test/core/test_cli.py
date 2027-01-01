import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src import cli, mcp_server, service
from src.service import ServiceError


class CliParserTest(unittest.TestCase):
    def setUp(self):
        self.parser = cli._build_parser()

    def test_send_parser_flags_and_repeatable_options(self):
        args = self.parser.parse_args(
            [
                "send",
                "--to",
                "owner",
                "--text",
                "hello",
                "--subject",
                "Subject",
                "--url",
                "https://example.com",
                "--template",
                "welcome",
                "--var",
                "a=1",
                "--var",
                "b=x=y",
                "--channel",
                "mail-01",
                "--channel",
                "telegram-01",
                "--attach",
                "/tmp/one.txt",
                "--attach",
                "/tmp/two.txt",
            ]
        )
        self.assertEqual(args.command, "send")
        self.assertEqual(args.to, "owner")
        self.assertEqual(args.text, "hello")
        self.assertEqual(args.subject, "Subject")
        self.assertEqual(args.url, "https://example.com")
        self.assertEqual(args.template, "welcome")
        self.assertEqual(args.var_pairs, [("a", "1"), ("b", "x=y")])
        self.assertEqual(args.channels, ["mail-01", "telegram-01"])
        self.assertEqual(args.attachments, ["/tmp/one.txt", "/tmp/two.txt"])

    def test_broadcast_subcommands(self):
        preview = self.parser.parse_args(
            [
                "broadcast",
                "preview",
                "--list",
                "clients",
                "--text",
                "hello",
                "--subject",
                "S",
                "--url",
                "https://example.com",
                "--template",
                "tpl",
                "--var",
                "n=2",
                "--attach",
                "/tmp/file.txt",
            ]
        )
        self.assertEqual(preview.command, "broadcast")
        self.assertEqual(preview.broadcast_command, "preview")
        self.assertEqual(preview.list_id, "clients")
        self.assertEqual(preview.text, "hello")
        self.assertEqual(preview.subject, "S")
        self.assertEqual(preview.url, "https://example.com")
        self.assertEqual(preview.template, "tpl")
        self.assertEqual(preview.var_pairs, [("n", "2")])
        self.assertEqual(preview.attachments, ["/tmp/file.txt"])

        send = self.parser.parse_args(["broadcast", "send", "abc123"])
        self.assertEqual(send.broadcast_command, "send")
        self.assertEqual(send.broadcast_id, "abc123")

    def test_other_commands_parse(self):
        self.assertEqual(self.parser.parse_args(["validate"]).command, "validate")
        self.assertEqual(self.parser.parse_args(["check"]).command, "check")
        self.assertEqual(
            self.parser.parse_args(["list-channels"]).command, "list-channels"
        )
        self.assertEqual(
            self.parser.parse_args(["list-directory"]).command, "list-directory"
        )
        self.assertEqual(self.parser.parse_args(["mcp"]).command, "mcp")
        self.assertEqual(self.parser.parse_args(["version"]).command, "version")
        check = self.parser.parse_args(["update", "--check"])
        self.assertTrue(check.check)
        self.assertFalse(check.auto)
        auto = self.parser.parse_args(["update", "--auto"])
        self.assertTrue(auto.auto)
        default = self.parser.parse_args(["update"])
        self.assertFalse(default.check)
        self.assertFalse(default.auto)

    def test_usage_errors_exit_2(self):
        cases = [
            ["send", "--text", "hi"],
            ["send", "--to", "owner", "--var", "missing_equals"],
            ["send", "--to", "owner", "--var", "=value"],
            ["broadcast", "preview", "--text", "hi"],
            ["broadcast", "send"],
            ["broadcast"],
            ["update", "--check", "--auto"],
        ]
        for argv in cases:
            with self.subTest(argv=argv):
                with redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as ctx:
                        self.parser.parse_args(argv)
                self.assertEqual(ctx.exception.code, 2)


class CliCommandTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.config_root = self.base / "config"
        self.state_root = self.base / "state"
        self.data_root = self.base / "data"
        self.env = {
            "NOTIFY_MCP_CONFIG_DIR": str(self.config_root),
            "NOTIFY_MCP_STATE_DIR": str(self.state_root),
            "NOTIFY_MCP_DATA_DIR": str(self.data_root),
            "HOME": str(self.base / "home"),
            "USERPROFILE": str(self.base / "home"),
            "APPDATA": str(self.base / "appdata"),
        }

    def tearDown(self):
        self._tmp.cleanup()

    def run_cli(self, argv, env=None):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with mock.patch.dict(os.environ, env or self.env, clear=True):
            with redirect_stdout(stdout), redirect_stderr(stderr):
                rc = cli.main(argv)
        return rc, stdout.getvalue(), stderr.getvalue()

    def test_validate_ok_with_missing_config(self):
        rc, out, _ = self.run_cli(["validate"])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out), {"ok": True, "errors": []})

    def test_validate_reports_config_and_directory_errors(self):
        (self.config_root / "config").mkdir(parents=True)
        (self.config_root / "config" / "config.ini").write_text(
            "[broken\n", encoding="utf-8"
        )
        recipient = self.config_root / "directory" / "recipients" / "owner.json"
        recipient.parent.mkdir(parents=True, exist_ok=True)
        recipient.write_text(json.dumps({"addresses": []}), encoding="utf-8")
        rc, out, _ = self.run_cli(["validate"])
        self.assertEqual(rc, 1)
        payload = json.loads(out)
        self.assertFalse(payload["ok"])
        joined = "\n".join(payload["errors"])
        self.assertIn("config.ini", joined)
        self.assertIn("cannot read", joined)
        self.assertIn("owner.json", joined)
        self.assertIn("must not be empty", joined)

    def test_check_verifies_mcp_handshake_and_tools(self):
        rc, out, _ = self.run_cli(["check"])
        self.assertEqual(rc, 0)
        payload = json.loads(out)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["protocol_version"], mcp_server.PROTOCOL_VERSION)
        self.assertEqual(payload["server"]["name"], "notify-mcp")
        self.assertEqual(
            payload["tools"],
            [
                "list_channels",
                "list_directory",
                "send",
                "preview_broadcast",
                "send_broadcast",
            ],
        )

    def test_check_failure_returns_json_and_exit_1(self):
        failure = {"ok": False, "error": "initialize returned an error response"}
        with mock.patch.object(
            mcp_server, "verify_connection", return_value=failure
        ):
            rc, out, _ = self.run_cli(["check"])
        self.assertEqual(rc, 1)
        self.assertEqual(json.loads(out), failure)

    def test_list_channels_outputs_json(self):
        rc, out, _ = self.run_cli(["list-channels"])
        self.assertEqual(rc, 0)
        payload = json.loads(out)
        self.assertEqual(payload["channels"], [])

    def test_list_directory_outputs_json(self):
        rc, out, _ = self.run_cli(["list-directory"])
        self.assertEqual(rc, 0)
        self.assertEqual(
            json.loads(out), {"recipients": [], "targets": [], "lists": []}
        )

    def test_send_command_maps_flags_and_exit_codes(self):
        with mock.patch.object(
            service,
            "send_message",
            return_value={"ok": True, "results": [], "attachments": []},
        ) as send:
            rc, out, _ = self.run_cli(
                [
                    "send",
                    "--to",
                    "owner",
                    "--text",
                    "hello",
                    "--subject",
                    "Sub",
                    "--url",
                    "https://example.com",
                    "--template",
                    "welcome",
                    "--var",
                    "a=1",
                    "--var",
                    "b=x=y",
                    "--channel",
                    "mail-01",
                    "--channel",
                    "telegram-01",
                    "--attach",
                    "/tmp/one.txt",
                ]
            )
        self.assertEqual(rc, 0)
        self.assertTrue(json.loads(out)["ok"])
        send.assert_called_once_with(
            "owner",
            text="hello",
            subject="Sub",
            url="https://example.com",
            template="welcome",
            variables={"a": "1", "b": "x=y"},
            channels=["mail-01", "telegram-01"],
            attachments=["/tmp/one.txt"],
            format="",
        )

        with mock.patch.object(
            service, "send_message", return_value={"ok": False, "results": []}
        ):
            rc, out, _ = self.run_cli(["send", "--to", "owner", "--text", "hi"])
        self.assertEqual(rc, 1)
        self.assertFalse(json.loads(out)["ok"])

    def test_send_defaults_and_service_error(self):
        with mock.patch.object(
            service, "send_message", return_value={"ok": True, "results": []}
        ) as send:
            rc, _, _ = self.run_cli(["send", "--to", "owner", "--text", "hi"])
        self.assertEqual(rc, 0)
        send.assert_called_once_with(
            "owner",
            text="hi",
            subject="",
            url="",
            template=None,
            variables={},
            channels=None,
            attachments=None,
            format="",
        )

        with mock.patch.object(
            service,
            "send_message",
            side_effect=ServiceError(
                "unknown recipient or target id: missing; available ids: owner"
            ),
        ):
            rc, out, _ = self.run_cli(["send", "--to", "missing", "--text", "hi"])
        self.assertEqual(rc, 1)
        payload = json.loads(out)
        self.assertFalse(payload["ok"])
        self.assertIn("unknown recipient or target id", payload["error"])
        self.assertIn("owner", payload["error"])

    def test_send_unknown_id_against_empty_directory(self):
        rc, out, _ = self.run_cli(
            ["send", "--to", "owner@example.com", "--text", "hi"]
        )
        self.assertEqual(rc, 1)
        payload = json.loads(out)
        self.assertIn("unknown recipient or target id", payload["error"])

    def test_broadcast_preview_command(self):
        with mock.patch.object(
            service,
            "preview_broadcast",
            return_value={"broadcast_id": "abc", "ok": True, "destinations": []},
        ) as preview:
            rc, out, _ = self.run_cli(
                [
                    "broadcast",
                    "preview",
                    "--list",
                    "clients",
                    "--text",
                    "Hi",
                    "--subject",
                    "S",
                    "--url",
                    "https://example.com",
                    "--template",
                    "tpl",
                    "--var",
                    "n=1",
                    "--attach",
                    "/tmp/file.txt",
                ]
            )
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["broadcast_id"], "abc")
        preview.assert_called_once_with(
            "clients",
            text="Hi",
            subject="S",
            url="https://example.com",
            template="tpl",
            variables={"n": "1"},
            attachments=["/tmp/file.txt"],
            format="",
        )

        with mock.patch.object(
            service,
            "preview_broadcast",
            return_value={
                "broadcast_id": "abc",
                "ok": False,
                "errors": ["blocked"],
            },
        ):
            rc, out, _ = self.run_cli(
                ["broadcast", "preview", "--list", "clients", "--text", "Hi"]
            )
        self.assertEqual(rc, 1)
        self.assertFalse(json.loads(out)["ok"])

        with mock.patch.object(
            service,
            "preview_broadcast",
            side_effect=ServiceError("unknown list id: missing; available lists: (none)"),
        ):
            rc, out, _ = self.run_cli(
                ["broadcast", "preview", "--list", "missing", "--text", "Hi"]
            )
        self.assertEqual(rc, 1)
        self.assertIn("unknown list id", json.loads(out)["error"])

    def test_broadcast_send_command(self):
        with mock.patch.object(
            service,
            "send_broadcast",
            return_value={"ok": True, "already_sent": False, "results": []},
        ) as send:
            rc, out, _ = self.run_cli(["broadcast", "send", "abc123"])
        self.assertEqual(rc, 0)
        self.assertTrue(json.loads(out)["ok"])
        send.assert_called_once_with("abc123")

        with mock.patch.object(
            service,
            "send_broadcast",
            return_value={"ok": False, "already_sent": False, "results": []},
        ):
            rc, out, _ = self.run_cli(["broadcast", "send", "abc123"])
        self.assertEqual(rc, 1)
        self.assertFalse(json.loads(out)["ok"])

        with mock.patch.object(
            service,
            "send_broadcast",
            side_effect=ServiceError("broadcast preview not found: abc"),
        ):
            rc, out, _ = self.run_cli(["broadcast", "send", "abc"])
        self.assertEqual(rc, 1)
        self.assertIn("preview not found", json.loads(out)["error"])

    def test_mcp_calls_updater_hook_best_effort_and_serve(self):
        calls = []

        def hook():
            calls.append("hook")
            raise RuntimeError("update check failed")

        fake_updater = SimpleNamespace(maybe_spawn_auto_update=hook)
        with mock.patch.object(cli, "_load_updater", return_value=fake_updater), \
                mock.patch.object(mcp_server, "serve", return_value=0) as serve:
            rc = cli.main(["mcp"])
        self.assertEqual(rc, 0)
        self.assertEqual(calls, ["hook"])
        serve.assert_called_once_with()

    def test_mcp_without_updater_still_serves(self):
        with mock.patch.object(cli, "_load_updater", return_value=None), \
                mock.patch.object(mcp_server, "serve", return_value=7) as serve:
            rc = cli.main(["mcp"])
        self.assertEqual(rc, 7)
        serve.assert_called_once_with()

    def test_mcp_spawn_hook_failure_never_breaks_serve(self):
        with mock.patch.object(
            cli.importlib,
            "import_module",
            side_effect=ImportError("no updater"),
        ), mock.patch.object(mcp_server, "serve", return_value=0) as serve:
            rc = cli.main(["mcp"])
        self.assertEqual(rc, 0)
        serve.assert_called_once_with()

    def test_update_placeholder_without_updater(self):
        with mock.patch.object(cli, "_load_updater", return_value=None):
            for argv in (["update"], ["update", "--check"], ["update", "--auto"]):
                with self.subTest(argv=argv):
                    rc, out, _ = self.run_cli(argv)
                    self.assertEqual(rc, 1)
                    payload = json.loads(out)
                    self.assertFalse(payload["ok"])
                    self.assertIn("self-update is not available", payload["error"])

    def test_update_delegates_to_updater_when_present(self):
        update_calls = []

        def update(auto=False):
            update_calls.append(auto)
            return {"status": "skipped"}

        check_calls = []

        def check_update():
            check_calls.append(True)
            return {
                "installed": "a",
                "remote": "b",
                "update_available": True,
            }

        fake_updater = SimpleNamespace(update=update, check_update=check_update)
        with mock.patch.object(cli, "_load_updater", return_value=fake_updater):
            rc, out, _ = self.run_cli(["update", "--auto"])
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(out), {"status": "skipped"})
            rc, out, _ = self.run_cli(["update", "--check"])
            self.assertEqual(rc, 0)
            self.assertTrue(json.loads(out)["update_available"])
        self.assertEqual(update_calls, [True])
        self.assertEqual(check_calls, [True])

    def test_update_error_is_sanitized(self):
        fake_updater = SimpleNamespace(
            update=mock.Mock(side_effect=RuntimeError("token=secret-token-value"))
        )
        with mock.patch.object(cli, "_load_updater", return_value=fake_updater):
            rc, out, _ = self.run_cli(["update"])
        self.assertEqual(rc, 1)
        self.assertNotIn("secret-token-value", out)
        self.assertIn("***", out)


if __name__ == "__main__":
    unittest.main()
