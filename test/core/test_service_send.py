import copy
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from src import channels, journal, service
from src.channels.base import (
    Capabilities,
    ChannelError,
    DeliveryResult,
    Limits,
)
from src.service import (
    ServiceError,
    list_channels_data,
    list_directory_data,
    resolve_content,
    send_message,
)



def _ini_text(payload):
    def value(v):
        if isinstance(v, bool):
            return "true" if v else "false"
        if isinstance(v, list):
            return ", ".join(str(item) for item in v)
        return str(v)

    lines = []
    for key, section in payload.items():
        if isinstance(section, dict):
            if key == "channels":
                for name, values in section.items():
                    lines.append(f"[channels.{name}]")
                    for item_key, item_value in values.items():
                        lines.append(f"{item_key} = {value(item_value)}")
            else:
                lines.append(f"[{key}]")
                for item_key, item_value in section.items():
                    lines.append(f"{item_key} = {value(item_value)}")
        else:
            lines.append(f"[{key}]")
            lines.append(f"{key} = {value(section)}")
    return "\n".join(lines) + "\n"



class FakeAdapter:
    def __init__(self, name, capabilities, limits, problem=None):
        self.name = name
        self.capabilities_obj = capabilities
        self.limits_obj = limits
        self.problem = problem
        self.sent = []
        self.on_send = None

    def capabilities(self):
        return self.capabilities_obj

    def limits(self, config, config_root):
        return self.limits_obj

    def configuration_problem(self, config, config_root):
        return self.problem

    def validate_address(self, address):
        return []

    def validate_target(self, target):
        return []

    def send(self, address, message, config, config_root):
        self.sent.append(
            {
                "address": copy.deepcopy(address),
                "message": message,
                "config": config,
                "config_root": config_root,
            }
        )
        if self.on_send is not None:
            return self.on_send(address, message, config, config_root)
        if self.name == "telegram-01":
            destination = f"telegram-01:{str(address.get('chat_id', '')).strip()}"
        elif self.name == "mail-01":
            destination = f"mail-01:{address.get('address', '')}"
        elif self.name == "bitrix24-01":
            if "user_id" in address:
                destination = f"bitrix24-01:user:{address['user_id']}"
            else:
                destination = (
                    f"bitrix24-01:{address.get('kind', '')}:"
                    f"{address.get('dialog_id', '')}"
                )
        elif self.name == "firefox-01":
            destination = "firefox-01:default:other:/"
        else:
            destination = self.name
        return DeliveryResult(
            channel=self.name,
            destination=destination,
            status="ok",
            detail="",
            message_ids=["mid-1"],
        )


def default_capabilities(name):
    if name == "mail-01":
        return Capabilities(subject=True, attachments=True, formatting="plain,markdown,html")
    if name in ("telegram-01", "bitrix24-01"):
        return Capabilities(subject=False, attachments=True, formatting="plain")
    return Capabilities(
        subject=False, attachments=False, formatting="plain", url=True
    )


class ServiceSendTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.root = self.base / "config"
        self.state = self.base / "state"
        self.root.mkdir()
        self.adapters = {}
        big = Limits(1000 * 1000 * 1000, 1000 * 1000 * 1000)
        for name in channels.CHANNEL_NAMES:
            limits = Limits(0, 0) if name == "firefox-01" else big
            self.adapters[name] = FakeAdapter(
                name, default_capabilities(name), limits
            )
        self._patch = mock.patch.object(
            channels, "get_channel", side_effect=self._get_channel
        )
        self._patch.start()

    def tearDown(self):
        self._patch.stop()
        self._tmp.cleanup()

    def _get_channel(self, name):
        adapter = self.adapters.get(name)
        if adapter is None:
            raise ChannelError(f"unknown channel: {name}")
        return adapter

    def write_config(self, payload):
        target = self.root / "config" / "config.ini"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(_ini_text(payload), encoding="utf-8")

    def write_entity(self, kind, id_, payload):
        target = self.root / "directory" / kind / f"{id_}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload), encoding="utf-8")
        return target

    def write_recipient(self, id_, payload):
        return self.write_entity("recipients", id_, payload)

    def write_target(self, id_, payload):
        return self.write_entity("targets", id_, payload)

    def write_template(self, id_, payload):
        target = self.root / "templates" / f"{id_}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload), encoding="utf-8")
        return target

    def write_attachment(self, name="file.txt", data=b"attachment data"):
        target = self.base / "files" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return target

    def owner_recipient(self):
        return self.write_recipient(
            "owner",
            {
                "name": "Owner",
                "addresses": [
                    {"channel": "mail-01", "address": "owner@example.com"},
                    {"channel": "telegram-01", "chat_id": "12345"},
                ],
            },
        )


class ListingTest(ServiceSendTestBase):
    def test_list_channels_data_shape_and_problem(self):
        self.write_config({"channels": {
            "telegram-01": {"enabled": True},
            "mail-01": {"enabled": True},
            "bitrix24-01": {"enabled": True},
            "firefox-01": {"enabled": True},
        }})
        self.adapters["telegram-01"].problem = "secret file not found"
        self.adapters["mail-01"].limits_obj = Limits(10, 20)
        data = list_channels_data(config_root=self.root)
        self.assertEqual(
            [item["name"] for item in data["channels"]],
            sorted(channels.CHANNEL_NAMES),
        )
        by_name = {item["name"]: item for item in data["channels"]}
        self.assertFalse(by_name["telegram-01"]["configured"])
        self.assertEqual(by_name["telegram-01"]["problem"], "secret file not found")
        self.assertTrue(by_name["mail-01"]["configured"])
        self.assertIsNone(by_name["mail-01"]["problem"])
        self.assertEqual(
            by_name["firefox-01"]["capabilities"],
            {
                "subject": False,
                "attachments": False,
                "formatting": "plain",
                "url": True,
            },
        )
        self.assertEqual(
            by_name["mail-01"]["limits"], {"max_file_bytes": 10, "max_total_bytes": 20}
        )

    def test_list_directory_data_summaries_hide_raw_addresses(self):
        self.owner_recipient()
        self.write_target(
            "news",
            {
                "name": "News",
                "channel": "telegram-01",
                "kind": "channel",
                "chat_id": "-100999",
            },
        )
        self.write_entity(
            "lists",
            "clients",
            {
                "name": "Clients",
                "channels": ["mail-01"],
                "targets": ["news"],
                "members": {"owner": {"channels": ["mail-01"]}},
            },
        )
        data = list_directory_data(config_root=self.root)
        self.assertEqual(
            data["recipients"],
            [
                {
                    "id": "owner",
                    "name": "Owner",
                    "active": True,
                    "channels": ["mail-01", "telegram-01"],
                    "addresses": 2,
                }
            ],
        )
        self.assertEqual(
            data["targets"],
            [{"id": "news", "name": "News", "channel": "telegram-01", "kind": "channel"}],
        )
        self.assertEqual(
            data["lists"],
            [
                {
                    "id": "clients",
                    "name": "Clients",
                    "channels": ["mail-01"],
                    "members": 1,
                    "targets": 1,
                }
            ],
        )
        serialized = json.dumps(data, ensure_ascii=False)
        self.assertNotIn("owner@example.com", serialized)
        self.assertNotIn("-100999", serialized)


class FormattingTest(ServiceSendTestBase):
    def test_mail_receives_requested_format(self):
        self.owner_recipient()
        result = send_message(
            "owner",
            text="# Заголовок\n\n**жирный**",
            format="markdown",
            channels=["mail-01"],
            config_root=self.root,
            state_dir=self.state,
        )
        self.assertTrue(result["ok"])
        message = self.adapters["mail-01"].sent[-1]["message"]
        self.assertEqual(message.format, "markdown")
        self.assertIn("# Заголовок", message.text)

    def test_unsupported_format_rejected_before_delivery(self):
        self.owner_recipient()
        with self.assertRaises(ServiceError) as ctx:
            send_message(
                "owner",
                text="<b>hi</b>",
                format="html",
                config_root=self.root,
                state_dir=self.state,
            )
        self.assertIn("does not support format html", str(ctx.exception))
        self.assertEqual(self.adapters["mail-01"].sent, [])
        self.assertEqual(self.adapters["telegram-01"].sent, [])

    def test_template_format_is_inherited_and_overridden(self):
        self.write_template(
            "rich",
            {"text": "**Hi {{ name }}**", "format": "markdown"},
        )
        self.owner_recipient()
        result = send_message(
            "owner",
            template="rich",
            channels=["mail-01"],
            config_root=self.root,
            state_dir=self.state,
        )
        self.assertTrue(result["ok"])
        self.assertEqual(self.adapters["mail-01"].sent[-1]["message"].format, "markdown")
        result = send_message(
            "owner",
            template="rich",
            format="plain",
            channels=["mail-01"],
            config_root=self.root,
            state_dir=self.state,
        )
        self.assertTrue(result["ok"])
        self.assertEqual(self.adapters["mail-01"].sent[-1]["message"].format, "plain")


class ResolveContentTest(ServiceSendTestBase):
    def test_requires_text_template_or_url(self):
        with self.assertRaises(ServiceError):
            resolve_content("", "", None, None, self.root)
        with self.assertRaises(ServiceError):
            resolve_content("   ", "", None, None, self.root)
        text, subject, url, variables, format_kind = resolve_content(
            "", "", None, None, self.root, url="https://example.com"
        )
        self.assertEqual(
            (text, subject, url, variables, format_kind),
            ("", "", "https://example.com", {}, "plain"),
        )

    def test_template_defaults_and_explicit_overrides(self):
        self.write_template(
            "welcome",
            {
                "subject": "S {{ note }}",
                "text": "Hi {{ name }} {{ note }}",
                "url": "https://example.com/{{ id }}",
            },
        )
        text, subject, url, variables, format_kind = resolve_content(
            "", "", "welcome", {"note": 7}, self.root
        )
        self.assertEqual(text, "Hi {{ name }} {{ note }}")
        self.assertEqual(subject, "S {{ note }}")
        self.assertEqual(url, "https://example.com/{{ id }}")
        self.assertEqual(variables, {"note": "7"})
        self.assertEqual(format_kind, "plain")

        text, subject, url, variables, format_kind = resolve_content(
            "Custom", "Subj", "welcome", None, self.root,
            url="https://x", format="markdown",
        )
        self.assertEqual(text, "Custom")
        self.assertEqual(subject, "Subj")
        self.assertEqual(url, "https://x")
        self.assertEqual(format_kind, "markdown")

    def test_variables_validation_and_string_conversion(self):
        with self.assertRaises(ServiceError):
            resolve_content("hi", "", None, ["bad"], self.root)
        with self.assertRaises(ServiceError):
            resolve_content("hi", "", None, {1: "x"}, self.root)
        _, _, _, merged, _ = resolve_content(
            "hi", "", None, {"a": 1, "b": True, "c": 2.5}, self.root
        )
        self.assertEqual(merged, {"a": "1", "b": "True", "c": "2.5"})

    def test_invalid_types_and_missing_template(self):
        with self.assertRaises(ServiceError):
            resolve_content("hi", None, None, None, self.root)
        with self.assertRaises(ServiceError):
            resolve_content("hi", "", "missing", None, self.root)
        with self.assertRaises(ServiceError):
            resolve_content("hi", "", None, None, self.root, format="rtf")


class SendMessageTest(ServiceSendTestBase):
    def test_recipient_sends_to_all_active_addresses_and_honours_selection(self):
        self.owner_recipient()
        result = send_message(
            "owner", text="hello", config_root=self.root, state_dir=self.state
        )
        self.assertTrue(result["ok"])
        self.assertEqual(len(result["results"]), 2)
        self.assertEqual(len(self.adapters["mail-01"].sent), 1)
        self.assertEqual(len(self.adapters["telegram-01"].sent), 1)
        self.assertEqual(result["attachments"], [])
        for item in result["results"]:
            self.assertEqual(
                set(item), {"channel", "destination", "status", "detail", "message_ids"}
            )

        result = send_message(
            "owner",
            text="hello",
            channels=["mail-01"],
            config_root=self.root,
            state_dir=self.state,
        )
        self.assertTrue(result["ok"])
        self.assertEqual(len(self.adapters["mail-01"].sent), 2)
        self.assertEqual(len(self.adapters["telegram-01"].sent), 1)
        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(result["results"][0]["channel"], "mail-01")
        self.assertEqual(
            self.adapters["mail-01"].sent[-1]["config_root"], self.root
        )

    def test_duplicate_addresses_deliver_once(self):
        self.write_recipient(
            "owner",
            {
                "name": "Owner",
                "addresses": [
                    {"channel": "mail-01", "address": "owner@example.com"},
                    {"channel": "mail-01", "address": "owner@example.com"},
                ],
            },
        )
        result = send_message(
            "owner", text="hello", config_root=self.root, state_dir=self.state
        )
        self.assertTrue(result["ok"])
        self.assertEqual(len(result["results"]), 1)
        self.assertEqual(len(self.adapters["mail-01"].sent), 1)

    def test_inactive_and_unconfigured_addresses_skipped(self):
        self.write_recipient(
            "owner",
            {
                "addresses": [
                    {
                        "channel": "mail-01",
                        "address": "owner@example.com",
                        "active": False,
                    },
                    {"channel": "telegram-01", "chat_id": "1"},
                    {"channel": "bitrix24-01", "user_id": "42"},
                ],
            },
        )
        self.adapters["bitrix24-01"].problem = "webhook missing"
        result = send_message(
            "owner", text="hello", config_root=self.root, state_dir=self.state
        )
        self.assertTrue(result["ok"])
        self.assertEqual([item["channel"] for item in result["results"]], ["telegram-01"])
        self.assertEqual(self.adapters["telegram-01"].sent[0]["address"]["chat_id"], "1")
        self.assertEqual(self.adapters["mail-01"].sent, [])
        self.assertEqual(self.adapters["bitrix24-01"].sent, [])

    def test_no_configured_destinations_and_inactive_recipient_rejected(self):
        self.write_recipient(
            "owner",
            {"addresses": [{"channel": "mail-01", "address": "owner@example.com"}]},
        )
        self.adapters["mail-01"].problem = "disabled"
        with self.assertRaises(ServiceError) as ctx:
            send_message(
                "owner", text="hello", config_root=self.root, state_dir=self.state
            )
        self.assertIn("no active configured destinations", str(ctx.exception))
        self.assertEqual(self.adapters["mail-01"].sent, [])

        self.write_recipient(
            "muted",
            {
                "active": False,
                "addresses": [{"channel": "mail-01", "address": "m@example.com"}],
            },
        )
        with self.assertRaises(ServiceError) as ctx:
            send_message(
                "muted", text="hello", config_root=self.root, state_dir=self.state
            )
        self.assertIn("inactive", str(ctx.exception))
        self.assertEqual(self.adapters["mail-01"].sent, [])

    def test_channel_selection_validation(self):
        self.owner_recipient()
        with self.assertRaises(ServiceError):
            send_message(
                "owner",
                text="hi",
                channels=["unknown"],
                config_root=self.root,
                state_dir=self.state,
            )
        with self.assertRaises(ServiceError):
            send_message(
                "owner",
                text="hi",
                channels=[],
                config_root=self.root,
                state_dir=self.state,
            )
        self.assertEqual(self.adapters["mail-01"].sent, [])
        self.assertEqual(self.adapters["telegram-01"].sent, [])

    def test_target_sends_once_to_raw_target(self):
        self.write_target(
            "news",
            {
                "name": "News",
                "channel": "telegram-01",
                "kind": "channel",
                "chat_id": "-100",
            },
        )
        result = send_message(
            "news", text="hello", config_root=self.root, state_dir=self.state
        )
        self.assertTrue(result["ok"])
        self.assertEqual(len(self.adapters["telegram-01"].sent), 1)
        address = self.adapters["telegram-01"].sent[0]["address"]
        self.assertEqual(address["chat_id"], "-100")
        self.assertEqual(address["kind"], "channel")
        with self.assertRaises(ServiceError):
            send_message(
                "news",
                text="hello",
                channels=["mail-01"],
                config_root=self.root,
                state_dir=self.state,
            )
        self.assertEqual(len(self.adapters["telegram-01"].sent), 1)

    def test_raw_address_and_unknown_id_rejected(self):
        self.owner_recipient()
        for raw in ("owner@example.com", "12345", "missing"):
            with self.assertRaises(ServiceError) as ctx:
                send_message(
                    raw, text="hi", config_root=self.root, state_dir=self.state
                )
            message = str(ctx.exception)
            self.assertIn("unknown recipient or target id", message)
            self.assertIn("owner", message)
        self.assertEqual(self.adapters["mail-01"].sent, [])
        self.assertEqual(self.adapters["telegram-01"].sent, [])

    def test_template_builtins_and_overrides_per_destination(self):
        self.owner_recipient()
        self.write_template(
            "welcome",
            {"subject": "Subject {{ note }}", "text": "Hi {{ name }} ({{ id }}) {{ note }}"},
        )
        result = send_message(
            "owner",
            template="welcome",
            variables={"note": 7},
            config_root=self.root,
            state_dir=self.state,
        )
        self.assertTrue(result["ok"])
        mail_message = self.adapters["mail-01"].sent[0]["message"]
        telegram_message = self.adapters["telegram-01"].sent[0]["message"]
        self.assertEqual(mail_message.text, "Hi Owner (owner) 7")
        self.assertEqual(mail_message.subject, "Subject 7")
        self.assertEqual(telegram_message.text, "Hi Owner (owner) 7")
        self.assertEqual(telegram_message.subject, "Subject 7")

        send_message(
            "owner",
            text="Custom {{ id }}",
            subject="Override {{ note }}",
            template="welcome",
            variables={"note": "x"},
            channels=["mail-01"],
            config_root=self.root,
            state_dir=self.state,
        )
        override_message = self.adapters["mail-01"].sent[1]["message"]
        self.assertEqual(override_message.text, "Custom owner")
        self.assertEqual(override_message.subject, "Override x")

    def test_firefox_target_renders_url_template(self):
        self.write_target(
            "bookmarks",
            {
                "channel": "firefox-01",
                "kind": "folder",
                "profile": "default-release",
                "root": "toolbar",
                "folder_path": ["Docs"],
            },
        )
        self.write_template(
            "link",
            {"text": "Read {{ name }}", "url": "https://example.com/{{ id }}"},
        )
        result = send_message(
            "bookmarks",
            template="link",
            config_root=self.root,
            state_dir=self.state,
        )
        self.assertTrue(result["ok"])
        message = self.adapters["firefox-01"].sent[0]["message"]
        self.assertEqual(message.text, "Read bookmarks")
        self.assertEqual(message.url, "https://example.com/bookmarks")
        self.assertEqual(
            result["results"][0]["channel"], "firefox-01"
        )

    def test_url_on_channel_without_url_capability_blocks(self):
        self.owner_recipient()
        with self.assertRaises(ServiceError) as ctx:
            send_message(
                "owner",
                text="hello",
                url="https://example.com",
                config_root=self.root,
                state_dir=self.state,
            )
        self.assertIn("does not support url", str(ctx.exception))
        self.assertEqual(self.adapters["mail-01"].sent, [])
        self.assertEqual(self.adapters["telegram-01"].sent, [])

    def test_firefox_requires_url_and_title(self):
        self.write_target(
            "bookmarks",
            {"channel": "firefox-01", "kind": "folder"},
        )
        with self.assertRaises(ServiceError) as ctx:
            send_message(
                "bookmarks",
                text="Title",
                config_root=self.root,
                state_dir=self.state,
            )
        self.assertIn("requires a non-empty url", str(ctx.exception))
        with self.assertRaises(ServiceError) as ctx:
            send_message(
                "bookmarks",
                url="https://example.com",
                config_root=self.root,
                state_dir=self.state,
            )
        self.assertIn("requires a non-empty title", str(ctx.exception))
        self.assertEqual(self.adapters["firefox-01"].sent, [])

    def test_empty_text_without_attachments_or_url_blocks(self):
        self.owner_recipient()
        with self.assertRaises(ServiceError):
            send_message(
                "owner", text="", config_root=self.root, state_dir=self.state
            )
        self.assertEqual(self.adapters["mail-01"].sent, [])
        self.assertEqual(self.adapters["telegram-01"].sent, [])

    def test_attachments_only_message_allowed(self):
        self.owner_recipient()
        attachment = self.write_attachment(data=b"file-bytes")
        result = send_message(
            "owner",
            text="",
            channels=["mail-01"],
            attachments=[str(attachment)],
            config_root=self.root,
            state_dir=self.state,
        )
        self.assertTrue(result["ok"])
        message = self.adapters["mail-01"].sent[0]["message"]
        self.assertEqual(message.text, "")
        self.assertEqual(len(message.attachments), 1)
        self.assertEqual(message.attachments[0].name, "file.txt")
        self.assertEqual(
            result["attachments"][0]["path"], os.path.realpath(str(attachment))
        )
        self.assertEqual(result["attachments"][0]["size"], len(b"file-bytes"))
        self.assertEqual(len(result["attachments"][0]["sha256"]), 64)

    def test_all_destinations_validated_before_first_send(self):
        self.owner_recipient()
        self.adapters["telegram-01"].capabilities_obj = Capabilities(
            subject=False, attachments=False, formatting="plain"
        )
        attachment = self.write_attachment()
        with self.assertRaises(ServiceError) as ctx:
            send_message(
                "owner",
                text="hello",
                attachments=[str(attachment)],
                config_root=self.root,
                state_dir=self.state,
            )
        message = str(ctx.exception)
        self.assertIn("telegram-01", message)
        self.assertIn("attachments", message)
        self.assertEqual(self.adapters["mail-01"].sent, [])
        self.assertEqual(self.adapters["telegram-01"].sent, [])

    def test_attachment_limits_use_smaller_of_adapter_and_config(self):
        self.owner_recipient()
        attachment = self.write_attachment(data=b"123456")
        self.write_config({"attachments": {"max_file_bytes": 5}})
        with self.assertRaises(ServiceError) as ctx:
            send_message(
                "owner",
                text="hi",
                channels=["mail-01"],
                attachments=[str(attachment)],
                config_root=self.root,
                state_dir=self.state,
            )
        self.assertIn("exceeds per-file limit of 5", str(ctx.exception))
        self.assertEqual(self.adapters["mail-01"].sent, [])

        self.write_config({"attachments": {"max_file_bytes": 100}})
        self.adapters["mail-01"].limits_obj = Limits(3, 100)
        with self.assertRaises(ServiceError) as ctx:
            send_message(
                "owner",
                text="hi",
                channels=["mail-01"],
                attachments=[str(attachment)],
                config_root=self.root,
                state_dir=self.state,
            )
        self.assertIn("exceeds per-file limit of 3", str(ctx.exception))
        self.assertEqual(self.adapters["mail-01"].sent, [])

    def test_attachment_allowed_roots_enforced(self):
        self.owner_recipient()
        attachment = self.write_attachment()
        allowed = self.base / "allowed"
        allowed.mkdir()
        self.write_config({"attachments": {"allowed_roots": [str(allowed)]}})
        with self.assertRaises(ServiceError) as ctx:
            send_message(
                "owner",
                text="hi",
                channels=["mail-01"],
                attachments=[str(attachment)],
                config_root=self.root,
                state_dir=self.state,
            )
        self.assertIn("outside allowed roots", str(ctx.exception))
        self.assertEqual(self.adapters["mail-01"].sent, [])

    def test_subject_mismatch_not_blocking(self):
        self.owner_recipient()
        result = send_message(
            "owner",
            text="hello",
            subject="Subject",
            channels=["telegram-01"],
            config_root=self.root,
            state_dir=self.state,
        )
        self.assertTrue(result["ok"])
        self.assertEqual(self.adapters["telegram-01"].sent[0]["message"].subject, "Subject")

    def test_adapter_failure_sanitized_and_journal_has_no_content(self):
        self.owner_recipient()
        attachment = self.write_attachment(data=b"ATTACHMENT_SECRET_BODY")

        def fail(address, message, config, config_root):
            raise RuntimeError("SECRET_BODY_TOKEN")

        self.adapters["mail-01"].on_send = fail
        result = send_message(
            "owner",
            text="BODY_SECRET_TOKEN",
            subject="SUBJECT_SECRET_TOKEN",
            channels=["mail-01"],
            attachments=[str(attachment)],
            config_root=self.root,
            state_dir=self.state,
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["results"][0]["status"], "failed")
        detail = result["results"][0]["detail"]
        self.assertIn("RuntimeError", detail)
        self.assertNotIn("SECRET_BODY_TOKEN", detail)

        events = journal.read_events(self.state)
        self.assertEqual(
            [event["type"] for event in events],
            ["send_destination", "send_summary"],
        )
        raw_journal = (self.state / "events.jsonl").read_text(encoding="utf-8")
        for forbidden in (
            "BODY_SECRET_TOKEN",
            "SUBJECT_SECRET_TOKEN",
            "SECRET_BODY_TOKEN",
            "ATTACHMENT_SECRET_BODY",
        ):
            self.assertNotIn(forbidden, raw_journal)
        destination_event = events[0]
        self.assertEqual(destination_event["id"], "owner")
        self.assertEqual(destination_event["channel"], "mail-01")
        self.assertEqual(destination_event["status"], "failed")
        self.assertEqual(destination_event["to"], "owner")
        self.assertEqual(
            set(destination_event["attachments"][0]), {"name", "size", "sha256"}
        )
        self.assertEqual(destination_event["attachments"][0]["name"], "file.txt")
        self.assertEqual(events[1]["ok"], False)

    def test_channel_error_detail_preserved_and_results_ok(self):
        self.owner_recipient()

        def fail(address, message, config, config_root):
            raise ChannelError("smtp error ***")

        self.adapters["mail-01"].on_send = fail
        result = send_message(
            "owner",
            text="hello",
            channels=["mail-01"],
            config_root=self.root,
            state_dir=self.state,
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["results"][0]["detail"], "smtp error ***")

        result = send_message(
            "owner",
            text="hello",
            channels=["telegram-01"],
            config_root=self.root,
            state_dir=self.state,
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["results"][0]["status"], "ok")


if __name__ == "__main__":
    unittest.main()
