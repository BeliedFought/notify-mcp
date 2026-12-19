#!/usr/bin/env python3
"""Local installer for notify-mcp: version copy, launcher, skill, client registration."""

from __future__ import annotations

import argparse
import copy
import json
import os
import re
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator

_REPO_ROOT = Path(__file__).resolve().parents[2]
if (_REPO_ROOT / "src" / "__init__.py").is_file() and str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src import updater as _updater  # noqa: E402

_TOML_SECTION = re.compile(r"(?m)^\s*\[mcp_servers\.notify\]\s*(?:#.*)?$")


def _is_windows() -> bool:
    return os.name == "nt" or sys.platform == "win32"


def _load_modules(source_root: Path) -> tuple[Any, Any, Any]:
    root = str(Path(source_root))
    if root not in sys.path:
        sys.path.insert(0, root)
    from src import cli, paths, updater

    return updater, cli, paths


def _json_manual(path: Path, section: str, value: Any) -> str:
    snippet = json.dumps({section: value}, ensure_ascii=False, indent=2)
    return (
        f"Manual update required for {path}:\n"
        f"Merge this fragment into the existing JSON/JSONC document:\n{snippet}\n"
    )


def register_opencode(home: Path, server: dict[str, Any]) -> dict[str, Any]:
    """Register the notify server in OpenCode config when it is pure JSON."""
    home_path = Path(home)
    path = home_path / ".config" / "opencode" / "opencode.jsonc"
    server_data = copy.deepcopy(server)
    if not path.exists():
        document = {"mcp": {"servers": {"notify": server_data}}}
        try:
            _updater._atomic_write_text(
                path,
                json.dumps(document, indent=2, ensure_ascii=False) + "\n",
                _updater._existing_mode(path, 0o644),
            )
        except OSError as exc:
            return {
                "client": "opencode",
                "path": str(path),
                "status": "error",
                "reason": type(exc).__name__,
            }
        return {"client": "opencode", "path": str(path), "status": "created"}

    try:
        original_text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return {
            "client": "opencode",
            "path": str(path),
            "status": "skipped",
            "reason": f"cannot read config: {type(exc).__name__}",
            "manual": _json_manual(
                path,
                "mcp",
                {"servers": {"notify": server_data}},
            ),
        }
    try:
        document = json.loads(original_text)
    except json.JSONDecodeError:
        manual = _json_manual(
            path,
            "mcp",
            {"servers": {"notify": server_data}},
        )
        return {
            "client": "opencode",
            "path": str(path),
            "status": "skipped",
            "reason": "not pure JSON (comments or syntax errors); config left untouched",
            "manual": manual,
        }
    if not isinstance(document, dict):
        return {
            "client": "opencode",
            "path": str(path),
            "status": "skipped",
            "reason": "config root is not a JSON object; config left untouched",
            "manual": _json_manual(
                path,
                "mcp",
                {"servers": {"notify": server_data}},
            ),
        }
    mcp = document.get("mcp")
    if mcp is None:
        mcp = {}
        document["mcp"] = mcp
    if not isinstance(mcp, dict):
        return {
            "client": "opencode",
            "path": str(path),
            "status": "skipped",
            "reason": "mcp field is not an object; config left untouched",
            "manual": _json_manual(
                path,
                "mcp",
                {"servers": {"notify": server_data}},
            ),
        }
    servers = mcp.get("servers")
    if servers is None:
        servers = {}
        mcp["servers"] = servers
    if not isinstance(servers, dict):
        return {
            "client": "opencode",
            "path": str(path),
            "status": "skipped",
            "reason": "mcp.servers field is not an object; config left untouched",
            "manual": _json_manual(
                path,
                "mcp",
                {"servers": {"notify": server_data}},
            ),
        }
    servers["notify"] = server_data
    text = json.dumps(document, indent=2, ensure_ascii=False) + "\n"
    if text == original_text:
        return {"client": "opencode", "path": str(path), "status": "unchanged"}
    try:
        _updater._atomic_write_text(path, text, _updater._existing_mode(path, 0o644))
    except OSError as exc:
        return {
            "client": "opencode",
            "path": str(path),
            "status": "error",
            "reason": type(exc).__name__,
        }
    return {"client": "opencode", "path": str(path), "status": "updated"}


def register_claude(home: Path, command: list[str]) -> dict[str, Any]:
    """Register the notify server in Claude's pure JSON config."""
    home_path = Path(home)
    path = home_path / ".claude.json"
    entry = {"command": command[0], "args": list(command[1:])}
    if not path.exists():
        document = {"mcpServers": {"notify": entry}}
        try:
            _updater._atomic_write_text(
                path,
                json.dumps(document, indent=2, ensure_ascii=False) + "\n",
                _updater._existing_mode(path, 0o644),
            )
        except OSError as exc:
            return {
                "client": "claude",
                "path": str(path),
                "status": "error",
                "reason": type(exc).__name__,
            }
        return {"client": "claude", "path": str(path), "status": "created"}

    try:
        original_text = path.read_text(encoding="utf-8")
        document = json.loads(original_text)
    except (OSError, UnicodeDecodeError) as exc:
        return {
            "client": "claude",
            "path": str(path),
            "status": "skipped",
            "reason": f"cannot read config: {type(exc).__name__}",
        }
    except json.JSONDecodeError:
        return {
            "client": "claude",
            "path": str(path),
            "status": "skipped",
            "reason": "not pure JSON (comments or syntax errors); config left untouched",
        }
    if not isinstance(document, dict):
        return {
            "client": "claude",
            "path": str(path),
            "status": "skipped",
            "reason": "config root is not a JSON object; config left untouched",
        }
    servers = document.get("mcpServers")
    if servers is None:
        servers = {}
        document["mcpServers"] = servers
    if not isinstance(servers, dict):
        return {
            "client": "claude",
            "path": str(path),
            "status": "skipped",
            "reason": "mcpServers field is not an object; config left untouched",
        }
    servers["notify"] = entry
    text = json.dumps(document, indent=2, ensure_ascii=False) + "\n"
    if text == original_text:
        return {"client": "claude", "path": str(path), "status": "unchanged"}
    try:
        _updater._atomic_write_text(path, text, _updater._existing_mode(path, 0o644))
    except OSError as exc:
        return {
            "client": "claude",
            "path": str(path),
            "status": "error",
            "reason": type(exc).__name__,
        }
    return {"client": "claude", "path": str(path), "status": "updated"}


def _codex_block(command: list[str]) -> str:
    command_text = json.dumps(command[0])
    args_text = json.dumps([str(item) for item in command[1:]])
    return (
        "[mcp_servers.notify]\n"
        f"command = {command_text}\n"
        f"args = {args_text}\n"
    )


def register_codex(home: Path, command: list[str]) -> dict[str, Any]:
    """Append the notify MCP server table to Codex config.toml when absent."""
    home_path = Path(home)
    path = home_path / ".codex" / "config.toml"
    block = _codex_block(command)
    if not path.exists():
        try:
            _updater._atomic_write_text(path, block, _updater._existing_mode(path, 0o644))
        except OSError as exc:
            return {
                "client": "codex",
                "path": str(path),
                "status": "error",
                "reason": type(exc).__name__,
            }
        return {"client": "codex", "path": str(path), "status": "created"}

    try:
        original_text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return {
            "client": "codex",
            "path": str(path),
            "status": "skipped",
            "reason": f"cannot read config: {type(exc).__name__}",
        }
    if _TOML_SECTION.search(original_text):
        return {"client": "codex", "path": str(path), "status": "unchanged"}
    if original_text.strip():
        try:
            import tomllib

            parsed = tomllib.loads(original_text)
        except Exception as exc:  # noqa: BLE001 - malformed TOML is left untouched
            return {
                "client": "codex",
                "path": str(path),
                "status": "skipped",
                "reason": f"invalid TOML ({type(exc).__name__}); config left untouched",
            }
        servers = parsed.get("mcp_servers")
        if isinstance(servers, dict) and "notify" in servers:
            return {"client": "codex", "path": str(path), "status": "unchanged"}
    text = original_text
    if text and not text.endswith("\n"):
        text += "\n"
    if text and not text.endswith("\n\n"):
        text += "\n"
    new_text = text + block
    try:
        _updater._atomic_write_text(path, new_text, _updater._existing_mode(path, 0o644))
    except OSError as exc:
        return {
            "client": "codex",
            "path": str(path),
            "status": "error",
            "reason": type(exc).__name__,
        }
    return {"client": "codex", "path": str(path), "status": "updated"}


def _launcher_script(data_dir: Path) -> str:
    data_repr = repr(str(data_dir))
    return (
        "#!/usr/bin/env python3\n"
        "import os\n"
        "import subprocess\n"
        "import sys\n"
        "from pathlib import Path\n\n"
        f"DATA_DIR = Path({data_repr})\n\n"
        "def main():\n"
        "    current = (DATA_DIR / \"current\").read_text(encoding=\"utf-8\").strip()\n"
        "    if not current:\n"
        "        raise SystemExit(\"notify-mcp: current version pointer is missing\")\n"
        "    version_dir = DATA_DIR / \"versions\" / current\n"
        "    venv_python = version_dir / (\"venv/Scripts/python.exe\" if os.name == \"nt\" else \"venv/bin/python\")\n"
        "    runner = \"import sys; sys.path.insert(0, sys.argv[1]); sys.argv = ['notify-mcp'] + sys.argv[2:]; from src.cli import main; raise SystemExit(main())\"\n"
        "    if venv_python.is_file():\n"
        "        return subprocess.call([str(venv_python), \"-c\", runner, str(version_dir)] + sys.argv[1:])\n"
        "    sys.path.insert(0, str(version_dir))\n"
        "    from src.cli import main as cli_main\n"
        "    return cli_main()\n\n"
        "if __name__ == \"__main__\":\n"
        "    raise SystemExit(main())\n"
    )


def _windows_cmd(python_exe: str, launcher: Path) -> str:
    return f'@echo off\r\n"{python_exe}" "{launcher}" %*\r\n'


def _write_launchers(
    data_dir: Path,
    bin_dir: Path,
    python_exe: str,
    windows: bool,
) -> Path:
    bin_dir.mkdir(parents=True, exist_ok=True)
    script = _launcher_script(data_dir)
    if windows:
        launcher_py = data_dir / "launcher.py"
        _updater._atomic_write_bytes(launcher_py, script.encode("utf-8"), 0o644)
        cmd_path = bin_dir / "notify-mcp.cmd"
        cmd_text = _windows_cmd(python_exe, launcher_py)
        _updater._atomic_write_bytes(cmd_path, cmd_text.encode("utf-8"), 0o755)
        return cmd_path
    launcher = bin_dir / "notify-mcp"
    _updater._atomic_write_bytes(launcher, script.encode("utf-8"), 0o755)
    return launcher


@contextmanager
def _temporary_env(values: dict[str, str]) -> Iterator[None]:
    keys = list(values)
    previous = {key: os.environ.get(key) for key in keys}
    try:
        for key, value in values.items():
            os.environ[key] = value
        yield
    finally:
        for key, raw in previous.items():
            if raw is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = raw


def _resolve_paths(
    paths_mod: Any,
    paths_override: dict[str, Any] | None,
) -> tuple[Path, Path, Path, Path]:
    override = dict(paths_override or {})
    config_dir = (
        Path(override["config_dir"])
        if override.get("config_dir")
        else paths_mod.config_dir()
    )
    state_dir = (
        Path(override["state_dir"])
        if override.get("state_dir")
        else paths_mod.state_dir()
    )
    data_dir = (
        Path(override["data_dir"])
        if override.get("data_dir")
        else paths_mod.data_dir()
    )
    bin_dir = (
        Path(override["bin_dir"])
        if override.get("bin_dir")
        else paths_mod.bin_dir()
    )
    return Path(config_dir), Path(state_dir), Path(data_dir), bin_dir


def _best_effort(name: str, func: Callable[..., dict[str, Any]], *args: Any) -> dict[str, Any]:
    try:
        return func(*args)
    except Exception as exc:  # noqa: BLE001 - registration is best effort
        return {
            "client": name,
            "status": "error",
            "reason": _updater._sanitize(f"{type(exc).__name__}: {exc}"),
        }


def install(
    source_root: Path,
    sha: str,
    python_exe: str,
    home: Path | None = None,
    paths_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Install notify-mcp into versioned data dir, launcher, skill and clients."""
    source = Path(source_root).resolve()
    if not (source / "src" / "__init__.py").is_file():
        raise FileNotFoundError(f"source package not found: {source / 'src' / '__init__.py'}")
    home_path = Path(home) if home is not None else Path.home()
    updater, cli, paths_mod = _load_modules(source)
    config_dir, state_dir, data_dir, bin_dir = _resolve_paths(paths_mod, paths_override)
    versions_dir = data_dir / "versions"
    old_metadata = updater.read_install_metadata(state_dir)
    version_dir = updater.install_tree(source, versions_dir, sha)
    with _temporary_env(
        {
            "NOTIFY_MCP_CONFIG_DIR": str(config_dir),
            "NOTIFY_MCP_STATE_DIR": str(state_dir),
            "NOTIFY_MCP_DATA_DIR": str(data_dir),
        }
    ):
        init_summary = cli.init_layout()
    launcher = _write_launchers(
        data_dir,
        bin_dir,
        python_exe,
        _is_windows(),
    )
    skill_result = updater.install_skill(
        version_dir,
        home_path,
        previous_manifest=old_metadata.get("skill_files"),
    )
    updater.switch_current(
        data_dir,
        sha,
        previous_sha=None,
        state_dir=state_dir,
        skill_files=skill_result["files"],
    )
    skill_path = str(Path(skill_result["path"]) / "SKILL.md")
    command = [str(launcher), "mcp"]
    server = {
        "type": "local",
        "command": list(command),
        "disabled": False,
    }
    registrations = {
        "opencode": _best_effort("opencode", register_opencode, home_path, server),
        "claude": _best_effort("claude", register_claude, home_path, command),
        "codex": _best_effort("codex", register_codex, home_path, command),
    }
    manual_blocks = [
        result["manual"]
        for result in registrations.values()
        if isinstance(result, dict) and result.get("manual")
    ]
    metadata = updater.read_install_metadata(state_dir)
    summary: dict[str, Any] = {
        "ok": True,
        "sha": sha,
        "version": metadata.get("version"),
        "source": str(source),
        "home": str(home_path),
        "data_dir": str(data_dir),
        "config_dir": str(config_dir),
        "state_dir": str(state_dir),
        "bin_dir": str(bin_dir),
        "versions_dir": str(versions_dir),
        "version_dir": str(version_dir),
        "current": sha,
        "launcher": str(launcher),
        "skill": str(skill_path),
        "skill_conflicts": skill_result["conflicts"],
        "config": init_summary,
        "registrations": registrations,
    }
    if manual_blocks:
        summary["manual"] = manual_blocks
    return summary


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="install.py")
    parser.add_argument("--source", required=True, help="source repository root")
    parser.add_argument("--sha", required=True, help="commit SHA to install")
    parser.add_argument(
        "--python",
        dest="python_exe",
        default=sys.executable,
        help="Python executable for the Windows launcher",
    )
    parser.add_argument("--home", default=None, help="home directory override")
    args = parser.parse_args(argv)
    try:
        summary = install(
            Path(args.source),
            args.sha,
            args.python_exe,
            home=Path(args.home) if args.home else None,
        )
    except Exception as exc:  # noqa: BLE001 - printed as JSON error
        _write_stdout(
            json.dumps(
                {
                    "ok": False,
                    "error": _updater._sanitize(f"{type(exc).__name__}: {exc}"),
                },
                indent=2,
                ensure_ascii=False,
            )
            + "\n"
        )
        return 1
    _write_stdout(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
