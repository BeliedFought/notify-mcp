import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from src import config, secret_store, setup_wizard


def _root(tmp: str) -> Path:
    return Path(tmp)


def _mail_config() -> dict:
    cfg = config.default_config()
    cfg["channels"]["mail-01"] = config.default_channel_config("mail", "mail-01")
    cfg["channels"]["mail-01"]["username"] = "owner@yandex.ru"
    cfg["channels"]["mail-01"]["from"] = "owner@yandex.ru"
    return cfg


class NumberedConfigTests(unittest.TestCase):
    def test_numbered_channels_load_and_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "config.ini").write_text(
                "[counters]\nmail = 2\ntelegram = 1\n\n"
                "[channels.mail-01]\nusername = one@yandex.ru\n"
                "from = one@yandex.ru\n\n"
                "[channels.mail-02]\nusername = two@yandex.ru\n"
                "from = two@yandex.ru\n\n"
                "[channels.telegram-01]\n",
                encoding="utf-8",
            )
            cfg = config.load_config(root)
            self.assertEqual(cfg["counters"], {
                "mail": 2, "telegram": 1, "bitrix24": 0, "firefox": 0,
            })
            self.assertEqual(cfg["channels"]["mail-01"]["host"], "smtp.yandex.ru")
            self.assertEqual(
                cfg["channels"]["mail-01"]["password_file"],
                "secrets/mail-01-password",
            )
            self.assertEqual(
                cfg["channels"]["telegram-01"]["token_file"],
                "secrets/telegram-01-token",
            )
            self.assertEqual(config.channel_type("mail-02"), "mail")
            self.assertIsNone(config.channel_type("mail"))
            self.assertIsNone(config.channel_type("mail-1"))
            self.assertIsNone(config.channel_type("mail-100"))

    def test_legacy_unnumbered_sections_are_rejected(self):
        for section in ("mail", "telegram", "bitrix24", "firefox"):
            with self.subTest(section=section):
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    (root / "config").mkdir()
                    (root / "config" / "config.ini").write_text(
                        f"[channels.{section}]\nenabled = true\n",
                        encoding="utf-8",
                    )
                    with self.assertRaises(config.ConfigError) as ctx:
                        config.load_config(root)
                    self.assertIn("invalid channel id", str(ctx.exception))

    def test_counter_limits_and_config_roundtrip(self):
        cfg = _mail_config()
        cfg["counters"]["mail"] = 99
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config.write_config(root, cfg)
            loaded = config.load_config(root)
            self.assertEqual(loaded["channels"], cfg["channels"])
            self.assertEqual(loaded["counters"], cfg["counters"])
            with self.assertRaises(setup_wizard.SetupError):
                setup_wizard.next_channel_id(loaded, "mail")
            self.assertEqual(setup_wizard.next_channel_id(loaded, "telegram"), "telegram-01")

    def test_counters_above_99_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config" / "config.ini").write_text(
                "[counters]\nmail = 100\n", encoding="utf-8"
            )
            with self.assertRaises(config.ConfigError):
                config.load_config(root)


class SecretStoreTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = _root(self._tmp.name)
        config.write_config(self.root, _mail_config())

    def test_empty_secret_file_then_status_filled(self):
        result = secret_store.set_secret(self.root, "mail-01", empty=True)
        self.assertTrue(result["ok"])
        self.assertEqual(result["state"], "empty")
        path = self.root / "secrets" / "mail-01-password"
        self.assertTrue(path.is_file())
        self.assertEqual(path.read_text(encoding="utf-8"), "")
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        status = secret_store.status(self.root, "mail-01")["secret"]
        self.assertEqual(status["state"], "empty")
        self.assertFalse(status["configured"])
        path.write_text("app-password\n", encoding="utf-8")
        status = secret_store.status(self.root, "mail-01")["secret"]
        self.assertEqual(status["state"], "filled")
        self.assertTrue(status["configured"])

    def test_stdin_value_and_replace_confirmation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config.write_config(root, _mail_config())
            result = secret_store.set_secret(
                root, "mail-01", stream=__import__("io").StringIO("first-secret\n")
            )
            self.assertEqual(result["state"], "filled")
            target = root / "secrets" / "mail-01-password"
            self.assertEqual(target.read_text(encoding="utf-8"), "first-secret\n")
            cancelled = secret_store.set_secret(
                root, "mail-01", stream=__import__("io").StringIO("second\n"),
                confirm_reader=lambda prompt: "n",
            )
            self.assertTrue(cancelled.get("cancelled"))
            self.assertEqual(target.read_text(encoding="utf-8"), "first-secret\n")
            replaced = secret_store.set_secret(
                root, "mail-01", stream=__import__("io").StringIO("second-secret\n"),
                confirm_reader=lambda prompt: "y",
            )
            self.assertEqual(replaced["state"], "filled")
            self.assertEqual(target.read_text(encoding="utf-8"), "second-secret\n")

    def test_hidden_double_entry_mismatch_and_empty_confirmation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config.write_config(root, _mail_config())
            class TtyStream:
                def isatty(self):
                    return True
                def readline(self):
                    return ""

            old_hidden = secret_store._hidden_prompt
            try:
                answers = iter(["one", "two", "one", "two"])
                secret_store._hidden_prompt = lambda prompt: next(answers)
                with self.assertRaises(secret_store.SecretStoreError):
                    secret_store.set_secret(root, "mail-01", stream=TtyStream())

                secret_store._hidden_prompt = lambda prompt: ""
                old_confirm = secret_store._line_prompt
                secret_store._line_prompt = lambda prompt: "y"
                try:
                    result = secret_store.set_secret(root, "mail-01", stream=TtyStream())
                finally:
                    secret_store._line_prompt = old_confirm
                self.assertEqual(result["state"], "empty")
            finally:
                secret_store._hidden_prompt = old_hidden

    def test_stdin_empty_rejected_without_empty_flag(self):
        import io
        with self.assertRaises(secret_store.SecretStoreError):
            secret_store.set_secret(
                self.root, "mail-01", stream=io.StringIO("\n")
            )

    def test_clear_requires_confirmation(self):
        secret_store.set_secret(self.root, "mail-01", empty=True)
        target = self.root / "secrets" / "mail-01-password"
        cancelled = secret_store.clear_secret(
            self.root, "mail-01", confirm_reader=lambda prompt: "n"
        )
        self.assertTrue(cancelled.get("cancelled"))
        self.assertTrue(target.exists())
        result = secret_store.clear_secret(self.root, "mail-01", yes=True)
        self.assertTrue(result["ok"])
        self.assertFalse(target.exists())

    def test_secret_path_outside_secrets_is_rejected(self):
        cfg = _mail_config()
        cfg["channels"]["mail-01"]["password_file"] = "../outside"
        config.write_config(self.root, cfg)
        with self.assertRaises(secret_store.SecretStoreError):
            secret_store.set_secret(self.root, "mail-01", empty=True)


class SetupWizardTests(unittest.TestCase):
    def test_setup_creates_numbered_channels_empty_secrets_and_recipient(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            answers = iter([
                "mail", "one@yandex.ru", "", "m",
                "mail", "two@yandex.ru", "two@yandex.ru", "s",
                "telegram", "m",
                "done",
                "y", "owner", "Owner", "owner@yandex.ru", "", "12345",
            ])
            output = __import__("io").StringIO()

            def reader(prompt):
                try:
                    return next(answers)
                except StopIteration:
                    raise EOFError

            result = setup_wizard.run_setup(
                root, reader=reader, out=output, reset_config=True
            )
            self.assertTrue(result["ok"], result)
            self.assertEqual(
                result["channels"],
                ["mail-01", "mail-02", "telegram-01"],
            )
            cfg = config.load_config(root)
            self.assertEqual(cfg["counters"]["mail"], 2)
            self.assertEqual(cfg["counters"]["telegram"], 1)
            self.assertEqual(
                cfg["channels"]["mail-01"]["password_file"],
                "secrets/mail-01-password",
            )
            self.assertTrue((root / "secrets" / "mail-01-password").is_file())
            self.assertTrue((root / "secrets" / "telegram-01-token").is_file())
            self.assertFalse((root / "secrets" / "mail-02-password").exists())
            recipient = json.loads(
                (root / "directory" / "recipients" / "owner.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(recipient["addresses"], [
                {"channel": "mail-01", "address": "owner@yandex.ru"},
                {"channel": "telegram-01", "chat_id": "12345"},
            ])

    def test_rerun_uses_next_counter(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = _mail_config()
            cfg["counters"]["mail"] = 1
            config.write_config(root, cfg)
            self.assertEqual(setup_wizard.next_channel_id(cfg, "mail"), "mail-02")
            self.assertEqual(cfg["counters"]["mail"], 2)


if __name__ == "__main__":
    unittest.main()
