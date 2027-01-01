#!/usr/bin/env python3
"""
First-time package installation script (run/deploy/install.py).

Installs the CLI tool into an isolated uv environment and initializes the
user configuration directory (APP_DIR, mode 0700) with config.ini, .env (mode
0600), and translations.json; materializes the packaged skills of the tool into
~/.agents/skills/<name>/ under a per-file manifest at APP_DIR/state/
packaged-skills.json. Supports `--dry-run` to validate inputs and print the
planned actions without mutation.

Substitute platform-specific constants (<OS_CONFIG_ENV>, <OS_CONFIG_DEFAULT>,
<UV_INSTALL_HINT>, <PATH_HINT>, and TOOL_NAME) according to the target OS
overlay standard (deploy_lin_standards.md or deploy_win_standards.md); an
unsubstituted constant stops the script with exit code 1.

The same file runs from the repository (run/deploy/, source "." with
pyproject.toml) and from the unpacked Windows archive (archive root, source
dist/<wheel>): the script detects the layout, so package.py copies it with the
constants substituted and no other change (deploy_win_standards.md, 04.01).
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

# AI-AGENT DIAGNOSTIC BLOCK (standard deploy_standards.md, 03.02)
# Activation: the user tags this file without explanation.
# Check: `uv tool list` contains TOOL_NAME in the first column;
# installed sources match the repository.
# Result: install when missing, update when stale, report "up to date" otherwise.
# Concrete platform commands: deploy_lin_standards.md / deploy_win_standards.md.

# Platform constants: replace placeholders using the target OS overlay table
SCRIPT_DIR = Path(__file__).resolve().parent
# Repository deploy (run/deploy/install.py): the root is two levels up and holds
# pyproject.toml. Archive: the script sits in the archive root next to dist/.
_REPO_ROOT = SCRIPT_DIR.parents[1] if len(SCRIPT_DIR.parents) > 1 else SCRIPT_DIR
ARCHIVE = not (_REPO_ROOT / "pyproject.toml").is_file()
PROJECT_ROOT = SCRIPT_DIR if ARCHIVE else _REPO_ROOT
TOOL_NAME = "tool-name"
APP_DIR = (
    Path(os.environ.get("<OS_CONFIG_ENV>", "<OS_CONFIG_DEFAULT>")).expanduser()
    / TOOL_NAME
)
UV_INSTALL_HINT = "<UV_INSTALL_HINT>"
PATH_HINT = "<PATH_HINT>"

# Packaged skills (skill_anthropic_standards.md, 03.07): source tree, target
# root and the per-file manifest in the machine state of the tool.
SKILL_SOURCE_DIR = Path("src") / "data" / "skills"
SKILLS_TARGET_ROOT = Path.home() / ".agents" / "skills"
MANIFEST_PATH = Path("state") / "packaged-skills.json"
_SKILL_EXCLUDED_PARTS = ("__pycache__",)
_SKILL_EXCLUDED_SUFFIXES = (".pyc", ".pyo")


def _script_ref(name: str) -> str:
    """Repository-relative reference to a sibling deploy script, or its file name in the archive."""
    if ARCHIVE:
        return name
    try:
        return (SCRIPT_DIR / name).resolve().relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return name


def _parse_args() -> bool:
    """Return True for --dry-run; reject any other argument with exit code 2."""
    args = sys.argv[1:]
    if not args:
        return False
    if args == ["--dry-run"]:
        return True
    print(f"Usage: python {_script_ref(Path(__file__).name)} [--dry-run]", flush=True)
    sys.exit(2)


def _check_constants() -> None:
    """Exit 1 when a template constant was left unsubstituted."""
    problems = []
    if TOOL_NAME == "tool-name" or "<" in TOOL_NAME or ">" in TOOL_NAME:
        problems.append("TOOL_NAME")
    text_app_dir = str(APP_DIR)
    if not APP_DIR.is_absolute() or "<" in text_app_dir or ">" in text_app_dir:
        problems.append("APP_DIR")
    for label, value in (("UV_INSTALL_HINT", UV_INSTALL_HINT), ("PATH_HINT", PATH_HINT)):
        if "<" in value or ">" in value:
            problems.append(label)
    if problems:
        print(f"Template constants not substituted: {', '.join(problems)}", flush=True)
        sys.exit(1)


def _check_uv() -> None:
    """Ensure uv is available on PATH."""
    if not shutil.which("uv"):
        print(f"uv not found. {UV_INSTALL_HINT}", flush=True)
        sys.exit(1)


def _install_source() -> str | None:
    """Install source: the repository itself, or the single wheel in dist/ of the archive."""
    if not ARCHIVE:
        return "."
    dist = SCRIPT_DIR / "dist"
    wheels = sorted(dist.glob("*.whl")) if dist.is_dir() else []
    return str(wheels[0]) if wheels else None


def _check_install_source() -> None:
    """Ensure the install source exists: pyproject.toml in the repository, or the wheel."""
    if ARCHIVE:
        source = _install_source()
        if source is None:
            print("Wheel not found in dist/ of the archive", flush=True)
            sys.exit(1)
        return
    pyproject_path = PROJECT_ROOT / "pyproject.toml"
    if not pyproject_path.exists():
        print("pyproject.toml not found in the project root", flush=True)
        sys.exit(1)
    try:
        tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        print(f"Cannot read pyproject.toml: {exc}", flush=True)
        sys.exit(1)


def _check_sources() -> None:
    """Ensure the mandatory templates exist; a missing one is a precondition error."""
    missing = [
        str(path)
        for path in (PROJECT_ROOT / "config" / "config.ini.example", PROJECT_ROOT / ".env.example")
        if not path.is_file()
    ]
    if missing:
        print(f"Template not found: {', '.join(missing)}", flush=True)
        sys.exit(1)


def _ensure_data_dirs() -> None:
    """Create the application directory (mode 0700) with config/ and log/."""
    _make_private_dir(APP_DIR)
    for name in ("config", "log"):
        _make_private_dir(APP_DIR / name)


def _make_private_dir(path: Path) -> None:
    """Create a directory readable by the owner only (POSIX); keep an existing one."""
    if os.name == "posix":
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.chmod(0o700)
    else:
        path.mkdir(parents=True, exist_ok=True)


def _copy_if_missing(src: Path, dst: Path) -> None:
    """Copy template file src to dst only if dst does not already exist."""
    if dst.exists():
        return
    shutil.copy2(src, dst)


def _copy_translations() -> None:
    """Copy translations.json from the install source into APP_DIR/config/ when it exists."""
    src = PROJECT_ROOT / "config" / "translations.json"
    if not src.is_file():
        return
    shutil.copy2(src, APP_DIR / "config" / "translations.json")


def _is_tool_installed(tool_output: str | None = None) -> bool:
    """
    Check whether TOOL_NAME is installed according to `uv tool list`.

    Matches only the exact package name in the first column of non-indented
    lines (ignoring indented `- binary` lines and substring matches).
    """
    if tool_output is None:
        result = subprocess.run(
            ["uv", "tool", "list"], capture_output=True, text=True, check=False
        )
        tool_output = result.stdout
    return any(
        line and not line[0].isspace() and line.split()[0] == TOOL_NAME
        for line in tool_output.splitlines()
    )


def _sha256(data: bytes) -> str:
    """Hex digest of the packaged bytes."""
    return hashlib.sha256(data).hexdigest()


def _file_sha256(path: Path) -> str:
    """Hex digest of a regular file, or an empty string for anything else."""
    if not path.is_file() or path.is_symlink():
        return ""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _atomic_write_bytes(path: Path, data: bytes, mode: int | None = None) -> None:
    """Write bytes to path atomically through a hidden temporary file.

    The temporary file is created in the same directory with the target mode
    (0600 for a file with secrets), flushed and fsynced, then replaces the
    target; a failed write removes the temporary file. Without an explicit mode
    the existing target mode is kept, else 0644.
    """
    if mode is None:
        mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    # A hidden temporary file in the same directory; a hidden target keeps its own dot.
    tmp_name = f"{path.name}.tmp" if path.name.startswith(".") else f".{path.name}.tmp"
    tmp = path.with_name(tmp_name)
    if tmp.exists():
        tmp.unlink()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        tmp.replace(path)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


def _packaged_skill_files() -> dict[str, list[tuple[str, int, bytes]]]:
    """Packaged skill files by skill name: (relative path, mode, bytes).

    Repository deploy reads PROJECT_ROOT/src/data/skills/<name>/; the archive
    reads the same tree from the single wheel in dist/. Bytecode artifacts
    are excluded.
    """
    source_root = PROJECT_ROOT / SKILL_SOURCE_DIR
    skills: dict[str, list[tuple[str, int, bytes]]] = {}
    if source_root.is_dir():
        for skill_dir in sorted(item for item in source_root.iterdir() if item.is_dir()):
            files = []
            for path in sorted(skill_dir.rglob("*")):
                relative = path.relative_to(skill_dir)
                if (
                    not path.is_file()
                    or any(part in _SKILL_EXCLUDED_PARTS for part in relative.parts)
                    or path.suffix in _SKILL_EXCLUDED_SUFFIXES
                ):
                    continue
                mode = 0o755 if path.stat().st_mode & 0o111 else 0o644
                files.append((relative.as_posix(), mode, path.read_bytes()))
            if files:
                skills[skill_dir.name] = files
        return skills
    if not ARCHIVE:
        return skills
    wheel = _install_source()
    if not wheel:
        return skills
    with zipfile.ZipFile(wheel) as archive:
        names = [name for name in archive.namelist() if "/data/skills/" in name]
        for name in names:
            head, _, tail = name.partition("/data/skills/")
            skill_name, _, relative = tail.partition("/")
            if not skill_name or not relative or relative.endswith("/"):
                continue
            if any(part in _SKILL_EXCLUDED_PARTS for part in relative.split("/")):
                continue
            if Path(relative).suffix in _SKILL_EXCLUDED_SUFFIXES:
                continue
            info = archive.getinfo(name)
            mode = 0o755 if info.external_attr >> 16 & 0o111 else 0o644
            skills.setdefault(skill_name, []).append((relative, mode, archive.read(name)))
    for files in skills.values():
        files.sort()
    return skills


def _sync_packaged_skills(dry_run: bool = False) -> None:
    """Materialize the packaged skills under the per-file manifest.

    A target file with no manifest entry is user-owned; a target file whose
    hash differs from the manifest entry is user-modified: both are preserved
    and reported as conflicts. An unchanged package-owned file is replaced when
    the packaged bytes differ; an absent package-owned file is recreated.
    """
    skills = _packaged_skill_files()
    if not skills:
        return
    manifest_path = APP_DIR / MANIFEST_PATH
    manifest: dict = (
        json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
    )
    written = 0
    conflicts: list[str] = []
    new_manifest: dict[str, dict[str, dict[str, str]]] = {}
    for name, files in skills.items():
        target_root = SKILLS_TARGET_ROOT / name
        previous = manifest.get(name) if isinstance(manifest.get(name), dict) else {}
        entries: dict[str, dict[str, str]] = {}
        for relative, mode, data in files:
            target = target_root / relative
            digest = _sha256(data)
            entry = {"sha256": digest, "mode": f"{mode:04o}"}
            prior = previous.get(relative)
            if target.exists() or target.is_symlink():
                installed = _file_sha256(target)
                if not isinstance(prior, dict) or installed != prior.get("sha256"):
                    conflicts.append(f"{name}/{relative}")
                    if isinstance(prior, dict):
                        entries[relative] = prior
                    continue
                if installed == digest:
                    entries[relative] = entry
                    continue
            if not dry_run:
                _atomic_write_bytes(target, data, mode)
            written += 1
            entries[relative] = entry
        new_manifest[name] = entries
    for conflict in conflicts:
        print(f"Packaged skill file preserved (user-owned or modified): {conflict}", flush=True)
    counts = f"{len(skills)} skill(s), {written} file(s), {len(conflicts)} conflict(s)"
    if dry_run:
        print(f"dry-run: would materialize packaged skills: {counts}", flush=True)
        return
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(new_manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"Packaged skills materialized: {counts}", flush=True)


def _print_dry_run() -> None:
    """Print the planned installation actions without mutating anything."""
    print(f"dry-run: would install package {TOOL_NAME} from {_install_source()}", flush=True)
    print(f"dry-run: would create {APP_DIR} (mode 0700) with config/ and log/", flush=True)
    print(
        f"dry-run: would copy config/config.ini.example to "
        f"{APP_DIR / 'config' / 'config.ini'} when missing",
        flush=True,
    )
    print(
        f"dry-run: would copy .env.example to {APP_DIR / '.env'} when missing "
        "and set mode 0600",
        flush=True,
    )
    if (PROJECT_ROOT / "config" / "translations.json").is_file():
        print(
            f"dry-run: would copy translations.json to "
            f"{APP_DIR / 'config' / 'translations.json'}",
            flush=True,
        )
    _sync_packaged_skills(dry_run=True)
    print("dry-run: no changes made", flush=True)


def main() -> None:
    """Run first-time tool installation."""
    dry_run = _parse_args()
    _check_constants()
    _check_uv()
    _check_install_source()
    _check_sources()
    if _is_tool_installed():
        print(
            f"Package '{TOOL_NAME}' is already installed. "
            f"To update: python {_script_ref('update.py')}",
            flush=True,
        )
        return
    if dry_run:
        _print_dry_run()
        return
    try:
        subprocess.run(
            ["uv", "tool", "install", _install_source() or "."],
            cwd=SCRIPT_DIR if ARCHIVE else PROJECT_ROOT,
            check=True,
        )
    except subprocess.CalledProcessError as exc:
        print(f"Package installation failed: {exc}", flush=True)
        sys.exit(1)
    _ensure_data_dirs()
    _copy_if_missing(
        PROJECT_ROOT / "config" / "config.ini.example",
        APP_DIR / "config" / "config.ini",
    )
    _copy_if_missing(PROJECT_ROOT / ".env.example", APP_DIR / ".env")
    # Set 0600 permissions on .env upon creation and after any update
    env_file = APP_DIR / ".env"
    if env_file.exists() and os.name == "posix":
        env_file.chmod(0o600)
    _copy_translations()
    _sync_packaged_skills()
    cmd_path = shutil.which(TOOL_NAME)
    if cmd_path:
        print(f"Command '{TOOL_NAME}' is available: {cmd_path}", flush=True)
    else:
        print(
            f"Command installed but not found in PATH. "
            f"Add {PATH_HINT} to PATH or restart the shell",
            flush=True,
        )


if __name__ == "__main__":
    main()
