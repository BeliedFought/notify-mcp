import hashlib
import json
import os
import re
import sqlite3
import stat
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from src import channels, config as config_module
from src.attachments import Attachment
from src.channels import firefox
from src.channels.base import (
    Capabilities,
    ChannelError,
    DeliveryResult,
    Limits,
    OutboundMessage,
)
from src.channels.firefox import (
    ROOT_GUIDS,
    FirefoxChannel,
    add_bookmark,
    check_profile_lock,
    resolve_profile,
)

GUID_RE = re.compile(r"^[A-Za-z0-9_-]{12}$")


def create_places(db_path: Path, *, optional_columns: bool = True) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    try:
        optional = ""
        if optional_columns:
            optional = (
                ", rev_host TEXT, frecency INTEGER, guid TEXT, url_hash INTEGER,"
                " dateAdded INTEGER, lastModified INTEGER,"
                " syncStatus INTEGER DEFAULT 0, syncChangeCounter INTEGER DEFAULT 0"
            )
        conn.execute(
            "CREATE TABLE moz_places ("
            " id INTEGER PRIMARY KEY, url TEXT, title TEXT" + optional + ")"
        )
        conn.execute(
            "CREATE TABLE moz_bookmarks ("
            " id INTEGER PRIMARY KEY, type INTEGER, fk INTEGER, parent INTEGER,"
            " position INTEGER, title TEXT, dateAdded INTEGER, lastModified INTEGER,"
            " guid TEXT, syncStatus INTEGER DEFAULT 0,"
            " syncChangeCounter INTEGER DEFAULT 0)"
        )
        roots = (
            ("unfiled_____", "Other Bookmarks", 2),
            ("menu________", "Bookmarks Menu", 1),
            ("toolbar_____", "Bookmarks Toolbar", 3),
            ("mobile______", "Mobile Bookmarks", 4),
        )
        for guid, title, position in roots:
            conn.execute(
                "INSERT INTO moz_bookmarks"
                " (type, fk, parent, position, title, dateAdded, lastModified, guid)"
                " VALUES (2, NULL, 0, ?, ?, 1, 1, ?)",
                (position, title, guid),
            )
        conn.commit()
    finally:
        conn.close()


def query_all(db_path: Path, sql: str, params: tuple = ()):
    conn = sqlite3.connect(str(db_path))
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def query_one(db_path: Path, sql: str, params: tuple = ()):
    rows = query_all(db_path, sql, params)
    return rows[0] if rows else None


def table_count(db_path: Path, table: str) -> int:
    return int(query_one(db_path, f"SELECT COUNT(*) FROM {table}")[0])


class FirefoxTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.root = self.tmp / "profiles"
        self.root.mkdir()
        self.state = self.tmp / "state"
        self.external = self.tmp / "external-profile"
        self.default_dir = self.root / "rel.default-release"
        self.dev_dir = self.root / "dev.profile"
        self.work_dir = self.root / "work.profile"
        self.external_dir = self.external
        for directory in (
            self.default_dir,
            self.dev_dir,
            self.work_dir,
            self.external_dir,
        ):
            create_places(directory / "places.sqlite")
        self.write_profiles_ini(
            "\n".join(
                [
                    "[Install4F96D1932A9F858E]",
                    "Default=rel.default-release",
                    "Locked=1",
                    "",
                    "[Profile0]",
                    "Name=default-release",
                    "IsRelative=1",
                    "Path=rel.default-release",
                    "Default=1",
                    "",
                    "[Profile1]",
                    "Name=dev",
                    "IsRelative=1",
                    "Path=dev.profile",
                    "",
                    "[Profile2]",
                    "Name=work",
                    "IsRelative=1",
                    "Path=work.profile",
                    "",
                    "[Profile3]",
                    "Name=external",
                    "IsRelative=0",
                    f"Path={self.external_dir}",
                    "",
                ]
            )
        )
        env_patch = mock.patch.dict(
            os.environ,
            {
                "NOTIFY_MCP_STATE_DIR": str(self.state),
                "NOTIFY_MCP_FIREFOX_01_PROFILES_ROOT": "",
            },
        )
        env_patch.start()
        self.addCleanup(env_patch.stop)
        self.config = {
            "channels": {
                "firefox-01": {
                    "enabled": True,
                    "profiles_root": str(self.root),
                    "timeout_seconds": 5,
                }
            }
        }
        self.channel = FirefoxChannel()

    def write_profiles_ini(self, text: str) -> None:
        (self.root / "profiles.ini").write_text(text, encoding="utf-8")

    def config_with(self, **overrides) -> dict:
        settings = {**self.config["channels"]["firefox-01"], **overrides}
        return {"channels": {"firefox-01": settings}}

    def send(
        self,
        target: dict | None = None,
        message: OutboundMessage | None = None,
        config: dict | None = None,
    ) -> DeliveryResult:
        return self.channel.send(
            target or {"channel": "firefox-01", "kind": "folder"},
            message or OutboundMessage(text="Example", url="https://example.com/"),
            self.config if config is None else config,
            self.tmp,
        )


class FirefoxContractTest(FirefoxTestBase):
    def test_name_and_registry(self):
        self.assertEqual(self.channel.name, "firefox-01")
        self.assertEqual(channels.get_channel("firefox-01").name, "firefox-01")

    def test_capabilities(self):
        self.assertEqual(
            self.channel.capabilities(),
            Capabilities(
                subject=False,
                attachments=False,
                formatting="plain",
                url=True,
            ),
        )

    def test_limits_return_unused_int_limits(self):
        limits = self.channel.limits(self.config, self.tmp)
        self.assertIsInstance(limits, Limits)
        self.assertEqual(limits.max_file_bytes, 0)
        self.assertEqual(limits.max_total_bytes, 0)

    def test_validate_address_always_targets_only(self):
        for value in (
            {"channel": "firefox-01", "address": "x"},
            {},
            None,
            "nope",
        ):
            with self.subTest(value=value):
                self.assertEqual(
                    self.channel.validate_address(value),
                    ["firefox channel accepts targets only"],
                )

    def test_validate_target_accepts_valid_targets(self):
        targets = [
            {"channel": "firefox-01", "kind": "folder"},
            {"channel": "firefox-01", "kind": "folder", "profile": "dev"},
            {"channel": "firefox-01", "kind": "folder", "profile": ""},
            {"channel": "firefox-01", "kind": "folder", "root": "other"},
            {"channel": "firefox-01", "kind": "folder", "root": "menu"},
            {"channel": "firefox-01", "kind": "folder", "root": "toolbar"},
            {"channel": "firefox-01", "kind": "folder", "root": "mobile"},
            {
                "channel": "firefox-01",
                "kind": "folder",
                "folder_path": ["Dev", "Dev", "Tools 2026"],
            },
        ]
        for target in targets:
            with self.subTest(target=target):
                self.assertEqual(self.channel.validate_target(target), [])

    def test_validate_target_rejects_bad_targets(self):
        cases = [
            ("nope", "object"),
            ({}, "channel"),
            ({"kind": "folder"}, "channel"),
            ({"channel": "telegram-01", "kind": "folder"}, "channel"),
            ({"channel": "firefox-01"}, "kind"),
            ({"channel": "firefox-01", "kind": "chat"}, "kind"),
            ({"channel": "firefox-01", "kind": "folder", "profile": 1}, "profile"),
            ({"channel": "firefox-01", "kind": "folder", "root": "bookmarks"}, "root"),
            ({"channel": "firefox-01", "kind": "folder", "root": 1}, "root"),
            ({"channel": "firefox-01", "kind": "folder", "folder_path": "Dev"}, "folder_path"),
            ({"channel": "firefox-01", "kind": "folder", "folder_path": [""]}, "folder_path"),
            ({"channel": "firefox-01", "kind": "folder", "folder_path": ["   "]}, "folder_path"),
            ({"channel": "firefox-01", "kind": "folder", "folder_path": [1]}, "folder_path"),
            ({"channel": "firefox-01", "kind": "folder", "folder_path": ["a/b"]}, "folder_path"),
            ({"channel": "firefox-01", "kind": "folder", "folder_path": ["a\\b"]}, "folder_path"),
            ({"channel": "firefox-01", "kind": "folder", "folder_path": ["a\nb"]}, "folder_path"),
            ({"channel": "firefox-01", "kind": "folder", "folder_path": ["a\x00b"]}, "folder_path"),
        ]
        for target, fragment in cases:
            with self.subTest(target=target):
                errors = self.channel.validate_target(target)
                self.assertTrue(errors)
                self.assertTrue(
                    any(fragment in error for error in errors), errors
                )

    def test_configuration_problem_valid_and_disabled(self):
        self.assertIsNone(
            self.channel.configuration_problem(self.config, self.tmp)
        )
        problem = self.channel.configuration_problem(
            self.config_with(enabled=False), self.tmp
        )
        self.assertIsNotNone(problem)
        self.assertIn("disabled", problem)

    def test_configuration_problem_shapes(self):
        for config in (
            {},
            {"channels": {}},
            {"channels": {"firefox-01": "nope"}},
        ):
            with self.subTest(config=config):
                self.assertIsNotNone(
                    self.channel.configuration_problem(config, self.tmp)
                )
        problem = self.channel.configuration_problem(
            self.config_with(profiles_root=123), self.tmp
        )
        self.assertIsNotNone(problem)
        self.assertIn("profiles_root", problem)

    def test_configuration_problem_missing_profiles_root(self):
        config = self.config_with(profiles_root=str(self.tmp / "missing"))
        problem = self.channel.configuration_problem(config, self.tmp)
        self.assertIsNotNone(problem)
        self.assertIn("missing", problem)

    def test_configuration_problem_ignores_missing_profiles_ini(self):
        empty_root = self.tmp / "empty-root"
        empty_root.mkdir()
        with mock.patch.dict(
            os.environ,
            {"NOTIFY_MCP_FIREFOX_01_PROFILES_ROOT": str(empty_root)},
        ):
            self.assertIsNone(
                self.channel.configuration_problem(self.config, self.tmp)
            )

    def test_configuration_problem_env_override_wins(self):
        config = self.config_with(profiles_root=str(self.tmp / "missing"))
        self.assertIsNotNone(
            self.channel.configuration_problem(config, self.tmp)
        )
        with mock.patch.dict(
            os.environ, {"NOTIFY_MCP_FIREFOX_01_PROFILES_ROOT": str(self.root)}
        ):
            self.assertIsNone(
                self.channel.configuration_problem(config, self.tmp)
            )

    def test_configuration_problem_relative_profiles_root_uses_config_root(self):
        config = self.config_with(profiles_root="profiles")
        self.assertIsNone(
            self.channel.configuration_problem(config, self.tmp)
        )

    def test_configuration_problem_platform_defaults(self):
        fake_home = str(self.tmp / "home")
        posix_os = types.SimpleNamespace(name="posix", environ=os.environ)
        with mock.patch.dict(
            os.environ, {"HOME": fake_home, "NOTIFY_MCP_FIREFOX_01_PROFILES_ROOT": ""}
        ), mock.patch.object(firefox, "os", posix_os), mock.patch.object(
            firefox, "sys", types.SimpleNamespace(platform="linux")
        ), mock.patch.object(
            firefox.Path, "home", return_value=Path(fake_home)
        ):
            config = self.config_with(profiles_root="")
            problem = self.channel.configuration_problem(config, self.tmp)
            self.assertIn(
                str(Path(fake_home) / ".mozilla" / "firefox"), problem
            )
        with mock.patch.dict(
            os.environ, {"HOME": fake_home, "NOTIFY_MCP_FIREFOX_01_PROFILES_ROOT": ""}
        ), mock.patch.object(firefox, "os", posix_os), mock.patch.object(
            firefox, "sys", types.SimpleNamespace(platform="darwin")
        ), mock.patch.object(
            firefox.Path, "home", return_value=Path(fake_home)
        ):
            config = self.config_with(profiles_root="")
            problem = self.channel.configuration_problem(config, self.tmp)
            self.assertIn(
                str(
                    Path(fake_home)
                    / "Library"
                    / "Application Support"
                    / "Firefox"
                ),
                problem,
            )
        appdata = str(self.tmp / "appdata")
        windows_os = types.SimpleNamespace(name="nt", environ=os.environ)
        with mock.patch.dict(
            os.environ,
            {
                "APPDATA": appdata,
                "NOTIFY_MCP_FIREFOX_01_PROFILES_ROOT": "",
            },
        ), mock.patch.object(firefox, "os", windows_os), mock.patch.object(
            firefox, "sys", types.SimpleNamespace(platform="win32")
        ):
            config = self.config_with(profiles_root="")
            problem = self.channel.configuration_problem(config, self.tmp)
            self.assertIn(
                str(Path(appdata) / "Mozilla" / "Firefox"), problem
            )

    def test_configuration_problem_without_home_returns_problem(self):
        cases = (
            ("nt", "win32"),
            ("posix", "linux"),
        )
        for os_name, platform in cases:
            with self.subTest(os_name=os_name):
                with mock.patch.dict(
                    os.environ,
                    {"NOTIFY_MCP_FIREFOX_01_PROFILES_ROOT": ""},
                    clear=True,
                ):
                    fake_os = types.SimpleNamespace(
                        name=os_name, environ=os.environ
                    )
                    with mock.patch.object(
                        firefox, "os", fake_os
                    ), mock.patch.object(
                        firefox,
                        "sys",
                        types.SimpleNamespace(platform=platform),
                    ), mock.patch.object(
                        firefox.Path,
                        "home",
                        side_effect=RuntimeError(
                            "Could not determine home directory."
                        ),
                    ):
                        config = self.config_with(profiles_root="")
                        problem = self.channel.configuration_problem(
                            config, self.tmp
                        )
                self.assertIsInstance(problem, str)
                self.assertIn("profiles root", problem)


class ProfileResolutionTest(FirefoxTestBase):
    def test_resolve_default_profile(self):
        self.assertEqual(resolve_profile(self.root, ""), self.default_dir)
        self.assertEqual(resolve_profile(self.root, "default"), self.default_dir)

    def test_resolve_by_name_path_and_last_component(self):
        self.assertEqual(resolve_profile(self.root, "dev"), self.dev_dir)
        self.assertEqual(
            resolve_profile(self.root, "dev.profile"), self.dev_dir
        )
        self.assertEqual(
            resolve_profile(self.root, "work.profile"), self.work_dir
        )
        self.assertEqual(
            resolve_profile(self.root, str(self.work_dir / "")), self.work_dir
        )

    def test_resolve_absolute_external_profile(self):
        self.assertEqual(
            resolve_profile(self.root, "external"), self.external_dir
        )
        self.assertEqual(
            resolve_profile(self.root, str(self.external_dir)),
            self.external_dir,
        )

    def test_resolve_install_default_fallback(self):
        self.write_profiles_ini(
            "\n".join(
                [
                    "[InstallABC]",
                    "Default=inst.default-release",
                    "",
                    "[Profile0]",
                    "Name=first",
                    "IsRelative=1",
                    "Path=first.profile",
                    "",
                    "[Profile1]",
                    "Name=default-release",
                    "IsRelative=1",
                    "Path=inst.default-release",
                    "",
                ]
            )
        )
        inst_dir = self.root / "inst.default-release"
        create_places(inst_dir / "places.sqlite")
        first_dir = self.root / "first.profile"
        create_places(first_dir / "places.sqlite")
        self.assertEqual(resolve_profile(self.root, ""), inst_dir)
        self.assertEqual(resolve_profile(self.root, "default"), inst_dir)

    def test_resolve_first_profile_fallback(self):
        self.write_profiles_ini(
            "\n".join(
                [
                    "[Profile0]",
                    "Name=first",
                    "IsRelative=1",
                    "Path=first.profile",
                    "",
                    "[Profile1]",
                    "Name=second",
                    "IsRelative=1",
                    "Path=second.profile",
                ]
            )
        )
        first_dir = self.root / "first.profile"
        create_places(first_dir / "places.sqlite")
        second_dir = self.root / "second.profile"
        create_places(second_dir / "places.sqlite")
        self.assertEqual(resolve_profile(self.root, "default"), first_dir)

    def test_resolve_profile_path_with_percent_sign(self):
        percent_dir = self.root / "pct%dir.profile"
        create_places(percent_dir / "places.sqlite")
        self.write_profiles_ini(
            "\n".join(
                [
                    "[Profile0]",
                    "Name=percent",
                    "IsRelative=1",
                    "Path=pct%dir.profile",
                    "Default=1",
                ]
            )
        )
        self.assertEqual(resolve_profile(self.root, ""), percent_dir)

    def test_resolve_missing_profile_lists_available(self):
        with self.assertRaises(ChannelError) as ctx:
            resolve_profile(self.root, "unknown")
        message = str(ctx.exception)
        self.assertIn("unknown", message)
        for available in ("default-release", "dev", "work", "external"):
            self.assertIn(available, message)

    def test_resolve_profile_missing_directory_or_places(self):
        self.write_profiles_ini(
            "\n".join(
                [
                    "[Profile0]",
                    "Name=ghost",
                    "IsRelative=1",
                    "Path=ghost.profile",
                ]
            )
        )
        with self.assertRaises(ChannelError) as ctx:
            resolve_profile(self.root, "ghost")
        self.assertIn("ghost.profile", str(ctx.exception))
        ghost_dir = self.root / "ghost.profile"
        ghost_dir.mkdir()
        with self.assertRaises(ChannelError) as ctx:
            resolve_profile(self.root, "ghost")
        self.assertIn("places.sqlite", str(ctx.exception))

    def test_resolve_missing_or_corrupt_profiles_ini(self):
        (self.root / "profiles.ini").unlink()
        with self.assertRaises(ChannelError) as ctx:
            resolve_profile(self.root, "default")
        self.assertIn("profiles.ini", str(ctx.exception))
        (self.root / "profiles.ini").write_text("[broken", encoding="utf-8")
        with self.assertRaises(ChannelError) as ctx:
            resolve_profile(self.root, "default")
        self.assertIn("profiles.ini", str(ctx.exception))

    def test_missing_places_database_is_ignored_by_configuration_problem(self):
        (self.default_dir / "places.sqlite").unlink()
        self.assertIsNone(
            self.channel.configuration_problem(self.config, self.tmp)
        )
        with self.assertRaises(ChannelError):
            resolve_profile(self.root, "")

    def test_check_profile_lock(self):
        self.assertIsNone(check_profile_lock(self.dev_dir))
        (self.dev_dir / "lock").write_text("", encoding="utf-8")
        reason = check_profile_lock(self.dev_dir)
        self.assertIsNotNone(reason)
        self.assertIn("lock", reason)
        (self.dev_dir / "lock").unlink()
        (self.dev_dir / "parent.lock").write_text("", encoding="utf-8")
        reason = check_profile_lock(self.dev_dir)
        self.assertIsNotNone(reason)
        self.assertIn("parent.lock", reason)

    def test_check_profile_lock_detects_broken_symlink(self):
        lock_path = self.dev_dir / "lock"
        try:
            lock_path.symlink_to(self.dev_dir / "missing-target")
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        reason = check_profile_lock(self.dev_dir)
        self.assertIsNotNone(reason)
        self.assertIn("lock", reason)


class AddBookmarkTest(FirefoxTestBase):
    def add(
        self,
        db_path: Path,
        *,
        root: str = "other",
        folder_path: list[str] | None = None,
        url: str = "https://example.com/page",
        title: str = "  Example Page  ",
        backup: Path | None = None,
    ):
        backup_path = backup or (
            self.state / "firefox-backups" / "profile-places.sqlite.bak"
        )
        return add_bookmark(
            db_path,
            root,
            [] if folder_path is None else folder_path,
            url,
            title,
            backup_path,
        )

    def test_adds_bookmark_to_other_bookmarks_root(self):
        db_path = self.dev_dir / "places.sqlite"
        original_bytes = db_path.read_bytes()
        backup_path = self.state / "firefox-backups" / "profile-places.sqlite.bak"
        status, detail = self.add(db_path, backup=backup_path)
        self.assertEqual(status, "ok")
        self.assertEqual(detail, "bookmark added")

        root_id = query_one(
            db_path,
            "SELECT id FROM moz_bookmarks WHERE guid=?",
            (ROOT_GUIDS["other"],),
        )[0]
        bookmark = query_one(
            db_path,
            "SELECT id, type, fk, parent, position, title, dateAdded,"
            " lastModified, guid, syncStatus, syncChangeCounter"
            " FROM moz_bookmarks WHERE type=1",
        )
        self.assertIsNotNone(bookmark)
        (
            _id,
            btype,
            fk,
            parent,
            position,
            title,
            date_added,
            last_modified,
            guid,
            sync_status,
            sync_counter,
        ) = bookmark
        self.assertEqual(btype, 1)
        self.assertEqual(parent, root_id)
        self.assertEqual(position, 0)
        self.assertEqual(title, "Example Page")
        self.assertIsInstance(date_added, int)
        self.assertIsInstance(last_modified, int)
        self.assertGreater(date_added, 1_000_000_000_000)
        self.assertRegex(guid, GUID_RE)
        self.assertEqual(sync_status, 1)
        self.assertEqual(sync_counter, 1)

        place = query_one(
            db_path,
            "SELECT id, url, title, rev_host, frecency, guid, url_hash,"
            " dateAdded, lastModified, syncStatus, syncChangeCounter"
            " FROM moz_places WHERE id=?",
            (fk,),
        )
        self.assertIsNotNone(place)
        self.assertEqual(place[0], fk)
        self.assertEqual(place[1], "https://example.com/page")
        self.assertEqual(place[2], "Example Page")
        self.assertEqual(place[3], "moc.elpmaxe")
        self.assertEqual(place[4], 1)
        self.assertRegex(place[5], GUID_RE)
        expected_hash = int.from_bytes(
            hashlib.sha256(b"https://example.com/page").digest()[:8],
            "big",
            signed=True,
        )
        if expected_hash == 0:
            expected_hash = 1
        self.assertEqual(place[6], expected_hash)
        self.assertNotEqual(place[6], 0)
        self.assertGreater(place[7], 1_000_000_000_000)
        self.assertGreater(place[8], 1_000_000_000_000)
        self.assertEqual(place[9], 1)
        self.assertEqual(place[10], 1)

        self.assertTrue(backup_path.is_file())
        self.assertEqual(backup_path.read_bytes(), original_bytes)
        if os.name != "nt":
            self.assertEqual(
                stat.S_IMODE(backup_path.parent.stat().st_mode), 0o700
            )

    def test_creates_nested_folders_under_toolbar_root(self):
        db_path = self.dev_dir / "places.sqlite"
        status, _ = self.add(
            db_path,
            root="toolbar",
            folder_path=["Dev", "Tools"],
            title="Tool",
        )
        self.assertEqual(status, "ok")
        toolbar_id = query_one(
            db_path,
            "SELECT id FROM moz_bookmarks WHERE guid=?",
            (ROOT_GUIDS["toolbar"],),
        )[0]
        dev = query_one(
            db_path,
            "SELECT id, type, parent, position, title, guid, dateAdded,"
            " lastModified, syncStatus, syncChangeCounter"
            " FROM moz_bookmarks WHERE parent=? AND type=2",
            (toolbar_id,),
        )
        self.assertIsNotNone(dev)
        self.assertEqual(dev[1], 2)
        self.assertEqual(dev[2], toolbar_id)
        self.assertEqual(dev[3], 0)
        self.assertEqual(dev[4], "Dev")
        self.assertRegex(dev[5], GUID_RE)
        self.assertGreater(dev[6], 1_000_000_000_000)
        self.assertEqual(dev[8], 1)
        self.assertEqual(dev[9], 1)
        tools = query_one(
            db_path,
            "SELECT id, parent, position, title FROM moz_bookmarks"
            " WHERE parent=? AND type=2",
            (dev[0],),
        )
        self.assertEqual(tools[1], dev[0])
        self.assertEqual(tools[2], 0)
        self.assertEqual(tools[3], "Tools")
        bookmark = query_one(
            db_path,
            "SELECT parent, position, title FROM moz_bookmarks WHERE type=1",
        )
        self.assertEqual(bookmark, (tools[0], 0, "Tool"))

    def test_reuses_existing_folder_and_increments_positions(self):
        db_path = self.dev_dir / "places.sqlite"
        self.add(
            db_path,
            root="menu",
            folder_path=["Inbox"],
            url="https://example.com/one",
            title="One",
        )
        self.add(
            db_path,
            root="menu",
            folder_path=["Inbox"],
            url="https://example.com/two",
            title="Two",
        )
        self.add(
            db_path,
            root="menu",
            folder_path=["Archive"],
            url="https://example.com/three",
            title="Three",
        )
        menu_id = query_one(
            db_path,
            "SELECT id FROM moz_bookmarks WHERE guid=?",
            (ROOT_GUIDS["menu"],),
        )[0]
        folders = query_all(
            db_path,
            "SELECT title, position FROM moz_bookmarks"
            " WHERE parent=? AND type=2 ORDER BY position",
            (menu_id,),
        )
        self.assertEqual(folders, [("Inbox", 0), ("Archive", 1)])
        inbox_id = query_one(
            db_path,
            "SELECT id FROM moz_bookmarks WHERE parent=? AND title='Inbox'",
            (menu_id,),
        )[0]
        bookmarks = query_all(
            db_path,
            "SELECT title, position FROM moz_bookmarks"
            " WHERE parent=? AND type=1 ORDER BY position",
            (inbox_id,),
        )
        self.assertEqual(bookmarks, [("One", 0), ("Two", 1)])

    def test_reuses_existing_moz_places_row(self):
        db_path = self.dev_dir / "places.sqlite"
        conn = sqlite3.connect(str(db_path))
        try:
            conn.execute(
                "INSERT INTO moz_places (url, title, frecency) VALUES (?, ?, 5)",
                ("https://example.com/page", "Original title"),
            )
            place_id = conn.execute(
                "SELECT id FROM moz_places WHERE url=?",
                ("https://example.com/page",),
            ).fetchone()[0]
            conn.commit()
        finally:
            conn.close()
        before_count = table_count(db_path, "moz_places")
        status, _ = self.add(db_path, title="New title")
        self.assertEqual(status, "ok")
        self.assertEqual(table_count(db_path, "moz_places"), before_count)
        place = query_one(
            db_path, "SELECT id, title FROM moz_places WHERE url=?",
            ("https://example.com/page",),
        )
        self.assertEqual(place, (place_id, "Original title"))
        bookmark = query_one(
            db_path, "SELECT fk FROM moz_bookmarks WHERE type=1"
        )
        self.assertEqual(bookmark[0], place_id)

    def test_duplicate_direct_child_is_skipped_without_changes(self):
        db_path = self.dev_dir / "places.sqlite"
        self.add(db_path, url="https://example.com/dup", title="First")
        bookmark_count = table_count(db_path, "moz_bookmarks")
        place_count = table_count(db_path, "moz_places")
        status, detail = self.add(
            db_path, url="https://example.com/dup", title="Second"
        )
        self.assertEqual(status, "skipped")
        self.assertEqual(detail, "bookmark already exists")
        self.assertEqual(table_count(db_path, "moz_bookmarks"), bookmark_count)
        self.assertEqual(table_count(db_path, "moz_places"), place_count)
        titles = query_all(
            db_path, "SELECT title FROM moz_bookmarks WHERE type=1"
        )
        self.assertEqual(titles, [("First",)])

    def test_same_url_in_different_folder_adds_bookmark_and_reuses_place(self):
        db_path = self.dev_dir / "places.sqlite"
        self.add(
            db_path,
            folder_path=["One"],
            url="https://example.com/shared",
            title="One",
        )
        place_count = table_count(db_path, "moz_places")
        status, _ = self.add(
            db_path,
            folder_path=["Two"],
            url="https://example.com/shared",
            title="Two",
        )
        self.assertEqual(status, "ok")
        self.assertEqual(table_count(db_path, "moz_places"), place_count)
        self.assertEqual(
            table_count(db_path, "moz_bookmarks WHERE type=1"), 2
        )

    def test_tolerates_schema_without_optional_place_columns(self):
        db_path = self.work_dir / "minimal.sqlite"
        create_places(db_path, optional_columns=False)
        status, _ = self.add(db_path, title="Minimal")
        self.assertEqual(status, "ok")
        place = query_one(db_path, "SELECT url, title FROM moz_places")
        self.assertEqual(place, ("https://example.com/page", "Minimal"))
        bookmark = query_one(
            db_path, "SELECT type, title, guid FROM moz_bookmarks WHERE type=1"
        )
        self.assertEqual(bookmark[0], 1)
        self.assertEqual(bookmark[1], "Minimal")
        self.assertRegex(bookmark[2], GUID_RE)

    def test_rejects_invalid_url_title_and_root(self):
        db_path = self.dev_dir / "places.sqlite"
        before = table_count(db_path, "moz_bookmarks")
        bad_urls = (
            "",
            "ftp://example.com/",
            "http://",
            "https:///path",
            "example.com",
            "https://exa mple.com/",
            " https://example.com/",
            "https://example.com/\n",
        )
        for url in bad_urls:
            with self.subTest(url=url):
                with self.assertRaises(ChannelError):
                    self.add(db_path, url=url)
        for title in ("", "   ", "bad\ntitle", "bad\x00title", None):
            with self.subTest(title=title):
                with self.assertRaises(ChannelError):
                    self.add(db_path, title=title)
        with self.assertRaises(ChannelError):
            self.add(db_path, root="bookmarks")
        with self.assertRaises(ChannelError):
            self.add(db_path, folder_path=["bad/folder"])
        self.assertEqual(table_count(db_path, "moz_bookmarks"), before)

    def test_missing_tables_raises_channel_error(self):
        db_path = self.work_dir / "empty.sqlite"
        sqlite3.connect(str(db_path)).close()
        with self.assertRaises(ChannelError) as ctx:
            self.add(db_path)
        message = str(ctx.exception)
        self.assertIn("moz_bookmarks", message)
        self.assertIn("moz_places", message)
        only_bookmarks = self.work_dir / "partial.sqlite"
        conn = sqlite3.connect(str(only_bookmarks))
        try:
            conn.execute(
                "CREATE TABLE moz_bookmarks ("
                " id INTEGER PRIMARY KEY, type INTEGER, fk INTEGER,"
                " parent INTEGER, position INTEGER, title TEXT,"
                " dateAdded INTEGER, lastModified INTEGER, guid TEXT,"
                " syncStatus INTEGER, syncChangeCounter INTEGER)"
            )
            conn.commit()
        finally:
            conn.close()
        with self.assertRaises(ChannelError) as ctx:
            self.add(only_bookmarks)
        self.assertIn("moz_places", str(ctx.exception))

    def test_missing_root_row_raises_channel_error(self):
        db_path = self.dev_dir / "noroot.sqlite"
        create_places(db_path)
        conn = sqlite3.connect(str(db_path))
        try:
            conn.execute(
                "DELETE FROM moz_bookmarks WHERE guid=?",
                (ROOT_GUIDS["mobile"],),
            )
            conn.commit()
        finally:
            conn.close()
        with self.assertRaises(ChannelError) as ctx:
            self.add(db_path, root="mobile")
        self.assertIn("mobile", str(ctx.exception))

    def test_sqlite_error_is_sanitized_and_rolled_back(self):
        db_path = self.work_dir / "broken.sqlite"
        create_places(db_path)
        conn = sqlite3.connect(str(db_path))
        try:
            conn.execute(
                "CREATE TRIGGER fail_insert BEFORE INSERT ON moz_bookmarks"
                " BEGIN SELECT RAISE(ABORT, 'boom secret-row-data'); END"
            )
            conn.commit()
        finally:
            conn.close()
        before = table_count(db_path, "moz_bookmarks")
        url = "https://example.com/secret-url-path"
        with self.assertRaises(ChannelError) as ctx:
            self.add(db_path, url=url, title="Secret title value")
        message = str(ctx.exception)
        self.assertIn("places database error", message)
        self.assertNotIn("secret-row-data", message)
        self.assertNotIn(url, message)
        self.assertNotIn("Secret title value", message)
        self.assertEqual(table_count(db_path, "moz_bookmarks"), before)
        self.assertEqual(table_count(db_path, "moz_places"), 0)

    def test_missing_places_database_raises_channel_error(self):
        with self.assertRaises(ChannelError) as ctx:
            self.add(self.work_dir / "missing" / "places.sqlite")
        self.assertIn("places.sqlite", str(ctx.exception))


class FirefoxSendTest(FirefoxTestBase):
    def test_send_adds_bookmark_and_returns_result(self):
        target = {
            "channel": "firefox-01",
            "kind": "folder",
            "profile": "dev",
            "root": "toolbar",
            "folder_path": ["Dev", "Tools"],
        }
        result = self.send(
            target=target,
            message=OutboundMessage(
                text="  Example Title  ", url="https://example.com/page"
            ),
        )
        self.assertIsInstance(result, DeliveryResult)
        self.assertEqual(result.channel, "firefox-01")
        self.assertEqual(result.destination, "firefox-01:dev:toolbar:/Dev/Tools")
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.detail, "bookmark added")
        self.assertEqual(result.message_ids, [])

        db_path = self.dev_dir / "places.sqlite"
        bookmark = query_one(
            db_path, "SELECT title FROM moz_bookmarks WHERE type=1"
        )
        self.assertEqual(bookmark, ("Example Title",))
        backup_path = (
            self.state
            / "firefox-backups"
            / f"{self.dev_dir.name}-places.sqlite.bak"
        )
        self.assertTrue(backup_path.is_file())
        self.assertEqual(backup_path.parent, self.state / "firefox-backups")

    def test_send_default_profile_label_and_duplicate_skip(self):
        message = OutboundMessage(text="Example", url="https://example.com/")
        first = self.send(message=message)
        self.assertEqual(first.destination, "firefox-01:default:other:/")
        self.assertEqual(first.status, "ok")
        second = self.send(message=message)
        self.assertEqual(second.status, "skipped")
        self.assertEqual(second.detail, "bookmark already exists")
        self.assertEqual(second.destination, "firefox-01:default:other:/")

    def test_send_uses_env_profiles_root_override(self):
        env_config = self.config_with(profiles_root=str(self.tmp / "missing"))
        with mock.patch.dict(
            os.environ, {"NOTIFY_MCP_FIREFOX_01_PROFILES_ROOT": str(self.root)}
        ):
            result = self.send(config=env_config)
        self.assertEqual(result.status, "ok")

    def test_send_refuses_locked_profile(self):
        (self.dev_dir / "lock").write_text("", encoding="utf-8")
        before = table_count(self.dev_dir / "places.sqlite", "moz_bookmarks")
        target = {"channel": "firefox-01", "kind": "folder", "profile": "dev"}
        with self.assertRaises(ChannelError) as ctx:
            self.send(target=target)
        self.assertIn("lock", str(ctx.exception))
        self.assertEqual(
            table_count(self.dev_dir / "places.sqlite", "moz_bookmarks"), before
        )
        self.assertFalse((self.state / "firefox-backups").exists())

    def test_send_refuses_parent_lock(self):
        (self.dev_dir / "parent.lock").write_text("", encoding="utf-8")
        target = {"channel": "firefox-01", "kind": "folder", "profile": "dev"}
        with self.assertRaises(ChannelError) as ctx:
            self.send(target=target)
        self.assertIn("parent.lock", str(ctx.exception))

    def test_send_rejects_bad_target_before_database_write(self):
        before = table_count(self.default_dir / "places.sqlite", "moz_bookmarks")
        for target in (
            {"kind": "folder"},
            {"channel": "firefox-01", "kind": "chat"},
            {"channel": "firefox-01", "kind": "folder", "root": "bad"},
            {"channel": "firefox-01", "kind": "folder", "folder_path": ["a/b"]},
        ):
            with self.subTest(target=target):
                with self.assertRaises(ChannelError):
                    self.send(target=target)
        self.assertEqual(
            table_count(self.default_dir / "places.sqlite", "moz_bookmarks"),
            before,
        )

    def test_send_rejects_bad_url_title_and_attachments(self):
        before = table_count(self.default_dir / "places.sqlite", "moz_bookmarks")
        attachment = Attachment(
            path=str(self.tmp / "file.txt"),
            name="file.txt",
            size=1,
            sha256="0" * 64,
            content_type="text/plain",
        )
        bad_messages = [
            OutboundMessage(text="Title", url=""),
            OutboundMessage(text="Title", url="   "),
            OutboundMessage(text="Title", url="ftp://example.com/"),
            OutboundMessage(text="", url="https://example.com/"),
            OutboundMessage(text="   ", url="https://example.com/"),
            OutboundMessage(
                text="bad\ntitle", url="https://example.com/"
            ),
            OutboundMessage(
                text="Title",
                url="https://example.com/",
                attachments=[attachment],
            ),
        ]
        for message in bad_messages:
            with self.subTest(message=message):
                with self.assertRaises(ChannelError):
                    self.send(message=message)
        self.assertEqual(
            table_count(self.default_dir / "places.sqlite", "moz_bookmarks"),
            before,
        )
        self.assertFalse((self.state / "firefox-backups").exists())

    def test_send_rejects_disabled_channel(self):
        with self.assertRaises(ChannelError) as ctx:
            self.send(config=self.config_with(enabled=False))
        self.assertIn("disabled", str(ctx.exception))

    def test_send_rejects_missing_profiles_root(self):
        config = self.config_with(profiles_root=str(self.tmp / "missing"))
        with self.assertRaises(ChannelError) as ctx:
            self.send(config=config)
        self.assertIn("missing", str(ctx.exception))

    def test_send_rejects_missing_profile(self):
        target = {
            "channel": "firefox-01",
            "kind": "folder",
            "profile": "unknown",
        }
        with self.assertRaises(ChannelError) as ctx:
            self.send(target=target)
        self.assertIn("dev", str(ctx.exception))

    def test_send_rejects_invalid_timeout(self):
        for value in (0, -1, True, "5", None):
            with self.subTest(value=value):
                with self.assertRaises(ChannelError) as ctx:
                    self.send(config=self.config_with(timeout_seconds=value))
                self.assertIn("timeout_seconds", str(ctx.exception))

    def test_send_state_dir_override_controls_backup_location(self):
        state_override = self.tmp / "custom-state"
        with mock.patch.dict(
            os.environ, {"NOTIFY_MCP_STATE_DIR": str(state_override)}
        ):
            self.send()
        self.assertTrue(
            (
                state_override
                / "firefox-backups"
                / f"{self.default_dir.name}-places.sqlite.bak"
            ).is_file()
        )
        self.assertFalse((self.state / "firefox-backups").exists())


class DefaultFirefoxConfigTest(unittest.TestCase):
    def test_default_config_contains_firefox(self):
        defaults = config_module.default_config()
        self.assertEqual(defaults["channels"], {})
        self.assertEqual(
            config_module.default_channel_config("firefox", "firefox-01"),
            {
                "enabled": True,
                "profiles_root": "",
                "timeout_seconds": 5,
            },
        )

    def test_load_config_validates_firefox_settings(self):
        cases = [
            ({"enabled": "yes"}, "channels.firefox-01.enabled"),
            ({"profiles_root": 1}, "channels.firefox-01.profiles_root"),
            ({"timeout_seconds": 0}, "channels.firefox-01.timeout_seconds"),
            ({"timeout_seconds": "5"}, "channels.firefox-01.timeout_seconds"),
        ]
        for settings, expected in cases:
            with self.subTest(settings=settings):
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    (root / "config.json").write_text(
                        json.dumps({"channels": {"firefox-01": settings}}),
                        encoding="utf-8",
                    )
                    with self.assertRaises(config_module.ConfigError) as ctx:
                        config_module.load_config(root)
                    self.assertIn(expected, str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
