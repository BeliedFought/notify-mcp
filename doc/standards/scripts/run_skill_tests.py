#!/usr/bin/env python3
"""Run the unittest suites of the skill packages and of the standards scripts.

Each test directory runs in its own interpreter: every skill ships its own
copy of the agent helper, and one process would cache the first copy it
imported. Directories are discovered under `doc/skills/<name>/tests`,
`data/skills/<name>/tests` and `doc/standards/scripts`. Output is the `agent`
format (cli_output_standards.md, 01.04). Exit codes: 0 - every suite passed,
1 - a suite failed or no test was executed (all skipped or none found), 2 - usage.

Usage:
    run_skill_tests.py [repo-root]
"""

import argparse
import re
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True

STATUS_OK = 0
STATUS_FAIL = 1
STATUS_USAGE = 2

TEST_BASES = ("doc/skills", "data/skills")
SCRIPTS_DIR = "doc/standards/scripts"
PATTERN = "test_*.py"
RAN_RE = re.compile(r"^Ran (\d+) tests? in", re.MULTILINE)
SKIPPED_RE = re.compile(r"skipped=(\d+)")
NO_TESTS = "NO TESTS RAN"


def say(key: str, value: object) -> None:
    print(f"{key}: {value}", flush=True)


def has_tests(directory: Path) -> bool:
    return directory.is_dir() and any(directory.glob(PATTERN))


def test_directories(root: Path) -> list[Path]:
    """Test directories of the repository in a stable order."""
    directories: list[Path] = []
    for base in TEST_BASES:
        base_dir = root / base
        if base_dir.is_dir():
            directories.extend(
                tests for tests in sorted(base_dir.glob("*/tests")) if has_tests(tests)
            )
    scripts = root / SCRIPTS_DIR
    if has_tests(scripts):
        directories.append(scripts)
    return directories


def run_directory(directory: Path) -> tuple[int, int, bool, str]:
    """Run one test directory in a subprocess; return (ran, skipped, failed, output)."""
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "unittest",
            "discover",
            "-s",
            str(directory),
            "-t",
            str(directory),
            "-p",
            PATTERN,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    output = result.stdout + result.stderr
    ran_match = RAN_RE.search(output)
    skipped_match = SKIPPED_RE.search(output)
    ran = int(ran_match.group(1)) if ran_match else 0
    skipped = int(skipped_match.group(1)) if skipped_match else 0
    failed = result.returncode != 0 or NO_TESTS in output
    return ran, skipped, failed, output


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the skill package and standards script tests")
    parser.add_argument("repo_root", nargs="?", help="repository root (default: the package root)")
    args = parser.parse_args(argv)

    root = Path(args.repo_root).resolve() if args.repo_root else Path(__file__).resolve().parents[3]
    if not root.is_dir():
        say("Error", f"repository root not found: {root}")
        return STATUS_FAIL
    say("Root", root)

    directories = test_directories(root)
    if not directories:
        say("Test directories", "none found")
        return STATUS_FAIL

    total = skipped_total = 0
    failed_directories: list[str] = []
    for directory in directories:
        label = directory.relative_to(root).as_posix()
        ran, skipped, failed, output = run_directory(directory)
        total += ran
        skipped_total += skipped
        say("Directory", f"{label}: {ran} tests, {skipped} skipped, {'failed' if failed else 'ok'}")
        if failed:
            failed_directories.append(label)
            for line in [item for item in output.splitlines() if item.strip()][-4:]:
                say("Output", line)
    executed = total - skipped_total
    say(
        "Skill tests",
        f"{len(directories)} directories, {total} tests, {skipped_total} skipped, "
        f"{len(failed_directories)} failed",
    )
    if executed == 0:
        say("Error", "no test was executed")
        return STATUS_FAIL
    return STATUS_FAIL if failed_directories else STATUS_OK


if __name__ == "__main__":
    sys.exit(main())
