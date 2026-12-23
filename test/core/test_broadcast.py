import copy
import json
import os
import re
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from src import channels, journal
from src.channels.base import (
    Capabilities,
    ChannelError,
    DeliveryResult,
    Limits,
)
from src.service import (
    ServiceError,
    preview_broadcast,
    send_broadcast,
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
            profile = address.get("profile") or "default"
            root_name = address.get("root") or "other"
            folder_path = address.get("folder_path") or []
            destination = (
                f"firefox-01:{profile}:{root_name}:/{'/'.join(folder_path)}"
            )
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


class BroadcastTestBase(unittest.TestCase):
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

    def write_list(self, id_, payload):
        return self.write_entity("lists", id_, payload)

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

    def preview(self, list_id, **kwargs):
        kwargs.setdefault("config_root", self.root)
        kwargs.setdefault("state_dir", self.state)
        return preview_broadcast(list_id, **kwargs)

    def send(self, broadcast_id):
        return send_broadcast(
            broadcast_id, config_root=self.root, state_dir=self.state
        )


class PreviewExpansionTest(BroadcastTestBase):
    def setUp(self):
        super().setUp()
        self.write_recipient(
            "owner",
            {
                "name": "Owner",
                "addresses": [
                    {"channel": "mail-01", "address": "owner@example.com"},
                    {"channel": "telegram-01", "chat_id": "111"},
                ],
            },
        )
        self.write_recipient(
            "anna",
            {
                "name": "Anna",
                "addresses": [
                    {"channel": "mail-01", "address": "anna@example.com"},
                    {"channel": "telegram-01", "chat_id": "222"},
                ],
            },
        )
        self.write_recipient(
            "muted",
            {
                "name": "Muted",
                "active": False,
                "addresses": [{"channel": "mail-01", "address": "muted@example.com"}],
            },
        )
        self.write_target(
            "news",
            {
                "name": "News",
                "channel": "telegram-01",
                "kind": "channel",
                "chat_id": "-100",
            },
        )
        self.write_list(
            "clients",
            {
                "name": "Clients",
                "channels": ["mail-01"],
                "targets": ["news"],
                "members": {
                    "owner": {"channels": ["telegram-01"]},
                    "anna": {},
                    "muted": {},
                },
            },
        )

    def test_member_list_and_default_channel_selection(self):
        result = self.preview("clients", text="Hello {{ name }}")
        self.assertTrue(result["ok"])
        destination_ids = sorted(
            (dest["id"], dest["channel"]) for dest in result["destinations"]
        )
        self.assertEqual(
            destination_ids,
            [("anna", "mail-01"), ("news", "telegram-01"), ("owner", "telegram-01")],
        )
        self.assertEqual(result["counts"]["destinations"], 3)
        self.assertEqual(result["counts"]["by_channel"], {"telegram-01": 2, "mail-01": 1})
        self.assertEqual(result["counts"]["skipped"], 3)
        skipped = {
            (item["id"], item["channel"]): item["reason"]
            for item in result["skipped"]
        }
        self.assertEqual(
            skipped,
            {
                ("owner", "mail-01"): "unselected",
                ("anna", "telegram-01"): "unselected",
                ("muted", "mail-01"): "recipient_inactive",
            },
        )

        self.write_list("defaults", {"members": {"anna": {}}})
        defaulted = self.preview("defaults", text="Hi")
        self.assertTrue(defaulted["ok"])
        self.assertEqual(
            sorted(dest["channel"] for dest in defaulted["destinations"]),
            ["mail-01", "telegram-01"],
        )

    def test_broadcast_preserves_format_with_template(self):
        self.write_template("rich", {"text": "**Hello {{ name }}**", "format": "markdown"})
        self.write_list("mailonly", {"members": {"owner": {"channels": ["mail-01"]}}})
        preview = self.preview("mailonly", template="rich")
        self.assertTrue(preview["ok"])
        self.assertTrue(preview["samples"][0]["text"].startswith("**Hello"))
        result = self.send(preview["broadcast_id"])
        self.assertTrue(result["ok"])
        message = self.adapters["mail-01"].sent[-1]["message"]
        self.assertEqual(message.format, "markdown")
        self.assertEqual(message.text, "**Hello Owner**")

    def test_broadcast_format_unsupported_by_selected_channel(self):
        self.write_list("telegramonly", {"members": {"owner": {"channels": ["telegram-01"]}}})
        preview = self.preview("telegramonly", text="<b>hi</b>", format="html")
        self.assertFalse(preview["ok"])
        self.assertTrue(any("does not support format html" in item for item in preview["errors"]))

    def test_unconfigured_channel_skipped(self):
        self.adapters["telegram-01"].problem = "token missing"
        self.write_list("direct", {"members": {"owner": {"channels": ["telegram-01"]}}})
        result = self.preview("direct", text="Hi")
        self.assertFalse(result["ok"])
        self.assertEqual(result["destinations"], [])
        self.assertEqual(
            [(item["id"], item["channel"], item["reason"]) for item in result["skipped"]],
            [("owner", "mail-01", "unselected"), ("owner", "telegram-01", "unconfigured")],
        )
        self.assertTrue(any("no destinations" in item for item in result["errors"]))

    def test_targets_added_once_regardless_of_members(self):
        self.write_list(
            "targets-only",
            {"targets": ["news"], "members": {"anna": {"active": False}}},
        )
        result = self.preview("targets-only", text="Hi")
        self.assertTrue(result["ok"])
        self.assertEqual(len(result["destinations"]), 1)
        destination = result["destinations"][0]
        self.assertEqual(destination["entity"], "target")
        self.assertEqual(destination["id"], "news")
        self.assertEqual(destination["channel"], "telegram-01")

    def test_unknown_list_and_missing_preview_raise(self):
        with self.assertRaises(ServiceError) as ctx:
            self.preview("missing", text="Hi")
        self.assertIn("unknown list id", str(ctx.exception))
        self.assertIn("clients", str(ctx.exception))
        with self.assertRaises(ServiceError) as ctx:
            self.send("deadbeefdeadbeef")
        self.assertIn("preview not found", str(ctx.exception))
        with self.assertRaises(ServiceError) as ctx:
            self.send("../escape")
        self.assertIn("invalid broadcast id", str(ctx.exception))
        with self.assertRaises(ServiceError):
            self.preview("clients", template="missing")


class DedupeTest(BroadcastTestBase):
    def test_duplicate_recipient_addresses_and_targets_deliver_once(self):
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
        self.write_target(
            "owner-mail",
            {
                "name": "Owner mailbox",
                "channel": "mail-01",
                "kind": "mailbox",
                "address": "owner@example.com",
            },
        )
        self.write_target(
            "t1",
            {"channel": "telegram-01", "kind": "chat", "chat_id": "555"},
        )
        self.write_target(
            "t2",
            {"channel": "telegram-01", "kind": "channel", "chat_id": "555"},
        )
        self.write_list(
            "all",
            {
                "channels": ["mail-01", "telegram-01"],
                "targets": ["owner-mail", "t1", "t2"],
                "members": {"owner": {}},
            },
        )
        result = self.preview("all", text="Hello")
        self.assertTrue(result["ok"])
        self.assertEqual(len(result["destinations"]), 2)
        self.assertEqual(
            sorted((dest["id"], dest["channel"]) for dest in result["destinations"]),
            [("owner", "mail-01"), ("t1", "telegram-01")],
        )
        duplicate_skips = [
            item for item in result["skipped"] if item["reason"] == "duplicate"
        ]
        self.assertEqual(
            sorted((item["id"], item["channel"]) for item in duplicate_skips),
            [("owner", "mail-01"), ("owner-mail", "mail-01"), ("t2", "telegram-01")],
        )

        sent = self.send(result["broadcast_id"])
        self.assertTrue(sent["ok"])
        self.assertEqual(len(self.adapters["mail-01"].sent), 1)
        self.assertEqual(len(self.adapters["telegram-01"].sent), 1)


class UnsubscribeAndMuteTest(BroadcastTestBase):
    def test_per_list_unsubscribe_differs_from_global_mute(self):
        self.write_recipient(
            "owner",
            {
                "name": "Owner",
                "addresses": [{"channel": "mail-01", "address": "owner@example.com"}],
            },
        )
        self.write_recipient(
            "anna",
            {
                "name": "Anna",
                "addresses": [{"channel": "mail-01", "address": "anna@example.com"}],
            },
        )
        self.write_recipient(
            "muted",
            {
                "name": "Muted",
                "active": False,
                "addresses": [{"channel": "mail-01", "address": "muted@example.com"}],
            },
        )
        self.write_list(
            "unsubscribed",
            {
                "channels": ["mail-01"],
                "members": {
                    "owner": {"active": False},
                    "anna": {},
                },
            },
        )
        self.write_list(
            "muted-list",
            {
                "channels": ["mail-01"],
                "members": {"muted": {"active": True}},
            },
        )

        unsubscribed = self.preview("unsubscribed", text="Hello")
        self.assertTrue(unsubscribed["ok"])
        self.assertEqual(
            [dest["id"] for dest in unsubscribed["destinations"]], ["anna"]
        )
        self.assertEqual(
            unsubscribed["skipped"],
            [{"id": "owner", "channel": "mail-01", "reason": "member_inactive"}],
        )
        sent = self.send(unsubscribed["broadcast_id"])
        self.assertTrue(sent["ok"])
        self.assertEqual(
            [record["address"]["address"] for record in self.adapters["mail-01"].sent],
            ["anna@example.com"],
        )

        muted = self.preview("muted-list", text="Hello")
        self.assertFalse(muted["ok"])
        self.assertEqual(muted["destinations"], [])
        self.assertEqual(
            muted["skipped"],
            [{"id": "muted", "channel": "mail-01", "reason": "recipient_inactive"}],
        )

        # Per-list unsubscribe leaves direct sends to owner available.
        direct = send_message(
            "owner",
            text="Direct",
            config_root=self.root,
            state_dir=self.state,
        )
        self.assertTrue(direct["ok"])
        self.assertEqual(self.adapters["mail-01"].sent[-1]["address"]["address"], "owner@example.com")
        with self.assertRaises(ServiceError):
            send_message(
                "muted",
                text="Direct",
                config_root=self.root,
                state_dir=self.state,
            )


class SamplesAndPreviewTest(BroadcastTestBase):
    def test_samples_limited_to_three_per_channel(self):
        members = {}
        for index in range(1, 5):
            recipient_id = f"user{index}"
            self.write_recipient(
                recipient_id,
                {
                    "name": f"User {index}",
                    "addresses": [
                        {"channel": "mail-01", "address": f"user{index}@example.com"}
                    ],
                },
            )
            members[recipient_id] = {}
        self.write_recipient(
            "user5",
            {
                "name": "User 5",
                "addresses": [
                    {"channel": "mail-01", "address": "user5@example.com"},
                    {"channel": "telegram-01", "chat_id": "555"},
                ],
            },
        )
        members["user5"] = {}
        self.write_list(
            "all",
            {"channels": ["mail-01", "telegram-01"], "members": members},
        )
        result = self.preview(
            "all",
            text="Hello {{ name }}",
            subject="For {{ id }}",
            variables={"note": 3},
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["counts"]["destinations"], 6)
        self.assertEqual(result["counts"]["by_channel"], {"mail-01": 5, "telegram-01": 1})
        samples = result["samples"]
        self.assertEqual(len(samples), 4)
        self.assertEqual(
            [sample["channel"] for sample in samples],
            ["mail-01", "mail-01", "mail-01", "telegram-01"],
        )
        self.assertEqual(
            [sample["id"] for sample in samples[:3]], ["user1", "user2", "user3"]
        )
        first = samples[0]
        self.assertEqual(
            set(first), {"channel", "label", "id", "subject", "text", "url"}
        )
        self.assertEqual(first["text"], "Hello User 1")
        self.assertEqual(first["subject"], "For user1")
        self.assertEqual(first["url"], "")
        self.assertEqual(first["label"], "mail-01:user1@example.com")
        self.assertEqual(samples[-1]["channel"], "telegram-01")

    def test_preview_id_stable_and_sensitive_to_content_and_attachments(self):
        self.write_recipient(
            "owner",
            {"addresses": [{"channel": "mail-01", "address": "owner@example.com"}]},
        )
        self.write_list("clients", {"members": {"owner": {}}})
        first = self.preview("clients", text="Hello")
        second = self.preview("clients", text="Hello")
        self.assertRegex(first["broadcast_id"], re.compile(r"^[0-9a-f]{16}$"))
        self.assertEqual(first["broadcast_id"], second["broadcast_id"])
        changed = self.preview("clients", text="Hello again")
        self.assertNotEqual(first["broadcast_id"], changed["broadcast_id"])
        attachment = self.write_attachment()
        with_file = self.preview(
            "clients", text="Hello", attachments=[str(attachment)]
        )
        self.assertNotEqual(first["broadcast_id"], with_file["broadcast_id"])

    def test_preview_file_contents_modes_and_no_temp_files(self):
        self.write_recipient(
            "owner",
            {
                "name": "Owner",
                "addresses": [{"channel": "mail-01", "address": "owner@example.com"}],
            },
        )
        self.write_list("clients", {"members": {"owner": {}}})
        attachment = self.write_attachment(data=b"abcde")
        result = self.preview(
            "clients",
            text="Hi {{ name }} {{ count }}",
            variables={"count": 2},
            attachments=[str(attachment)],
        )
        self.assertTrue(result["ok"])
        preview_path = self.state / "previews" / f"{result['broadcast_id']}.json"
        self.assertTrue(preview_path.is_file())
        stored = json.loads(preview_path.read_text(encoding="utf-8"))
        self.assertEqual(stored["broadcast_id"], result["broadcast_id"])
        self.assertTrue(stored["ok"])
        self.assertEqual(stored["list_id"], "clients")
        self.assertEqual(stored["text_template"], "Hi {{ name }} {{ count }}")
        self.assertEqual(stored["variables"], {"count": "2"})
        self.assertEqual(stored["errors"], [])
        self.assertEqual(len(stored["destinations"]), 1)
        self.assertEqual(stored["destinations"][0]["name"], "Owner")
        self.assertEqual(
            stored["attachments"][0]["path"], os.path.realpath(str(attachment))
        )
        self.assertEqual(stored["attachments"][0]["size"], 5)
        self.assertEqual(len(stored["attachments"][0]["sha256"]), 64)
        self.assertEqual(stored["attachments"][0]["content_type"], "text/plain")
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(preview_path.stat().st_mode), 0o600)
            self.assertEqual(
                stat.S_IMODE(preview_path.parent.stat().st_mode), 0o700
            )
            self.assertEqual(stat.S_IMODE(self.state.stat().st_mode), 0o700)
        self.assertEqual(
            [entry.name for entry in preview_path.parent.iterdir()],
            [preview_path.name],
        )


class PreviewBlockingTest(BroadcastTestBase):
    def setUp(self):
        super().setUp()
        self.write_recipient(
            "owner",
            {
                "name": "Owner",
                "addresses": [{"channel": "mail-01", "address": "owner@example.com"}],
            },
        )
        self.write_target(
            "bookmarks",
            {"channel": "firefox-01", "kind": "folder", "root": "other"},
        )
        self.write_list("clients", {"channels": ["mail-01"], "members": {"owner": {}}})
        self.write_list("markers", {"targets": ["bookmarks"]})

    def test_preview_blocks_unsupported_attachments_before_send(self):
        attachment = self.write_attachment()
        blocked = self.preview(
            "markers",
            text="Title",
            url="https://example.com",
            attachments=[str(attachment)],
        )
        self.assertFalse(blocked["ok"])
        self.assertTrue(blocked["errors"])
        self.assertTrue(
            any("does not support attachments" in item for item in blocked["errors"])
        )
        self.assertTrue(
            (self.state / "previews" / f"{blocked['broadcast_id']}.json").is_file()
        )
        with self.assertRaises(ServiceError) as ctx:
            self.send(blocked["broadcast_id"])
        self.assertIn("blocked", str(ctx.exception))
        self.assertIn("attachments", str(ctx.exception))
        self.assertEqual(self.adapters["firefox-01"].sent, [])

    def test_preview_blocks_oversized_attachments(self):
        self.write_config({"attachments": {"max_file_bytes": 5}})
        attachment = self.write_attachment(data=b"123456")
        blocked = self.preview(
            "clients",
            text="Hello",
            attachments=[str(attachment)],
        )
        self.assertFalse(blocked["ok"])
        self.assertTrue(
            any("exceeds per-file limit of 5" in item for item in blocked["errors"])
        )
        with self.assertRaises(ServiceError):
            self.send(blocked["broadcast_id"])
        self.assertEqual(self.adapters["mail-01"].sent, [])

        self.write_config({"attachments": {"max_file_bytes": 100}})
        self.adapters["mail-01"].limits_obj = Limits(2, 100)
        blocked = self.preview(
            "clients",
            text="Hello",
            attachments=[str(attachment)],
        )
        self.assertFalse(blocked["ok"])
        self.assertTrue(
            any("exceeds per-file limit of 2" in item for item in blocked["errors"])
        )
        self.assertEqual(self.adapters["mail-01"].sent, [])

    def test_preview_blocks_url_capability_and_firefox_requirements(self):
        blocked = self.preview(
            "clients", text="Hello", url="https://example.com"
        )
        self.assertFalse(blocked["ok"])
        self.assertTrue(
            any("does not support url" in item for item in blocked["errors"])
        )

        missing_url = self.preview("markers", text="Title")
        self.assertFalse(missing_url["ok"])
        self.assertTrue(
            any("requires a non-empty url" in item for item in missing_url["errors"])
        )

        missing_title = self.preview("markers", url="https://example.com")
        self.assertFalse(missing_title["ok"])
        self.assertTrue(
            any(
                "requires a non-empty title" in item
                for item in missing_title["errors"]
            )
        )

        with self.assertRaises(ServiceError):
            self.preview("clients", text="")
        self.assertEqual(self.adapters["mail-01"].sent, [])
        self.assertEqual(self.adapters["firefox-01"].sent, [])

    def test_preview_blocks_template_render_errors(self):
        self.write_template("broken", {"text": "Hi {{ missing }}"})
        blocked = self.preview("clients", template="broken")
        self.assertFalse(blocked["ok"])
        self.assertTrue(
            any("template render failed" in item for item in blocked["errors"])
        )
        self.assertTrue(
            any("unknown template variable" in item for item in blocked["errors"])
        )
        with self.assertRaises(ServiceError):
            self.send(blocked["broadcast_id"])
        self.assertEqual(self.adapters["mail-01"].sent, [])


class SendBroadcastTest(BroadcastTestBase):
    def test_success_already_sent_and_journal_has_no_content(self):
        self.write_recipient(
            "owner",
            {
                "name": "Owner",
                "addresses": [{"channel": "mail-01", "address": "owner@example.com"}],
            },
        )
        self.write_list("clients", {"channels": ["mail-01"], "members": {"owner": {}}})
        attachment = self.write_attachment(data=b"ATTACHMENT_CONTENT_SECRET")
        result = self.preview(
            "clients",
            text="BROADCAST_BODY_SECRET {{ note }}",
            subject="SUBJECT_SECRET {{ id }}",
            variables={"note": "VARIABLE_SECRET_TOKEN"},
            attachments=[str(attachment)],
        )
        self.assertTrue(result["ok"])
        broadcast_id = result["broadcast_id"]

        sent = self.send(broadcast_id)
        self.assertTrue(sent["ok"])
        self.assertFalse(sent["already_sent"])
        self.assertEqual(sent["errors"], [])
        self.assertEqual(len(sent["results"]), 1)
        self.assertEqual(sent["results"][0]["status"], "ok")
        record = self.adapters["mail-01"].sent[0]
        self.assertEqual(
            record["message"].text, "BROADCAST_BODY_SECRET VARIABLE_SECRET_TOKEN"
        )
        self.assertEqual(record["message"].subject, "SUBJECT_SECRET owner")
        self.assertEqual(len(record["message"].attachments), 1)

        sent_path = self.state / "sent" / f"{broadcast_id}.json"
        self.assertTrue(sent_path.is_file())
        stored = json.loads(sent_path.read_text(encoding="utf-8"))
        self.assertEqual(stored["broadcast_id"], broadcast_id)
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(sent_path.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(sent_path.parent.stat().st_mode), 0o700)
        self.assertEqual([entry.name for entry in sent_path.parent.iterdir()], [sent_path.name])

        again = self.send(broadcast_id)
        self.assertTrue(again["ok"])
        self.assertTrue(again["already_sent"])
        self.assertEqual(again["results"], sent["results"])
        self.assertEqual(len(self.adapters["mail-01"].sent), 1)

        events = journal.read_events(self.state)
        self.assertEqual(
            [event["type"] for event in events],
            ["broadcast_destination", "broadcast_summary"],
        )
        raw_journal = (self.state / "events.jsonl").read_text(encoding="utf-8")
        for forbidden in (
            "BROADCAST_BODY_SECRET",
            "VARIABLE_SECRET_TOKEN",
            "SUBJECT_SECRET",
            "ATTACHMENT_CONTENT_SECRET",
            "note",
        ):
            self.assertNotIn(forbidden, raw_journal)
        destination_event = events[0]
        self.assertEqual(destination_event["broadcast_id"], broadcast_id)
        self.assertEqual(destination_event["list_id"], "clients")
        self.assertEqual(destination_event["id"], "owner")
        self.assertEqual(destination_event["channel"], "mail-01")
        self.assertEqual(destination_event["status"], "ok")
        self.assertEqual(
            set(destination_event["attachments"][0]), {"name", "size", "sha256"}
        )
        self.assertEqual(events[1]["ok"], True)
        self.assertEqual(events[1]["status_counts"], {"ok": 1})

    def test_partial_failure_retry_only_failed_destination(self):
        for recipient_id, address in (
            ("alpha", "alpha@example.com"),
            ("beta", "beta@example.com"),
        ):
            self.write_recipient(
                recipient_id,
                {"addresses": [{"channel": "mail-01", "address": address}]},
            )
        self.write_list(
            "clients", {"channels": ["mail-01"], "members": {"alpha": {}, "beta": {}}}
        )
        attempts = {"beta@example.com": 0}

        def flaky(address, message, config, config_root):
            if address["address"] == "beta@example.com":
                attempts["beta@example.com"] += 1
                if attempts["beta@example.com"] == 1:
                    raise ChannelError("temporary failure")
            return DeliveryResult(
                channel="mail-01",
                destination=f"mail-01:{address['address']}",
                status="ok",
                detail="",
                message_ids=["mid"],
            )

        self.adapters["mail-01"].on_send = flaky
        result = self.preview("clients", text="Hello")
        broadcast_id = result["broadcast_id"]
        first = self.send(broadcast_id)
        self.assertFalse(first["ok"])
        self.assertFalse(first["already_sent"])
        self.assertEqual(
            [(item["destination"], item["status"]) for item in first["results"]],
            [("mail-01:alpha@example.com", "ok"), ("mail-01:beta@example.com", "failed")],
        )
        self.assertEqual(
            [record["address"]["address"] for record in self.adapters["mail-01"].sent],
            ["alpha@example.com", "beta@example.com"],
        )
        stored_path = self.state / "sent" / f"{broadcast_id}.json"
        stored = json.loads(stored_path.read_text(encoding="utf-8"))
        self.assertEqual(
            sorted(item["status"] for item in stored["results"].values()),
            ["failed", "ok"],
        )

        second = self.send(broadcast_id)
        self.assertTrue(second["ok"])
        self.assertFalse(second["already_sent"])
        self.assertEqual(
            [item["status"] for item in second["results"]], ["ok", "ok"]
        )
        self.assertEqual(
            [record["address"]["address"] for record in self.adapters["mail-01"].sent],
            ["alpha@example.com", "beta@example.com", "beta@example.com"],
        )
        self.assertEqual(attempts["beta@example.com"], 2)

        third = self.send(broadcast_id)
        self.assertTrue(third["ok"])
        self.assertTrue(third["already_sent"])
        self.assertEqual(len(self.adapters["mail-01"].sent), 3)

        events = journal.read_events(self.state)
        alpha_events = [
            event
            for event in events
            if event["type"] == "broadcast_destination" and event["id"] == "alpha"
        ]
        beta_events = [
            event
            for event in events
            if event["type"] == "broadcast_destination" and event["id"] == "beta"
        ]
        self.assertEqual(len(alpha_events), 1)
        self.assertEqual(len(beta_events), 2)
        self.assertEqual([event["status"] for event in beta_events], ["failed", "ok"])

    def test_skipped_adapter_status_counts_as_done(self):
        self.write_target(
            "bookmarks",
            {"channel": "firefox-01", "kind": "folder", "profile": "default"},
        )
        self.write_list("markers", {"targets": ["bookmarks"]})

        def skipped(address, message, config, config_root):
            return DeliveryResult(
                channel="firefox-01",
                destination="firefox-01:default:other:/",
                status="skipped",
                detail="bookmark already exists",
                message_ids=[],
            )

        self.adapters["firefox-01"].on_send = skipped
        result = self.preview(
            "markers", text="Title", url="https://example.com"
        )
        self.assertTrue(result["ok"])
        sent = self.send(result["broadcast_id"])
        self.assertTrue(sent["ok"])
        self.assertFalse(sent["already_sent"])
        self.assertEqual(sent["results"][0]["status"], "skipped")
        again = self.send(result["broadcast_id"])
        self.assertTrue(again["already_sent"])
        self.assertEqual(len(self.adapters["firefox-01"].sent), 1)

    def test_changed_attachment_hash_blocks_before_send(self):
        self.write_recipient(
            "owner",
            {"addresses": [{"channel": "mail-01", "address": "owner@example.com"}]},
        )
        self.write_list("clients", {"channels": ["mail-01"], "members": {"owner": {}}})
        attachment = self.write_attachment(data=b"abc")
        result = self.preview(
            "clients", text="Hello", attachments=[str(attachment)]
        )
        self.assertTrue(result["ok"])
        attachment.write_bytes(b"abd")
        with self.assertRaises(ServiceError) as ctx:
            self.send(result["broadcast_id"])
        self.assertIn("attachment changed since preview", str(ctx.exception))
        self.assertEqual(self.adapters["mail-01"].sent, [])
        self.assertFalse(
            (self.state / "sent" / f"{result['broadcast_id']}.json").exists()
        )

        attachment.unlink()
        with self.assertRaises(ServiceError) as ctx:
            self.send(result["broadcast_id"])
        self.assertIn("attachments changed since preview", str(ctx.exception))
        self.assertEqual(self.adapters["mail-01"].sent, [])


if __name__ == "__main__":
    unittest.main()
