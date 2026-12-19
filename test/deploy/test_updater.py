import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src import cli, journal, updater
from src.updater import UpdateError


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False


def make_tar_bytes(entries):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for entry in entries:
            if entry.get("type") == "dir":
                info = tarfile.TarInfo(entry["name"])
                info.type = tarfile.DIRTYPE
                info.mode = 0o755
                archive.addfile(info)
            elif entry.get("type") == "symlink":
                info = tarfile.TarInfo(entry["name"])
                info.type = tarfile.SYMTYPE
                info.linkname = entry["linkname"]
                archive.addfile(info)
            elif entry.get("type") == "hardlink":
                info = tarfile.TarInfo(entry["name"])
                info.type = tarfile.LNKTYPE
                info.linkname = entry["linkname"]
                archive.addfile(info)
            else:
                data = entry.get("data", b"")
                info = tarfile.TarInfo(entry["name"])
                info.size = len(data)
                info.mode = entry.get("mode", 0o644)
                archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def make_archive_tree(dest, version="0.2.0", skill_text="updated skill\n"):
    root = Path(dest) / f"notify-mcp-{version}"
    package = root / "src"
    skill = package / "data" / "skills" / "notify-mcp"
    skill.mkdir(parents=True, exist_ok=True)
    (package / "__init__.py").write_text(
        f'"""test package"""\n__version__ = "{version}"\n',
        encoding="utf-8",
    )
    (package / "cli.py").write_text(
        "def main(argv=None):\n    return 0\n",
        encoding="utf-8",
    )
    (skill / "SKILL.md").write_text(skill_text, encoding="utf-8")
    (root / "pyproject.toml").write_text(
        f'[project]\nname = "notify-mcp"\nversion = "{version}"\n',
        encoding="utf-8",
    )
    return root


def make_repo_source(base, version="0.1.0", skill_text="skill v1\n"):
    root = Path(base) / "repo"
    package = root / "src"
    (package / "data" / "skills" / "notify-mcp").mkdir(parents=True, exist_ok=True)
    package.mkdir(parents=True, exist_ok=True)
    (package / "__init__.py").write_text(
        f'__version__ = "{version}"\n', encoding="utf-8"
    )
    (package / "data" / "skills" / "notify-mcp" / "SKILL.md").write_text(
        skill_text, encoding="utf-8"
    )
    (root / "pyproject.toml").write_text(
        f'[project]\nname = "notify-mcp"\nversion = "{version}"\n',
        encoding="utf-8",
    )
    return root


class UpdaterTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.data = self.base / "data"
        self.state = self.base / "state"
        self.config = self.base / "config"
        self._home_patch = mock.patch.object(
            updater.Path, "home", return_value=self.home
        )
        self._home_patch.start()

    def tearDown(self):
        self._home_patch.stop()
        self._tmp.cleanup()


class GitHeadTest(UpdaterTestBase):
    def test_github_head_sha_reads_local_repo_ref(self):
        repo = self.base / "repo"
        subprocess.run(
            ["git", "init", "-b", "main", str(repo)],
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["git", "-C", str(repo), "config", "user.email", "test@example.invalid"],
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["git", "-C", str(repo), "config", "user.name", "Test"],
            check=True,
            capture_output=True,
        )
        (repo / "file.txt").write_text("hello\n", encoding="utf-8")
        subprocess.run(
            ["git", "-C", str(repo), "add", "file.txt"],
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["git", "-C", str(repo), "commit", "-m", "initial"],
            check=True,
            capture_output=True,
        )
        expected = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        self.assertEqual(
            updater.github_head_sha(str(repo), "refs/heads/main"),
            expected.lower(),
        )

    def test_github_head_sha_failure_and_timeout(self):
        with self.assertRaises(UpdateError):
            updater.github_head_sha(str(self.base / "missing"), "refs/heads/main")
        with mock.patch.object(
            updater.subprocess,
            "run",
            side_effect=subprocess.TimeoutExpired(["git"], 10),
        ):
            with self.assertRaises(UpdateError):
                updater.github_head_sha("https://example.invalid/repo.git", "main")
        completed = subprocess.CompletedProcess([], 0, stdout="", stderr="")
        with mock.patch.object(updater.subprocess, "run", return_value=completed):
            with self.assertRaises(UpdateError):
                updater.github_head_sha("https://example.invalid/repo.git", "main")

    def test_github_head_sha_failure_does_not_echo_stderr_secrets(self):
        completed = subprocess.CompletedProcess(
            [],
            128,
            stdout="",
            stderr=(
                "fatal: could not read https://user:secretpass@example.invalid/repo "
                "token=secret-token-value"
            ),
        )
        with mock.patch.object(updater.subprocess, "run", return_value=completed):
            with self.assertRaises(UpdateError) as ctx:
                updater.github_head_sha(
                    "https://user:secretpass@example.invalid/repo.git", "main"
                )
        message = str(ctx.exception)
        self.assertIn("exit code 128", message)
        self.assertNotIn("secretpass", message)
        self.assertNotIn("secret-token-value", message)
        self.assertNotIn("fatal", message)


class DownloadArchiveTest(UpdaterTestBase):
    def test_download_and_safe_extract_returns_repo_root(self):
        payload = make_tar_bytes(
            [
                {"name": "notify-mcp-abc", "type": "dir"},
                {"name": "notify-mcp-abc/src", "type": "dir"},
                {"name": "notify-mcp-abc/src", "type": "dir"},
                {
                    "name": "notify-mcp-abc/src/__init__.py",
                    "data": b'__version__ = "9.9.9"\n',
                },
                {"name": "notify-mcp-abc/pyproject.toml", "data": b"[project]\n"},
            ]
        )
        with mock.patch.object(
            updater.urllib.request,
            "urlopen",
            return_value=FakeResponse(payload),
        ) as urlopen:
            root = updater.download_archive(
                "abc123", "https://github.com/BeliedFought/notify-mcp.git",
                self.base / "extract",
            )
        urlopen.assert_called_once_with(
            "https://github.com/BeliedFought/notify-mcp/archive/abc123.tar.gz",
            timeout=30,
        )
        self.assertEqual(root.name, "notify-mcp-abc")
        self.assertTrue((root / "src" / "__init__.py").is_file())

    def test_download_archive_rejects_traversal_absolute_and_links(self):
        bad_entries = [
            [{"name": "../evil.txt", "data": b"x"}],
            [{"name": "/tmp/evil.txt", "data": b"x"}],
            [{"name": "root/../../evil.txt", "data": b"x"}],
            [{"name": "root/link", "type": "symlink", "linkname": "/etc/passwd"}],
            [{"name": "root/hard", "type": "hardlink", "linkname": "root/a"}],
        ]
        for index, entries in enumerate(bad_entries):
            with self.subTest(entries=entries):
                payload = make_tar_bytes(entries)
                dest = self.base / f"extract{index}"
                with mock.patch.object(
                    updater.urllib.request,
                    "urlopen",
                    return_value=FakeResponse(payload),
                ):
                    with self.assertRaises(UpdateError):
                        updater.download_archive("abc123", "https://x.invalid/repo.git", dest)
                self.assertFalse((self.base / "evil.txt").exists())
                self.assertFalse((dest.parent / "evil.txt").exists())

    def test_download_archive_rejects_member_limit(self):
        entries = [{"name": f"root/f{i}", "type": "dir"} for i in range(10001)]
        payload = make_tar_bytes(entries)
        with mock.patch.object(
            updater.urllib.request,
            "urlopen",
            return_value=FakeResponse(payload),
        ):
            with self.assertRaises(UpdateError):
                updater.download_archive("abc123", "https://x.invalid/repo.git", self.base / "many")

    def test_download_archive_network_and_layout_errors(self):
        with mock.patch.object(
            updater.urllib.request,
            "urlopen",
            side_effect=OSError("offline"),
        ):
            with self.assertRaises(UpdateError):
                updater.download_archive("abc123", "https://x.invalid/repo.git", self.base / "e")
        payload = make_tar_bytes([{"name": "root/readme.txt", "data": b"x"}])
        with mock.patch.object(
            updater.urllib.request,
            "urlopen",
            return_value=FakeResponse(payload),
        ):
            with self.assertRaises(UpdateError):
                updater.download_archive("abc123", "https://x.invalid/repo.git", self.base / "e2")
        with mock.patch.object(
            updater.urllib.request,
            "urlopen",
            return_value=FakeResponse(b"not a tar"),
        ):
            with self.assertRaises(UpdateError):
                updater.download_archive("abc123", "https://x.invalid/repo.git", self.base / "e3")


class SmokeCheckTest(UpdaterTestBase):
    def test_smoke_check_passes_with_matching_metadata(self):
        root = make_repo_source(self.base, version="1.2.3")
        parent = root / "versions" / "sha1"
        updater.install_tree(root / "src", root / "versions", "sha1")
        updater.smoke_check(parent)

    def test_smoke_check_rejects_version_mismatch_and_missing_package(self):
        root = make_repo_source(self.base, version="1.2.3")
        updater.install_tree(root / "src", root / "versions", "sha1")
        parent = root / "versions" / "sha1"
        (parent / "pyproject.toml").write_text(
            '[project]\nname = "notify-mcp"\nversion = "9.9.9"\n',
            encoding="utf-8",
        )
        with self.assertRaises(UpdateError):
            updater.smoke_check(parent)
        with self.assertRaises(UpdateError):
            updater.smoke_check(self.base / "missing")


class InstallTreeTest(UpdaterTestBase):
    def test_install_tree_copies_ignoring_pycache_and_replaces_version(self):
        root = make_repo_source(self.base, version="0.4.0")
        source = root / "src"
        (source / "__pycache__").mkdir()
        (source / "__pycache__" / "x.pyc").write_bytes(b"bytecode")
        (source / "stale.pyc").write_bytes(b"bytecode")
        versions = self.base / "versions"
        (versions / "abc123").mkdir(parents=True)
        (versions / "other").mkdir()
        result = updater.install_tree(source, versions, "abc123")
        self.assertEqual(result, versions / "abc123")
        self.assertTrue((result / "src" / "__init__.py").is_file())
        self.assertFalse((result / "src" / "__pycache__").exists())
        self.assertFalse((result / "src" / "stale.pyc").exists())
        self.assertTrue((result / "pyproject.toml").is_file())
        self.assertTrue((versions / "other").is_dir())
        (result / "leftover.txt").write_text("old", encoding="utf-8")
        updater.install_tree(source, versions, "abc123")
        self.assertFalse((result / "leftover.txt").exists())
        leftovers = [p.name for p in versions.iterdir() if p.name.startswith(".")]
        self.assertEqual(leftovers, [])

    def test_install_tree_rejects_bad_sha_and_source(self):
        versions = self.base / "versions"
        with self.assertRaises(UpdateError):
            updater.install_tree(self.base, versions, "abc123")
        root = make_repo_source(self.base)
        with self.assertRaises(UpdateError):
            updater.install_tree(root / "src", versions, "../bad")


class SwitchCurrentAndSkillTest(UpdaterTestBase):
    def test_switch_current_and_metadata(self):
        root = make_repo_source(self.base, version="0.5.0")
        versions = self.data / "versions"
        updater.install_tree(root / "src", versions, "sha1")
        updater.switch_current(self.data, "sha1", state_dir=self.state)
        self.assertEqual((self.data / "current").read_text(encoding="utf-8").strip(), "sha1")
        meta = updater.read_install_metadata(self.state)
        self.assertEqual(meta["source_commit"], "sha1")
        self.assertIsNone(meta["previous_sha"])
        self.assertEqual(meta["version"], "0.5.0")
        installed_at = meta["installed_at"]

        root2 = make_repo_source(self.base / "second", version="0.6.0")
        updater.install_tree(root2 / "src", versions, "sha2")
        updater.switch_current(self.data, "sha2", previous_sha="sha1", state_dir=self.state)
        meta = updater.read_install_metadata(self.state)
        self.assertEqual((self.data / "current").read_text(encoding="utf-8").strip(), "sha2")
        self.assertEqual(meta["source_commit"], "sha2")
        self.assertEqual(meta["previous_sha"], "sha1")
        self.assertEqual(meta["version"], "0.6.0")
        self.assertEqual(meta["installed_at"], installed_at)

    def test_switch_current_restores_current_when_metadata_write_fails(self):
        root = make_repo_source(self.base, version="0.5.0")
        versions = self.data / "versions"
        updater.install_tree(root / "src", versions, "sha1")
        updater.switch_current(self.data, "sha1", state_dir=self.state)
        root2 = make_repo_source(self.base / "second", version="0.6.0")
        updater.install_tree(root2 / "src", versions, "sha2")
        original = updater._atomic_write_text
        calls = {"count": 0}

        def failing(path, text, mode=None):
            calls["count"] += 1
            if calls["count"] == 2:
                raise OSError("disk full")
            return original(path, text, mode)

        with mock.patch.object(updater, "_atomic_write_text", side_effect=failing):
            with self.assertRaises(OSError):
                updater.switch_current(self.data, "sha2", previous_sha="sha1", state_dir=self.state)
        self.assertEqual(
            (self.data / "current").read_text(encoding="utf-8").strip(), "sha1"
        )
        self.assertEqual(updater.read_install_metadata(self.state)["source_commit"], "sha1")

    def test_read_install_metadata_tolerates_missing_and_corrupt(self):
        self.assertEqual(updater.read_install_metadata(self.state), {})
        self.state.mkdir(parents=True)
        (self.state / "state.json").write_text("{broken", encoding="utf-8")
        self.assertEqual(updater.read_install_metadata(self.state), {})

    def test_install_skill_copies_and_refreshes_atomically(self):
        root = make_repo_source(self.base, skill_text="first skill\n")
        package = root / "src"
        result = updater.install_skill(package, self.home)
        dest = Path(result["path"]) / "SKILL.md"
        self.assertEqual(dest, self.home / ".agents" / "skills" / "notify-mcp" / "SKILL.md")
        self.assertEqual(dest.read_text(encoding="utf-8"), "first skill\n")
        self.assertIn("SKILL.md", result["files"])
        (package / "data" / "skills" / "notify-mcp" / "SKILL.md").write_text(
            "second skill\n", encoding="utf-8"
        )
        result2 = updater.install_skill(package, self.home, previous_manifest=result["files"])
        self.assertEqual(dest.read_text(encoding="utf-8"), "second skill\n")
        self.assertEqual(result2["conflicts"], [])
        leftovers = list(dest.parent.parent.iterdir())
        self.assertEqual([p.name for p in leftovers], ["notify-mcp"])
        with self.assertRaises(UpdateError):
            updater.install_skill(self.base / "missing-package", self.home / "other-missing")

    def test_install_skill_preserves_user_modified_and_preexisting_files(self):
        root = make_repo_source(self.base, skill_text="packaged\n")
        dest_dir = self.home / ".agents" / "skills" / "notify-mcp"
        dest_dir.mkdir(parents=True)
        (dest_dir / "SKILL.md").write_text("user preexisting\n", encoding="utf-8")
        result = updater.install_skill(root / "src", self.home)
        self.assertEqual((dest_dir / "SKILL.md").read_text(encoding="utf-8"), "user preexisting\n")
        self.assertEqual(result["conflicts"], ["SKILL.md"])
        self.assertNotIn("SKILL.md", result["files"])
        (dest_dir / "SKILL.md").unlink()
        first = updater.install_skill(root / "src", self.home)
        (dest_dir / "SKILL.md").write_text("user edit\n", encoding="utf-8")
        (root / "src" / "data" / "skills" / "notify-mcp" / "SKILL.md").write_text(
            "new packaged\n", encoding="utf-8"
        )
        second = updater.install_skill(root / "src", self.home, previous_manifest=first["files"])
        self.assertEqual((dest_dir / "SKILL.md").read_text(encoding="utf-8"), "user edit\n")
        self.assertEqual(second["conflicts"], ["SKILL.md"])


class UpdateFlowTest(UpdaterTestBase):
    def _install_old(self, sha="oldsha", version="0.1.0"):
        root = make_repo_source(self.base / "old", version=version, skill_text="old skill\n")
        updater.install_tree(root / "src", self.data / "versions", sha)
        updater.switch_current(self.data, sha, state_dir=self.state)
        return root

    def _write_config(self, **update_settings):
        (self.config / "config").mkdir(parents=True, exist_ok=True)
        lines = ["[update]"]
        for key, value in (update_settings or {}).items():
            rendered = "true" if value is True else "false" if value is False else str(value)
            lines.append(f"{key} = {rendered}")
        (self.config / "config" / "config.ini").write_text(
            "\n".join(lines) + "\n", encoding="utf-8"
        )

    def _update(self, **kwargs):
        return updater.update(
            data_dir=self.data,
            config_root=self.config,
            state_dir=self.state,
            **kwargs,
        )

    def test_update_current_reports_current_and_journals(self):
        self._install_old()
        with mock.patch.object(updater, "github_head_sha", return_value="oldsha") as head, \
                mock.patch.object(updater, "download_archive") as download:
            result = self._update()
        self.assertEqual(result["status"], "current")
        self.assertEqual(result["installed"], "oldsha")
        self.assertEqual(result["remote"], "oldsha")
        head.assert_called_once()
        download.assert_not_called()
        self.assertEqual((self.data / "current").read_text(encoding="utf-8").strip(), "oldsha")
        events = journal.read_events(self.state)
        self.assertEqual(events[-1]["type"], "update")
        self.assertEqual(events[-1]["status"], "current")

    def test_update_installs_new_sha_switches_prunes_and_copies_skill(self):
        self._install_old()
        stale = self.data / "versions" / "stale"
        stale.mkdir(parents=True)
        archive_root = make_archive_tree(self.base / "new", version="0.2.0")
        with mock.patch.object(updater, "github_head_sha", return_value="newsha"), \
                mock.patch.object(
                    updater, "download_archive", return_value=archive_root
                ) as download:
            result = self._update()
        self.assertEqual(result["status"], "updated")
        self.assertEqual(result["installed"], "newsha")
        self.assertEqual(result["previous"], "oldsha")
        self.assertEqual(result["version"], "0.2.0")
        download.assert_called_once_with("newsha", "https://github.com/BeliedFought/notify-mcp.git", mock.ANY)
        self.assertEqual((self.data / "current").read_text(encoding="utf-8").strip(), "newsha")
        meta = updater.read_install_metadata(self.state)
        self.assertEqual(meta["source_commit"], "newsha")
        self.assertEqual(meta["previous_sha"], "oldsha")
        self.assertEqual(meta["version"], "0.2.0")
        self.assertTrue((self.data / "versions" / "newsha" / "src").is_dir())
        self.assertTrue((self.data / "versions" / "oldsha" / "src").is_dir())
        self.assertFalse(stale.exists())
        skill = self.home / ".agents" / "skills" / "notify-mcp" / "SKILL.md"
        self.assertEqual(skill.read_text(encoding="utf-8"), "updated skill\n")
        events = journal.read_events(self.state)
        self.assertEqual(events[-1]["type"], "update")
        self.assertEqual(events[-1]["status"], "updated")
        self.assertEqual(events[-1]["to"], "newsha")
        state = json.loads((self.state / "update.json").read_text(encoding="utf-8"))
        self.assertIsInstance(state["last_check"], (int, float))
        self.assertFalse((self.state / "update.lock").exists())
        self.assertEqual(list(self.state.glob("update-tmp-*")), [])

    def test_update_rolls_back_when_smoke_check_fails(self):
        self._install_old()
        archive_root = make_archive_tree(self.base / "bad", version="0.3.0")
        (archive_root / "pyproject.toml").write_text(
            '[project]\nname = "notify-mcp"\nversion = "9.9.9"\n',
            encoding="utf-8",
        )
        before_meta = updater.read_install_metadata(self.state)
        with mock.patch.object(updater, "github_head_sha", return_value="badsha"), \
                mock.patch.object(updater, "download_archive", return_value=archive_root):
            with self.assertRaises(UpdateError):
                self._update()
        self.assertEqual((self.data / "current").read_text(encoding="utf-8").strip(), "oldsha")
        self.assertEqual(updater.read_install_metadata(self.state), before_meta)
        events = journal.read_events(self.state)
        self.assertEqual(events[-1]["type"], "update_failed")
        self.assertFalse((self.state / "update.lock").exists())

    def test_update_rolls_back_after_switch_failure(self):
        self._install_old()
        archive_root = make_archive_tree(self.base / "new", version="0.2.0")
        before_meta = updater.read_install_metadata(self.state)
        with mock.patch.object(updater, "github_head_sha", return_value="newsha"), \
                mock.patch.object(updater, "download_archive", return_value=archive_root), \
                mock.patch.object(
                    updater, "install_skill", side_effect=UpdateError("skill failed")
                ):
            with self.assertRaises(UpdateError):
                self._update()
        self.assertEqual((self.data / "current").read_text(encoding="utf-8").strip(), "oldsha")
        self.assertEqual(updater.read_install_metadata(self.state), before_meta)
        events = journal.read_events(self.state)
        self.assertEqual(events[-1]["type"], "update_failed")
        self.assertIn("skill failed", events[-1]["error"])

    def test_auto_disabled_returns_disabled(self):
        self._install_old()
        self._write_config(auto=False)
        with mock.patch.object(updater, "github_head_sha") as head:
            result = self._update(auto=True)
        self.assertEqual(result, {"status": "disabled"})
        head.assert_not_called()
        self.assertFalse((self.state / "update.json").exists())

    def test_auto_cooldown_skips_and_manual_ignores_cooldown(self):
        self._install_old()
        now = 100000.0
        (self.state / "update.json").write_text(
            json.dumps({"last_check": now}), encoding="utf-8"
        )
        with mock.patch.object(updater.time, "time", return_value=now + 60), \
                mock.patch.object(updater, "github_head_sha") as head:
            result = self._update(auto=True)
        self.assertEqual(result["status"], "skipped")
        self.assertEqual(result["reason"], "cooldown")
        head.assert_not_called()

        with mock.patch.object(updater.time, "time", return_value=now + 60), \
                mock.patch.object(updater, "github_head_sha", return_value="oldsha"):
            result = self._update(auto=False)
        self.assertEqual(result["status"], "current")

        with mock.patch.object(updater.time, "time", return_value=now + 7 * 3600), \
                mock.patch.object(updater, "github_head_sha", return_value="oldsha") as head:
            result = self._update(auto=True)
        self.assertEqual(result["status"], "current")
        head.assert_called_once()

    def test_lock_contention_and_stale_lock_removal(self):
        self._install_old()
        lock = self.state / "update.lock"
        lock.write_text("held", encoding="utf-8")
        with mock.patch.object(updater, "github_head_sha") as head:
            result = self._update()
        self.assertEqual(result["status"], "skipped")
        self.assertEqual(result["reason"], "locked")
        head.assert_not_called()
        self.assertTrue(lock.exists())

        old_time = time.time() - 700
        os.utime(lock, (old_time, old_time))
        with mock.patch.object(updater, "github_head_sha", return_value="oldsha"):
            result = self._update()
        self.assertEqual(result["status"], "current")
        self.assertFalse(lock.exists())

    def test_update_failure_before_switch_journals_update_failed(self):
        self._install_old()
        with mock.patch.object(updater, "github_head_sha", side_effect=UpdateError("offline")):
            with self.assertRaises(UpdateError):
                self._update()
        self.assertEqual((self.data / "current").read_text(encoding="utf-8").strip(), "oldsha")
        events = journal.read_events(self.state)
        self.assertEqual(events[-1]["type"], "update_failed")
        self.assertIn("offline", events[-1]["error"])
        state = json.loads((self.state / "update.json").read_text(encoding="utf-8"))
        self.assertIsInstance(state["last_check"], (int, float))

    def test_auto_network_failure_records_last_check_and_cooldown_skips_retry(self):
        self._install_old()
        now = 200000.0
        with mock.patch.object(updater.time, "time", return_value=now), \
                mock.patch.object(
                    updater, "github_head_sha", side_effect=UpdateError("offline")
                ):
            with self.assertRaises(UpdateError):
                self._update(auto=True)
        state = json.loads((self.state / "update.json").read_text(encoding="utf-8"))
        self.assertEqual(state["last_check"], now)
        with mock.patch.object(updater.time, "time", return_value=now + 60), \
                mock.patch.object(updater, "github_head_sha") as head:
            result = self._update(auto=True)
        self.assertEqual(result["status"], "skipped")
        self.assertEqual(result["reason"], "cooldown")
        head.assert_not_called()

    def test_update_error_is_sanitized_and_redacts_credentials(self):
        self._install_old()
        leak = (
            "failed https://user:secretpass@example.invalid/repo "
            "token=secret-token-value"
        )
        with mock.patch.object(
            updater, "github_head_sha", side_effect=UpdateError(leak)
        ):
            with self.assertRaises(UpdateError) as ctx:
                self._update()
        message = str(ctx.exception)
        self.assertNotIn("secretpass", message)
        self.assertNotIn("secret-token-value", message)
        self.assertIn("***", message)
        events = journal.read_events(self.state)
        self.assertEqual(events[-1]["type"], "update_failed")
        self.assertNotIn("secretpass", events[-1]["error"])
        self.assertNotIn("secret-token-value", events[-1]["error"])

    def test_lock_acquisition_errors_raise_update_error(self):
        self._install_old()
        with mock.patch.object(
            updater.os, "open", side_effect=PermissionError("denied")
        ):
            with self.assertRaises(UpdateError) as ctx:
                self._update()
        self.assertIn("cannot create update lock", str(ctx.exception))
        self.assertNotIn("denied", str(ctx.exception))

        shutil.rmtree(self.state)
        self.state.write_text("not a directory", encoding="utf-8")
        with self.assertRaises(UpdateError) as ctx:
            self._update()
        self.assertIn("cannot create state directory", str(ctx.exception))
        self.state.unlink()

    def test_release_lock_checks_ownership_token(self):
        self.state.mkdir(parents=True)
        acquired = updater._acquire_lock(self.state)
        self.assertIsNotNone(acquired)
        lock_path, token = acquired
        stored = json.loads(lock_path.read_text(encoding="utf-8"))
        self.assertEqual(stored["token"], token)
        lock_path.write_text(
            json.dumps({"pid": 99, "ts": 1, "token": "successor"}),
            encoding="utf-8",
        )
        updater._release_lock(lock_path, token)
        self.assertTrue(lock_path.exists())
        lock_path.write_text(
            json.dumps({"pid": os.getpid(), "ts": 2, "token": token}),
            encoding="utf-8",
        )
        updater._release_lock(lock_path, token)
        self.assertFalse(lock_path.exists())

    def test_check_update_reports_without_changes(self):
        self._install_old()
        with mock.patch.object(updater, "github_head_sha", return_value="newsha"):
            payload = updater.check_update(
                data_dir=self.data, config_root=self.config, state_dir=self.state
            )
        self.assertEqual(
            payload,
            {"installed": "oldsha", "remote": "newsha", "update_available": True},
        )
        self.assertFalse((self.state / "update.json").exists())
        with mock.patch.object(updater, "github_head_sha", return_value="oldsha"):
            payload = updater.check_update(
                data_dir=self.data, config_root=self.config, state_dir=self.state
            )
        self.assertFalse(payload["update_available"])


class MaybeSpawnTest(UpdaterTestBase):
    def _env(self):
        return {
            "NOTIFY_MCP_CONFIG_DIR": str(self.config),
            "NOTIFY_MCP_STATE_DIR": str(self.state),
            "NOTIFY_MCP_DATA_DIR": str(self.data),
            "HOME": str(self.home),
        }

    def test_spawns_detached_when_installed_and_due(self):
        self.data.mkdir(parents=True)
        (self.data / "current").write_text("abc123\n", encoding="utf-8")
        with mock.patch.dict(os.environ, self._env(), clear=True), \
                mock.patch.object(updater.subprocess, "Popen") as popen:
            updater.maybe_spawn_auto_update()
        popen.assert_called_once()
        command = popen.call_args.args[0]
        self.assertEqual(
            command, [sys.executable, "-m", "src", "update", "--auto"]
        )
        kwargs = popen.call_args.kwargs
        if os.name != "nt":
            self.assertTrue(kwargs.get("start_new_session"))
        self.assertIs(kwargs["stdin"], subprocess.DEVNULL)
        self.assertIs(kwargs["stdout"], subprocess.DEVNULL)
        self.assertIs(kwargs["stderr"], subprocess.DEVNULL)

    def test_no_spawn_when_disabled_cooldown_without_install_or_spawn_error(self):
        self.data.mkdir(parents=True)
        (self.data / "current").write_text("abc123\n", encoding="utf-8")
        (self.config / "config").mkdir(parents=True)
        (self.config / "config" / "config.ini").write_text(
            "[update]\nauto = false\n", encoding="utf-8"
        )
        with mock.patch.dict(os.environ, self._env(), clear=True), \
                mock.patch.object(updater.subprocess, "Popen") as popen:
            updater.maybe_spawn_auto_update()
        popen.assert_not_called()

        (self.config / "config" / "config.ini").write_text("[update]\n", encoding="utf-8")
        self.state.mkdir(parents=True)
        (self.state / "update.json").write_text(
            json.dumps({"last_check": time.time()}), encoding="utf-8"
        )
        with mock.patch.dict(os.environ, self._env(), clear=True), \
                mock.patch.object(updater.subprocess, "Popen") as popen:
            updater.maybe_spawn_auto_update()
        popen.assert_not_called()

        (self.state / "update.json").unlink()
        (self.data / "current").unlink()
        with mock.patch.dict(os.environ, self._env(), clear=True), \
                mock.patch.object(updater.subprocess, "Popen") as popen:
            updater.maybe_spawn_auto_update()
        popen.assert_not_called()

        (self.data / "current").write_text("abc123\n", encoding="utf-8")
        with mock.patch.dict(os.environ, self._env(), clear=True), \
                mock.patch.object(
                    updater.subprocess, "Popen", side_effect=OSError("denied")
                ) as popen:
            updater.maybe_spawn_auto_update()
        popen.assert_called_once()

    def test_stale_lock_does_not_block_spawn_while_fresh_lock_does(self):
        self.data.mkdir(parents=True)
        (self.data / "current").write_text("abc123\n", encoding="utf-8")
        self.state.mkdir(parents=True)
        lock = self.state / "update.lock"
        lock.write_text("stale", encoding="utf-8")
        old_time = time.time() - 700
        os.utime(lock, (old_time, old_time))
        with mock.patch.dict(os.environ, self._env(), clear=True), \
                mock.patch.object(updater.subprocess, "Popen") as popen:
            updater.maybe_spawn_auto_update()
        popen.assert_called_once()

        lock.write_text("fresh", encoding="utf-8")
        with mock.patch.dict(os.environ, self._env(), clear=True), \
                mock.patch.object(updater.subprocess, "Popen") as popen:
            updater.maybe_spawn_auto_update()
        popen.assert_not_called()

    def test_windows_spawn_uses_creation_flags(self):
        self.data.mkdir(parents=True)
        (self.data / "current").write_text("abc123\n", encoding="utf-8")
        with mock.patch.dict(os.environ, self._env(), clear=True), \
                mock.patch.object(updater, "_is_windows", return_value=True), \
                mock.patch.object(updater.subprocess, "Popen") as popen:
            updater.maybe_spawn_auto_update()
        kwargs = popen.call_args.kwargs
        self.assertIn("creationflags", kwargs)
        self.assertNotIn("start_new_session", kwargs)


class CliUpdateTest(UpdaterTestBase):
    def _run(self, argv, fake_updater):
        stdout = io.StringIO()
        with mock.patch.object(cli, "_load_updater", return_value=fake_updater):
            with mock.patch("sys.stdout", stdout):
                rc = cli.main(argv)
        return rc, json.loads(stdout.getvalue())

    def test_cli_update_status_exit_codes(self):
        for status in ("current", "updated", "skipped", "disabled"):
            with self.subTest(status=status):
                fake = mock.Mock()
                fake.update.return_value = {"status": status}
                rc, payload = self._run(["update"], fake)
                self.assertEqual(rc, 0)
                self.assertEqual(payload["status"], status)
                fake.update.assert_called_once_with(auto=False)
        fake = mock.Mock()
        fake.update.return_value = {"status": "failed"}
        rc, _ = self._run(["update"], fake)
        self.assertEqual(rc, 1)
        fake = mock.Mock()
        fake.update.side_effect = UpdateError("network down")
        rc, payload = self._run(["update", "--auto"], fake)
        self.assertEqual(rc, 1)
        self.assertFalse(payload["ok"])
        self.assertIn("network down", payload["error"])

    def test_cli_update_check_returns_status_and_handles_error(self):
        fake = mock.Mock()
        fake.check_update.return_value = {
            "installed": "a",
            "remote": "b",
            "update_available": True,
        }
        rc, payload = self._run(["update", "--check"], fake)
        self.assertEqual(rc, 0)
        self.assertTrue(payload["update_available"])
        fake.check_update.side_effect = UpdateError("timeout")
        rc, payload = self._run(["update", "--check"], fake)
        self.assertEqual(rc, 1)
        self.assertIn("timeout", payload["error"])

    def test_cli_version_flag(self):
        stdout = io.StringIO()
        with self.assertRaises(SystemExit) as ctx:
            with mock.patch("sys.stdout", stdout):
                cli.main(["--version"])
        self.assertEqual(ctx.exception.code, 0)
        self.assertIn("notify-mcp 0.1.0", stdout.getvalue())


if __name__ == "__main__":
    unittest.main()
