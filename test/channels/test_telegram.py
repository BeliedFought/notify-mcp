import http.client
import io
import json
import os
import sys
import tempfile
import traceback
import unittest
import urllib.error
import urllib.parse
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from src.attachments import Attachment, resolve_attachments
from src.channels.base import (
    Capabilities,
    ChannelError,
    DeliveryResult,
    Limits,
    OutboundMessage,
)
from src.channels.telegram import TelegramChannel


class FakeResponse:
    def __init__(self, payload):
        self._data = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
        self.closed = False

    def read(self):
        return self._data

    def close(self):
        self.closed = True


def parse_content_type(header: str) -> dict[str, str]:
    parts = [part.strip() for part in header.split(";")]
    result = {"_type": parts[0]}
    for part in parts[1:]:
        key, _, value = part.partition("=")
        result[key.strip().lower()] = value.strip().strip('"')
    return result


def parse_multipart(body: bytes, boundary: str) -> dict[str, dict]:
    marker = b"--" + boundary.encode("ascii")
    chunks = body.split(marker)
    fields: dict[str, dict] = {}
    for chunk in chunks[1:]:
        if chunk.startswith(b"--"):
            break
        if chunk.startswith(b"\r\n"):
            chunk = chunk[2:]
        if chunk.endswith(b"\r\n"):
            chunk = chunk[:-2]
        head, sep, data = chunk.partition(b"\r\n\r\n")
        if not sep:
            continue
        headers = {}
        for line in head.decode("utf-8").split("\r\n"):
            name, _, value = line.partition(":")
            headers[name.strip().lower()] = value.strip()
        disposition = headers.get("content-disposition", "")
        name = None
        filename = None
        for piece in disposition.split(";"):
            piece = piece.strip()
            if piece.startswith("name="):
                name = piece.split("=", 1)[1].strip('"')
            elif piece.startswith("filename="):
                filename = piece.split("=", 1)[1].strip('"')
        fields[name or (filename or "file")] = {
            "headers": headers,
            "data": data,
            "filename": filename,
        }
    return fields


class TelegramTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.token = "123456:TEST-SECRET-TOKEN"
        secrets = self.root / "secrets"
        secrets.mkdir()
        self.token_file = secrets / "telegram-token"
        self.token_file.write_text(self.token + "\n", encoding="utf-8")
        if os.name != "nt":
            os.chmod(self.token_file, 0o600)
        self.config = {
            "channels": {
                "telegram-01": {
                    "enabled": True,
                    "token_file": "secrets/telegram-token",
                }
            }
        }
        self.channel = TelegramChannel()

    def tearDown(self):
        self._tmp.cleanup()

    def write_file(self, name: str, data: bytes) -> Attachment:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return resolve_attachments([str(path)])[0]

    def fake_urlopen(self, message_ids=None):
        requests = []
        responses = []
        ids = list(message_ids or [42])
        calls = {"count": 0}

        def respond(request, timeout=None):
            requests.append((request, timeout))
            index = calls["count"]
            calls["count"] += 1
            message_id = ids[index] if index < len(ids) else 100 + index
            response = FakeResponse({"ok": True, "result": {"message_id": message_id}})
            responses.append(response)
            return response

        return respond, requests, responses


def full_traceback_text(exc: BaseException) -> str:
    parts = traceback.format_exception(type(exc), exc, exc.__traceback__)
    cause = exc.__cause__
    while cause is not None:
        parts.extend(
            traceback.format_exception(type(cause), cause, cause.__traceback__)
        )
        cause = cause.__cause__
    return "".join(parts)


class TelegramContractTest(TelegramTestBase):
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

    def test_limits(self):
        limits = self.channel.limits(self.config, self.root)
        self.assertEqual(
            limits,
            Limits(
                max_file_bytes=50 * 1024 * 1024,
                max_total_bytes=50 * 1024 * 1024,
            ),
        )

    def test_validate_address(self):
        self.assertEqual(
            self.channel.validate_address(
                {"channel": "telegram-01", "chat_id": "123", "active": True}
            ),
            [],
        )
        self.assertEqual(
            self.channel.validate_address({"channel": "telegram-01", "chat_id": "-100"}),
            [],
        )
        for bad in (
            {},
            {"chat_id": ""},
            {"chat_id": "   "},
            {"chat_id": 123},
            {"chat_id": None},
            "not-a-dict",
            None,
        ):
            with self.subTest(bad=bad):
                errors = self.channel.validate_address(bad)
                self.assertTrue(errors)
                joined = " ".join(errors)
                if isinstance(bad, dict):
                    self.assertIn("chat_id", joined)
                else:
                    self.assertIn("object", joined)

    def test_validate_target(self):
        for kind in ("channel", "chat"):
            with self.subTest(kind=kind):
                self.assertEqual(
                    self.channel.validate_target(
                        {"channel": "telegram-01", "kind": kind, "chat_id": "-100"}
                    ),
                    [],
                )
        cases = [
            ({"chat_id": "1"}, "kind"),
            ({"kind": "group", "chat_id": "1"}, "kind"),
            ({"kind": "", "chat_id": "1"}, "kind"),
            ({"kind": 1, "chat_id": "1"}, "kind"),
            ({"kind": "chat"}, "chat_id"),
            ({"kind": "chat", "chat_id": ""}, "chat_id"),
            ({"kind": "chat", "chat_id": "  "}, "chat_id"),
            ({"kind": "chat", "chat_id": 1}, "chat_id"),
        ]
        for target, fragment in cases:
            with self.subTest(target=target):
                errors = self.channel.validate_target(target)
                self.assertTrue(errors)
                self.assertTrue(any(fragment in error for error in errors), errors)
        self.assertTrue(self.channel.validate_target("nope"))
        errors = self.channel.validate_target({})
        self.assertEqual(len(errors), 2)

    def test_configuration_problem_none_when_secret_valid(self):
        self.assertIsNone(
            self.channel.configuration_problem(self.config, self.root)
        )

    def test_configuration_problem_missing_secret(self):
        config = {
            "channels": {
                "telegram-01": {
                    "enabled": True,
                    "token_file": "secrets/missing",
                }
            }
        }
        problem = self.channel.configuration_problem(config, self.root)
        self.assertIsNotNone(problem)
        self.assertIn("missing", problem)
        self.assertNotIn(self.token, problem)

    def test_configuration_problem_insecure_secret_file_does_not_leak(self):
        if os.name == "nt":
            self.skipTest("POSIX permission bits only")
        os.chmod(self.token_file, 0o644)
        problem = self.channel.configuration_problem(self.config, self.root)
        self.assertIsNotNone(problem)
        self.assertIn("telegram-token", problem)
        self.assertNotIn(self.token, problem)

    def test_configuration_problem_blank_secret_does_not_leak(self):
        self.token_file.write_text(" \n", encoding="utf-8")
        problem = self.channel.configuration_problem(self.config, self.root)
        self.assertIsNotNone(problem)
        self.assertNotIn(self.token, problem)

    def test_configuration_problem_env_token_override(self):
        config = {
            "channels": {
                "telegram-01": {
                    "enabled": True,
                    "token_file": "secrets/missing",
                }
            }
        }
        with mock.patch.dict(
            os.environ, {"NOTIFY_MCP_TELEGRAM_01_TOKEN": "env-token"}
        ):
            self.assertIsNone(
                self.channel.configuration_problem(config, self.root)
            )

    def test_configuration_problem_missing_channel_settings(self):
        self.assertIsNotNone(self.channel.configuration_problem({}, self.root))
        self.assertIsNotNone(
            self.channel.configuration_problem({"channels": {}}, self.root)
        )
        self.assertIsNotNone(
            self.channel.configuration_problem(
                {"channels": {"telegram-01": "nope"}}, self.root
            )
        )

    def test_configuration_problem_disabled_channel(self):
        config = {
            "channels": {
                "telegram-01": {
                    "enabled": False,
                    "token_file": "secrets/telegram-token",
                }
            }
        }
        problem = self.channel.configuration_problem(config, self.root)
        self.assertIn("disabled", problem)


class TelegramSendTextTest(TelegramTestBase):
    def test_send_message_without_attachments(self):
        respond, requests, responses = self.fake_urlopen([42])
        with mock.patch("urllib.request.urlopen", side_effect=respond):
            result = self.channel.send(
                {"channel": "telegram-01", "chat_id": "123", "active": True},
                OutboundMessage(text="hello world"),
                self.config,
                self.root,
            )
        self.assertIsInstance(result, DeliveryResult)
        self.assertEqual(result.channel, "telegram-01")
        self.assertEqual(result.destination, "telegram-01:123")
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.message_ids, ["42"])
        self.assertEqual(len(requests), 1)
        request, timeout = requests[0]
        self.assertEqual(timeout, 30)
        self.assertEqual(request.full_url, f"https://api.telegram.org/bot{self.token}/sendMessage")
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(
            parse_content_type(request.get_header("Content-type"))["_type"],
            "application/x-www-form-urlencoded",
        )
        form = urllib.parse.parse_qs(request.data.decode("utf-8"))
        self.assertEqual(form, {"chat_id": ["123"], "text": ["hello world"]})
        self.assertTrue(responses[0].closed)

    def test_empty_text_without_attachments_rejected(self):
        for text in ("", "   "):
            with self.subTest(text=text):
                with mock.patch("urllib.request.urlopen") as urlopen:
                    with self.assertRaises(ChannelError) as ctx:
                        self.channel.send(
                            {"channel": "telegram-01", "chat_id": "123"},
                            OutboundMessage(text=text),
                            self.config,
                            self.root,
                        )
                self.assertIn("empty", str(ctx.exception))
                urlopen.assert_not_called()

    def test_padded_chat_id_is_stripped_for_request_and_label(self):
        respond, requests, _ = self.fake_urlopen([42])
        with mock.patch("urllib.request.urlopen", side_effect=respond):
            result = self.channel.send(
                {"channel": "telegram-01", "chat_id": " 123\t"},
                OutboundMessage(text="hello"),
                self.config,
                self.root,
            )
        self.assertEqual(result.destination, "telegram-01:123")
        request, _ = requests[0]
        form = urllib.parse.parse_qs(request.data.decode("utf-8"))
        self.assertEqual(form, {"chat_id": ["123"], "text": ["hello"]})

    def test_padded_chat_id_is_stripped_for_attachment_request(self):
        attachment = self.write_file("a.txt", b"a")
        respond, requests, _ = self.fake_urlopen([9])
        with mock.patch("urllib.request.urlopen", side_effect=respond):
            result = self.channel.send(
                {"channel": "telegram-01", "chat_id": " -100 "},
                OutboundMessage(text="caption", attachments=[attachment]),
                self.config,
                self.root,
            )
        self.assertEqual(result.destination, "telegram-01:-100")
        request, _ = requests[0]
        content_type = parse_content_type(request.get_header("Content-type"))
        fields = parse_multipart(request.data, content_type["boundary"])
        self.assertEqual(fields["chat_id"]["data"], b"-100")

    def test_invalid_address_rejected_in_send(self):
        with mock.patch("urllib.request.urlopen") as urlopen:
            with self.assertRaises(ChannelError) as ctx:
                self.channel.send(
                    {"channel": "telegram-01", "chat_id": ""},
                    OutboundMessage(text="hello"),
                    self.config,
                    self.root,
                )
        self.assertIn("chat_id", str(ctx.exception))
        urlopen.assert_not_called()

    def test_missing_secret_raises_channel_error(self):
        config = {
            "channels": {
                "telegram-01": {
                    "enabled": True,
                    "token_file": "secrets/missing",
                }
            }
        }
        with mock.patch("urllib.request.urlopen") as urlopen:
            with self.assertRaises(ChannelError) as ctx:
                self.channel.send(
                    {"channel": "telegram-01", "chat_id": "123"},
                    OutboundMessage(text="hello"),
                    config,
                    self.root,
                )
        self.assertIn("missing", str(ctx.exception))
        self.assertNotIn(self.token, str(ctx.exception))
        urlopen.assert_not_called()


class TelegramAttachmentsTest(TelegramTestBase):
    def test_single_attachment_short_text_becomes_caption(self):
        attachment = self.write_file("report.txt", b"file-bytes")
        text = "x" * 1024
        respond, requests, _ = self.fake_urlopen([7])
        with mock.patch("urllib.request.urlopen", side_effect=respond):
            result = self.channel.send(
                {"channel": "telegram-01", "chat_id": "-100"},
                OutboundMessage(text=text, attachments=[attachment]),
                self.config,
                self.root,
            )
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.destination, "telegram-01:-100")
        self.assertEqual(result.message_ids, ["7"])
        self.assertEqual(len(requests), 1)
        request, timeout = requests[0]
        self.assertEqual(timeout, 30)
        self.assertEqual(
            request.full_url, f"https://api.telegram.org/bot{self.token}/sendDocument"
        )
        content_type = parse_content_type(request.get_header("Content-type"))
        self.assertEqual(content_type["_type"], "multipart/form-data")
        fields = parse_multipart(request.data, content_type["boundary"])
        self.assertEqual(fields["chat_id"]["data"], b"-100")
        self.assertEqual(fields["caption"]["data"], text.encode("utf-8"))
        self.assertEqual(fields["document"]["filename"], "report.txt")
        self.assertEqual(fields["document"]["data"], b"file-bytes")
        self.assertEqual(
            fields["document"]["headers"]["content-type"], "text/plain"
        )

    def test_single_attachment_text_1025_splits_into_document_and_message(self):
        attachment = self.write_file("report.txt", b"abc")
        text = "y" * 1025
        respond, requests, _ = self.fake_urlopen([10, 11])
        with mock.patch("urllib.request.urlopen", side_effect=respond):
            result = self.channel.send(
                {"channel": "telegram-01", "chat_id": "123"},
                OutboundMessage(text=text, attachments=[attachment]),
                self.config,
                self.root,
            )
        self.assertEqual(result.message_ids, ["10", "11"])
        self.assertEqual(len(requests), 2)
        doc_request, _ = requests[0]
        self.assertTrue(doc_request.full_url.endswith("/sendDocument"))
        content_type = parse_content_type(doc_request.get_header("Content-type"))
        fields = parse_multipart(doc_request.data, content_type["boundary"])
        self.assertNotIn("caption", fields)
        self.assertEqual(fields["document"]["filename"], "report.txt")
        msg_request, _ = requests[1]
        self.assertTrue(msg_request.full_url.endswith("/sendMessage"))
        form = urllib.parse.parse_qs(msg_request.data.decode("utf-8"))
        self.assertEqual(form, {"chat_id": ["123"], "text": [text]})

    def test_single_attachment_empty_text_has_no_caption_or_message(self):
        attachment = self.write_file("a.txt", b"a")
        respond, requests, _ = self.fake_urlopen([5])
        with mock.patch("urllib.request.urlopen", side_effect=respond):
            result = self.channel.send(
                {"channel": "telegram-01", "chat_id": "123"},
                OutboundMessage(text="", attachments=[attachment]),
                self.config,
                self.root,
            )
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.message_ids, ["5"])
        self.assertEqual(len(requests), 1)
        request, _ = requests[0]
        content_type = parse_content_type(request.get_header("Content-type"))
        fields = parse_multipart(request.data, content_type["boundary"])
        self.assertNotIn("caption", fields)

    def test_two_attachments_send_documents_without_caption_then_text_message(self):
        first = self.write_file("first.txt", b"one")
        second = self.write_file("second.bin", b"two\x00")
        respond, requests, _ = self.fake_urlopen([20, 21, 22])
        with mock.patch("urllib.request.urlopen", side_effect=respond):
            result = self.channel.send(
                {"channel": "telegram-01", "chat_id": "-100"},
                OutboundMessage(
                    text="short text",
                    attachments=[first, second],
                ),
                self.config,
                self.root,
            )
        self.assertEqual(result.message_ids, ["20", "21", "22"])
        self.assertEqual(len(requests), 3)
        expected_names = ["first.txt", "second.bin"]
        expected_data = [b"one", b"two\x00"]
        for index in range(2):
            request, _ = requests[index]
            self.assertTrue(request.full_url.endswith("/sendDocument"))
            content_type = parse_content_type(request.get_header("Content-type"))
            fields = parse_multipart(request.data, content_type["boundary"])
            self.assertNotIn("caption", fields)
            self.assertEqual(fields["chat_id"]["data"], b"-100")
            self.assertEqual(fields["document"]["filename"], expected_names[index])
            self.assertEqual(fields["document"]["data"], expected_data[index])
        message_request, _ = requests[2]
        self.assertTrue(message_request.full_url.endswith("/sendMessage"))
        form = urllib.parse.parse_qs(message_request.data.decode("utf-8"))
        self.assertEqual(form, {"chat_id": ["-100"], "text": ["short text"]})

    def test_two_attachments_with_empty_text_sends_only_documents(self):
        first = self.write_file("first.txt", b"one")
        second = self.write_file("second.txt", b"two")
        respond, requests, _ = self.fake_urlopen([1, 2])
        with mock.patch("urllib.request.urlopen", side_effect=respond):
            result = self.channel.send(
                {"channel": "telegram-01", "chat_id": "123"},
                OutboundMessage(text="", attachments=[first, second]),
                self.config,
                self.root,
            )
        self.assertEqual(result.message_ids, ["1", "2"])
        self.assertEqual(len(requests), 2)
        for request, _ in requests:
            self.assertTrue(request.full_url.endswith("/sendDocument"))

    def test_unreadable_attachment_raises_channel_error(self):
        attachment = Attachment(
            path=str(self.root / "gone.txt"),
            name="gone.txt",
            size=3,
            sha256="0" * 64,
            content_type="text/plain",
        )
        with mock.patch("urllib.request.urlopen") as urlopen:
            with self.assertRaises(ChannelError) as ctx:
                self.channel.send(
                    {"channel": "telegram-01", "chat_id": "123"},
                    OutboundMessage(text="hello", attachments=[attachment]),
                    self.config,
                    self.root,
                )
        self.assertIn("gone.txt", str(ctx.exception))
        urlopen.assert_not_called()


class TelegramErrorSanitizationTest(TelegramTestBase):
    def test_api_error_response_redacts_token(self):
        def respond(request, timeout=None):
            return FakeResponse(
                {
                    "ok": False,
                    "error_code": 400,
                    "description": "Bad Request: token " + self.token + " rejected",
                }
            )

        with mock.patch("urllib.request.urlopen", side_effect=respond):
            with self.assertRaises(ChannelError) as ctx:
                self.channel.send(
                    {"channel": "telegram-01", "chat_id": "123"},
                    OutboundMessage(text="hello"),
                    self.config,
                    self.root,
                )
        message = str(ctx.exception)
        self.assertNotIn(self.token, message)
        self.assertIn("***", message)
        self.assertIn("Bad Request", message)
        self.assertIsNone(ctx.exception.__cause__)
        self.assertNotIn(self.token, full_traceback_text(ctx.exception))

    def test_http_error_redacts_token(self):
        def respond(request, timeout=None):
            body = io.BytesIO(
                json.dumps(
                    {
                        "ok": False,
                        "error_code": 401,
                        "description": "Unauthorized for " + self.token,
                    }
                ).encode("utf-8")
            )
            raise urllib.error.HTTPError(
                request.full_url, 401, "Unauthorized", {}, body
            )

        with mock.patch("urllib.request.urlopen", side_effect=respond):
            with self.assertRaises(ChannelError) as ctx:
                self.channel.send(
                    {"channel": "telegram-01", "chat_id": "123"},
                    OutboundMessage(text="hello"),
                    self.config,
                    self.root,
                )
        message = str(ctx.exception)
        self.assertNotIn(self.token, message)
        self.assertIn("***", message)
        self.assertIn("401", message)
        self.assertIsNone(ctx.exception.__cause__)
        self.assertNotIn(self.token, full_traceback_text(ctx.exception))

    def test_network_error_redacts_token(self):
        def respond(request, timeout=None):
            raise urllib.error.URLError("failed to reach " + request.full_url)

        with mock.patch("urllib.request.urlopen", side_effect=respond):
            with self.assertRaises(ChannelError) as ctx:
                self.channel.send(
                    {"channel": "telegram-01", "chat_id": "123"},
                    OutboundMessage(text="hello"),
                    self.config,
                    self.root,
                )
        message = str(ctx.exception)
        self.assertNotIn(self.token, message)
        self.assertIn("***", message)
        self.assertIsNone(ctx.exception.__cause__)
        self.assertNotIn(self.token, full_traceback_text(ctx.exception))

    def test_os_error_redacts_token_and_has_no_unsanitized_cause(self):
        def respond(request, timeout=None):
            raise OSError("connection reset for " + self.token)

        with mock.patch("urllib.request.urlopen", side_effect=respond):
            with self.assertRaises(ChannelError) as ctx:
                self.channel.send(
                    {"channel": "telegram-01", "chat_id": "123"},
                    OutboundMessage(text="hello"),
                    self.config,
                    self.root,
                )
        self.assertNotIn(self.token, str(ctx.exception))
        self.assertIn("***", str(ctx.exception))
        self.assertIsNone(ctx.exception.__cause__)
        self.assertNotIn(self.token, full_traceback_text(ctx.exception))

    def test_invalid_json_response_raises_channel_error_without_token_cause(self):
        def respond(request, timeout=None):
            return FakeResponse(b"not json " + self.token.encode("utf-8"))

        with mock.patch("urllib.request.urlopen", side_effect=respond):
            with self.assertRaises(ChannelError) as ctx:
                self.channel.send(
                    {"channel": "telegram-01", "chat_id": "123"},
                    OutboundMessage(text="hello"),
                    self.config,
                    self.root,
                )
        self.assertIn("JSON", str(ctx.exception))
        self.assertIsNone(ctx.exception.__cause__)
        self.assertNotIn(self.token, full_traceback_text(ctx.exception))

    def test_incomplete_read_raises_sanitized_channel_error(self):
        token = self.token

        class BrokenResponse:
            def __init__(self):
                self.closed = False

            def read(self):
                raise http.client.IncompleteRead(
                    partial=b"partial " + token.encode("utf-8"),
                    expected=200,
                )

            def close(self):
                self.closed = True

        response = BrokenResponse()

        def respond(request, timeout=None):
            return response

        with mock.patch("urllib.request.urlopen", side_effect=respond):
            with self.assertRaises(ChannelError) as ctx:
                self.channel.send(
                    {"channel": "telegram-01", "chat_id": "123"},
                    OutboundMessage(text="hello"),
                    self.config,
                    self.root,
                )
        message = str(ctx.exception)
        self.assertIn("network error", message)
        self.assertNotIn(self.token, message)
        self.assertIsNone(ctx.exception.__cause__)
        self.assertNotIn(self.token, full_traceback_text(ctx.exception))
        self.assertTrue(response.closed)

    def test_missing_message_id_raises_channel_error(self):
        def respond(request, timeout=None):
            return FakeResponse({"ok": True, "result": {}})

        with mock.patch("urllib.request.urlopen", side_effect=respond):
            with self.assertRaises(ChannelError) as ctx:
                self.channel.send(
                    {"channel": "telegram-01", "chat_id": "123"},
                    OutboundMessage(text="hello"),
                    self.config,
                    self.root,
                )
        self.assertIn("message_id", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
