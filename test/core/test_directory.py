import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from src import directory
from src.directory import (
    AddressBook,
    DirectoryError,
    ID_PATTERN,
    ListEntity,
    Recipient,
    TargetEntity,
    load_directory,
    validate_directory,
)


def _write_json(root: Path, kind: str, name: str, payload) -> Path:
    target = root / "directory" / kind / name
    target.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(payload, str):
        target.write_text(payload, encoding="utf-8")
    else:
        target.write_text(json.dumps(payload), encoding="utf-8")
    return target


class DirectoryTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write_recipient(self, name: str, payload) -> Path:
        return _write_json(self.root, "recipients", name, payload)

    def write_target(self, name: str, payload) -> Path:
        return _write_json(self.root, "targets", name, payload)

    def write_list(self, name: str, payload) -> Path:
        return _write_json(self.root, "lists", name, payload)


class EmptyAndDefaultsTest(DirectoryTestBase):
    def test_missing_directory_yields_empty_book(self):
        self.assertEqual(validate_directory(self.root), [])
        book = load_directory(self.root)
        self.assertIsInstance(book, AddressBook)
        self.assertEqual(book.recipients, {})
        self.assertEqual(book.targets, {})
        self.assertEqual(book.lists, {})
        self.assertEqual(book.config_root, self.root)

    def test_missing_kind_directories_yield_empty_book(self):
        (self.root / "directory" / "recipients").mkdir(parents=True)
        self.write_recipient("owner.json", {
            "addresses": [{"channel": "mail-01", "address": "owner@example.com"}],
        })
        book = load_directory(self.root)
        self.assertEqual(sorted(book.recipients), ["owner"])
        self.assertEqual(book.targets, {})
        self.assertEqual(book.lists, {})

    def test_valid_book_and_defaults(self):
        self.write_recipient("owner.json", {
            "addresses": [
                {"channel": "mail-01", "address": "owner@example.com"},
                {"channel": "telegram-01", "chat_id": "123", "active": False},
            ],
        })
        self.write_target("news.json", {
            "channel": "telegram-01",
            "kind": "channel",
            "chat_id": "-100",
        })
        self.write_list("clients.json", {
            "targets": ["news"],
            "members": {
                "owner": {"channels": ["mail-01"]},
                "quiet": {},
            },
        })
        self.write_recipient("quiet.json", {
            "name": "Quiet",
            "active": False,
            "addresses": [{"channel": "mail-01", "address": "q@example.com"}],
        })

        book = load_directory(self.root)
        owner = book.recipients["owner"]
        self.assertIsInstance(owner, Recipient)
        self.assertEqual(owner.id, "owner")
        self.assertEqual(owner.name, "owner")
        self.assertTrue(owner.active)
        self.assertEqual(owner.addresses, [
            {"channel": "mail-01", "address": "owner@example.com", "active": True},
            {"channel": "telegram-01", "chat_id": "123", "active": False},
        ])

        quiet = book.recipients["quiet"]
        self.assertEqual(quiet.name, "Quiet")
        self.assertFalse(quiet.active)

        target = book.targets["news"]
        self.assertIsInstance(target, TargetEntity)
        self.assertEqual(target.id, "news")
        self.assertEqual(target.name, "news")
        self.assertEqual(target.channel, "telegram-01")
        self.assertEqual(target.kind, "channel")
        self.assertEqual(target.raw, {
            "channel": "telegram-01",
            "kind": "channel",
            "chat_id": "-100",
        })

        listing = book.lists["clients"]
        self.assertIsInstance(listing, ListEntity)
        self.assertEqual(listing.id, "clients")
        self.assertEqual(listing.name, "clients")
        self.assertEqual(listing.channels, [])
        self.assertEqual(listing.targets, ["news"])
        self.assertEqual(listing.members, {
            "owner": {"channels": ["mail-01"], "active": True},
            "quiet": {"channels": [], "active": True},
        })

    def test_explicit_names_are_preserved(self):
        self.write_target("news.json", {
            "name": "News",
            "channel": "telegram-01",
            "kind": "channel",
            "chat_id": "-100",
        })
        self.write_list("everyone.json", {
            "name": "Everyone",
            "channels": ["mail-01", "telegram-01"],
            "targets": ["news"],
            "members": {"owner": {"active": False}},
        })
        self.write_recipient("owner.json", {
            "addresses": [{"channel": "mail-01", "address": "o@example.com"}],
        })
        book = load_directory(self.root)
        self.assertEqual(book.targets["news"].name, "News")
        self.assertEqual(book.lists["everyone"].name, "Everyone")
        self.assertEqual(book.lists["everyone"].channels, ["mail-01", "telegram-01"])
        self.assertEqual(
            book.lists["everyone"].members["owner"],
            {"channels": [], "active": False},
        )

    def test_non_json_files_are_ignored(self):
        kind_dir = self.root / "directory" / "recipients"
        kind_dir.mkdir(parents=True)
        (kind_dir / "notes.txt").write_text("ignore me", encoding="utf-8")
        self.assertEqual(validate_directory(self.root), [])
        self.assertEqual(load_directory(self.root).recipients, {})


class IdTest(DirectoryTestBase):
    def test_id_pattern(self):
        self.assertTrue(ID_PATTERN.match("a"))
        self.assertTrue(ID_PATTERN.match("owner-1_x"))
        self.assertIsNotNone(ID_PATTERN.fullmatch("a1_-"))
        for bad in ("", "Owner", "-bad", "_bad", "a.b", "a b"):
            self.assertIsNone(ID_PATTERN.fullmatch(bad), bad)

    def test_bad_filename_id_rejected(self):
        path = self.write_recipient("Owner.json", {
            "addresses": [{"channel": "mail-01", "address": "o@example.com"}],
        })
        errors = validate_directory(self.root)
        self.assertEqual(len(errors), 1)
        self.assertIn(str(path), errors[0])
        self.assertIn("Owner", errors[0])
        with self.assertRaises(DirectoryError) as ctx:
            load_directory(self.root)
        self.assertEqual(str(ctx.exception), "; ".join(sorted(errors)))

    def test_bad_filename_id_for_target_and_list(self):
        t = self.write_target("Bad Target.json", {
            "channel": "telegram-01", "kind": "chat", "chat_id": "1",
        })
        l = self.write_list("-list.json", {"members": {}})
        errors = validate_directory(self.root)
        self.assertEqual(len(errors), 2)
        self.assertTrue(any(str(t) in e for e in errors))
        self.assertTrue(any(str(l) in e for e in errors))

    def test_cross_kind_duplicate_id_rejected(self):
        r = self.write_recipient("same.json", {
            "addresses": [{"channel": "mail-01", "address": "o@example.com"}],
        })
        t = self.write_target("same.json", {
            "channel": "telegram-01", "kind": "chat", "chat_id": "1",
        })
        l = self.write_list("same.json", {"members": {}})
        errors = validate_directory(self.root)
        self.assertEqual(len(errors), 2)
        joined = "\n".join(errors)
        self.assertIn(str(r), joined)
        self.assertIn(str(t), joined)
        self.assertIn(str(l), joined)
        self.assertTrue(all("same" in e for e in errors))
        with self.assertRaises(DirectoryError):
            load_directory(self.root)

    def test_duplicate_recipient_and_target_ids_only(self):
        r = self.write_recipient("dup.json", {
            "addresses": [{"channel": "mail-01", "address": "o@example.com"}],
        })
        t = self.write_target("dup.json", {
            "channel": "telegram-01", "kind": "chat", "chat_id": "1",
        })
        errors = validate_directory(self.root)
        self.assertEqual(len(errors), 1)
        self.assertIn(str(r), errors[0])
        self.assertIn(str(t), errors[0])

    def test_errors_are_sorted(self):
        self.write_target("zzz.json", {"channel": "telegram-01"})
        self.write_target("aaa.json", {"kind": "chat"})
        errors = validate_directory(self.root)
        self.assertGreaterEqual(len(errors), 2)
        self.assertEqual(errors, sorted(errors))


class JsonErrorTest(DirectoryTestBase):
    def test_invalid_json_error_names_path_and_position(self):
        path = self.write_recipient("owner.json", "{bad")
        errors = validate_directory(self.root)
        self.assertEqual(len(errors), 1)
        self.assertIn(str(path), errors[0])
        self.assertIn("line", errors[0])

    def test_non_object_root_rejected_with_path(self):
        path = self.write_recipient("owner.json", [])
        errors = validate_directory(self.root)
        self.assertEqual(len(errors), 1)
        self.assertIn(str(path), errors[0])
        self.assertIn("object", errors[0])

    def test_unreadable_path_is_directory_error(self):
        path = self.root / "directory" / "recipients" / "owner.json"
        path.mkdir(parents=True)
        errors = validate_directory(self.root)
        self.assertEqual(len(errors), 1)
        self.assertIn(str(path), errors[0])


class RecipientValidationTest(DirectoryTestBase):
    def assert_recipient_error(self, payload, *fragments):
        path = self.write_recipient("owner.json", payload)
        errors = validate_directory(self.root)
        self.assertEqual(len(errors), 1, errors)
        self.assertIn(str(path), errors[0])
        for fragment in fragments:
            self.assertIn(fragment, errors[0])
        self.assertEqual(errors, sorted(errors))

    def test_recipient_field_errors(self):
        cases = [
            ({"addresses": []}, "addresses"),
            ({}, "addresses"),
            ({"addresses": "nope"}, "addresses"),
            ({"addresses": [1]}, "addresses[0]"),
            ({"addresses": [{}]}, "addresses[0].channel"),
            ({"addresses": [{"channel": 1}]}, "addresses[0].channel"),
            ({"addresses": [{"channel": ""}]}, "addresses[0].channel"),
            ({"addresses": [{"channel": "mail-01", "address": "owner@example.com"}], "active": "yes"}, "active"),
            ({"addresses": [{"channel": "mail-01", "address": "owner@example.com"}], "name": 5}, "name"),
            ({"addresses": [{"channel": "mail-01", "address": "owner@example.com", "active": "no"}]}, "addresses[0].active"),
            ({"addresses": [{"channel": "mail-01", "address": "owner@example.com"}], "extra": 1}, "extra"),
        ]
        for payload, fragment in cases:
            with self.subTest(payload=payload):
                with tempfile.TemporaryDirectory() as tmp:
                    self._tmp.cleanup()
                    self._tmp = tempfile.TemporaryDirectory()
                    self.root = Path(self._tmp.name)
                    self.assert_recipient_error(payload, fragment)

    def test_arbitrary_address_keys_allowed_on_known_channel(self):
        self.write_recipient("owner.json", {
            "addresses": [{
                "channel": "mail-01",
                "address": "owner@example.com",
                "foo": "bar",
                "nested": {"a": 1},
            }],
        })
        book = load_directory(self.root)
        self.assertEqual(book.recipients["owner"].addresses, [{
            "channel": "mail-01",
            "address": "owner@example.com",
            "foo": "bar",
            "nested": {"a": 1},
            "active": True,
        }])


class TargetValidationTest(DirectoryTestBase):
    def test_target_field_errors(self):
        cases = [
            ({}, "channel"),
            ({"channel": "telegram-01"}, "kind"),
            ({"kind": "channel"}, "channel"),
            ({"channel": 1, "kind": "channel"}, "channel"),
            ({"channel": "telegram-01", "kind": 2}, "kind"),
            ({"channel": "", "kind": "channel"}, "channel"),
            ({"channel": "telegram-01", "kind": "channel", "name": 3}, "name"),
        ]
        for payload, fragment in cases:
            with self.subTest(payload=payload):
                with tempfile.TemporaryDirectory() as tmp:
                    self._tmp.cleanup()
                    self._tmp = tempfile.TemporaryDirectory()
                    self.root = Path(self._tmp.name)
                    path = self.write_target("target.json", payload)
                    errors = validate_directory(self.root)
                    self.assertTrue(errors)
                    self.assertTrue(all(str(path) in error for error in errors))
                    self.assertTrue(any(fragment in error for error in errors), errors)

    def test_target_keeps_arbitrary_keys_in_raw(self):
        payload = {
            "name": "News",
            "channel": "telegram-01",
            "kind": "channel",
            "chat_id": "-100",
            "custom": [1, 2],
        }
        self.write_target("news.json", payload)
        target = load_directory(self.root).targets["news"]
        self.assertEqual(target.channel, "telegram-01")
        self.assertEqual(target.kind, "channel")
        self.assertEqual(target.name, "News")
        self.assertEqual(target.raw, payload)


class ListValidationTest(DirectoryTestBase):
    def setUp(self):
        super().setUp()
        self.write_recipient("owner.json", {
            "addresses": [{"channel": "mail-01", "address": "o@example.com"}],
        })
        self.write_target("news.json", {
            "channel": "telegram-01", "kind": "channel", "chat_id": "-100",
        })

    def write_new_list(self, payload):
        return self.write_list("group.json", payload)

    def assert_list_error(self, payload, *fragments):
        path = self.write_new_list(payload)
        errors = validate_directory(self.root)
        self.assertEqual(len(errors), 1, errors)
        self.assertIn(str(path), errors[0])
        for fragment in fragments:
            self.assertIn(fragment, errors[0])

    def test_list_field_errors(self):
        cases = [
            ({"channels": "mail-01"}, "channels"),
            ({"channels": [1]}, "channels"),
            ({"channels": [""]}, "channels"),
            ({"targets": "news"}, "targets"),
            ({"targets": [1]}, "targets"),
            ({"targets": ["news", "news"]}, "targets"),
            ({"targets": ["missing"]}, "missing"),
            ({"targets": ["Bad"]}, "Bad"),
            ({"members": []}, "members"),
            ({"members": {"missing": {}}}, "missing"),
            ({"members": {"Bad": {}}}, "Bad"),
            ({"members": {"owner": []}}, "members.owner"),
            ({"members": {"owner": {"channels": "mail-01"}}}, "members.owner.channels"),
            ({"members": {"owner": {"channels": [1]}}}, "members.owner.channels"),
            ({"members": {"owner": {"active": "no"}}}, "members.owner.active"),
            ({"members": {"owner": {"extra": 1}}}, "members.owner.extra"),
            ({"name": 1}, "name"),
            ({"extra": 1}, "extra"),
        ]
        for payload, fragment in cases:
            with self.subTest(payload=payload):
                path = self.root / "directory" / "lists" / "group.json"
                if path.exists():
                    path.unlink()
                self.assert_list_error(payload, fragment)

    def test_multiple_list_errors_reported_and_sorted(self):
        path = self.write_new_list({
            "targets": ["missing", "missing"],
            "members": {"ghost": {}},
        })
        errors = validate_directory(self.root)
        self.assertEqual(len(errors), 3, errors)
        self.assertEqual(errors, sorted(errors))
        self.assertTrue(all(str(path) in e for e in errors))

    def test_list_valid_references(self):
        self.write_list("group.json", {
            "channels": ["mail-01"],
            "targets": ["news"],
            "members": {"owner": {"channels": ["mail-01"], "active": False}},
        })
        book = load_directory(self.root)
        listing = book.lists["group"]
        self.assertEqual(listing.targets, ["news"])
        self.assertEqual(listing.members, {
            "owner": {"channels": ["mail-01"], "active": False},
        })


class AdapterHookTest(DirectoryTestBase):
    def _fake_channels(self, validate_address=None, validate_target=None):
        module = types.ModuleType("src.channels")
        if validate_address is not None:
            module.validate_address = validate_address
        if validate_target is not None:
            module.validate_target = validate_target
        return module

    def test_adapter_hooks_called_and_errors_reported(self):
        address_calls = []
        target_calls = []

        def validate_address(channel, address):
            address_calls.append((channel, dict(address)))
            if address.get("chat_id") == "bad":
                return ["chat_id must be digits"]
            return []

        def validate_target(channel, target):
            target_calls.append((channel, dict(target)))
            if target.get("kind") != "channel":
                return ["kind must be channel"]
            return []

        fake = self._fake_channels(validate_address, validate_target)
        rpath = self.write_recipient("owner.json", {
            "addresses": [
                {"channel": "telegram-01", "chat_id": "123"},
                {"channel": "telegram-01", "chat_id": "bad"},
            ],
        })
        tpath = self.write_target("news.json", {
            "name": "News",
            "channel": "telegram-01",
            "kind": "chat",
            "chat_id": "-100",
        })
        with mock.patch.dict(sys.modules, {"src.channels": fake}):
            errors = validate_directory(self.root)
        self.assertEqual(len(errors), 2, errors)
        address_error = next(e for e in errors if str(rpath) in e)
        target_error = next(e for e in errors if str(tpath) in e)
        self.assertIn("addresses[1]", address_error)
        self.assertIn("chat_id must be digits", address_error)
        self.assertIn("kind must be channel", target_error)

        self.assertEqual(address_calls[0], (
            "telegram-01", {"channel": "telegram-01", "chat_id": "123", "active": True},
        ))
        self.assertEqual(address_calls[1], (
            "telegram-01", {"channel": "telegram-01", "chat_id": "bad", "active": True},
        ))
        self.assertEqual(target_calls, [(
            "telegram-01",
            {
                "name": "News",
                "channel": "telegram-01",
                "kind": "chat",
                "chat_id": "-100",
            },
        )])

    def test_adapter_hooks_pass_after_valid(self):
        calls = []

        def validate_address(channel, address):
            calls.append(("address", channel, address["chat_id"]))
            return []

        def validate_target(channel, target):
            calls.append(("target", channel, target["chat_id"]))
            return []

        fake = self._fake_channels(validate_address, validate_target)
        self.write_recipient("owner.json", {
            "addresses": [{"channel": "telegram-01", "chat_id": "123"}],
        })
        self.write_target("news.json", {
            "channel": "telegram-01", "kind": "channel", "chat_id": "-100",
        })
        with mock.patch.dict(sys.modules, {"src.channels": fake}):
            book = load_directory(self.root)
        self.assertIn("owner", book.recipients)
        self.assertIn("news", book.targets)
        self.assertEqual(calls, [
            ("address", "telegram-01", "123"),
            ("target", "telegram-01", "-100"),
        ])

    def test_adapter_validation_skipped_when_channels_missing(self):
        with mock.patch.dict(sys.modules, {"src.channels": None}):
            self.write_recipient("owner.json", {
                "addresses": [{"channel": "telegram-01", "chat_id": "123"}],
            })
            book = load_directory(self.root)
        self.assertIn("owner", book.recipients)

    def test_adapter_import_error_is_skipped(self):
        import importlib

        real_import = importlib.import_module

        def fake_import(name, *args, **kwargs):
            if name == "src.channels":
                raise ImportError("no channels yet")
            return real_import(name, *args, **kwargs)

        self.write_recipient("owner.json", {
            "addresses": [{"channel": "telegram-01", "chat_id": "123"}],
        })
        with mock.patch.object(directory.importlib, "import_module", side_effect=fake_import):
            book = load_directory(self.root)
        self.assertIn("owner", book.recipients)

    def test_adapter_exception_reported_as_error(self):
        def validate_address(channel, address):
            raise RuntimeError("boom")

        fake = self._fake_channels(validate_address=validate_address)
        path = self.write_recipient("owner.json", {
            "addresses": [{"channel": "telegram-01", "chat_id": "123"}],
        })
        with mock.patch.dict(sys.modules, {"src.channels": fake}):
            errors = validate_directory(self.root)
        self.assertEqual(len(errors), 1)
        self.assertIn(str(path), errors[0])
        self.assertIn("boom", errors[0])

    def test_adapter_without_hooks_is_skipped(self):
        fake = self._fake_channels()
        self.write_recipient("owner.json", {
            "addresses": [{"channel": "telegram-01", "chat_id": "123"}],
        })
        with mock.patch.dict(sys.modules, {"src.channels": fake}):
            book = load_directory(self.root)
        self.assertIn("owner", book.recipients)


class LoadErrorAggregationTest(DirectoryTestBase):
    def test_load_raises_joined_sorted_errors(self):
        p1 = self.write_recipient("aaa.json", {"addresses": []})
        p2 = self.write_target("bbb.json", {"channel": "telegram-01"})
        errors = validate_directory(self.root)
        self.assertEqual(errors, sorted(errors))
        self.assertEqual(len(errors), 2)
        self.assertTrue(any(str(p1) in e for e in errors))
        self.assertTrue(any(str(p2) in e for e in errors))
        with self.assertRaises(DirectoryError) as ctx:
            load_directory(self.root)
        self.assertEqual(str(ctx.exception), "; ".join(errors))

    def test_invalid_entity_does_not_hide_reference_error_and_vice_versa(self):
        self.write_recipient("owner.json", {"addresses": []})
        self.write_list("group.json", {"members": {"owner": {}}})
        errors = validate_directory(self.root)
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("addresses", errors[0])


if __name__ == "__main__":
    unittest.main()
