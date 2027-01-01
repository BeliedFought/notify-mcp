#!/usr/bin/env python3
"""Mandatory prerequisite gate shared by the sync skills (spec_sync_preflight.md).

The gate checks the tool set before a skill touches a repository and installs a
missing Arch package through the file askpass (project_standards.md 05.04, level 3)
in one batched sudo call. A missing tool stops the run before any git operation.
The askpass secret and the wrapper are required only when the gate must elevate;
when every tool is present they are warnings, because nothing is installed.

The module is imported by the entry scripts, so nothing runs on import; the CLI
runs only under ``if __name__ == "__main__"``.
"""

import argparse
import atexit
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True

from agent_output import say  # noqa: E402  # local helper, path set above

TOOLS = {"git": "git", "python3": "python", "whoami": "coreutils", "hostname": "inetutils"}
WRAPPER = Path.home() / ".local/bin/sudo-askpass.sh"
PASS_FILE = Path.home() / ".config/sudo-pass"
OVERRIDES = Path("doc/specs/overrides.md")
PACKAGED = Path(__file__).resolve().parent / "sudo-askpass.sh"
SUDO_PROMPT = "Password: "

_attempted = False


def err(message: str) -> None:
    """Print one diagnostic to stderr; preflight must continue after a refused route."""
    print(f"error: {message}", file=sys.stderr)


def missing_tools() -> list[str]:
    """Tools from TOOLS that are not on PATH."""
    return [tool for tool in TOOLS if shutil.which(tool) is None]


def check_secret() -> str | None:
    """None when the secret file is valid, otherwise the reason it is not.

    The file is inspected with stat only; its content is never read, printed, copied
    or created.
    """
    if PASS_FILE.is_symlink():
        return "it is a symlink"
    if not PASS_FILE.exists():
        return "the file is absent"
    try:
        status = PASS_FILE.stat()
    except OSError as exc:
        return f"it is not accessible ({exc.strerror})"
    if not PASS_FILE.is_file():
        return "it is not a regular file"
    if status.st_size == 0:
        return "the file is empty"
    if status.st_size > 4096:
        return f"it is {status.st_size} bytes, above the 4096 byte limit"
    if status.st_uid != os.getuid():
        return f"it is owned by uid {status.st_uid}, not by the current user"
    mode = status.st_mode & 0o777
    if mode != 0o600:
        return f"it has mode {mode:04o}, expected 0600"
    return None


def wrapper_mode(path: Path) -> str | None:
    """Octal mode of a wrapper file, None when it cannot be read."""
    try:
        return f"{path.stat().st_mode & 0o777:04o}"
    except OSError:
        return None


def wrapper_mode_ok(path: Path) -> bool:
    """True when the wrapper grants no group or world access (mode 0700)."""
    try:
        return (path.stat().st_mode & 0o077) == 0
    except OSError:
        return False


def resolve_askpass() -> Path | None:
    """Resolve the askpass route: SUDO_ASKPASS, the shared wrapper, the packaged copy.

    The shared wrapper must be executable and mode 0700 (spec_sync_preflight.md 3).
    The same mode rule applies to a `SUDO_ASKPASS` script: sudo executes either
    route with the user's privileges and it reads the 0600 secret, so a wrapper
    open to the group or the world is refused.
    """
    configured = os.environ.get("SUDO_ASKPASS", "").strip()
    if configured:
        path = Path(configured).expanduser()
        if path.is_file() and os.access(path, os.X_OK):
            # The mode rule is not specific to the shared wrapper: an askpass
            # script open to the group or the world reads the 0600 secret on
            # behalf of any local user, so every route is checked the same way.
            if wrapper_mode_ok(path):
                return path
            err(f"{path} has mode {wrapper_mode(path)}, expected 0700; refused")
        else:
            err(f"SUDO_ASKPASS is not an executable file: {path}")
    if WRAPPER.is_file() and os.access(WRAPPER, os.X_OK):
        if wrapper_mode_ok(WRAPPER):
            return WRAPPER
        err(f"{WRAPPER} has mode {wrapper_mode(WRAPPER)}, expected 0700; refused")
    if PACKAGED.is_file():
        return PACKAGED
    return None


def install_wrapper() -> Path:
    """Install the packaged wrapper to WRAPPER with mode 0700; never overwrite one."""
    if WRAPPER.exists() or WRAPPER.is_symlink():
        return WRAPPER
    if not PACKAGED.is_file():
        raise FileNotFoundError(f"packaged wrapper not found: {PACKAGED}")
    WRAPPER.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(PACKAGED, WRAPPER)
    WRAPPER.chmod(0o700)
    return WRAPPER


def override_row(skill: str) -> bool:
    """True when OVERRIDES holds the level 3 row of the skill."""
    try:
        text = OVERRIDES.read_text(encoding="utf-8")
    except OSError:
        return False
    pattern = rf"^\|\s*{re.escape(skill)}\s*\|\s*3\s*\|"
    return re.search(pattern, text, re.MULTILINE) is not None


def manual_command(packages: list[str]) -> str:
    """Manual install command printed when the gate refuses to elevate."""
    return "sudo pacman -S --needed " + " ".join(packages)


def attempt_marker() -> Path:
    """Single-attempt marker in XDG_RUNTIME_DIR or the temporary directory."""
    base = os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()
    return Path(base) / f"sync-preflight-askpass-{os.getuid()}"


def _claim_attempt(marker: Path) -> bool:
    """Claim the marker for this run; a live marker from another run refuses it.

    The marker stays for the life of the process and is removed at exit, so a second
    elevation attempt in the same run is refused by the marker as well as by the
    in-process flag. A marker left by a dead process is replaced.
    """
    if marker.exists():
        try:
            pid = int(marker.read_text(encoding="utf-8").split()[0])
        except (OSError, ValueError, IndexError):
            pid = 0
        if pid and pid != os.getpid():
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                pid = 0
            except OSError:
                pass
        if pid:
            return False
        try:
            marker.unlink()
        except OSError:
            return False
    try:
        descriptor = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except OSError:
        return False
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(f"{os.getpid()}\n")
    atexit.register(_release_attempt, marker)
    return True


def _release_attempt(marker: Path) -> None:
    """Remove the single-attempt marker at process exit."""
    try:
        marker.unlink()
    except OSError:
        pass


def _install_packages(packages: list[str], askpass: Path, skill: str) -> int:
    """Elevation primitive: one batched sudo pacman call; return its exit code.

    Private on purpose. Every call re-asserts the three guards here, so no importer
    can reach sudo through this module without them: pacman exists, sudo exists and
    the level 3 override row for the skill is present.
    """
    global _attempted

    if shutil.which("pacman") is None:
        err("pacman is required; this gate supports Arch only")
        return 1
    if shutil.which("sudo") is None:
        err("sudo is required to install packages")
        return 1
    if not override_row(skill):
        err(
            f"{OVERRIDES} has no level 3 row for {skill} (expected `| {skill} | 3 |`); "
            "elevation refused"
        )
        return 1

    if _attempted:
        err("a second elevation attempt in the same run is refused")
        return 1
    _attempted = True

    marker = attempt_marker()
    if not _claim_attempt(marker):
        err(f"another preflight holds the single-attempt marker: {marker}")
        return 1

    command = [
        "sudo",
        "-k",
        "-A",
        "-p",
        SUDO_PROMPT,
        "pacman",
        "-S",
        "--needed",
        "--noconfirm",
        *packages,
    ]
    say("Preflight", " ".join(command))
    environment = dict(os.environ, SUDO_ASKPASS=str(askpass))
    try:
        result = subprocess.run(command, env=environment, check=False, timeout=900)
    except subprocess.TimeoutExpired:
        err("pacman did not finish within 900 seconds; the attempt is not retried")
        return 1
    except OSError as exc:
        err(f"cannot run sudo ({exc.strerror}); the attempt is not retried")
        return 1
    if result.returncode != 0:
        err("a non-zero exit can come from a stale database; `sudo pacman -Sy` refreshes it")
    return result.returncode


def _report_secret(reason: str) -> None:
    """Print the secret failure and the manual provisioning instruction."""
    err(f"{PASS_FILE} is unusable: {reason}")
    err("provision the secret with the `secret --set sudo` command when a tool provides it")
    err(f"otherwise create {PASS_FILE} manually, one line, mode 0600, owned by the current user")


def ensure(skill: str, allow_install: bool = True) -> None:
    """Verify the prerequisites; raise SystemExit(1) when an install is impossible.

    A missing tool always stops the run before any git operation. The secret and the
    wrapper are hard stops only on the elevation path: when every tool is present,
    nothing is installed and nothing elevates, so an unusable secret or an unresolved
    wrapper is a warning. The override row is checked only there too, so a complete
    environment and the read-only CLI never depend on doc/specs/overrides.md.
    """
    missing = missing_tools()
    secret_reason = check_secret()
    askpass = resolve_askpass()

    if not missing:
        if secret_reason is None and askpass is not None:
            say("Preflight", f"prerequisites present for {skill}")
            return
        if secret_reason is not None:
            say(
                "Warning",
                f"{PASS_FILE} is unusable: {secret_reason}; nothing is installed, "
                "so this is a warning",
            )
        if askpass is None:
            say(
                "Warning",
                "no usable askpass wrapper: SUDO_ASKPASS is unset, "
                f"{WRAPPER} is absent or not mode 0700, and {PACKAGED} is absent; "
                "nothing is installed, so this is a warning"
            )
        say("Warning", f"all tools present for {skill}; no elevation is needed")
        return

    for tool in missing:
        err(f"{tool} is missing (package {TOOLS[tool]})")
    packages = sorted({TOOLS[tool] for tool in missing})
    manual = manual_command(packages)

    if not allow_install:
        err(f"this mode installs nothing; run manually: {manual}")
        raise SystemExit(1)

    if secret_reason is not None:
        _report_secret(secret_reason)
        err(f"manual command after provisioning the secret: {manual}")
        raise SystemExit(1)

    if askpass is None:
        err(
            f"no usable askpass wrapper: set SUDO_ASKPASS, install {WRAPPER} with mode 0700 "
            f"from {PACKAGED}, or restore the packaged copy"
        )
        err(f"manual command: {manual}")
        raise SystemExit(1)

    if shutil.which("pacman") is None:
        err("pacman is required; this gate supports Arch only")
        err(f"manual command: {manual}")
        raise SystemExit(1)

    if shutil.which("sudo") is None:
        err("sudo is required to install packages")
        err(f"manual command: {manual}")
        raise SystemExit(1)

    if not override_row(skill):
        err(
            f"{OVERRIDES} has no level 3 row for {skill} (expected `| {skill} | 3 |`); "
            "elevation refused"
        )
        err(f"manual command: {manual}")
        raise SystemExit(1)

    if askpass == PACKAGED:
        try:
            askpass = install_wrapper()
        except OSError as exc:
            err(f"cannot install the askpass wrapper: {exc}")
            err(f"manual command: {manual}")
            raise SystemExit(1) from None
        if not (askpass.is_file() and os.access(askpass, os.X_OK)):
            err(
                f"{askpass} exists but is not executable; "
                "fix its mode to 0700 without overwriting it"
            )
            err(f"manual command: {manual}")
            raise SystemExit(1)
        if not wrapper_mode_ok(askpass):
            err(
                f"{askpass} has mode {wrapper_mode(askpass)}, expected 0700; "
                "fix the mode without overwriting the file"
            )
            err(f"manual command: {manual}")
            raise SystemExit(1)
        say("Preflight", f"askpass wrapper ready at {askpass}")

    say(
        "Preflight",
        f"installing {', '.join(packages)} with one pacman call "
        "through the file askpass",
    )
    code = _install_packages(packages, askpass, skill)
    if code != 0:
        err(f"pacman exited with code {code}; the attempt is not retried")
        err(f"manual command: {manual}")
        raise SystemExit(1)

    still_missing = missing_tools()
    if still_missing:
        for tool in still_missing:
            err(f"{tool} is still missing after the install (package {TOOLS[tool]})")
        err("the install is partial; the run stops before any git operation")
        raise SystemExit(1)

    say("Preflight", f"installed {', '.join(packages)}; prerequisites present for {skill}")


def check_report() -> int:
    """Report the prerequisite state on stdout.

    The exit code depends on the tool set only: the secret and the wrapper are
    warnings here, because this mode never elevates and installs nothing.
    """
    say("Preflight", "prerequisite report, nothing is installed by this mode")

    missing = missing_tools()
    for tool, package in TOOLS.items():
        if tool in missing:
            say("Tool", f"{tool} missing (package {package})")
        else:
            say("Tool", f"{tool} present")

    secret_reason = check_secret()
    if secret_reason is None:
        say("Secret", f"valid ({PASS_FILE}, mode 0600)")
    else:
        say(
            "Warning",
            f"secret unusable: {secret_reason} ({PASS_FILE}); an install would stop here",
        )

    askpass = resolve_askpass()
    if askpass is None:
        say(
            "Warning",
            f"askpass none (SUDO_ASKPASS, {WRAPPER}, {PACKAGED}); "
            "an install would stop here",
        )
    else:
        say("Askpass", f"{askpass} (mode {wrapper_mode(askpass)})")
    if askpass != WRAPPER and WRAPPER.exists() and not wrapper_mode_ok(WRAPPER):
        say("Warning", f"shared {WRAPPER} has mode {wrapper_mode(WRAPPER)}, expected 0700")

    if missing:
        err(f"result: {len(missing)} tool(s) missing; an install is required")
        return 1
    say("Preflight", "all tools present, no elevation is needed")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="preflight.py",
        description="Mandatory prerequisite gate for the sync skills (spec_sync_preflight.md).",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="report the prerequisite state and exit; never installs and never elevates",
    )
    parser.parse_args(argv)
    return check_report()


if __name__ == "__main__":
    raise SystemExit(main())
