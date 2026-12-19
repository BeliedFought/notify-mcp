import json
import os
import stat
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from notify_mcp import journal
from notify_mcp.journal import append_event, read_events


class JournalTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "state"

    def tearDown(self):
        self._tmp.cleanup()


class ReadEventsTest(JournalTestBase):
    def test_missing_state_returns_empty_list(self):
        self.assertEqual(read_events(self.root), [])
        self.assertFalse(self.root.exists())

    def test_blank_lines_are_ignored(self):
        self.root.mkdir(parents=True)
        events = self.root / "events.jsonl"
        events.write_text("\n  \n{\"type\": \"one\"}\n\n", encoding="utf-8")
        self.assertEqual(read_events(self.root), [{"type": "one"}])

    def test_malformed_json_names_line(self):
        self.root.mkdir(parents=True)
        events = self.root / "events.jsonl"
        events.write_text(
            "{\"type\": \"one\"}\nnot-json\n", encoding="utf-8"
        )
        with self.assertRaises(ValueError) as ctx:
            read_events(self.root)
        self.assertIn("line 2", str(ctx.exception))

    def test_non_object_line_rejected(self):
        self.root.mkdir(parents=True)
        (self.root / "events.jsonl").write_text("[1, 2]\n", encoding="utf-8")
        with self.assertRaises(ValueError) as ctx:
            read_events(self.root)
        self.assertIn("line 1", str(ctx.exception))

    def test_invalid_utf8_rejected(self):
        self.root.mkdir(parents=True)
        (self.root / "events.jsonl").write_bytes(b"\xff\xfe")
        with self.assertRaises(ValueError):
            read_events(self.root)


class AppendEventTest(JournalTestBase):
    def test_creates_private_dir_and_file_and_appends_jsonl(self):
        append_event(self.root, {"type": "first", "value": 1})
        append_event(self.root, {"type": "second", "text": "привет"})
        events_path = self.root / "events.jsonl"
        lines = events_path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 2)
        for line in lines:
            parsed = json.loads(line)
            self.assertIn("ts", parsed)
        parsed = read_events(self.root)
        self.assertEqual([item["type"] for item in parsed], ["first", "second"])
        self.assertEqual(parsed[0]["value"], 1)
        self.assertEqual(parsed[1]["text"], "привет")
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(self.root.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(events_path.stat().st_mode), 0o600)

    def test_timestamp_is_utc_and_overrides_caller(self):
        before = datetime.now(timezone.utc)
        append_event(self.root, {"type": "x", "ts": "not-a-time"})
        after = datetime.now(timezone.utc)
        event = read_events(self.root)[0]
        self.assertNotEqual(event["ts"], "not-a-time")
        self.assertTrue(event["ts"].endswith("Z"))
        parsed = datetime.fromisoformat(event["ts"].replace("Z", "+00:00"))
        self.assertGreaterEqual(parsed, before)
        self.assertLessEqual(parsed, after)

    def test_event_dict_not_mutated(self):
        original = {"type": "x", "nested": {"a": 1}}
        append_event(self.root, original)
        self.assertEqual(original, {"type": "x", "nested": {"a": 1}})

    def test_non_mapping_event_rejected(self):
        with self.assertRaises(TypeError):
            append_event(self.root, ["not", "a", "dict"])
        self.assertFalse((self.root / "events.jsonl").exists())

    def test_existing_file_with_broad_mode_is_tightened(self):
        self.root.mkdir(parents=True)
        events_path = self.root / "events.jsonl"
        events_path.write_text("", encoding="utf-8")
        if os.name != "nt":
            os.chmod(events_path, 0o644)
            append_event(self.root, {"type": "x"})
            self.assertEqual(stat.S_IMODE(events_path.stat().st_mode), 0o600)
        else:
            append_event(self.root, {"type": "x"})
        self.assertEqual(len(read_events(self.root)), 1)


if __name__ == "__main__":
    unittest.main()
