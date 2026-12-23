import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from src import channels
from src.attachments import Attachment
from src.channels.base import (
    Capabilities,
    ChannelError,
    DeliveryResult,
    Destination,
    Limits,
    OutboundMessage,
)


class DataclassContractTest(unittest.TestCase):
    def test_capabilities_defaults_and_fields(self):
        caps = Capabilities(subject=False, attachments=True, formatting="plain")
        self.assertFalse(caps.subject)
        self.assertTrue(caps.attachments)
        self.assertEqual(caps.formatting, "plain")
        self.assertFalse(caps.url)
        self.assertTrue(
            Capabilities(False, True, "plain", url=True).url
        )
        self.assertEqual(
            Capabilities(False, True, "plain", url=True),
            Capabilities(subject=False, attachments=True, formatting="plain", url=True),
        )

    def test_limits_fields(self):
        limits = Limits(max_file_bytes=10, max_total_bytes=20)
        self.assertEqual(limits.max_file_bytes, 10)
        self.assertEqual(limits.max_total_bytes, 20)

    def test_outbound_message_defaults(self):
        message = OutboundMessage(text="hello")
        self.assertEqual(message.text, "hello")
        self.assertEqual(message.subject, "")
        self.assertEqual(message.url, "")
        self.assertEqual(message.attachments, [])
        attachment = Attachment(
            path="/tmp/a.txt",
            name="a.txt",
            size=1,
            sha256="0" * 64,
            content_type="text/plain",
        )
        full = OutboundMessage(
            text="hello",
            subject="sub",
            url="https://example.com",
            attachments=[attachment],
        )
        self.assertEqual(full.subject, "sub")
        self.assertEqual(full.url, "https://example.com")
        self.assertEqual(full.attachments, [attachment])

    def test_destination_defaults(self):
        destination = Destination(
            channel="telegram-01",
            address={"chat_id": "1"},
            label="telegram-01:1",
        )
        self.assertEqual(destination.channel, "telegram-01")
        self.assertEqual(destination.address, {"chat_id": "1"})
        self.assertEqual(destination.label, "telegram-01:1")
        self.assertIsNone(destination.recipient_id)
        self.assertEqual(destination.recipient_name, "")
        full = Destination(
            channel="mail-01",
            address={"address": "a@example.com"},
            label="mail-01:a@example.com",
            recipient_id="owner",
            recipient_name="Owner",
        )
        self.assertEqual(full.recipient_id, "owner")
        self.assertEqual(full.recipient_name, "Owner")

    def test_delivery_result_defaults(self):
        result = DeliveryResult(
            channel="telegram-01",
            destination="telegram-01:1",
            status="ok",
        )
        self.assertEqual(result.channel, "telegram-01")
        self.assertEqual(result.destination, "telegram-01:1")
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.detail, "")
        self.assertEqual(result.message_ids, [])
        full = DeliveryResult(
            channel="telegram-01",
            destination="telegram-01:1",
            status="failed",
            detail="boom",
            message_ids=["1"],
        )
        self.assertEqual(full.detail, "boom")
        self.assertEqual(full.message_ids, ["1"])

    def test_channel_error_is_exception(self):
        self.assertTrue(issubclass(ChannelError, Exception))
        with self.assertRaises(ChannelError):
            raise ChannelError("bad")


class RegistryTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.token = "123456:FAKE-TEST-TOKEN"
        secrets = self.root / "secrets"
        secrets.mkdir()
        token_file = secrets / "telegram-token"
        token_file.write_text(self.token + "\n", encoding="utf-8")
        if os.name != "nt":
            os.chmod(token_file, 0o600)
        self.config = {
            "channels": {
                "telegram-01": {
                    "enabled": True,
                    "token_file": "secrets/telegram-token",
                }
            }
        }

    def tearDown(self):
        self._tmp.cleanup()

    def test_channel_names(self):
        self.assertEqual(
            channels.CHANNEL_NAMES,
            ("telegram-01", "mail-01", "bitrix24-01", "firefox-01"),
        )

    def test_get_channel_telegram(self):
        adapter = channels.get_channel("telegram-01")
        self.assertEqual(adapter.name, "telegram-01")
        self.assertTrue(callable(adapter.capabilities))
        self.assertTrue(callable(adapter.limits))
        self.assertTrue(callable(adapter.configuration_problem))
        self.assertTrue(callable(adapter.validate_address))
        self.assertTrue(callable(adapter.validate_target))
        self.assertTrue(callable(adapter.send))

    def test_get_channel_unknown_and_unimplemented_raise(self):
        with self.assertRaises(ChannelError) as ctx:
            channels.get_channel("nope")
        self.assertIn("unknown channel", str(ctx.exception))
        with mock.patch.object(
            channels, "CHANNEL_NAMES", channels.CHANNEL_NAMES + ("ghost",)
        ), mock.patch.dict(
            channels._ADAPTER_TARGETS, {"ghost": (".ghost", "Ghost")}
        ):
            with self.assertRaises(ChannelError) as ctx:
                channels.get_channel("ghost")
            self.assertIn("ghost", str(ctx.exception))

    def test_wrappers_delegate_to_telegram(self):
        caps = channels.channel_capabilities("telegram-01")
        self.assertEqual(
            caps,
            Capabilities(
                subject=False,
                attachments=True,
                formatting="plain",
                url=False,
            ),
        )
        limits = channels.channel_limits("telegram-01", self.config, self.root)
        self.assertEqual(limits.max_file_bytes, 50 * 1024 * 1024)
        self.assertEqual(limits.max_total_bytes, 50 * 1024 * 1024)
        self.assertIsNone(
            channels.channel_configuration_problem("telegram-01", self.config, self.root)
        )
        self.assertEqual(
            channels.validate_address(
                "telegram-01", {"channel": "telegram-01", "chat_id": "123"}
            ),
            [],
        )
        self.assertTrue(
            channels.validate_address("telegram-01", {"chat_id": ""})
        )
        self.assertEqual(
            channels.validate_target(
                "telegram-01",
                {"channel": "telegram-01", "kind": "channel", "chat_id": "-100"},
            ),
            [],
        )
        self.assertTrue(
            channels.validate_target(
                "telegram-01", {"kind": "group", "chat_id": "-100"}
            )
        )

    def test_wrappers_delegate_to_mail(self):
        caps = channels.channel_capabilities("mail-01")
        self.assertTrue(caps.subject)
        self.assertTrue(caps.attachments)
        limits = channels.channel_limits("mail-01", self.config, self.root)
        self.assertEqual(limits.max_file_bytes, 25 * 1024 * 1024)
        self.assertEqual(limits.max_total_bytes, 25 * 1024 * 1024)
        self.assertEqual(
            channels.validate_address(
                "mail-01", {"channel": "mail-01", "address": "owner@example.com"}
            ),
            [],
        )
        self.assertTrue(
            channels.validate_address("mail-01", {"channel": "mail-01", "address": ""})
        )
        self.assertEqual(
            channels.validate_target(
                "mail-01",
                {
                    "channel": "mail-01",
                    "kind": "mailbox",
                    "address": "owner@example.com",
                },
            ),
            [],
        )
        self.assertTrue(
            channels.validate_target(
                "mail-01",
                {"channel": "mail-01", "kind": "chat", "address": "owner@example.com"},
            )
        )

    def test_wrappers_delegate_to_bitrix24(self):
        caps = channels.channel_capabilities("bitrix24-01")
        self.assertFalse(caps.subject)
        self.assertTrue(caps.attachments)
        self.assertEqual(caps.formatting, "plain")
        limits = channels.channel_limits("bitrix24-01", self.config, self.root)
        self.assertEqual(limits.max_file_bytes, 20 * 1024 * 1024)
        self.assertEqual(limits.max_total_bytes, 20 * 1024 * 1024)
        self.assertEqual(
            channels.validate_address(
                "bitrix24-01", {"channel": "bitrix24-01", "user_id": "42"}
            ),
            [],
        )
        self.assertTrue(
            channels.validate_address("bitrix24-01", {"channel": "bitrix24-01", "user_id": ""})
        )
        self.assertEqual(
            channels.validate_target(
                "bitrix24-01",
                {"channel": "bitrix24-01", "kind": "chat", "dialog_id": "chat1"},
            ),
            [],
        )
        self.assertTrue(
            channels.validate_target(
                "bitrix24-01", {"kind": "user", "dialog_id": "1"}
            )
        )

    def test_wrappers_delegate_to_firefox(self):
        caps = channels.channel_capabilities("firefox-01")
        self.assertFalse(caps.subject)
        self.assertFalse(caps.attachments)
        self.assertTrue(caps.url)
        self.assertEqual(caps.formatting, "plain")
        limits = channels.channel_limits("firefox-01", self.config, self.root)
        self.assertEqual(limits.max_file_bytes, 0)
        self.assertEqual(limits.max_total_bytes, 0)
        self.assertEqual(
            channels.validate_address(
                "firefox-01", {"channel": "firefox-01", "path": "x"}
            ),
            ["firefox channel accepts targets only"],
        )
        self.assertEqual(
            channels.validate_target(
                "firefox-01",
                {
                    "channel": "firefox-01",
                    "kind": "folder",
                    "profile": "default",
                    "root": "toolbar",
                    "folder_path": ["Dev"],
                },
            ),
            [],
        )
        self.assertTrue(
            channels.validate_target(
                "firefox-01", {"channel": "firefox-01", "kind": "chat"}
            )
        )

    def test_wrappers_raise_channel_error_for_missing_adapter(self):
        for call in (
            lambda: channels.channel_capabilities("unknown"),
            lambda: channels.channel_limits("unknown", self.config, self.root),
            lambda: channels.channel_configuration_problem(
                "unknown", self.config, self.root
            ),
        ):
            with self.subTest(call=call):
                with self.assertRaises(ChannelError):
                    call()

    def test_validation_unknown_channel_is_rejected(self):
        self.assertEqual(
            channels.validate_address(
                "custom", {"channel": "custom", "address": "owner@example.com"}
            ),
            ["unknown channel: custom"],
        )
        self.assertEqual(
            channels.validate_target(
                "custom", {"channel": "custom", "kind": "x"}
            ),
            ["unknown channel: custom"],
        )

    def test_configuration_problem_reports_missing_secret_without_value(self):
        config = {
            "channels": {
                "telegram-01": {
                    "enabled": True,
                    "token_file": "secrets/missing-token",
                }
            }
        }
        problem = channels.channel_configuration_problem(
            "telegram-01", config, self.root
        )
        self.assertIsNotNone(problem)
        self.assertIn("missing-token", problem)
        self.assertNotIn(self.token, problem)


if __name__ == "__main__":
    unittest.main()
