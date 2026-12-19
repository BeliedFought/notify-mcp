"""Platform path resolution and filesystem permission helpers."""

from __future__ import annotations

import getpass
import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

APP_NAME = "notify-mcp"
_PATH_CLASS = type(Path())
_PRIVATE_MODE = 0o700
_PRIVATE_FILE_MODE = 0o600


def _is_windows() -> bool:
    return os.name == "nt" or sys.platform == "win32"


def _env_path(name: str) -> Path | None:
    value = os.environ.get(name, "")
    if not value:
        return None
    return _PATH_CLASS(value).expanduser()


def _local_app_data() -> Path:
    base = _env_path("LOCALAPPDATA")
    if base is not None:
        return base
    try:
        home = _PATH_CLASS.home()
    except RuntimeError:
        home = _env_path("HOME") or _env_path("USERPROFILE")
        if home is None:
            return _PATH_CLASS("AppData") / "Local"
    return home / "AppData" / "Local"


def _app_data() -> Path:
    base = _env_path("APPDATA")
    if base is not None:
        return base
    try:
        home = _PATH_CLASS.home()
    except RuntimeError:
        home = _env_path("HOME") or _env_path("USERPROFILE")
        if home is None:
            return _PATH_CLASS("AppData") / "Roaming"
    return home / "AppData" / "Roaming"


def _home() -> Path:
    try:
        return _PATH_CLASS.home()
    except RuntimeError:
        return _env_path("HOME") or _env_path("USERPROFILE") or _PATH_CLASS(".")


def config_dir() -> Path:
    """Variant C PROJECT_ROOT: platform config root for notify-mcp."""
    override = _env_path("NOTIFY_MCP_CONFIG_DIR")
    if override is not None:
        return override
    if _is_windows():
        return _app_data() / APP_NAME
    base = _env_path("XDG_CONFIG_HOME")
    if base is None:
        base = _home() / ".config"
    return base / APP_NAME


def state_dir() -> Path:
    """Variant C STATE_DIR: platform state root for notify-mcp."""
    override = _env_path("NOTIFY_MCP_STATE_DIR")
    if override is not None:
        return override
    if _is_windows():
        return _local_app_data() / APP_NAME / "state"
    base = _env_path("XDG_STATE_HOME")
    if base is None:
        base = _home() / ".local" / "state"
    return base / APP_NAME


def data_dir() -> Path:
    """Variant C DATA_DIR: platform data root for installed versions."""
    override = _env_path("NOTIFY_MCP_DATA_DIR")
    if override is not None:
        return override
    if _is_windows():
        return _local_app_data() / APP_NAME
    base = _env_path("XDG_DATA_HOME")
    if base is None:
        base = _home() / ".local" / "share"
    return base / APP_NAME


def bin_dir() -> Path:
    """Stable launcher directory: ~/.local/bin on every platform."""
    return _home() / ".local" / "bin"


def secure_dir(path: Path) -> None:
    """Restrict a directory to the current user on POSIX or Windows (best effort)."""
    target = _PATH_CLASS(os.fspath(path))
    if _is_windows():
        user = os.environ.get("USERNAME") or ""
        if not user:
            try:
                user = getpass.getuser()
            except Exception:
                return
        try:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.run(
                [
                    "icacls",
                    str(target),
                    "/inheritance:r",
                    "/grant:r",
                    f"{user}:(OI)(CI)F",
                ],
                check=False,
                capture_output=True,
                creationflags=flags,
            )
        except OSError:
            pass
        return
    os.chmod(target, _PRIVATE_MODE)


def ensure_dir(path: Path, mode: int = _PRIVATE_MODE) -> Path:
    target = _PATH_CLASS(os.fspath(path))
    target.mkdir(parents=True, exist_ok=True, mode=mode)
    if _is_windows():
        secure_dir(target)
    else:
        os.chmod(target, mode)
    return target


def ensure_private_file(path: Path, text: str) -> Path:
    target = _PATH_CLASS(os.fspath(path))
    if not target.parent.exists():
        ensure_dir(target.parent)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", dir=str(target.parent))
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(fd, _PRIVATE_FILE_MODE)
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        os.replace(tmp_name, target)
    except BaseException:
        try:
            os.close(fd)
        except OSError:
            pass
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    if not _is_windows():
        os.chmod(target, _PRIVATE_FILE_MODE)
    else:
        secure_dir(target.parent)
    return target


def private_file_problem(path: Path) -> str | None:
    """Return a safe problem description for a secret file, or None when valid."""
    target = _PATH_CLASS(os.fspath(path))
    try:
        info = os.lstat(target)
    except FileNotFoundError:
        return f"secret file not found: {target}"
    except OSError:
        return f"cannot access secret file: {target}"
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        return f"secret file is not a regular file: {target}"
    if not _is_windows() and (stat.S_IMODE(info.st_mode) & 0o077):
        return f"secret file permissions must be 0600 or stricter: {target}"
    return None
