"""Self-update: GitHub head checks, archive download, staging and rollback."""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import config, journal, paths
from .config import ConfigError

_SAFE_SHA = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_MAX_ARCHIVE_MEMBERS = 10000
_LOCK_STALE_SECONDS = 600
_ARCHIVE_TIMEOUT = 30
_GIT_TIMEOUT = 10
_SMOKE_SCRIPT = """
import os
import re
import sys

root = os.path.realpath(sys.argv[1])
expected = sys.argv[2]
sys.path.insert(0, root)
try:
    import notify_mcp
except Exception as exc:
    raise SystemExit("import notify_mcp failed: %s: %s" % (type(exc).__name__, exc))
package_file = os.path.realpath(getattr(notify_mcp, "__file__", "") or "")
if os.path.commonpath([root, package_file]) != root:
    raise SystemExit("notify_mcp was not imported from the version tree")
version = getattr(notify_mcp, "__version__", None)
if not isinstance(version, str) or not version.strip():
    raise SystemExit("notify_mcp.__version__ is missing")
if expected:
    if version != expected:
        raise SystemExit("version mismatch: %s != %s" % (version, expected))
elif not re.fullmatch(r"[0-9]+(\\.[0-9]+)+(?:[-.+][0-9A-Za-z.-]+)?", version):
    raise SystemExit("invalid notify_mcp version: %s" % version)
print(version)
"""


class UpdateError(Exception):
    """Raised when a self-update step fails."""


def _is_windows() -> bool:
    return os.name == "nt" or sys.platform == "win32"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


_CREDENTIAL_URL = re.compile(r"([A-Za-z][A-Za-z0-9+.-]*://)[^/\s@]+@")


def _sanitize(message: str) -> str:
    try:
        from .mcp_server import sanitize_text
    except Exception:  # noqa: BLE001 - sanitizer is best effort
        sanitized = message
    else:
        sanitized = sanitize_text(message)
    return _CREDENTIAL_URL.sub(r"\1***@", sanitized)


def _validate_sha(sha: str) -> str:
    if not isinstance(sha, str) or not _SAFE_SHA.fullmatch(sha):
        raise UpdateError("invalid version identifier")
    return sha


def github_head_sha(repo_url: str, ref: str, timeout: int = 10) -> str:
    """Resolve the remote SHA for ref using git ls-remote."""
    if not isinstance(repo_url, str) or not repo_url.strip():
        raise UpdateError("repository URL is empty")
    if not isinstance(ref, str) or not ref.strip():
        raise UpdateError("git ref is empty")
    try:
        result = subprocess.run(
            ["git", "ls-remote", repo_url, ref],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError:
        raise UpdateError("git is not available") from None
    except subprocess.TimeoutExpired:
        raise UpdateError("git ls-remote timed out") from None
    except OSError as exc:
        raise UpdateError(f"cannot run git ls-remote: {type(exc).__name__}") from None
    if result.returncode != 0:
        raise UpdateError(f"git ls-remote failed with exit code {result.returncode}")
    for line in (result.stdout or "").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        first = stripped.split("\t", 1)[0].strip()
        if re.fullmatch(r"[0-9a-fA-F]{7,64}", first):
            return first.lower()
        raise UpdateError("git ls-remote returned an unexpected line")
    raise UpdateError(f"ref not found: {ref}")


def _archive_url(repo_url: str, sha: str) -> str:
    base = (repo_url or "").strip().rstrip("/")
    if base.endswith(".git"):
        base = base[:-4]
    if base.startswith("git@github.com:"):
        base = "https://github.com/" + base[len("git@github.com:") :]
    if not base:
        base = "https://github.com/BeliedFought/notify-mcp"
    return f"{base}/archive/{sha}.tar.gz"


def _safe_member_parts(name: str) -> list[str]:
    normalized = name.replace("\\", "/")
    if normalized.startswith("/") or re.match(r"^[A-Za-z]:", normalized):
        raise UpdateError("archive member uses an absolute path")
    parts = [part for part in normalized.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        raise UpdateError("archive member escapes the extraction root")
    return parts


def download_archive(sha: str, repo_url: str, dest_dir: Path) -> Path:
    """Download and safely extract a GitHub source archive, returning its root."""
    sha = _validate_sha(sha)
    url = _archive_url(repo_url, sha)
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    try:
        with urllib.request.urlopen(url, timeout=_ARCHIVE_TIMEOUT) as response:
            payload = response.read()
    except Exception as exc:  # noqa: BLE001 - network failures become UpdateError
        raise UpdateError(f"archive download failed: {type(exc).__name__}") from None
    try:
        archive = tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz")
    except (tarfile.TarError, OSError) as exc:
        raise UpdateError(f"invalid archive: {type(exc).__name__}") from None

    dest_resolved = dest.resolve()
    with archive:
        try:
            members = archive.getmembers()
        except (tarfile.TarError, OSError) as exc:
            raise UpdateError(f"invalid archive: {type(exc).__name__}") from None
        if len(members) > _MAX_ARCHIVE_MEMBERS:
            raise UpdateError("archive contains too many members")
        planned: list[tuple[tarfile.TarInfo, Path, list[str]]] = []
        for member in members:
            parts = _safe_member_parts(member.name)
            if member.issym() or member.islnk():
                raise UpdateError("archive contains a link member")
            if not (member.isfile() or member.isdir()):
                raise UpdateError("archive contains an unsupported member type")
            if not parts:
                continue
            target = dest.joinpath(*parts)
            try:
                target.resolve(strict=False).relative_to(dest_resolved)
            except ValueError:
                raise UpdateError("archive member escapes the extraction root") from None
            planned.append((member, target, parts))
        for member, target, _parts in planned:
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            source = archive.extractfile(member)
            if source is None:
                raise UpdateError("archive member cannot be read")
            try:
                with source, open(target, "wb") as handle:
                    shutil.copyfileobj(source, handle)
            except OSError as exc:
                raise UpdateError(f"cannot extract archive: {type(exc).__name__}") from None
            os.chmod(target, 0o755 if member.mode & 0o111 else 0o644)

    if (dest / "src" / "notify_mcp").is_dir():
        return dest
    for child in sorted(dest.iterdir()):
        if (
            child.is_dir()
            and not child.is_symlink()
            and (child / "src" / "notify_mcp").is_dir()
        ):
            return child
    raise UpdateError("archive does not contain src/notify_mcp")


def _expected_version(version_parent: Path) -> str:
    pyproject = version_parent / "pyproject.toml"
    if not pyproject.is_file():
        return ""
    try:
        import tomllib

        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 - malformed metadata fails the check
        raise UpdateError(f"cannot read version metadata: {type(exc).__name__}") from None
    project = data.get("project")
    if isinstance(project, dict):
        version = project.get("version")
        if isinstance(version, str) and version.strip():
            return version.strip()
    return ""


def smoke_check(version_parent: Path) -> None:
    """Import notify_mcp from a version tree in a subprocess and verify version."""
    parent = Path(version_parent)
    if not (parent / "notify_mcp" / "__init__.py").is_file():
        raise UpdateError("version tree has no notify_mcp package")
    expected = _expected_version(parent)
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-c",
                _SMOKE_SCRIPT,
                str(parent),
                expected,
            ],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=str(parent),
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise UpdateError("smoke check timed out") from None
    except OSError as exc:
        raise UpdateError(f"cannot run smoke check: {type(exc).__name__}") from None
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip().splitlines()
        message = detail[-1] if detail else f"exit code {result.returncode}"
        raise UpdateError(f"smoke check failed: {message}")


def _copy_ignore(_directory: str, names: list[str]) -> list[str]:
    return [
        name
        for name in names
        if name == "__pycache__" or name.endswith((".pyc", ".pyo"))
    ]


def install_tree(source_package_dir: Path, versions_dir: Path, sha: str) -> Path:
    """Copy a package into versions_dir/<sha> and return the version directory."""
    sha = _validate_sha(sha)
    source = Path(source_package_dir)
    if not (source / "__init__.py").is_file():
        raise UpdateError("source package directory is missing __init__.py")
    versions = Path(versions_dir)
    versions.mkdir(parents=True, exist_ok=True)
    target = versions / sha
    staging = Path(tempfile.mkdtemp(prefix=f".{sha}.tmp-", dir=str(versions)))
    try:
        shutil.copytree(
            source,
            staging / "notify_mcp",
            ignore=_copy_ignore,
        )
        pyproject = source.parent.parent / "pyproject.toml"
        if pyproject.is_file():
            shutil.copy2(pyproject, staging / "pyproject.toml")
        backup: Path | None = None
        if target.exists() or target.is_symlink():
            backup = versions / f".{sha}.old-{os.getpid()}-{time.time_ns()}"
            os.replace(target, backup)
        try:
            os.replace(staging, target)
        except OSError:
            if backup is not None and not target.exists():
                os.replace(backup, target)
            raise
        staging = None  # type: ignore[assignment]
        if backup is not None:
            if backup.is_dir() and not backup.is_symlink():
                shutil.rmtree(backup, ignore_errors=True)
            else:
                try:
                    backup.unlink()
                except OSError:
                    pass
        return target
    except OSError as exc:
        raise UpdateError(f"cannot install version tree: {type(exc).__name__}") from None
    finally:
        if staging is not None and staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def _atomic_write_text(path: Path, text: str, mode: int | None = None) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        if mode is not None and os.name != "nt":
            os.chmod(tmp_name, mode)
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


def _atomic_write_bytes(path: Path, data: bytes, mode: int | None = None) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", dir=str(target.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        if mode is not None and os.name != "nt":
            os.chmod(tmp_name, mode)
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


def _existing_mode(path: Path, default: int) -> int:
    try:
        return path.stat().st_mode & 0o777
    except OSError:
        return default


def _read_json_dict(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def read_install_metadata(data_dir: Path) -> dict[str, Any]:
    """Return install.json as a dict, or an empty dict when absent/invalid."""
    return _read_json_dict(Path(data_dir) / "install.json")


def _read_current(data_dir: Path) -> str:
    try:
        value = (Path(data_dir) / "current").read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return ""
    return value if _SAFE_SHA.fullmatch(value) else ""


def _installed_sha(data_dir: Path) -> str:
    metadata = read_install_metadata(data_dir)
    sha = metadata.get("sha")
    if isinstance(sha, str) and sha.strip():
        return sha.strip()
    return _read_current(data_dir)


def _package_version(version_dir: Path) -> str:
    init_file = Path(version_dir) / "notify_mcp" / "__init__.py"
    try:
        text = init_file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""
    match = re.search(
        r'^__version__\s*=\s*["\']([^"\']+)["\']',
        text,
        flags=re.MULTILINE,
    )
    return match.group(1) if match else ""


def switch_current(data_dir: Path, sha: str, previous_sha: str | None = None) -> None:
    """Atomically point current at sha and update install.json metadata."""
    sha = _validate_sha(sha)
    data = Path(data_dir)
    data.mkdir(parents=True, exist_ok=True)
    existing = read_install_metadata(data)
    old_sha = existing.get("sha") if isinstance(existing.get("sha"), str) else ""
    if not old_sha:
        old_sha = _read_current(data)
    previous = previous_sha if previous_sha is not None else (old_sha or None)
    now = _utc_now()
    metadata = dict(existing)
    metadata["sha"] = sha
    metadata["previous_sha"] = previous
    version = _package_version(data / "versions" / sha)
    if version:
        metadata["version"] = version
    metadata.setdefault("installed_at", now)
    metadata["updated_at"] = now
    current_path = data / "current"
    meta_path = data / "install.json"
    try:
        previous_current = current_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        previous_current = None
    _atomic_write_text(
        current_path,
        sha + "\n",
        _existing_mode(current_path, 0o644),
    )
    try:
        _atomic_write_text(
            meta_path,
            json.dumps(metadata, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            _existing_mode(meta_path, 0o644),
        )
    except BaseException:
        try:
            if previous_current is not None:
                _atomic_write_text(
                    current_path,
                    previous_current,
                    _existing_mode(current_path, 0o644),
                )
            else:
                current_path.unlink()
        except OSError:
            pass
        raise


def install_skill(package_dir: Path, home: Path) -> Path:
    """Atomically copy the bundled SKILL.md into <home>/.agents/skills."""
    package = Path(package_dir)
    candidates = [
        package / "data" / "skills" / "notify-mcp" / "SKILL.md",
        package / "notify_mcp" / "data" / "skills" / "notify-mcp" / "SKILL.md",
        package / "src" / "notify_mcp" / "data" / "skills" / "notify-mcp" / "SKILL.md",
    ]
    source = next((candidate for candidate in candidates if candidate.is_file()), None)
    if source is None:
        raise UpdateError("bundled SKILL.md is missing")
    destination = (
        Path(home) / ".agents" / "skills" / "notify-mcp" / "SKILL.md"
    )
    try:
        data = source.read_bytes()
        mode = _existing_mode(destination, 0o644)
        _atomic_write_bytes(destination, data, mode)
    except OSError as exc:
        raise UpdateError(f"cannot install skill: {type(exc).__name__}") from None
    return destination


def check_update(
    data_dir: Path | None = None,
    config_root: Path | None = None,
    repo_url: str | None = None,
    ref: str | None = None,
) -> dict[str, Any]:
    """Compare the installed SHA with the remote head without changing state."""
    data = Path(data_dir) if data_dir is not None else paths.data_dir()
    root = Path(config_root) if config_root is not None else paths.config_dir()
    try:
        cfg = config.load_config(root)
    except ConfigError as exc:
        raise UpdateError(_sanitize(str(exc))) from None
    settings = cfg.get("update", {})
    repo = repo_url or settings.get("repo_url") or ""
    ref_name = ref or settings.get("ref") or "refs/heads/main"
    installed = _installed_sha(data) or None
    remote = github_head_sha(repo, ref_name)
    return {
        "installed": installed,
        "remote": remote,
        "update_available": installed != remote,
    }


def _read_update_state(state_dir: Path) -> dict[str, Any]:
    return _read_json_dict(Path(state_dir) / "update.json")


def _cooldown_active(state_dir: Path, interval_hours: Any, now: float) -> bool:
    state = _read_update_state(state_dir)
    last_check = state.get("last_check")
    if not isinstance(last_check, (int, float)) or isinstance(last_check, bool):
        return False
    if not isinstance(interval_hours, (int, float)) or isinstance(interval_hours, bool):
        return False
    if interval_hours <= 0:
        return False
    elapsed = now - float(last_check)
    return 0 <= elapsed < float(interval_hours) * 3600.0


def _write_update_state(state_dir: Path, updates: dict[str, Any]) -> None:
    state = Path(state_dir)
    state.mkdir(parents=True, exist_ok=True)
    path = state / "update.json"
    data = _read_update_state(state)
    data.update(updates)
    _atomic_write_text(
        path,
        json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        _existing_mode(path, 0o644),
    )


def _acquire_lock(state_dir: Path) -> tuple[Path, str] | None:
    state = Path(state_dir)
    try:
        state.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise UpdateError(
            f"cannot create state directory: {type(exc).__name__}"
        ) from None
    lock_path = state / "update.lock"
    token = uuid.uuid4().hex
    for _attempt in range(3):
        try:
            fd = os.open(
                lock_path,
                os.O_CREAT | os.O_EXCL | os.O_WRONLY,
                0o600,
            )
        except FileExistsError:
            try:
                age = time.time() - lock_path.stat().st_mtime
            except FileNotFoundError:
                continue
            except OSError as exc:
                raise UpdateError(
                    f"cannot inspect update lock: {type(exc).__name__}"
                ) from None
            if age > _LOCK_STALE_SECONDS:
                try:
                    lock_path.unlink()
                except FileNotFoundError:
                    pass
                except OSError as exc:
                    raise UpdateError(
                        f"cannot remove stale update lock: {type(exc).__name__}"
                    ) from None
                continue
            return None
        except OSError as exc:
            raise UpdateError(
                f"cannot create update lock: {type(exc).__name__}"
            ) from None
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(
                    json.dumps({"pid": os.getpid(), "ts": time.time(), "token": token})
                )
        except OSError as exc:
            try:
                os.close(fd)
            except OSError:
                pass
            try:
                lock_path.unlink()
            except OSError:
                pass
            raise UpdateError(
                f"cannot write update lock: {type(exc).__name__}"
            ) from None
        return lock_path, token
    return None


def _release_lock(lock_path: Path, token: str) -> None:
    try:
        raw = lock_path.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return
    if not isinstance(data, dict) or data.get("token") != token:
        return
    try:
        lock_path.unlink()
    except OSError:
        pass


def _prune_versions(versions_dir: Path, keep: set[str]) -> None:
    versions = Path(versions_dir)
    if not versions.is_dir():
        return
    keep_names = {name for name in keep if name}
    for entry in versions.iterdir():
        if entry.name in keep_names:
            continue
        try:
            if entry.is_dir() and not entry.is_symlink():
                shutil.rmtree(entry, ignore_errors=True)
            else:
                entry.unlink()
        except OSError:
            pass


def _restore_current(
    data_dir: Path,
    previous_sha: str | None,
    old_metadata: dict[str, Any],
) -> None:
    data = Path(data_dir)
    current_path = data / "current"
    meta_path = data / "install.json"
    try:
        if previous_sha:
            _atomic_write_text(
                current_path,
                previous_sha + "\n",
                _existing_mode(current_path, 0o644),
            )
        else:
            try:
                current_path.unlink()
            except OSError:
                pass
        if old_metadata:
            _atomic_write_text(
                meta_path,
                json.dumps(old_metadata, ensure_ascii=False, indent=2, sort_keys=True)
                + "\n",
                _existing_mode(meta_path, 0o644),
            )
        else:
            try:
                meta_path.unlink()
            except OSError:
                pass
    except OSError:
        pass


def update(
    auto: bool = False,
    data_dir: Path | None = None,
    config_root: Path | None = None,
    state_dir: Path | None = None,
    repo_url: str | None = None,
    ref: str | None = None,
) -> dict[str, Any]:
    """Check remote head and install it when newer, with lock, cooldown and rollback."""
    data = Path(data_dir) if data_dir is not None else paths.data_dir()
    root = Path(config_root) if config_root is not None else paths.config_dir()
    state = Path(state_dir) if state_dir is not None else paths.state_dir()
    try:
        cfg = config.load_config(root)
    except ConfigError as exc:
        raise UpdateError(_sanitize(str(exc))) from None
    settings = cfg.get("update", {})
    if auto and not bool(settings.get("auto", True)):
        return {"status": "disabled"}
    repo = repo_url or settings.get("repo_url") or ""
    ref_name = ref or settings.get("ref") or "refs/heads/main"
    interval_hours = settings.get("check_interval_hours", 6)
    now = time.time()
    if auto and _cooldown_active(state, interval_hours, now):
        return {
            "status": "skipped",
            "reason": "cooldown",
            "installed": _installed_sha(data) or None,
        }

    lock = _acquire_lock(state)
    if lock is None:
        return {
            "status": "skipped",
            "reason": "locked",
            "installed": _installed_sha(data) or None,
        }
    lock_path, lock_token = lock

    old_metadata = read_install_metadata(data)
    installed = _installed_sha(data) or None
    switched = False
    remote: str | None = None
    try:
        try:
            _write_update_state(
                state,
                {"last_check": now, "installed": installed},
            )
        except OSError:
            pass
        remote = github_head_sha(repo, ref_name)
        try:
            _write_update_state(
                state,
                {
                    "last_check": now,
                    "remote": remote,
                    "installed": installed,
                },
            )
        except OSError:
            pass
        if installed == remote:
            journal.append_event(
                state,
                {
                    "type": "update",
                    "status": "current",
                    "installed": installed,
                    "remote": remote,
                },
            )
            return {"status": "current", "installed": installed, "remote": remote}

        work_dir = Path(tempfile.mkdtemp(prefix="update-tmp-", dir=str(state)))
        try:
            archive_root = download_archive(remote, repo, work_dir / "archive")
            source_package = archive_root / "src" / "notify_mcp"
            version_dir = install_tree(source_package, data / "versions", remote)
            smoke_check(version_dir)
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)

        switch_current(data, remote, previous_sha=installed)
        switched = True
        install_skill(version_dir / "notify_mcp", Path.home())
        _prune_versions(data / "versions", {remote, installed or ""})
        new_version = _package_version(version_dir) or None
        event: dict[str, Any] = {
            "type": "update",
            "status": "updated",
            "from": installed,
            "to": remote,
            "previous": installed,
        }
        if new_version:
            event["version"] = new_version
        journal.append_event(state, event)
        result: dict[str, Any] = {
            "status": "updated",
            "installed": remote,
            "previous": installed,
            "remote": remote,
        }
        if new_version:
            result["version"] = new_version
        return result
    except Exception as exc:  # noqa: BLE001 - all update failures roll back
        if switched:
            _restore_current(data, installed, old_metadata)
        message = _sanitize(str(exc).strip() or type(exc).__name__)
        try:
            journal.append_event(
                state,
                {
                    "type": "update_failed",
                    "error": message,
                    "from": installed,
                    "remote": remote,
                },
            )
        except Exception:  # noqa: BLE001 - journal failure must not mask error
            pass
        raise UpdateError(message) from None
    finally:
        _release_lock(lock_path, lock_token)


def maybe_spawn_auto_update() -> None:
    """Spawn a detached auto update when enabled, due and installed."""
    try:
        try:
            cfg = config.load_config(paths.config_dir())
        except Exception:  # noqa: BLE001 - update hint must never break startup
            return
        settings = cfg.get("update", {})
        if not bool(settings.get("auto", True)):
            return
        data = paths.data_dir()
        if not (_read_current(data) or read_install_metadata(data).get("sha")):
            return
        state = paths.state_dir()
        interval_hours = settings.get("check_interval_hours", 6)
        if _cooldown_active(state, interval_hours, time.time()):
            return
        try:
            lock_mtime = (state / "update.lock").stat().st_mtime
        except FileNotFoundError:
            lock_mtime = None
        except OSError:
            return
        if (
            lock_mtime is not None
            and time.time() - lock_mtime <= _LOCK_STALE_SECONDS
        ):
            return
        env = os.environ.copy()
        try:
            package_root = str(Path(__file__).resolve().parent.parent)
            previous = env.get("PYTHONPATH", "")
            env["PYTHONPATH"] = (
                package_root + (os.pathsep + previous if previous else "")
            )
        except Exception:  # noqa: BLE001 - environment copy is best effort
            pass
        command = [sys.executable, "-m", "notify_mcp", "update", "--auto"]
        kwargs: dict[str, Any] = {
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
            "env": env,
            "close_fds": True,
        }
        if _is_windows():
            kwargs["creationflags"] = getattr(
                subprocess, "DETACHED_PROCESS", 0
            ) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        else:
            kwargs["start_new_session"] = True
        subprocess.Popen(command, **kwargs)
    except Exception:  # noqa: BLE001 - spawn errors are always swallowed
        return
