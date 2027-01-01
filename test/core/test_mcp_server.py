import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src import __version__, mcp_server, service
from src.service import ServiceError


def request(request_id, method, params=None):
    message = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params is not None:
        message["params"] = params
    return json.dumps(message, ensure_ascii=False)


def notification(method, params=None):
    message = {"jsonrpc": "2.0", "method": method}
    if params is not None:
        message["params"] = params
    return json.dumps(message, ensure_ascii=False)


def tool_call(request_id, name, arguments=None):
    params = {"name": name}
    if arguments is not None:
        params["arguments"] = arguments
    return request(request_id, "tools/call", params)


def tool_text(response):
    result = response["result"]
    content = result["content"]
    assert len(content) == 1
    assert content[0]["type"] == "text"
    return json.loads(content[0]["text"])


class McpTestBase(unittest.TestCase):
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

    def run_lines(self, lines, env=None):
        payload = "\n".join(lines)
        if payload and not payload.endswith("\n"):
            payload += "\n"
        stdin = io.StringIO(payload)
        stdout = io.StringIO()
        stderr = io.StringIO()
        with mock.patch.dict(os.environ, env or self.env, clear=True):
            rc = mcp_server.serve(stdin, stdout, stderr)
        raw = stdout.getvalue()
        responses = [json.loads(line) for line in raw.splitlines() if line.strip()]
        return rc, responses, raw, stderr.getvalue()

    def write_recipient(self, id_, payload):
        path = self.config_root / "directory" / "recipients" / f"{id_}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload), encoding="utf-8")


class ProtocolTest(McpTestBase):
    def test_handshake_ping_and_tools_list_with_missing_config(self):
        rc, responses, _, stderr = self.run_lines(
            [
                "",
                "   ",
                request(1, "initialize", {"protocolVersion": "2024-11-05"}),
                notification("notifications/initialized"),
                request("ping-id", "ping"),
                request(3, "tools/list"),
            ]
        )
        self.assertEqual(rc, 0)
        self.assertEqual(stderr, "")
        self.assertEqual(len(responses), 3)

        init = responses[0]
        self.assertEqual(init["jsonrpc"], "2.0")
        self.assertEqual(init["id"], 1)
        self.assertNotIn("error", init)
        self.assertEqual(init["result"]["protocolVersion"], "2024-11-05")
        self.assertEqual(
            init["result"]["capabilities"], {"tools": {"listChanged": False}}
        )
        self.assertEqual(
            init["result"]["serverInfo"],
            {"name": "notify-mcp", "version": __version__},
        )

        self.assertEqual(responses[1], {"jsonrpc": "2.0", "id": "ping-id", "result": {}})

        tools = responses[2]["result"]["tools"]
        names = [tool["name"] for tool in tools]
        self.assertEqual(
            names,
            [
                "list_channels",
                "list_directory",
                "send",
                "preview_broadcast",
                "send_broadcast",
            ],
        )
        by_name = {tool["name"]: tool for tool in tools}
        self.assertEqual(by_name["list_channels"]["inputSchema"]["properties"], {})
        self.assertEqual(by_name["list_directory"]["inputSchema"]["properties"], {})
        for name in ("list_channels", "list_directory", "send", "preview_broadcast",
                     "send_broadcast"):
            self.assertTrue(by_name[name]["description"])
            self.assertEqual(by_name[name]["inputSchema"]["type"], "object")

        send_schema = by_name["send"]["inputSchema"]
        self.assertEqual(
            set(send_schema["properties"]),
            {
                "to",
                "text",
                "subject",
                "url",
                "format",
                "template",
                "variables",
                "channels",
                "attachments",
            },
        )
        self.assertEqual(send_schema["required"], ["to"])
        self.assertEqual(send_schema["properties"]["to"]["type"], "string")
        self.assertEqual(send_schema["properties"]["text"]["type"], "string")
        self.assertEqual(send_schema["properties"]["subject"]["type"], "string")
        self.assertEqual(send_schema["properties"]["url"]["type"], "string")
        self.assertEqual(send_schema["properties"]["template"]["type"], "string")
        self.assertEqual(send_schema["properties"]["variables"]["type"], "object")
        self.assertEqual(
            send_schema["properties"]["variables"]["additionalProperties"],
            {"type": "string"},
        )
        self.assertEqual(send_schema["properties"]["channels"]["type"], "array")
        self.assertEqual(
            send_schema["properties"]["channels"]["items"], {"type": "string"}
        )
        self.assertEqual(send_schema["properties"]["attachments"]["type"], "array")
        self.assertEqual(
            send_schema["properties"]["attachments"]["items"]["type"], "string"
        )

        preview_schema = by_name["preview_broadcast"]["inputSchema"]
        self.assertEqual(
            set(preview_schema["properties"]),
            {"list", "text", "subject", "url", "format", "template", "variables", "attachments"},
        )
        self.assertEqual(preview_schema["required"], ["list"])
        self.assertEqual(preview_schema["properties"]["list"]["type"], "string")
        self.assertEqual(preview_schema["properties"]["url"]["type"], "string")

        broadcast_schema = by_name["send_broadcast"]["inputSchema"]
        self.assertEqual(set(broadcast_schema["properties"]), {"broadcast_id"})
        self.assertEqual(broadcast_schema["required"], ["broadcast_id"])
        self.assertEqual(
            broadcast_schema["properties"]["broadcast_id"]["type"], "string"
        )

    def test_unknown_method_and_parse_error(self):
        rc, responses, _, _ = self.run_lines(
            [
                request(7, "tools/unknown"),
                "{not json",
            ]
        )
        self.assertEqual(rc, 0)
        self.assertEqual(len(responses), 2)
        self.assertEqual(responses[0]["id"], 7)
        self.assertEqual(responses[0]["error"]["code"], -32601)
        self.assertIsNone(responses[1]["id"])
        self.assertEqual(responses[1]["error"]["code"], -32700)

    def test_invalid_request_and_params(self):
        rc, responses, _, _ = self.run_lines(
            [
                "[]",
                json.dumps({"id": 1, "method": "ping"}),
                request(2, "ping", params=[1, 2]),
                request(3, "tools/call", {"arguments": {}}),
                request(4, "tools/call", {"name": "list_channels", "arguments": []}),
            ]
        )
        self.assertEqual(rc, 0)
        self.assertEqual(len(responses), 5)
        self.assertEqual(responses[0]["error"]["code"], -32600)
        self.assertEqual(responses[1]["error"]["code"], -32600)
        self.assertEqual(responses[2]["id"], 2)
        self.assertEqual(responses[2]["error"]["code"], -32602)
        self.assertEqual(responses[3]["id"], 3)
        self.assertEqual(responses[3]["error"]["code"], -32602)
        self.assertEqual(responses[4]["id"], 4)
        self.assertEqual(responses[4]["error"]["code"], -32602)

    def test_notifications_get_no_response(self):
        rc, responses, raw, _ = self.run_lines(
            [
                notification("ping"),
                notification("notifications/initialized"),
                notification("unknown/method", {"x": 1}),
                request(9, "ping"),
            ]
        )
        self.assertEqual(rc, 0)
        self.assertEqual(len(responses), 1)
        self.assertEqual(responses[0]["id"], 9)
        self.assertEqual(raw.count("\n"), 1)

    def test_internal_error_does_not_crash_server(self):
        with mock.patch.object(
            service, "list_channels_data", side_effect=RuntimeError("boom")
        ):
            rc, responses, _, _ = self.run_lines(
                [
                    request(1, "tools/call", {"name": "list_channels"}),
                    request(2, "ping"),
                ]
            )
        self.assertEqual(rc, 0)
        self.assertEqual(len(responses), 2)
        self.assertTrue(responses[0]["result"]["isError"])
        self.assertIn("boom", responses[0]["result"]["content"][0]["text"])
        self.assertEqual(responses[1]["result"], {})

    def test_binary_streams_and_invalid_utf8(self):
        stdin = io.BytesIO(
            b'{"jsonrpc":"2.0","id":1,"method":"ping"}\n\xff\xfe\n'
        )
        stdout = io.BytesIO()
        rc = mcp_server.serve(stdin, stdout, io.BytesIO())
        self.assertEqual(rc, 0)
        lines = [json.loads(line) for line in stdout.getvalue().decode("utf-8").splitlines()]
        self.assertEqual(lines[0]["result"], {})
        self.assertEqual(lines[1]["error"]["code"], -32700)


class ToolsTest(McpTestBase):
    def test_list_channels_and_directory_with_empty_config(self):
        rc, responses, raw, _ = self.run_lines(
            [
                request(1, "tools/call", {"name": "list_channels"}),
                request(
                    2,
                    "tools/call",
                    {"name": "list_directory", "arguments": {}},
                ),
            ]
        )
        self.assertEqual(rc, 0)
        self.assertEqual(len(responses), 2)
        channels_payload = tool_text(responses[0])
        self.assertEqual(channels_payload["channels"], [])
        directory_payload = tool_text(responses[1])
        self.assertEqual(
            directory_payload, {"recipients": [], "targets": [], "lists": []}
        )
        self.assertNotIn("isError", responses[0]["result"])
        self.assertNotIn("SECRET", raw)

    def test_unknown_tool_and_unknown_top_level_arguments(self):
        rc, responses, _, _ = self.run_lines(
            [
                tool_call(1, "missing_tool", {}),
                tool_call(2, "list_channels", {"extra": "x"}),
                tool_call(3, "list_directory", {"unknown": True}),
                tool_call(4, "send", {"to": "owner", "text": "hi", "bad": 1}),
            ]
        )
        self.assertEqual(rc, 0)
        for response in responses:
            result = response["result"]
            self.assertTrue(result["isError"])
            self.assertEqual(len(result["content"]), 1)
            self.assertEqual(result["content"][0]["type"], "text")
        self.assertIn("unknown tool: missing_tool", responses[0]["result"]["content"][0]["text"])
        self.assertIn("available tools", responses[0]["result"]["content"][0]["text"])
        self.assertIn("extra", responses[1]["result"]["content"][0]["text"])
        self.assertIn("unknown", responses[2]["result"]["content"][0]["text"])
        self.assertIn("bad", responses[3]["result"]["content"][0]["text"])

    def test_argument_validation_errors_are_tool_errors(self):
        rc, responses, _, _ = self.run_lines(
            [
                tool_call(1, "send", {"text": "hi"}),
                tool_call(2, "send", {"to": 123, "text": "hi"}),
                tool_call(3, "send", {"to": "owner", "variables": {"a": 1}}),
                tool_call(4, "send", {"to": "owner", "channels": "mail-01"}),
                tool_call(5, "send", {"to": "owner", "attachments": [12]}),
                tool_call(6, "preview_broadcast", {"text": "hi"}),
                tool_call(7, "send_broadcast", {}),
            ]
        )
        self.assertEqual(rc, 0)
        self.assertEqual(len(responses), 7)
        texts = []
        for response in responses:
            result = response["result"]
            self.assertTrue(result["isError"])
            texts.append(result["content"][0]["text"])
        self.assertIn("missing required argument(s) for send: to", texts[0])
        self.assertIn("must be a string", texts[1])
        self.assertIn("object of strings", texts[2])
        self.assertIn("array of strings", texts[3])
        self.assertIn("array of strings", texts[4])
        self.assertIn("missing required argument(s) for preview_broadcast: list", texts[5])
        self.assertIn("missing required argument(s) for send_broadcast: broadcast_id", texts[6])

    def test_send_unknown_id_lists_available_ids(self):
        self.write_recipient(
            "owner",
            {
                "name": "Owner",
                "addresses": [{"channel": "telegram-01", "chat_id": "12345"}],
            },
        )
        rc, responses, _, _ = self.run_lines(
            [
                tool_call(1, "send", {"to": "missing", "text": "hello"}),
                tool_call(2, "send", {"to": "owner@example.com", "text": "hello"}),
            ]
        )
        self.assertEqual(rc, 0)
        for response in responses:
            result = response["result"]
            self.assertTrue(result["isError"])
            text = result["content"][0]["text"]
            self.assertIn("unknown recipient or target id", text)
            self.assertIn("owner", text)

    def test_relative_attachment_rejected_before_any_send(self):
        self.write_recipient(
            "owner",
            {
                "addresses": [{"channel": "telegram-01", "chat_id": "12345"}],
            },
        )
        rc, responses, _, _ = self.run_lines(
            [
                tool_call(
                    1,
                    "send",
                    {"to": "owner", "text": "hello", "attachments": ["relative.txt"]},
                )
            ]
        )
        self.assertEqual(rc, 0)
        result = responses[0]["result"]
        self.assertTrue(result["isError"])
        self.assertIn("absolute", result["content"][0]["text"])

    def test_tool_exception_is_sanitized(self):
        secret_url = "https://example.bitrix24.ru/rest/1/secret-webhook-token"
        with mock.patch.object(
            service, "send_message", side_effect=ServiceError(f"failed at {secret_url}")
        ), mock.patch.object(
            service,
            "list_directory_data",
            side_effect=ServiceError("password=super-secret-value"),
        ):
            rc, responses, raw, _ = self.run_lines(
                [
                    tool_call(1, "send", {"to": "owner", "text": "hi"}),
                    tool_call(2, "list_directory", {}),
                ]
            )
        self.assertEqual(rc, 0)
        for response in responses:
            self.assertTrue(response["result"]["isError"])
        self.assertNotIn("secret-webhook-token", raw)
        self.assertNotIn("super-secret-value", raw)
        self.assertIn("***", raw)

    def test_success_json_keeps_unicode(self):
        with mock.patch.object(
            service, "list_directory_data", return_value={"name": "caf\u00e9"}
        ):
            rc, responses, raw, _ = self.run_lines(
                [tool_call(1, "list_directory")]
            )
        self.assertEqual(rc, 0)
        self.assertIn("caf\u00e9", raw)
        self.assertEqual(tool_text(responses[0]), {"name": "caf\u00e9"})

    def test_preview_and_send_broadcast_tools_pass_arguments(self):
        with mock.patch.object(
            service,
            "preview_broadcast",
            return_value={"broadcast_id": "abc", "ok": True},
        ) as preview, mock.patch.object(
            service,
            "send_broadcast",
            return_value={"ok": True, "already_sent": False, "results": []},
        ) as send_broadcast:
            rc, responses, _, _ = self.run_lines(
                [
                    tool_call(
                        1,
                        "preview_broadcast",
                        {
                            "list": "clients",
                            "text": "Hi {{ name }}",
                            "subject": "S",
                            "url": "https://example.com",
                            "template": "welcome",
                            "variables": {"n": "1"},
                            "attachments": ["/tmp/file.txt"],
                        },
                    ),
                    tool_call(2, "send_broadcast", {"broadcast_id": "abc"}),
                ]
            )
        self.assertEqual(rc, 0)
        preview.assert_called_once_with(
            "clients",
            text="Hi {{ name }}",
            subject="S",
            url="https://example.com",
            template="welcome",
            variables={"n": "1"},
            attachments=["/tmp/file.txt"],
            format="",
        )
        send_broadcast.assert_called_once_with("abc")
        self.assertEqual(tool_text(responses[0])["broadcast_id"], "abc")
        self.assertTrue(tool_text(responses[1])["ok"])

    def test_send_tool_passes_all_arguments(self):
        with mock.patch.object(
            service,
            "send_message",
            return_value={"ok": True, "results": [], "attachments": []},
        ) as send:
            rc, responses, _, _ = self.run_lines(
                [
                    tool_call(
                        1,
                        "send",
                        {
                            "to": "owner",
                            "text": "hi",
                            "subject": "sub",
                            "url": "https://example.com",
                            "template": "tpl",
                            "variables": {"k": "v"},
                            "channels": ["mail-01", "telegram-01"],
                            "attachments": ["/tmp/one.txt"],
                        },
                    )
                ]
            )
        self.assertEqual(rc, 0)
        send.assert_called_once_with(
            "owner",
            text="hi",
            subject="sub",
            url="https://example.com",
            template="tpl",
            variables={"k": "v"},
            channels=["mail-01", "telegram-01"],
            attachments=["/tmp/one.txt"],
            format="",
        )
        self.assertTrue(tool_text(responses[0])["ok"])


class SubprocessTest(McpTestBase):
    def _subprocess_env(self):
        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT)
        env.update(self.env)
        env["XDG_CONFIG_HOME"] = str(self.base / "xdg-config")
        env["XDG_STATE_HOME"] = str(self.base / "xdg-state")
        env["XDG_DATA_HOME"] = str(self.base / "xdg-data")
        return env

    def _run_server(self, lines):
        payload = "\n".join(lines) + "\n"
        result = subprocess.run(
            [sys.executable, "-m", "src", "mcp"],
            input=payload,
            capture_output=True,
            text=True,
            env=self._subprocess_env(),
            cwd=str(ROOT),
            timeout=30,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        responses = [
            json.loads(line)
            for line in result.stdout.splitlines()
            if line.strip()
        ]
        return responses, result

    def test_subprocess_handshake_and_empty_config_tools(self):
        responses, result = self._run_server(
            [
                request(1, "initialize", {"protocolVersion": "2024-11-05"}),
                notification("notifications/initialized"),
                request(2, "tools/list"),
                tool_call(3, "list_channels"),
                tool_call(4, "list_directory"),
            ]
        )
        self.assertEqual(result.stderr, "")
        self.assertEqual(len(responses), 4)
        self.assertEqual(responses[0]["result"]["serverInfo"]["name"], "notify-mcp")
        names = [tool["name"] for tool in responses[1]["result"]["tools"]]
        self.assertIn("send", names)
        channels_payload = tool_text(responses[2])
        self.assertEqual(channels_payload["channels"], [])
        self.assertEqual(
            tool_text(responses[3]),
            {"recipients": [], "targets": [], "lists": []},
        )
        self.assertNotIn("isError", responses[2]["result"])
        self.assertNotIn("isError", responses[3]["result"])

    def test_subprocess_stdio_uses_utf8_under_ascii_io_encoding(self):
        self.write_recipient(
            "owner",
            {
                "name": "Владелец",
                "addresses": [{"channel": "telegram-01", "chat_id": "12345"}],
            },
        )
        env = self._subprocess_env()
        env["PYTHONIOENCODING"] = "ascii"
        env["PYTHONUTF8"] = "0"
        env["LANG"] = "C"
        env["LC_ALL"] = "C"
        payload = "\n".join(
            [
                request("владелец", "ping"),
                tool_call(2, "list_directory", {}),
            ]
        ) + "\n"
        result = subprocess.run(
            [sys.executable, "-m", "src", "mcp"],
            input=payload.encode("utf-8"),
            capture_output=True,
            env=env,
            cwd=str(ROOT),
            timeout=30,
            check=False,
        )
        self.assertEqual(
            result.returncode, 0, result.stderr.decode("utf-8", "replace")
        )
        responses = [
            json.loads(line)
            for line in result.stdout.decode("utf-8").splitlines()
            if line.strip()
        ]
        self.assertEqual(len(responses), 2)
        self.assertEqual(responses[0]["id"], "владелец")
        self.assertEqual(responses[0]["result"], {})
        self.assertEqual(
            tool_text(responses[1])["recipients"][0]["name"], "Владелец"
        )

    def test_subprocess_send_unknown_id_and_malformed_json(self):
        self.write_recipient(
            "owner",
            {
                "name": "Owner",
                "addresses": [{"channel": "telegram-01", "chat_id": "12345"}],
            },
        )
        responses, _ = self._run_server(
            [
                request(1, "initialize", {}),
                tool_call(2, "send", {"to": "missing", "text": "hello"}),
                "{broken json",
                request(3, "ping"),
            ]
        )
        self.assertEqual(len(responses), 4)
        self.assertEqual(responses[0]["id"], 1)
        send_result = responses[1]["result"]
        self.assertTrue(send_result["isError"])
        text = send_result["content"][0]["text"]
        self.assertIn("missing", text)
        self.assertIn("owner", text)
        self.assertEqual(responses[2]["error"]["code"], -32700)
        self.assertEqual(responses[3]["result"], {})


class ConnectionCheckTest(unittest.TestCase):
    def test_verify_connection_succeeds_against_own_server(self):
        with tempfile.TemporaryDirectory() as tmp_name:
            tmp = Path(tmp_name)
            env = {
                "NOTIFY_MCP_CONFIG_DIR": str(tmp / "config"),
                "NOTIFY_MCP_STATE_DIR": str(tmp / "state"),
                "NOTIFY_MCP_DATA_DIR": str(tmp / "data"),
                "HOME": str(tmp / "home"),
                "USERPROFILE": str(tmp / "home"),
                "APPDATA": str(tmp / "appdata"),
            }
            with mock.patch.dict(os.environ, env, clear=True):
                payload = mcp_server.verify_connection()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["protocol_version"], mcp_server.PROTOCOL_VERSION)
        self.assertEqual(payload["server"]["name"], "notify-mcp")
        self.assertEqual(payload["tools"], list(mcp_server._TOOL_NAMES))

    def test_verify_connection_rejects_wrong_protocol_and_missing_tools(self):
        wrong_protocol = [
            sys.executable,
            "-c",
            (
                "import json;"
                "print(json.dumps({'jsonrpc': '2.0', 'id': 1, 'result': "
                "{'protocolVersion': '1999-01-01', 'serverInfo': {'name': 'notify-mcp'}}}));"
                "print(json.dumps({'jsonrpc': '2.0', 'id': 2, 'result': {'tools': []}}))"
            ),
        ]
        payload = mcp_server.verify_connection(command=wrong_protocol)
        self.assertFalse(payload["ok"])
        self.assertIn("protocol version", payload["error"])

        missing_tools = [
            sys.executable,
            "-c",
            (
                "import json;"
                "print(json.dumps({'jsonrpc': '2.0', 'id': 1, 'result': "
                "{'protocolVersion': '2024-11-05', 'serverInfo': {'name': 'notify-mcp'}}}));"
                "print(json.dumps({'jsonrpc': '2.0', 'id': 2, 'result': {'tools': []}}))"
            ),
        ]
        payload = mcp_server.verify_connection(command=missing_tools)
        self.assertFalse(payload["ok"])
        self.assertIn("tool names", payload["error"])

    def test_verify_connection_rejects_malformed_output_and_nonzero_exit(self):
        malformed = [sys.executable, "-c", "print('not-json')"]
        payload = mcp_server.verify_connection(command=malformed)
        self.assertFalse(payload["ok"])
        self.assertIn("malformed response", payload["error"])

        crashing = [
            sys.executable,
            "-c",
            "import sys; sys.stderr.write('boom\\n'); sys.exit(3)",
        ]
        payload = mcp_server.verify_connection(command=crashing)
        self.assertFalse(payload["ok"])
        self.assertIn("exited with code 3", payload["error"])
        self.assertIn("boom", payload["error"])

    def test_verify_connection_rejects_response_to_notification(self):
        rogue = [
            sys.executable,
            "-c",
            (
                "import json;"
                "print(json.dumps({'jsonrpc': '2.0', 'id': 1, 'result': "
                "{'protocolVersion': '2024-11-05', 'serverInfo': {'name': 'notify-mcp'}}}));"
                "print(json.dumps({'jsonrpc': '2.0', 'result': {}}));"
                "print(json.dumps({'jsonrpc': '2.0', 'id': 2, 'result': {'tools': []}}))"
            ),
        ]
        payload = mcp_server.verify_connection(command=rogue)
        self.assertFalse(payload["ok"])
        self.assertIn("notification", payload["error"])


if __name__ == "__main__":
    unittest.main()
