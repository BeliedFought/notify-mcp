import hashlib
import mimetypes
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from notify_mcp import attachments as attachments_module
from notify_mcp.attachments import (
    Attachment,
    AttachmentError,
    check_limits,
    resolve_attachments,
)


class AttachmentTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write_file(self, relative: str, data: bytes = b"hello") -> Path:
        target = self.root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return target


class ResolveAttachmentsTest(AttachmentTestBase):
    def test_resolves_single_file_metadata(self):
        data = b"hello world\n"
        path = self.write_file("report.txt", data)
        result = resolve_attachments([str(path)])
        self.assertEqual(len(result), 1)
        attachment = result[0]
        self.assertIsInstance(attachment, Attachment)
        self.assertEqual(attachment.path, str(path.resolve()))
        self.assertEqual(attachment.name, "report.txt")
        self.assertEqual(attachment.size, len(data))
        self.assertEqual(attachment.sha256, hashlib.sha256(data).hexdigest())
        self.assertEqual(attachment.content_type, "text/plain")

    def test_empty_list_returns_empty_list(self):
        self.assertEqual(resolve_attachments([]), [])
        self.assertEqual(resolve_attachments([], [str(self.root)]), [])

    def test_multiple_files_preserve_order(self):
        first = self.write_file("first.txt", b"one")
        second = self.write_file("second.bin", b"two")
        result = resolve_attachments([str(second), str(first)])
        self.assertEqual([item.name for item in result], ["second.bin", "first.txt"])
        self.assertEqual([item.size for item in result], [3, 3])

    def test_large_file_hash_matches(self):
        data = b"chunk-data-" * 200_000
        path = self.write_file("large.bin", data)
        attachment = resolve_attachments([str(path)])[0]
        self.assertEqual(attachment.size, len(data))
        self.assertEqual(attachment.sha256, hashlib.sha256(data).hexdigest())

    def test_empty_path_element_rejected(self):
        for bad in ("", "   "):
            with self.subTest(bad=bad):
                with self.assertRaises(AttachmentError) as ctx:
                    resolve_attachments([bad])
                self.assertIn("empty", str(ctx.exception))

    def test_non_string_path_element_rejected(self):
        with self.assertRaises(AttachmentError):
            resolve_attachments([123])

    def test_relative_path_rejected(self):
        self.write_file("local.txt", b"x")
        with self.assertRaises(AttachmentError) as ctx:
            resolve_attachments(["local.txt"])
        self.assertIn("local.txt", str(ctx.exception))
        self.assertIn("absolute", str(ctx.exception))

    def test_missing_file_rejected(self):
        missing = self.root / "missing.txt"
        with self.assertRaises(AttachmentError) as ctx:
            resolve_attachments([str(missing)])
        self.assertIn(str(missing), str(ctx.exception))

    def test_directory_rejected(self):
        directory = self.root / "folder"
        directory.mkdir()
        with self.assertRaises(AttachmentError) as ctx:
            resolve_attachments([str(directory)])
        message = str(ctx.exception)
        self.assertIn(str(directory), message)
        self.assertIn("directory", message)

    def test_fifo_rejected_as_non_regular(self):
        if not hasattr(os, "mkfifo"):
            self.skipTest("mkfifo unavailable")
        fifo = self.root / "pipe.txt"
        os.mkfifo(fifo)
        with self.assertRaises(AttachmentError) as ctx:
            resolve_attachments([str(fifo)])
        message = str(ctx.exception)
        self.assertIn(str(fifo), message)
        self.assertIn("regular", message)

    def test_broken_symlink_rejected(self):
        link = self.root / "broken.txt"
        try:
            os.symlink(self.root / "none.txt", link)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        with self.assertRaises(AttachmentError) as ctx:
            resolve_attachments([str(link)])
        self.assertIn(str(link), str(ctx.exception))

    def test_symlink_to_file_resolves_real_path(self):
        target = self.write_file("target.dat", b"payload")
        link = self.root / "alias.txt"
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        attachment = resolve_attachments([str(link)])[0]
        self.assertEqual(attachment.path, str(target.resolve()))
        self.assertEqual(attachment.name, "target.dat")
        self.assertEqual(attachment.size, len(b"payload"))
        self.assertEqual(attachment.sha256, hashlib.sha256(b"payload").hexdigest())

    def test_allowed_roots_accepts_file_inside_root(self):
        root = self.root / "allowed"
        root.mkdir()
        path = self.write_file("allowed/doc.txt", b"ok")
        result = resolve_attachments([str(path)], [str(root)])
        self.assertEqual([item.path for item in result], [str(path.resolve())])

    def test_empty_allowed_roots_means_unrestricted(self):
        path = self.write_file("doc.txt", b"ok")
        self.assertEqual(len(resolve_attachments([str(path)], [])), 1)

    def test_symlink_escaping_allowed_root_rejected(self):
        allowed = self.root / "allowed"
        allowed.mkdir()
        outside = self.write_file("outside/secret.txt", b"secret")
        link = allowed / "link.txt"
        try:
            os.symlink(outside, link)
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        with self.assertRaises(AttachmentError) as ctx:
            resolve_attachments([str(link)], [str(allowed)])
        message = str(ctx.exception)
        self.assertIn(str(link), message)
        self.assertIn("allowed", message)

    def test_sibling_prefix_not_treated_as_allowed_root(self):
        allowed = self.root / "root"
        allowed.mkdir()
        sibling = self.write_file("root2/doc.txt", b"no")
        with self.assertRaises(AttachmentError):
            resolve_attachments([str(sibling)], [str(allowed)])

    def test_duplicate_basenames_rejected(self):
        first = self.write_file("a/same.txt", b"one")
        second = self.write_file("b/same.txt", b"two")
        with self.assertRaises(AttachmentError) as ctx:
            resolve_attachments([str(first), str(second)])
        message = str(ctx.exception)
        self.assertIn("same.txt", message)
        self.assertIn("duplicate", message)

    def test_same_path_twice_rejected_as_duplicate_basename(self):
        path = self.write_file("once.txt", b"one")
        with self.assertRaises(AttachmentError) as ctx:
            resolve_attachments([str(path), str(path)])
        self.assertIn("once.txt", str(ctx.exception))

    def test_mime_type_uses_guess_type_and_fallback(self):
        known = self.write_file("image.png", b"png")
        fallback = self.write_file("data.unknown-ext-xyz", b"raw")
        result = resolve_attachments([str(known), str(fallback)])
        expected = mimetypes.guess_type("image.png")[0] or "application/octet-stream"
        self.assertEqual(result[0].content_type, expected)
        self.assertEqual(result[1].content_type, "application/octet-stream")

    def test_multiple_errors_are_aggregated(self):
        missing = self.root / "missing.txt"
        with self.assertRaises(AttachmentError) as ctx:
            resolve_attachments(["relative.txt", str(missing)])
        message = str(ctx.exception)
        self.assertIn("relative.txt", message)
        self.assertIn(str(missing), message)

    def test_invalid_allowed_root_rejected(self):
        path = self.write_file("doc.txt", b"ok")
        with self.assertRaises(AttachmentError):
            resolve_attachments([str(path)], ["relative-root"])

    def test_paths_must_be_list(self):
        with self.assertRaises(AttachmentError):
            resolve_attachments("not-a-list")

    def test_single_descriptor_open_and_fstat_used_for_type_and_size(self):
        path = self.write_file("single.txt", b"same descriptor")
        real_open = os.open
        calls = []

        def spy_open(target, flags, *args, **kwargs):
            calls.append((target, flags))
            return real_open(target, flags, *args, **kwargs)

        with mock.patch.object(attachments_module.os, "open", side_effect=spy_open) as patched_open:
            with mock.patch.object(
                attachments_module.os,
                "stat",
                side_effect=AssertionError("os.stat must not be used"),
            ):
                result = resolve_attachments([str(path)])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], str(path.resolve()))
        nofollow = getattr(os, "O_NOFOLLOW", 0)
        if nofollow:
            self.assertTrue(calls[0][1] & nofollow)
        self.assertEqual(patched_open.call_count, 1)
        self.assertEqual(result[0].size, len(b"same descriptor"))
        self.assertEqual(result[0].sha256, hashlib.sha256(b"same descriptor").hexdigest())

    def test_fstat_result_must_be_regular_file(self):
        path = self.write_file("looks-regular.txt", b"data")
        fake_info = mock.Mock(st_mode=stat.S_IFDIR | 0o755, st_size=4)
        with mock.patch.object(attachments_module.os, "fstat", return_value=fake_info):
            with self.assertRaises(AttachmentError) as ctx:
                resolve_attachments([str(path)])
        self.assertIn("directory", str(ctx.exception))
        self.assertIn(str(path), str(ctx.exception))

    def test_open_permission_error_on_directory_classified_as_directory(self):
        directory = self.root / "folder"
        directory.mkdir()
        with mock.patch.object(
            attachments_module.os,
            "open",
            side_effect=PermissionError("access denied"),
        ):
            with self.assertRaises(AttachmentError) as ctx:
                resolve_attachments([str(directory)])
        message = str(ctx.exception)
        self.assertIn(str(directory), message)
        self.assertIn("directory", message)


class CheckLimitsTest(unittest.TestCase):
    def make(self, name: str, size: int) -> Attachment:
        return Attachment(
            path=f"/tmp/{name}",
            name=name,
            size=size,
            sha256="0" * 64,
            content_type="application/octet-stream",
        )

    def test_within_limits_returns_no_errors(self):
        items = [self.make("a.txt", 5), self.make("b.txt", 5)]
        self.assertEqual(check_limits(items, 5, 10), [])

    def test_empty_list_returns_no_errors(self):
        self.assertEqual(check_limits([], 10, 10), [])

    def test_file_limit_error(self):
        items = [self.make("big.bin", 11)]
        errors = check_limits(items, 10, 100)
        self.assertEqual(len(errors), 1)
        self.assertIn("big.bin", errors[0])
        self.assertIn("11", errors[0])
        self.assertIn("10", errors[0])

    def test_multiple_file_limit_errors(self):
        items = [self.make("one.bin", 11), self.make("ok.bin", 5), self.make("two.bin", 12)]
        errors = check_limits(items, 10, 100)
        self.assertEqual(len(errors), 2)
        self.assertIn("one.bin", errors[0])
        self.assertIn("two.bin", errors[1])

    def test_total_limit_error(self):
        items = [self.make("a.bin", 6), self.make("b.bin", 6)]
        errors = check_limits(items, 10, 10)
        self.assertEqual(len(errors), 1)
        self.assertIn("12", errors[0])
        self.assertIn("10", errors[0])
        self.assertIn("total", errors[0].lower())

    def test_file_and_total_errors_both_returned(self):
        items = [self.make("a.bin", 11), self.make("b.bin", 5)]
        errors = check_limits(items, 10, 10)
        self.assertEqual(len(errors), 2)
        self.assertIn("a.bin", errors[0])
        self.assertIn("total", errors[1].lower())


if __name__ == "__main__":
    unittest.main()
