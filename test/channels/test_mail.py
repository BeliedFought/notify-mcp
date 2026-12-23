import os
import smtplib
import sys
import tempfile
import traceback
import unittest
from email.header import decode_header, make_header
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from src import channels
from src.attachments import Attachment, resolve_attachments
from src.channels.base import (
    Capabilities,
    ChannelError,
    DeliveryResult,
    Limits,
    OutboundMessage,
)
from src.channels.mail import MailChannel


def full_traceback_text(exc: BaseException) -> str:
    parts = traceback.format_exception(type(exc), exc, exc.__traceback__)
    cause = exc.__cause__
    while cause is not None:
        parts.extend(
            traceback.format_exception(type(cause), cause, cause.__traceback__)
        )
        cause = cause.__cause__
    return "".join(parts)


def decoded_header(value) -> str:
    return str(make_header(decode_header(str(value))))


class FakeSMTP:
    def __init__(self, host, port, timeout=None):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.logins = []
        self.sent = []
        self.quit_called = False
        self.login_error = None
        self.send_error = None

    def login(self, username, password):
        self.logins.append((username, password))
        if self.login_error is not None:
            raise self.login_error

    def send_message(self, message, from_addr=None, to_addrs=None):
        self.sent.append((message, from_addr, to_addrs))
        if self.send_error is not None:
            raise self.send_error
        return {}

    def quit(self):
        self.quit_called = True


class MailTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.password = "app-password-123"
        secrets = self.root / "secrets"
        secrets.mkdir()
        self.password_file = secrets / "yandex-password"
        self.password_file.write_text(self.password + "\n", encoding="utf-8")
        if os.name != "nt":
            os.chmod(self.password_file, 0o600)
        self.config = {
            "channels": {
                "mail-01": {
                    "enabled": True,
                    "host": "smtp.yandex.ru",
                    "port": 465,
                    "security": "ssl",
                    "username": "owner@yandex.ru",
                    "from": "owner@yandex.ru",
                    "password_file": "secrets/yandex-password",
                }
            }
        }
        self.channel = MailChannel()

    def tearDown(self):
        self._tmp.cleanup()

    def write_file(self, name: str, data: bytes) -> Attachment:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return resolve_attachments([str(path)])[0]

    def send_with_fake(
        self,
        message: OutboundMessage,
        address: dict | None = None,
        config: dict | None = None,
    ) -> tuple[DeliveryResult, FakeSMTP]:
        instances: list[FakeSMTP] = []

        def factory(host, port, timeout=None):
            instance = FakeSMTP(host, port, timeout=timeout)
            instances.append(instance)
            return instance

        with mock.patch("smtplib.SMTP_SSL", side_effect=factory):
            result = self.channel.send(
                address or {"channel": "mail-01", "address": "owner@yandex.ru"},
                message,
                self.config if config is None else config,
                self.root,
            )
        self.assertEqual(len(instances), 1)
        return result, instances[0]


class MailContractTest(MailTestBase):
    def test_name(self):
        self.assertEqual(self.channel.name, "mail-01")
        self.assertEqual(channels.get_channel("mail-01").name, "mail-01")

    def test_capabilities(self):
        self.assertEqual(
            self.channel.capabilities(),
            Capabilities(
                subject=True,
                attachments=True,
                formatting="plain,markdown,html",
                url=False,
            ),
        )

    def test_limits_are_adapter_constants(self):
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
                max_file_bytes=25 * 1024 * 1024,
                max_total_bytes=25 * 1024 * 1024,
            ),
        )

    def test_validate_address(self):
        for address in (
            {"channel": "mail-01", "address": "owner@yandex.ru", "active": True},
            {"address": "a.b+tag@example.com"},
            {"address": "user@sub.example.com"},
        ):
            with self.subTest(address=address):
                self.assertEqual(self.channel.validate_address(address), [])
        for bad in (
            {},
            {"address": ""},
            {"address": "   "},
            {"address": 123},
            {"address": None},
            {"address": "owner"},
            {"address": "owner@yandex"},
            {"address": "@yandex.ru"},
            {"address": "owner@"},
            {"address": "owner@.ru"},
            {"address": "owner@yandex..ru"},
            {"address": "a@b@example.com"},
            {"address": "a b@example.com"},
            {"address": "owner@example.com\nBcc: evil@example.com"},
            {"address": "owner@example.com\r\nBcc: evil@example.com"},
            {"address": "Owner <owner@example.com>"},
            {"address": "owner@example.com, other@example.com"},
            "not-a-dict",
            None,
        ):
            with self.subTest(bad=bad):
                errors = self.channel.validate_address(bad)
                self.assertTrue(errors)
                joined = " ".join(errors)
                if isinstance(bad, dict) and "address" in bad:
                    self.assertIn("address", joined)
                elif not isinstance(bad, dict):
                    self.assertIn("object", joined)

    def test_validate_target(self):
        valid = {
            "channel": "mail-01",
            "kind": "mailbox",
            "address": "owner@yandex.ru",
            "name": "Owner",
        }
        self.assertEqual(self.channel.validate_target(valid), [])
        cases = [
            ({"kind": "chat", "address": "owner@yandex.ru"}, "kind"),
            ({"address": "owner@yandex.ru"}, "kind"),
            ({"kind": 1, "address": "owner@yandex.ru"}, "kind"),
            ({"kind": "mailbox"}, "address"),
            ({"kind": "mailbox", "address": ""}, "address"),
            ({"kind": "mailbox", "address": "Owner <owner@yandex.ru>"}, "address"),
            ({"kind": "mailbox", "address": "owner@yandex.ru\n"}, "address"),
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

    def test_configuration_problem_shapes(self):
        for config in (
            {},
            {"channels": {}},
            {"channels": {"mail-01": "nope"}},
        ):
            with self.subTest(config=config):
                self.assertIsNotNone(
                    self.channel.configuration_problem(config, self.root)
                )

    def test_configuration_problem_disabled_channel(self):
        config = {
            "channels": {
                "mail-01": {
                    **self.config["channels"]["mail-01"],
                    "enabled": False,
                }
            }
        }
        problem = self.channel.configuration_problem(config, self.root)
        self.assertIn("disabled", problem)

    def test_configuration_problem_invalid_fields(self):
        cases = [
            ({"username": ""}, "username"),
            ({"username": "   "}, "username"),
            ({"username": 1}, "username"),
            ({"username": "owner@yandex.ru\nBcc: x@example.com"}, "username"),
            ({"from": ""}, "from"),
            ({"from": "  "}, "from"),
            ({"from": None}, "from"),
            ({"from": "owner@yandex.ru\r\nBcc: x@example.com"}, "from"),
            ({"port": 0}, "port"),
            ({"port": 65536}, "port"),
            ({"port": "465"}, "port"),
            ({"port": True}, "port"),
            ({"port": None}, "port"),
            ({"security": "starttls"}, "security"),
            ({"security": ""}, "security"),
            ({"security": None}, "security"),
            ({"host": ""}, "host"),
            ({"host": None}, "host"),
        ]
        for override, fragment in cases:
            with self.subTest(override=override):
                settings = {**self.config["channels"]["mail-01"], **override}
                config = {"channels": {"mail-01": settings}}
                problem = self.channel.configuration_problem(config, self.root)
                self.assertIsNotNone(problem)
                self.assertIn(fragment, problem)
                self.assertNotIn(self.password, problem)

    def test_configuration_problem_missing_port_and_security(self):
        for key in ("port", "security"):
            with self.subTest(key=key):
                settings = dict(self.config["channels"]["mail-01"])
                del settings[key]
                config = {"channels": {"mail-01": settings}}
                problem = self.channel.configuration_problem(config, self.root)
                self.assertIsNotNone(problem)
                self.assertIn(key, problem)

    def test_configuration_problem_missing_secret(self):
        config = {
            "channels": {
                "mail-01": {
                    **self.config["channels"]["mail-01"],
                    "password_file": "secrets/missing",
                }
            }
        }
        problem = self.channel.configuration_problem(config, self.root)
        self.assertIsNotNone(problem)
        self.assertIn("missing", problem)
        self.assertNotIn(self.password, problem)

    def test_configuration_problem_insecure_secret_file_does_not_leak(self):
        if os.name == "nt":
            self.skipTest("POSIX permission bits only")
        os.chmod(self.password_file, 0o644)
        problem = self.channel.configuration_problem(self.config, self.root)
        self.assertIsNotNone(problem)
        self.assertIn("yandex-password", problem)
        self.assertNotIn(self.password, problem)

    def test_configuration_problem_blank_secret_does_not_leak(self):
        self.password_file.write_text(" \n", encoding="utf-8")
        problem = self.channel.configuration_problem(self.config, self.root)
        self.assertIsNotNone(problem)
        self.assertNotIn(self.password, problem)

    def test_configuration_problem_env_password_override(self):
        config = {
            "channels": {
                "mail-01": {
                    **self.config["channels"]["mail-01"],
                    "password_file": "secrets/missing",
                }
            }
        }
        with mock.patch.dict(
            os.environ, {"NOTIFY_MCP_MAIL_01_PASSWORD": "env-password"}
        ):
            self.assertIsNone(
                self.channel.configuration_problem(config, self.root)
            )


class MailSendTest(MailTestBase):
    def test_send_text_message(self):
        result, smtp = self.send_with_fake(
            OutboundMessage(text="hello world", subject="Отчет по проекту")
        )
        self.assertIsInstance(result, DeliveryResult)
        self.assertEqual(result.channel, "mail-01")
        self.assertEqual(result.destination, "mail-01:owner@yandex.ru")
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.detail, "")
        self.assertEqual(result.message_ids, [])
        self.assertEqual(
            (smtp.host, smtp.port, smtp.timeout),
            ("smtp.yandex.ru", 465, 30),
        )
        self.assertEqual(smtp.logins, [("owner@yandex.ru", self.password)])
        self.assertTrue(smtp.quit_called)
        self.assertEqual(len(smtp.sent), 1)
        message, from_addr, to_addrs = smtp.sent[0]
        self.assertEqual(from_addr, "owner@yandex.ru")
        self.assertEqual(to_addrs, ["owner@yandex.ru"])
        self.assertEqual(message["From"], "owner@yandex.ru")
        self.assertEqual(message["To"], "owner@yandex.ru")
        self.assertEqual(decoded_header(message["Subject"]), "Отчет по проекту")
        self.assertEqual(message.get_content_type(), "multipart/alternative")
        plain = message.get_body(preferencelist=("plain",))
        html_part = message.get_body(preferencelist=("html",))
        self.assertIsNotNone(plain)
        self.assertIsNotNone(html_part)
        self.assertEqual(plain.get_content_charset(), "utf-8")
        self.assertEqual(html_part.get_content_charset(), "utf-8")
        self.assertEqual(plain.get_content(), "hello world\n")
        self.assertIn("hello world", html_part.get_content())
        self.assertIn("<!DOCTYPE html>", html_part.get_content())
        self.assertEqual(list(message.iter_attachments()), [])

    def test_send_omits_subject_header_when_empty(self):
        _, smtp = self.send_with_fake(OutboundMessage(text="body"))
        message, _, _ = smtp.sent[0]
        self.assertNotIn("Subject", message)

    def test_send_with_utf8_body_and_attachments(self):
        text_attachment = self.write_file("report.txt", b"file-bytes\x00")
        binary_attachment = self.write_file("data.bin", b"\x00\x01\x02binary")
        result, smtp = self.send_with_fake(
            OutboundMessage(
                text="Привет, мир",
                subject="Тема письма",
                attachments=[text_attachment, binary_attachment],
            ),
            address={"channel": "mail-01", "address": "recipient@example.com"},
        )
        self.assertEqual(result.destination, "mail-01:recipient@example.com")
        message, from_addr, to_addrs = smtp.sent[0]
        self.assertEqual(from_addr, "owner@yandex.ru")
        self.assertEqual(to_addrs, ["recipient@example.com"])
        self.assertEqual(message["To"], "recipient@example.com")
        self.assertEqual(decoded_header(message["Subject"]), "Тема письма")
        body = message.get_body(preferencelist=("plain",))
        self.assertIsNotNone(body)
        self.assertEqual(body.get_content_charset(), "utf-8")
        self.assertEqual(body.get_content(), "Привет, мир\n")
        parts = list(message.iter_attachments())
        self.assertEqual(len(parts), 2)
        by_name = {part.get_filename(): part for part in parts}
        self.assertEqual(set(by_name), {"report.txt", "data.bin"})
        text_part = by_name["report.txt"]
        self.assertEqual(text_part.get_content_type(), "text/plain")
        self.assertEqual(
            text_part.get("Content-Transfer-Encoding"), "base64"
        )
        self.assertEqual(
            text_part.get_payload(decode=True), b"file-bytes\x00"
        )
        binary_part = by_name["data.bin"]
        self.assertEqual(binary_part.get_content_type(), "application/octet-stream")
        self.assertEqual(
            binary_part.get("Content-Transfer-Encoding"), "base64"
        )
        self.assertEqual(
            binary_part.get_payload(decode=True), b"\x00\x01\x02binary"
        )

    def test_send_markdown_creates_plain_and_html_parts(self):
        _, smtp = self.send_with_fake(
            OutboundMessage(
                text="# Заголовок\n\n**жирный** и `код`",
                subject="Markdown",
                format="markdown",
            )
        )
        message, _, _ = smtp.sent[0]
        plain = message.get_body(preferencelist=("plain",))
        html_part = message.get_body(preferencelist=("html",))
        self.assertEqual(plain.get_content(), "# Заголовок\n\n**жирный** и `код`\n")
        html_text = html_part.get_content()
        self.assertIn("<h1>Заголовок</h1>", html_text)
        self.assertIn("<strong>жирный</strong>", html_text)
        self.assertIn("<code>код</code>", html_text)

    def test_send_html_has_plain_fallback_and_keeps_markup(self):
        _, smtp = self.send_with_fake(
            OutboundMessage(
                text="<h2>Привет</h2><p>Мир &amp; жара</p>",
                format="html",
            )
        )
        message, _, _ = smtp.sent[0]
        html_part = message.get_body(preferencelist=("html",))
        plain = message.get_body(preferencelist=("plain",))
        self.assertIn("<h2>Привет</h2>", html_part.get_content())
        self.assertIn("Привет", plain.get_content())
        self.assertIn("Мир & жара", plain.get_content())
        self.assertNotIn("<h2>", plain.get_content())

    def test_send_plain_escapes_html(self):
        _, smtp = self.send_with_fake(
            OutboundMessage(text="<b>not markup</b>")
        )
        message, _, _ = smtp.sent[0]
        html_part = message.get_body(preferencelist=("html",))
        self.assertIn("&lt;b&gt;not markup&lt;/b&gt;", html_part.get_content())
        self.assertNotIn("<b>not markup</b>", html_part.get_content())

    def test_attachment_content_type_split(self):
        path = self.root / "doc.pdf"
        path.write_bytes(b"%PDF")
        attachment = Attachment(
            path=str(path),
            name="doc.pdf",
            size=4,
            sha256="0" * 64,
            content_type="application/pdf",
        )
        _, smtp = self.send_with_fake(
            OutboundMessage(text="see attached", attachments=[attachment])
        )
        message, _, _ = smtp.sent[0]
        parts = list(message.iter_attachments())
        self.assertEqual(len(parts), 1)
        self.assertEqual(parts[0].get_content_type(), "application/pdf")

    def test_attachment_missing_content_type_falls_back(self):
        path = self.root / "blob"
        path.write_bytes(b"abc")
        attachment = Attachment(
            path=str(path),
            name="blob",
            size=3,
            sha256="0" * 64,
            content_type="",
        )
        _, smtp = self.send_with_fake(
            OutboundMessage(text="see attached", attachments=[attachment])
        )
        message, _, _ = smtp.sent[0]
        parts = list(message.iter_attachments())
        self.assertEqual(parts[0].get_content_type(), "application/octet-stream")

    def test_unreadable_attachment_raises_channel_error_without_smtp(self):
        attachment = Attachment(
            path=str(self.root / "gone.txt"),
            name="gone.txt",
            size=3,
            sha256="0" * 64,
            content_type="text/plain",
        )
        with mock.patch("smtplib.SMTP_SSL") as smtp_class:
            with self.assertRaises(ChannelError) as ctx:
                self.channel.send(
                    {"channel": "mail-01", "address": "owner@yandex.ru"},
                    OutboundMessage(text="hello", attachments=[attachment]),
                    self.config,
                    self.root,
                )
        self.assertIn("gone.txt", str(ctx.exception))
        smtp_class.assert_not_called()

    def test_invalid_address_rejected_without_smtp(self):
        with mock.patch("smtplib.SMTP_SSL") as smtp_class:
            with self.assertRaises(ChannelError) as ctx:
                self.channel.send(
                    {"channel": "mail-01", "address": "Owner <owner@yandex.ru>"},
                    OutboundMessage(text="hello"),
                    self.config,
                    self.root,
                )
        self.assertIn("address", str(ctx.exception))
        smtp_class.assert_not_called()

    def test_missing_secret_raises_channel_error_without_smtp(self):
        config = {
            "channels": {
                "mail-01": {
                    **self.config["channels"]["mail-01"],
                    "password_file": "secrets/missing",
                }
            }
        }
        with mock.patch("smtplib.SMTP_SSL") as smtp_class:
            with self.assertRaises(ChannelError) as ctx:
                self.channel.send(
                    {"channel": "mail-01", "address": "owner@yandex.ru"},
                    OutboundMessage(text="hello"),
                    config,
                    self.root,
                )
        self.assertIn("missing", str(ctx.exception))
        self.assertNotIn(self.password, str(ctx.exception))
        smtp_class.assert_not_called()

    def test_subject_header_injection_rejected(self):
        for subject in (
            "hello\r\nBcc: evil@example.com",
            "hello\nBcc: evil@example.com",
            "hello\rBcc: evil@example.com",
        ):
            with self.subTest(subject=subject):
                with mock.patch("smtplib.SMTP_SSL") as smtp_class:
                    with self.assertRaises(ChannelError) as ctx:
                        self.channel.send(
                            {"channel": "mail-01", "address": "owner@yandex.ru"},
                            OutboundMessage(text="body", subject=subject),
                            self.config,
                            self.root,
                        )
                self.assertIn("subject", str(ctx.exception))
                smtp_class.assert_not_called()

    def test_from_header_injection_rejected(self):
        config = {
            "channels": {
                "mail-01": {
                    **self.config["channels"]["mail-01"],
                    "from": "owner@yandex.ru\r\nBcc: evil@example.com",
                }
            }
        }
        with mock.patch("smtplib.SMTP_SSL") as smtp_class:
            with self.assertRaises(ChannelError) as ctx:
                self.channel.send(
                    {"channel": "mail-01", "address": "owner@yandex.ru"},
                    OutboundMessage(text="body"),
                    config,
                    self.root,
                )
        self.assertIn("from", str(ctx.exception).lower())
        smtp_class.assert_not_called()

    def test_recipient_header_injection_rejected(self):
        with mock.patch("smtplib.SMTP_SSL") as smtp_class:
            with self.assertRaises(ChannelError):
                self.channel.send(
                    {
                        "channel": "mail-01",
                        "address": "owner@yandex.ru\r\nBcc: evil@example.com",
                    },
                    OutboundMessage(text="body"),
                    self.config,
                    self.root,
                )
        smtp_class.assert_not_called()


class MailErrorRedactionTest(MailTestBase):
    def run_failing_send(self, error: Exception) -> ChannelError:
        instance = FakeSMTP("smtp.yandex.ru", 465, timeout=30)
        if isinstance(error, smtplib.SMTPException):
            instance.login_error = error
        else:
            instance.send_error = error

        def factory(host, port, timeout=None):
            return instance

        with mock.patch("smtplib.SMTP_SSL", side_effect=factory):
            with self.assertRaises(ChannelError) as ctx:
                self.channel.send(
                    {"channel": "mail-01", "address": "owner@yandex.ru"},
                    OutboundMessage(text="hello"),
                    self.config,
                    self.root,
                )
        return ctx.exception

    def test_smtp_login_error_redacts_password(self):
        exc = smtplib.SMTPAuthenticationError(
            535, ("auth failed for " + self.password).encode("utf-8")
        )
        error = self.run_failing_send(exc)
        message = str(error)
        self.assertNotIn(self.password, message)
        self.assertIn("***", message)
        self.assertIsNone(error.__cause__)
        self.assertNotIn(self.password, full_traceback_text(error))

    def test_smtp_send_error_redacts_password(self):
        exc = smtplib.SMTPServerDisconnected(
            "connection closed for " + self.password
        )
        error = self.run_failing_send(exc)
        message = str(error)
        self.assertNotIn(self.password, message)
        self.assertIn("***", message)
        self.assertIsNone(error.__cause__)
        self.assertNotIn(self.password, full_traceback_text(error))

    def test_os_error_redacts_password_and_has_no_unsanitized_cause(self):
        error = self.run_failing_send(
            OSError("connection reset for " + self.password)
        )
        message = str(error)
        self.assertNotIn(self.password, message)
        self.assertIn("***", message)
        self.assertIsNone(error.__cause__)
        self.assertNotIn(self.password, full_traceback_text(error))

    def test_connect_error_redacts_password_and_has_no_cause(self):
        with mock.patch(
            "smtplib.SMTP_SSL",
            side_effect=OSError("connect failed for " + self.password),
        ):
            with self.assertRaises(ChannelError) as ctx:
                self.channel.send(
                    {"channel": "mail-01", "address": "owner@yandex.ru"},
                    OutboundMessage(text="hello"),
                    self.config,
                    self.root,
                )
        message = str(ctx.exception)
        self.assertNotIn(self.password, message)
        self.assertIn("***", message)
        self.assertIsNone(ctx.exception.__cause__)
        self.assertNotIn(self.password, full_traceback_text(ctx.exception))


if __name__ == "__main__":
    unittest.main()
