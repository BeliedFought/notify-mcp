"""Unit tests for set_pip_conf.sh: the mirror is written under the user HOME only."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "set_pip_conf.sh"
BASH_REQUIRED = unittest.skipUnless(shutil.which("bash"), "bash required for the pip.conf script")


def run(home: Path, *args: str) -> subprocess.CompletedProcess:
    import os

    env = dict(os.environ, HOME=str(home))
    return subprocess.run(
        ["bash", str(SCRIPT), *args], capture_output=True, text=True, encoding="utf-8", env=env,
        check=False,
    )


@BASH_REQUIRED
class SetPipConfTests(unittest.TestCase):
    """One argument writes pip.conf under $HOME; any other argument count is a usage error."""

    def test_mirror_is_written_under_the_home_of_the_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            home.mkdir()
            result = run(home, "https://mirror.example.com/pypi/simple/")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            conf = home / ".config" / "pip" / "pip.conf"
            self.assertEqual(
                conf.read_text(encoding="utf-8"),
                "[global]\nindex-url = https://mirror.example.com/pypi/simple/\n",
            )
            self.assertIn(
                f"PyPI mirror: https://mirror.example.com/pypi/simple/ -> {conf}", result.stdout
            )

    def test_second_run_overwrites_the_previous_mirror(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            run(home, "https://first.example.com/simple/")
            run(home, "https://second.example.com/simple/")
            self.assertIn(
                "index-url = https://second.example.com/simple/",
                (home / ".config" / "pip" / "pip.conf").read_text(encoding="utf-8"),
            )
            self.assertNotIn(
                "first.example.com",
                (home / ".config" / "pip" / "pip.conf").read_text(encoding="utf-8"),
            )

    def test_wrong_argument_count_is_a_usage_error_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            for argv in ((), ("https://a.example.com", "https://b.example.com")):
                with self.subTest(argv=argv):
                    result = run(home, *argv)
                    self.assertEqual(result.returncode, 2)
                    self.assertIn("usage: set_pip_conf.sh <mirror_url>", result.stderr)
            self.assertFalse((home / ".config").exists())


if __name__ == "__main__":
    unittest.main()
