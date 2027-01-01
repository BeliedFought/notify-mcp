"""Command line interface for notify-mcp."""

from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
from typing import Any

from . import __version__, config, directory, mcp_server, paths, secret_store, service, setup_wizard
from .service import ServiceError


def _version_line() -> str:
    label = "dev"
    try:
        metadata = json.loads(
            (paths.state_dir() / "state.json").read_text(encoding="utf-8")
        )
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        metadata = None
    if isinstance(metadata, dict):
        sha = metadata.get("source_commit") or metadata.get("sha")
        if isinstance(sha, str) and sha.strip():
            label = f"sha {sha.strip()}"
    return f"notify-mcp {__version__} ({label})"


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
    config_dir = root / "config"
    paths.ensure_dir(config_dir)
    config_file = config_dir / "config.ini"
    example_file = config_dir / "config.ini.example"
    example_text = config.default_config_ini_text()
    if not example_file.exists():
        paths.ensure_private_file(example_file, example_text)
    created = False
    if not config_file.exists():
        try:
            with open(config_file, "x", encoding="utf-8", newline="") as handle:
                handle.write(example_text)
            if os.name != "nt":
                os.chmod(config_file, 0o600)
            created = True
        except FileExistsError:
            created = False
    return {
        "config_dir": str(root),
        "state_dir": str(state),
        "config_file": str(config_file),
        "config_example": str(example_file),
        "created_config": created,
    }


def _write_stdout(text: str) -> None:
    stream = sys.stdout
    buffer = getattr(stream, "buffer", None)
    if buffer is not None:
        flush = getattr(stream, "flush", None)
        if callable(flush):
            flush()
        buffer.write(text.encode("utf-8"))
        buffer.flush()
        return
    stream.write(text)
    flush = getattr(stream, "flush", None)
    if callable(flush):
        flush()


def _print_json(payload: Any) -> None:
    _write_stdout(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")


def _error_payload(exc: Exception) -> dict[str, Any]:
    message = str(exc).strip() or type(exc).__name__
    return {"ok": False, "error": mcp_server.sanitize_text(message)}


def _parse_var(raw: str) -> tuple[str, str]:
    if "=" not in raw:
        raise argparse.ArgumentTypeError(f"expected KEY=VALUE, got {raw!r}")
    key, value = raw.split("=", 1)
    key = key.strip()
    if not key:
        raise argparse.ArgumentTypeError(f"expected non-empty KEY in KEY=VALUE, got {raw!r}")
    return key, value


def _variables_from_pairs(pairs: list[tuple[str, str]]) -> dict[str, str]:
    variables: dict[str, str] = {}
    for key, value in pairs:
        variables[key] = value
    return variables


def _add_content_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--text", default="")
    parser.add_argument("--subject", default="")
    parser.add_argument("--url", default="")
    parser.add_argument(
        "--format",
        choices=("plain", "markdown", "html"),
        default="",
        help="content format (mail supports plain, markdown, html)",
    )
    parser.add_argument("--template", default=None)
    parser.add_argument(
        "--var",
        dest="var_pairs",
        action="append",
        default=[],
        type=_parse_var,
        metavar="KEY=VALUE",
        help="template variable, repeatable",
    )
    parser.add_argument(
        "--attach",
        dest="attachments",
        action="append",
        default=[],
        metavar="PATH",
        help="absolute attachment path, repeatable",
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="notify-mcp")
    parser.add_argument("--version", action="version", version=_version_line())
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="create config, state and address-book layout")
    sub.add_parser("validate", help="validate config and address book")
    sub.add_parser("check", help="verify MCP stdio handshake and tools/list")
    sub.add_parser("list-channels", help="print configured channel status as JSON")
    sub.add_parser("list-directory", help="print address book summaries as JSON")

    send_parser = sub.add_parser("send", help="send a direct notification")
    send_parser.add_argument("--to", required=True)
    _add_content_arguments(send_parser)
    send_parser.add_argument(
        "--channel",
        dest="channels",
        action="append",
        default=[],
        help="restrict delivery to a channel, repeatable",
    )

    broadcast_parser = sub.add_parser("broadcast", help="preview or send a broadcast")
    broadcast_sub = broadcast_parser.add_subparsers(
        dest="broadcast_command", required=True
    )
    preview_parser = broadcast_sub.add_parser(
        "preview", help="preview a broadcast and print its broadcast_id"
    )
    preview_parser.add_argument("--list", dest="list_id", required=True)
    _add_content_arguments(preview_parser)
    send_broadcast_parser = broadcast_sub.add_parser(
        "send", help="send a stored broadcast preview by id"
    )
    send_broadcast_parser.add_argument("broadcast_id", metavar="ID")

    sub.add_parser("mcp", help="run the MCP stdio server")

    secret_parser = sub.add_parser(
        "secret", help="set, inspect or clear channel secret files"
    )
    secret_group = secret_parser.add_mutually_exclusive_group(required=True)
    secret_group.add_argument(
        "--set", dest="set_channel", metavar="CHANNEL",
        help="set one channel secret using hidden double entry",
    )
    secret_group.add_argument(
        "--status", dest="status_channel", nargs="?", const="", metavar="CHANNEL",
        help="show secret file path, mode and presence without the value",
    )
    secret_group.add_argument(
        "--clear", dest="clear_channel", metavar="CHANNEL",
        help="remove one channel secret file after confirmation",
    )
    secret_parser.add_argument(
        "--empty", action="store_true",
        help="create an empty 0600 secret file for manual filling",
    )
    secret_parser.add_argument(
        "--yes", action="store_true",
        help="confirm secret --clear without an interactive prompt",
    )

    setup_parser = sub.add_parser(
        "setup", help="interactively create numbered channels, secrets and address book entries"
    )
    setup_parser.add_argument(
        "--reset-config", action="store_true",
        help="rewrite config.ini in the numbered schema before setup",
    )

    update_parser = sub.add_parser("update", help="check for or install updates")
    update_mode = update_parser.add_mutually_exclusive_group()
    update_mode.add_argument("--check", action="store_true")
    update_mode.add_argument("--auto", action="store_true")

    sub.add_parser("version", help="print version")
    return parser


def _cmd_validate() -> int:
    errors: list[str] = []
    try:
        config.load_config()
    except config.ConfigError as exc:
        errors.append(str(exc))
    root = paths.config_dir()
    errors.extend(directory.validate_directory(root))
    payload = {"ok": not errors, "errors": errors}
    _print_json(payload)
    return 0 if not errors else 1


def _cmd_check() -> int:
    payload = mcp_server.verify_connection()
    _print_json(payload)
    return 0 if payload.get("ok") else 1


def _cmd_list_channels() -> int:
    try:
        payload = service.list_channels_data()
    except ServiceError as exc:
        _print_json(_error_payload(exc))
        return 1
    _print_json(payload)
    return 0


def _cmd_list_directory() -> int:
    try:
        payload = service.list_directory_data()
    except ServiceError as exc:
        _print_json(_error_payload(exc))
        return 1
    _print_json(payload)
    return 0


def _cmd_send(args: argparse.Namespace) -> int:
    variables = _variables_from_pairs(args.var_pairs)
    try:
        result = service.send_message(
            args.to,
            text=args.text,
            subject=args.subject,
            url=args.url,
            template=args.template,
            variables=variables,
            channels=args.channels or None,
            attachments=args.attachments or None,
            format=args.format,
        )
    except ServiceError as exc:
        _print_json(_error_payload(exc))
        return 1
    _print_json(result)
    return 0 if result.get("ok") else 1


def _cmd_broadcast_preview(args: argparse.Namespace) -> int:
    variables = _variables_from_pairs(args.var_pairs)
    try:
        result = service.preview_broadcast(
            args.list_id,
            text=args.text,
            subject=args.subject,
            url=args.url,
            template=args.template,
            variables=variables,
            attachments=args.attachments or None,
            format=args.format,
        )
    except ServiceError as exc:
        _print_json(_error_payload(exc))
        return 1
    _print_json(result)
    return 0 if result.get("ok") else 1


def _cmd_broadcast_send(args: argparse.Namespace) -> int:
    try:
        result = service.send_broadcast(args.broadcast_id)
    except ServiceError as exc:
        _print_json(_error_payload(exc))
        return 1
    _print_json(result)
    return 0 if result.get("ok") else 1


def _load_updater() -> Any | None:
    try:
        return importlib.import_module(f"{__package__}.updater")
    except Exception:  # noqa: BLE001 - updater is optional in this build
        return None


def _maybe_spawn_auto_update() -> None:
    updater = _load_updater()
    if updater is None:
        return
    hook = getattr(updater, "maybe_spawn_auto_update", None)
    if not callable(hook):
        return
    try:
        hook()
    except Exception:  # noqa: BLE001 - update hint must never break the server
        pass


def _cmd_mcp() -> int:
    _maybe_spawn_auto_update()
    return mcp_server.serve()


def _cmd_secret(args: argparse.Namespace) -> int:
    root = paths.config_dir()
    try:
        if args.set_channel:
            payload = secret_store.set_secret(root, args.set_channel, empty=args.empty)
        elif args.clear_channel:
            payload = secret_store.clear_secret(root, args.clear_channel, yes=args.yes)
        else:
            payload = secret_store.status(root, args.status_channel or None)
    except (secret_store.SecretStoreError, config.ConfigError) as exc:
        _print_json(_error_payload(exc))
        return 2
    _print_json(payload)
    if args.clear_channel:
        return 0 if payload.get("ok") else 1
    if args.set_channel:
        return 0 if payload.get("ok") else 1
    return 0


def _cmd_setup(args: argparse.Namespace) -> int:
    try:
        result = setup_wizard.run_setup(
            paths.config_dir(), reset_config=args.reset_config
        )
    except (setup_wizard.SetupError, config.ConfigError,
            secret_store.SecretStoreError) as exc:
        _print_json(_error_payload(exc))
        return 2
    _print_json(result)
    return 0 if result.get("ok") else 1


def _cmd_update(args: argparse.Namespace) -> int:
    updater = _load_updater()
    if updater is None:
        _print_json(
            {
                "ok": False,
                "error": "self-update is not available in this installation",
            }
        )
        return 1
    if args.check:
        check = getattr(updater, "check_update", None)
        if not callable(check):
            check = getattr(updater, "update_check", None)
        if not callable(check):
            _print_json(
                {
                    "ok": False,
                    "error": "self-update check is not available in this installation",
                }
            )
            return 1
        try:
            payload = check()
        except Exception as exc:  # noqa: BLE001 - reported as exit 1
            _print_json(_error_payload(exc))
            return 1
        _print_json(payload)
        return 0
    update = getattr(updater, "update", None)
    if not callable(update):
        _print_json(
            {
                "ok": False,
                "error": "self-update is not available in this installation",
            }
        )
        return 1
    try:
        payload = update(auto=bool(args.auto))
    except Exception as exc:  # noqa: BLE001 - reported as exit 1
        _print_json(_error_payload(exc))
        return 1
    _print_json(payload)
    status = payload.get("status") if isinstance(payload, dict) else None
    return 0 if status in ("current", "updated", "skipped", "disabled") else 1


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "init":
        summary = init_layout()
        _print_json(summary)
        return 0
    if args.command == "version":
        _write_stdout(_version_line() + "\n")
        return 0
    if args.command == "validate":
        return _cmd_validate()
    if args.command == "check":
        return _cmd_check()
    if args.command == "list-channels":
        return _cmd_list_channels()
    if args.command == "list-directory":
        return _cmd_list_directory()
    if args.command == "send":
        return _cmd_send(args)
    if args.command == "broadcast":
        if args.broadcast_command == "preview":
            return _cmd_broadcast_preview(args)
        if args.broadcast_command == "send":
            return _cmd_broadcast_send(args)
        return 2
    if args.command == "secret":
        return _cmd_secret(args)
    if args.command == "setup":
        return _cmd_setup(args)
    if args.command == "mcp":
        return _cmd_mcp()
    if args.command == "update":
        return _cmd_update(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
