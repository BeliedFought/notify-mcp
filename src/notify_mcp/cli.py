"""Command line interface for notify-mcp."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import __version__, config, paths


def _version_line() -> str:
    return f"notify-mcp {__version__} (dev)"


def init_layout() -> dict[str, Any]:
    """Create config, state and address-book directories idempotently."""
    root = paths.config_dir()
    state = paths.state_dir()
    paths.ensure_dir(root)
    paths.ensure_dir(state)
    for name in ("directory", "templates", "secrets"):
        paths.ensure_dir(root / name)
    for kind in ("recipients", "targets", "lists"):
        paths.ensure_dir(root / "directory" / kind)
    config_file = root / "config.json"
    created = False
    if not config_file.exists():
        text = json.dumps(config.default_config(), indent=2, ensure_ascii=False) + "\n"
        try:
            with open(config_file, "x", encoding="utf-8") as handle:
                handle.write(text)
            created = True
        except FileExistsError:
            created = False
    return {
        "config_dir": str(root),
        "state_dir": str(state),
        "config_file": str(config_file),
        "created_config": created,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="notify-mcp")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init", help="create config, state and address-book layout")
    sub.add_parser("version", help="print version")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "init":
        summary = init_layout()
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        return 0
    if args.command == "version":
        print(_version_line())
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
