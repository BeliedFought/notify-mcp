import base64
import io
import json
import os
import sys
import tempfile
import traceback
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from notify_mcp import channels
from notify_mcp.attachments import Attachment, resolve_attachments
from notify_mcp.channels import bitrix24
from notify_mcp.channels.base import (
    Capabilities,
    ChannelError,
    DeliveryResult,
    Limits,
    OutboundMessage,
)
from notify_mcp.channels.bitrix24 import Bitrix24Channel, rest_call


def full_traceback_text(exc: BaseException) -> str:
    parts = traceback.format_exception(type(exc), exc, exc.__traceback__)
    cause = exc.__cause__
    while cause is not None:
        parts.extend(
            traceback.format_exception(type(cause), cause, cause.__traceback__)
        )
        cause = cause.__cause__
    return "".join(parts)


class FakeResponse:
    def __init__(self, payload=None, raw=None):
        if raw is not None:
            self.raw = raw
        else:
            self.raw = json.dumps(payload).encode("utf-8")
        self.closed = False

    def read(self):
        return self.raw

    def close(self):
        self.closed = True


class FakeTime:
    def __init__(self, now=100.0):
        self.now = now
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


class Bitrix24TestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.webhook = (
            "https://portal.example.bitrix24.ru/rest/1/secret-webhook-token/"
        )
        self.token = "secret-webhook-token"
        secrets = self.root / "secrets"
        secrets.mkdir()
        self.webhook_file = secrets / "bitrix24-webhook"
        self.webhook_file.write_text(self.webhook + "\n", encoding="utf-8")
        if os.name != "nt":
            os.chmod(self.webhook_file, 0o600)
        self.config = {
            "channels": {
                "bitrix24": {
                    "enabled": True,
                    "webhook_file": "secrets/bitrix24-webhook",
                    "rate_limit_per_sec": 1.0,
                    "upload_folder_id": "42",
                }
            }
        }
        self.channel = Bitrix24Channel()
        bitrix24._last_call_at = None

    def tearDown(self):
        bitrix24._last_call_at = None
        self._tmp.cleanup()

    def write_file(self, name: str, data: bytes) -> Attachment:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return resolve_attachments([str(path)])[0]

    def config_with(self, **overrides) -> dict:
        settings = {**self.config["channels"]["bitrix24"], **overrides}
        settings = {key: value for key, value in settings.items() if value is not _DROP}
        return {"channels": {"bitrix24": settings}}

    def send_with_fake_rest(
        self,
        responses,
        message: OutboundMessage,
        address: dict | None = None,
        config: dict | None = None,
    ):
        calls = []

        def fake_rest(webhook, method, payload, rate_limit_per_sec):
            calls.append((webhook, method, payload, rate_limit_per_sec))
            if isinstance(responses, list):
                if not responses:
                    raise AssertionError(f"unexpected rest_call: {method}")
                response = responses.pop(0)
            else:
                response = responses(method, payload)
            if isinstance(response, Exception):
                raise response
            return response

        with mock.patch(
            "notify_mcp.channels.bitrix24.rest_call", side_effect=fake_rest
        ):
            result = self.channel.send(
                address or {"channel": "bitrix24", "user_id": "42"},
                message,
                self.config if config is None else config,
                self.root,
            )
        return result, calls


_DROP = object()


class Bitrix24ContractTest(Bitrix24TestBase):
    def test_name(self):
        self.assertEqual(self.channel.name, "bitrix24")
        self.assertEqual(channels.get_channel("bitrix24").name, "bitrix24")

    def test_capabilities(self):
        self.assertEqual(
            self.channel.capabilities(),
            Capabilities(
                subject=False,
                attachments=True,
                formatting="plain",
                url=False,
            ),
        )

    def test_limits_are_20_mib_adapter_constants(self):
        config = {
            "attachments": {
                "max_file_bytes": 100,
                "max_total_bytes": 200,
            },
            **self.config,
        }
        self.assertEqual(
            self.channel.limits(config, self.root),
            Limits(
                max_file_bytes=20 * 1024 * 1024,
                max_total_bytes=20 * 1024 * 1024,
            ),
        )

    def test_validate_address(self):
        for address in (
            {"channel": "bitrix24", "user_id": "42", "active": True},
            {"user_id": "1"},
            {"user_id": " 7 "},
        ):
            with self.subTest(address=address):
                self.assertEqual(self.channel.validate_address(address), [])
        for bad in (
            {},
            {"user_id": ""},
            {"user_id": "   "},
            {"user_id": 42},
            {"user_id": None},
            "not-a-dict",
            None,
        ):
            with self.subTest(bad=bad):
                errors = self.channel.validate_address(bad)
                self.assertTrue(errors)
                if isinstance(bad, dict):
                    self.assertIn("user_id", " ".join(errors))
                else:
                    self.assertIn("object", " ".join(errors))

    def test_validate_target(self):
        for target in (
            {"channel": "bitrix24", "kind": "chat", "dialog_id": "chat123"},
            {"channel": "bitrix24", "kind": "channel", "dialog_id": "channel456"},
            {"kind": "chat", "dialog_id": " 9 "},
        ):
            with self.subTest(target=target):
                self.assertEqual(self.channel.validate_target(target), [])
        cases = [
            ({"kind": "user", "dialog_id": "1"}, "kind"),
            ({"dialog_id": "1"}, "kind"),
            ({"kind": 1, "dialog_id": "1"}, "kind"),
            ({"kind": "chat"}, "dialog_id"),
            ({"kind": "chat", "dialog_id": ""}, "dialog_id"),
            ({"kind": "chat", "dialog_id": "   "}, "dialog_id"),
            ({"kind": "channel", "dialog_id": 123}, "dialog_id"),
        ]
        for target, fragment in cases:
            with self.subTest(target=target):
                errors = self.channel.validate_target(target)
                self.assertTrue(errors)
                self.assertTrue(any(fragment in error for error in errors), errors)
        self.assertTrue(self.channel.validate_target("nope"))
        self.assertEqual(len(self.channel.validate_target({})), 2)

    def test_configuration_problem_none_when_valid(self):
        self.assertIsNone(
            self.channel.configuration_problem(self.config, self.root)
        )

    def test_configuration_problem_upload_folder_optional(self):
        for overrides in ({}, {"upload_folder_id": ""}, {"upload_folder_id": 123}):
            with self.subTest(overrides=overrides):
                config = self.config_with(**overrides)
                if "upload_folder_id" not in overrides:
                    config = self.config_with(upload_folder_id=_DROP)
                self.assertIsNone(
                    self.channel.configuration_problem(config, self.root)
                )

    def test_configuration_problem_shapes(self):
        for config in (
            {},
            {"channels": {}},
            {"channels": {"bitrix24": "nope"}},
        ):
            with self.subTest(config=config):
                self.assertIsNotNone(
                    self.channel.configuration_problem(config, self.root)
                )

    def test_configuration_problem_disabled_channel(self):
        problem = self.channel.configuration_problem(
            self.config_with(enabled=False), self.root
        )
        self.assertIn("disabled", problem)

    def test_configuration_problem_rejects_non_https_webhook(self):
        invalid_values = (
            "http://portal.example.bitrix24.ru/rest/1/secret-webhook-token/",
            "ftp://portal.example.bitrix24.ru/rest/1/secret-webhook-token/",
            "https://",
            "not-a-url",
            "https://portal.example.bitrix24.ru/rest/1/\nsecret-webhook-token/",
        )
        for value in invalid_values:
            with self.subTest(value=value):
                self.webhook_file.write_text(value, encoding="utf-8")
                if os.name != "nt":
                    os.chmod(self.webhook_file, 0o600)
                problem = self.channel.configuration_problem(self.config, self.root)
                self.assertIsNotNone(problem)
                if "https://" not in value:
                    self.assertIn("https://", problem)
                self.assertNotIn(self.token, problem)
                if len(value.strip()) > len("https://"):
                    self.assertNotIn(value.strip(), problem)

    def test_configuration_problem_missing_secret(self):
        problem = self.channel.configuration_problem(
            self.config_with(webhook_file="secrets/missing"), self.root
        )
        self.assertIsNotNone(problem)
        self.assertIn("missing", problem)
        self.assertNotIn(self.token, problem)

    def test_configuration_problem_insecure_secret_file_does_not_leak(self):
        if os.name == "nt":
            self.skipTest("POSIX permission bits only")
        os.chmod(self.webhook_file, 0o644)
        problem = self.channel.configuration_problem(self.config, self.root)
        self.assertIsNotNone(problem)
        self.assertIn("bitrix24-webhook", problem)
        self.assertNotIn(self.token, problem)

    def test_configuration_problem_blank_secret_does_not_leak(self):
        self.webhook_file.write_text(" \n", encoding="utf-8")
        problem = self.channel.configuration_problem(self.config, self.root)
        self.assertIsNotNone(problem)
        self.assertNotIn(self.token, problem)

    def test_configuration_problem_env_webhook_override(self):
        config = self.config_with(webhook_file="secrets/missing")
        with mock.patch.dict(
            os.environ, {"NOTIFY_MCP_BITRIX24_WEBHOOK": self.webhook}
        ):
            self.assertIsNone(
                self.channel.configuration_problem(config, self.root)
            )
        with mock.patch.dict(
            os.environ,
            {"NOTIFY_MCP_BITRIX24_WEBHOOK": "http://portal.example/rest/token/"},
        ):
            problem = self.channel.configuration_problem(config, self.root)
            self.assertIsNotNone(problem)
            self.assertIn("https://", problem)
            self.assertNotIn("token", problem)


class RestCallTest(Bitrix24TestBase):
    def test_posts_json_payload_to_method_url(self):
        captured = {}

        def fake_urlopen(request, timeout=None):
            captured["url"] = request.get_full_url()
            captured["method"] = request.get_method()
            captured["headers"] = dict(request.header_items())
            captured["data"] = request.data
            captured["timeout"] = timeout
            return FakeResponse({"result": {"ID": "10"}, "time": {}})

        payload = {"DIALOG_ID": "42", "MESSAGE": "hello"}
        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            result = rest_call(self.webhook, "im.message.add", payload, 1.0)
        self.assertEqual(result, {"result": {"ID": "10"}, "time": {}})
        self.assertEqual(
            captured["url"],
            "https://portal.example.bitrix24.ru/rest/1/secret-webhook-token/im.message.add",
        )
        self.assertEqual(captured["method"], "POST")
        self.assertEqual(captured["timeout"], 30)
        self.assertEqual(
            json.loads(captured["data"].decode("utf-8")),
            payload,
        )
        headers = {key.lower(): value for key, value in captured["headers"].items()}
        self.assertEqual(headers.get("content-type"), "application/json")

    def test_error_field_raises_sanitized_channel_error(self):
        error_body = {
            "error": "ACCESS_DENIED",
            "error_description": (
                f"call {self.webhook} with token {self.token} failed"
            ),
        }
        with mock.patch(
            "urllib.request.urlopen",
            return_value=FakeResponse(error_body),
        ):
            with self.assertRaises(ChannelError) as ctx:
                rest_call(self.webhook, "im.message.add", {}, 1.0)
        message = str(ctx.exception)
        self.assertIn("im.message.add", message)
        self.assertIn("failed", message)
        self.assertNotIn(self.token, message)
        self.assertNotIn("https://portal.example.bitrix24.ru", message)
        self.assertIn("***", message)
        self.assertNotIn(self.token, full_traceback_text(ctx.exception))

    def test_invalid_json_raises_channel_error(self):
        with mock.patch(
            "urllib.request.urlopen",
            return_value=FakeResponse(raw=b"not json"),
        ):
            with self.assertRaises(ChannelError) as ctx:
                rest_call(self.webhook, "im.message.add", {}, 1.0)
        self.assertIn("im.message.add", str(ctx.exception))
        self.assertNotIn(self.token, str(ctx.exception))

    def test_non_object_json_raises_channel_error(self):
        with mock.patch(
            "urllib.request.urlopen",
            return_value=FakeResponse([1, 2, 3]),
        ):
            with self.assertRaises(ChannelError) as ctx:
                rest_call(self.webhook, "im.message.add", {}, 1.0)
        self.assertIn("im.message.add", str(ctx.exception))

    def make_http_error(self, code: int, body: dict | None = None):
        raw = json.dumps(body).encode("utf-8") if body is not None else b""
        return urllib.error.HTTPError(
            self.webhook, code, f"status {code}", {}, io.BytesIO(raw)
        )

    def test_retries_429_and_5xx_at_most_twice(self):
        responses = [
            self.make_http_error(500, {"error_description": "server busy"}),
            self.make_http_error(429, {"error_description": "slow down"}),
            FakeResponse({"result": {"ok": True}}),
        ]
        urlopen = mock.Mock(side_effect=responses)
        fake_time = FakeTime(100.0)
        with mock.patch("urllib.request.urlopen", urlopen), mock.patch.object(
            bitrix24, "time", fake_time
        ):
            result = rest_call(self.webhook, "im.message.add", {}, 1e12)
        self.assertEqual(result, {"result": {"ok": True}})
        self.assertEqual(urlopen.call_count, 3)
        self.assertEqual(len(fake_time.sleeps), 2)
        self.assertTrue(all(delay > 0 for delay in fake_time.sleeps))

    def test_retry_exhaustion_raises_sanitized_error(self):
        urlopen = mock.Mock(
            side_effect=[
                self.make_http_error(
                    500, {"error_description": f"bad {self.webhook}"}
                ),
                self.make_http_error(502),
                self.make_http_error(503),
            ]
        )
        with mock.patch("urllib.request.urlopen", urlopen), mock.patch.object(
            bitrix24.time, "sleep"
        ):
            with self.assertRaises(ChannelError) as ctx:
                rest_call(self.webhook, "disk.folder.uploadfile", {}, 1e12)
        self.assertEqual(urlopen.call_count, 3)
        message = str(ctx.exception)
        self.assertIn("disk.folder.uploadfile", message)
        self.assertIn("503", message)
        self.assertNotIn(self.token, message)
        self.assertNotIn(self.token, full_traceback_text(ctx.exception))

    def test_non_retryable_http_error_raises_without_retry(self):
        urlopen = mock.Mock(
            side_effect=[
                self.make_http_error(
                    400,
                    {
                        "error": "INVALID_REQUEST",
                        "error_description": f"denied for {self.token}",
                    },
                )
            ]
        )
        with mock.patch("urllib.request.urlopen", urlopen):
            with self.assertRaises(ChannelError) as ctx:
                rest_call(self.webhook, "im.message.add", {}, 1e12)
        self.assertEqual(urlopen.call_count, 1)
        message = str(ctx.exception)
        self.assertIn("400", message)
        self.assertIn("im.message.add", message)
        self.assertNotIn(self.token, message)

    def test_network_error_raises_sanitized_channel_error(self):
        with mock.patch(
            "urllib.request.urlopen",
            side_effect=urllib.error.URLError(f"failed {self.webhook}"),
        ):
            with self.assertRaises(ChannelError) as ctx:
                rest_call(self.webhook, "im.message.add", {}, 1e12)
        message = str(ctx.exception)
        self.assertIn("im.message.add", message)
        self.assertNotIn(self.token, message)
        self.assertNotIn(self.token, full_traceback_text(ctx.exception))

    def test_os_error_raises_sanitized_channel_error(self):
        with mock.patch(
            "urllib.request.urlopen",
            side_effect=OSError(f"reset for {self.token}"),
        ):
            with self.assertRaises(ChannelError) as ctx:
                rest_call(self.webhook, "im.message.add", {}, 1e12)
        message = str(ctx.exception)
        self.assertNotIn(self.token, message)
        self.assertIsNone(ctx.exception.__cause__)

    def test_throttles_calls_in_process(self):
        fake_time = FakeTime(100.0)
        calls = []

        def fake_urlopen(request, timeout=None):
            calls.append(fake_time.now)
            return FakeResponse({"result": {"ok": True}})

        with mock.patch.object(bitrix24, "time", fake_time), mock.patch(
            "urllib.request.urlopen", side_effect=fake_urlopen
        ):
            rest_call(self.webhook, "method.one", {}, 1.0)
            rest_call(self.webhook, "method.two", {}, 1.0)
            fake_time.now += 0.25
            rest_call(self.webhook, "method.three", {}, 1.0)
        self.assertEqual(calls, [100.0, 101.0, 102.0])
        self.assertEqual(fake_time.sleeps, [1.0, 0.75])

    def test_throttle_interval_uses_rate_limit(self):
        fake_time = FakeTime(10.0)

        with mock.patch.object(bitrix24, "time", fake_time), mock.patch(
            "urllib.request.urlopen",
            return_value=FakeResponse({"result": {"ok": True}}),
        ):
            rest_call(self.webhook, "a", {}, 2.0)
            rest_call(self.webhook, "b", {}, 2.0)
        self.assertEqual(fake_time.sleeps, [0.5])

    def test_no_throttle_sleep_when_interval_elapsed(self):
        fake_time = FakeTime(10.0)

        with mock.patch.object(bitrix24, "time", fake_time), mock.patch(
            "urllib.request.urlopen",
            return_value=FakeResponse({"result": {"ok": True}}),
        ):
            rest_call(self.webhook, "a", {}, 1.0)
            fake_time.now += 5.0
            rest_call(self.webhook, "b", {}, 1.0)
        self.assertEqual(fake_time.sleeps, [])


class Bitrix24SendTest(Bitrix24TestBase):
    def test_send_user_message_payload_and_destination(self):
        result, calls = self.send_with_fake_rest(
            [{"result": {"MESSAGE_ID": 456}}],
            OutboundMessage(text="hello world"),
            address={"channel": "bitrix24", "user_id": "42"},
        )
        self.assertIsInstance(result, DeliveryResult)
        self.assertEqual(result.channel, "bitrix24")
        self.assertEqual(result.destination, "bitrix24:user:42")
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.detail, "")
        self.assertEqual(result.message_ids, ["456"])
        self.assertEqual(
            calls,
            [
                (
                    self.webhook,
                    "im.message.add",
                    {"DIALOG_ID": "42", "MESSAGE": "hello world"},
                    1.0,
                )
            ],
        )

    def test_send_uses_result_id_fallback_for_message_id(self):
        result, _ = self.send_with_fake_rest(
            [{"result": {"ID": 789}}],
            OutboundMessage(text="hello"),
        )
        self.assertEqual(result.message_ids, ["789"])

    def test_send_chat_and_channel_targets(self):
        for kind, dialog_id in (("chat", "chat123"), ("channel", "channel456")):
            with self.subTest(kind=kind):
                result, calls = self.send_with_fake_rest(
                    [{"result": {"MESSAGE_ID": "10"}}],
                    OutboundMessage(text="hello"),
                    address={
                        "channel": "bitrix24",
                        "kind": kind,
                        "dialog_id": dialog_id,
                    },
                )
                self.assertEqual(result.destination, f"bitrix24:{kind}:{dialog_id}")
                self.assertEqual(len(calls), 1)
                payload = calls[0][2]
                self.assertEqual(
                    payload, {"DIALOG_ID": dialog_id, "MESSAGE": "hello"}
                )
                self.assertNotIn("ATTACH", payload)

    def test_user_id_is_trimmed_for_dialog_id(self):
        result, calls = self.send_with_fake_rest(
            [{"result": {"MESSAGE_ID": "1"}}],
            OutboundMessage(text="hello"),
            address={"channel": "bitrix24", "user_id": " 42 "},
        )
        self.assertEqual(result.destination, "bitrix24:user:42")
        self.assertEqual(calls[0][2]["DIALOG_ID"], "42")

    def test_uses_env_webhook_override_and_rate_limit(self):
        config = self.config_with(
            webhook_file="secrets/missing", rate_limit_per_sec=2.5
        )
        with mock.patch.dict(
            os.environ, {"NOTIFY_MCP_BITRIX24_WEBHOOK": self.webhook}
        ):
            result, calls = self.send_with_fake_rest(
                [{"result": {"MESSAGE_ID": "1"}}],
                OutboundMessage(text="hello"),
                config=config,
            )
        self.assertEqual(result.status, "ok")
        self.assertEqual(calls[0][0], self.webhook)
        self.assertEqual(calls[0][3], 2.5)

    def test_rate_limit_defaults_to_one_when_missing(self):
        config = self.config_with(rate_limit_per_sec=_DROP)
        _, calls = self.send_with_fake_rest(
            [{"result": {"MESSAGE_ID": "1"}}],
            OutboundMessage(text="hello"),
            config=config,
        )
        self.assertEqual(calls[0][3], 1.0)

    def test_invalid_rate_limit_raises_channel_error_without_rest_call(self):
        for value in (0, -1, "1", True, None):
            with self.subTest(value=value):
                calls = []
                with mock.patch(
                    "notify_mcp.channels.bitrix24.rest_call",
                    side_effect=lambda *args, **kwargs: calls.append(args),
                ):
                    with self.assertRaises(ChannelError) as ctx:
                        self.channel.send(
                            {"channel": "bitrix24", "user_id": "42"},
                            OutboundMessage(text="hello"),
                            self.config_with(rate_limit_per_sec=value),
                            self.root,
                        )
                self.assertIn("rate_limit_per_sec", str(ctx.exception))
                self.assertEqual(calls, [])

    def test_attachments_upload_chain_and_attach_ids(self):
        first = self.write_file("report.txt", b"file-bytes\x00")
        second = self.write_file("data.bin", b"\x00\x01\x02binary")
        result, calls = self.send_with_fake_rest(
            [
                {"result": {"ID": "101"}},
                {"result": {"ID": "102"}},
                {"result": {"MESSAGE_ID": "500"}},
            ],
            OutboundMessage(
                text="see attached", attachments=[first, second]
            ),
        )
        self.assertEqual(result.message_ids, ["500"])
        self.assertEqual(len(calls), 3)
        first_call, second_call, message_call = calls
        self.assertEqual(first_call[1], "disk.folder.uploadfile")
        self.assertEqual(
            first_call[2],
            {
                "id": "42",
                "data": {"NAME": "report.txt"},
                "fileContent": base64.b64encode(b"file-bytes\x00").decode(
                    "ascii"
                ),
            },
        )
        self.assertEqual(second_call[2]["id"], "42")
        self.assertEqual(second_call[2]["data"], {"NAME": "data.bin"})
        self.assertEqual(
            base64.b64decode(second_call[2]["fileContent"]),
            b"\x00\x01\x02binary",
        )
        self.assertEqual(message_call[1], "im.message.add")
        self.assertEqual(
            message_call[2],
            {
                "DIALOG_ID": "42",
                "MESSAGE": "see attached",
                "ATTACH": [{"ID": "101"}, {"ID": "102"}],
            },
        )
        for call in calls:
            self.assertEqual(call[0], self.webhook)
            self.assertEqual(call[3], 1.0)

    def test_attachment_requires_upload_folder_id_before_network(self):
        attachment = self.write_file("report.txt", b"data")
        for override in (
            {"upload_folder_id": _DROP},
            {"upload_folder_id": ""},
            {"upload_folder_id": "   "},
            {"upload_folder_id": None},
            {"upload_folder_id": 42},
        ):
            with self.subTest(override=override):
                with mock.patch(
                    "notify_mcp.channels.bitrix24.rest_call"
                ) as rest:
                    with self.assertRaises(ChannelError) as ctx:
                        self.channel.send(
                            {"channel": "bitrix24", "user_id": "42"},
                            OutboundMessage(
                                text="hello", attachments=[attachment]
                            ),
                            self.config_with(**override),
                            self.root,
                        )
                self.assertIn("upload_folder_id", str(ctx.exception))
                rest.assert_not_called()

    def test_unreadable_attachment_raises_before_network(self):
        attachment = Attachment(
            path=str(self.root / "gone.txt"),
            name="gone.txt",
            size=3,
            sha256="0" * 64,
            content_type="text/plain",
        )
        with mock.patch("notify_mcp.channels.bitrix24.rest_call") as rest:
            with self.assertRaises(ChannelError) as ctx:
                self.channel.send(
                    {"channel": "bitrix24", "user_id": "42"},
                    OutboundMessage(text="hello", attachments=[attachment]),
                    self.config,
                    self.root,
                )
        self.assertIn("gone.txt", str(ctx.exception))
        rest.assert_not_called()

    def test_upload_failure_stops_before_message_add(self):
        attachment = self.write_file("report.txt", b"data")
        with mock.patch(
            "notify_mcp.channels.bitrix24.rest_call",
            side_effect=[ChannelError("upload rejected")],
        ) as rest:
            with self.assertRaises(ChannelError) as ctx:
                self.channel.send(
                    {"channel": "bitrix24", "user_id": "42"},
                    OutboundMessage(text="hello", attachments=[attachment]),
                    self.config,
                    self.root,
                )
        self.assertIn("upload rejected", str(ctx.exception))
        self.assertEqual(rest.call_count, 1)

    def test_missing_upload_result_id_raises_channel_error(self):
        attachment = self.write_file("report.txt", b"data")
        with self.assertRaises(ChannelError) as ctx:
            self.send_with_fake_rest(
                [{"result": {}}],
                OutboundMessage(text="hello", attachments=[attachment]),
            )
        self.assertIn("disk.folder.uploadfile", str(ctx.exception))

    def test_invalid_address_rejected_without_rest_call(self):
        with mock.patch("notify_mcp.channels.bitrix24.rest_call") as rest:
            with self.assertRaises(ChannelError) as ctx:
                self.channel.send(
                    {"channel": "bitrix24", "user_id": ""},
                    OutboundMessage(text="hello"),
                    self.config,
                    self.root,
                )
        self.assertIn("user_id", str(ctx.exception))
        rest.assert_not_called()

    def test_invalid_target_rejected_without_rest_call(self):
        with mock.patch("notify_mcp.channels.bitrix24.rest_call") as rest:
            with self.assertRaises(ChannelError) as ctx:
                self.channel.send(
                    {"channel": "bitrix24", "kind": "user", "dialog_id": "1"},
                    OutboundMessage(text="hello"),
                    self.config,
                    self.root,
                )
        self.assertIn("kind", str(ctx.exception))
        rest.assert_not_called()

    def test_disabled_channel_rejected_without_rest_call(self):
        with mock.patch("notify_mcp.channels.bitrix24.rest_call") as rest:
            with self.assertRaises(ChannelError) as ctx:
                self.channel.send(
                    {"channel": "bitrix24", "user_id": "42"},
                    OutboundMessage(text="hello"),
                    self.config_with(enabled=False),
                    self.root,
                )
        self.assertIn("disabled", str(ctx.exception))
        rest.assert_not_called()

    def test_missing_webhook_secret_rejected_without_rest_call(self):
        with mock.patch("notify_mcp.channels.bitrix24.rest_call") as rest:
            with self.assertRaises(ChannelError) as ctx:
                self.channel.send(
                    {"channel": "bitrix24", "user_id": "42"},
                    OutboundMessage(text="hello"),
                    self.config_with(webhook_file="secrets/missing"),
                    self.root,
                )
        self.assertIn("missing", str(ctx.exception))
        self.assertNotIn(self.token, str(ctx.exception))
        rest.assert_not_called()

    def test_send_redacts_webhook_in_rest_error(self):
        def failing_rest(*args, **kwargs):
            raise ChannelError(f"failure {self.token}")

        with mock.patch(
            "notify_mcp.channels.bitrix24.rest_call", side_effect=failing_rest
        ):
            with self.assertRaises(ChannelError) as ctx:
                self.channel.send(
                    {"channel": "bitrix24", "user_id": "42"},
                    OutboundMessage(text="hello"),
                    self.config,
                    self.root,
                )
        message = str(ctx.exception)
        self.assertIn("failure", message)
        self.assertNotIn(self.token, message)
        self.assertIn("***", message)
        self.assertIsNone(ctx.exception.__cause__)


if __name__ == "__main__":
    unittest.main()
