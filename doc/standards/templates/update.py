#!/usr/bin/env python3
"""
Package update and configuration migration script (run/deploy/update.py).

Synchronizes the version across pyproject.toml, config/config.ini, and
config/config.ini.example (repository deploy only); cleans the uv cache for
the package; reinstalls the package via `uv tool install <source> --force`;
updates translations.json; migrates production config.ini and .env while
preserving user values and creating timestamped backups; and updates the
packaged skills of the tool under the per-file manifest at
APP_DIR/state/packaged-skills.json. Supports `--dry-run` to validate inputs and
print the planned actions without mutation.

Substitute platform-specific constants (<OS_CONFIG_ENV>, <OS_CONFIG_DEFAULT>,
<UV_INSTALL_HINT>, <PATH_HINT>, and TOOL_NAME) according to the target OS
overlay standard (deploy_lin_standards.md or deploy_win_standards.md); an
unsubstituted constant stops the script with exit code 1.

The same file runs from the repository (run/deploy/, source "." with
pyproject.toml) and from the unpacked Windows archive (archive root, source
dist/<wheel>): the script detects the layout and skips the repository-bound
stage 0 in the archive (deploy_win_standards.md, 04.01 and 04.04).
"""

import configparser
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
import zipfile
from datetime import datetime
from pathlib import Path

# AI-AGENT DIAGNOSTIC BLOCK (standard deploy_standards.md, 03.02)
# Activation: the user tags this file without explanation.
# Check: `uv tool list` contains TOOL_NAME in the first column;
# installed sources match the repository.
# Result: update when stale, install when missing, report "up to date" otherwise.
# Concrete platform commands: deploy_lin_standards.md / deploy_win_standards.md.

# Platform constants: replace placeholders using the target OS overlay table
SCRIPT_DIR = Path(__file__).resolve().parent
# Repository deploy (run/deploy/update.py): the root is two levels up and holds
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

_BAK_STAMP = "%Y-%m-%d_%H-%M"
_SECTION_RE = re.compile(r"^\[(.+)\]\s*$")
_INI_KEY_RE = re.compile(r"^([^#;=\s][^=]*?)\s*=(.*)$")
_ENV_KEY_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")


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


def _make_parser() -> configparser.ConfigParser:
    """Create a ConfigParser instance that strips inline comments."""
    return configparser.ConfigParser(inline_comment_prefixes=(";", "#"))


def _strip_inline_comment(raw_value: str) -> str:
    """Extract INI value before any inline comment (; or #)."""
    stripped = raw_value.lstrip()
    if stripped.startswith((";", "#")):
        return ""
    return re.split(r"\s+[;#]", stripped, maxsplit=1)[0].strip()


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
        if _install_source() is None:
            print("Wheel not found in dist/ of the archive", flush=True)
            sys.exit(1)
        return
    if not (PROJECT_ROOT / "pyproject.toml").exists():
        print("pyproject.toml not found in the project root", flush=True)
        sys.exit(1)


def _ensure_data_dirs(dry_run: bool = False) -> None:
    """Create application data, config, and log directories."""
    if dry_run:
        print(f"dry-run: would create {APP_DIR} (mode 0700) with config/ and log/", flush=True)
        return
    for directory in (APP_DIR, APP_DIR / "config", APP_DIR / "log"):
        _make_private_dir(directory)


def _make_private_dir(path: Path) -> None:
    """Create a directory readable by the owner only (POSIX); keep an existing one."""
    if os.name == "posix":
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.chmod(0o700)
    else:
        path.mkdir(parents=True, exist_ok=True)


def _copy_translations(dry_run: bool = False) -> None:
    """Copy translations.json from repository into APP_DIR/config/."""
    src = PROJECT_ROOT / "config" / "translations.json"
    if not src.is_file():
        return
    target = APP_DIR / "config" / "translations.json"
    if dry_run:
        print(f"dry-run: would copy translations.json to {target}", flush=True)
        return
    shutil.copy2(src, target)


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


def _pyproject_meta() -> tuple[str, str]:
    """Read [project] name and version from pyproject.toml using tomllib."""
    pyproject_path = PROJECT_ROOT / "pyproject.toml"
    if not pyproject_path.exists():
        return TOOL_NAME, "dev"
    text = pyproject_path.read_text(encoding="utf-8")
    try:
        data = tomllib.loads(text)
        project = data.get("project", {})
        if isinstance(project, dict):
            name = str(project.get("name") or TOOL_NAME)
            version = str(project.get("version") or "dev")
            return name, version
    except tomllib.TOMLDecodeError:
        pass
    name_match = re.search(r'^name\s*=\s*"([^"]+)"', text, re.MULTILINE)
    ver_match = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
    return (
        name_match.group(1) if name_match else TOOL_NAME,
        ver_match.group(1) if ver_match else "dev",
    )


def _pyproject_version() -> str:
    """Return [project] version from pyproject.toml."""
    _, version = _pyproject_meta()
    return version


def _semver_key(value: str) -> tuple[int, ...] | None:
    """Parse numeric SemVer string 'X.Y.Z' into an integer tuple for comparison."""
    parts = value.strip().split(".")
    if not parts or not all(part.isdigit() for part in parts):
        return None
    return tuple(int(part) for part in parts)


def _with_app_values(text: str, name: str, version: str) -> str:
    """
    Return INI text with [app] name and version set to the provided values.

    If [app] exists but is missing name or version, inserts the missing keys
    at the end of the [app] section. If [app] is absent altogether, prepends
    an [app] section with name and version.
    """
    out: list[str] = []
    section = ""
    saw_app = False
    wrote_name = False
    wrote_version = False

    def _flush_missing_app_keys() -> None:
        nonlocal wrote_name, wrote_version
        if wrote_name and wrote_version:
            return
        trailing_blanks: list[str] = []
        while out and not out[-1].strip():
            trailing_blanks.append(out.pop())
        if not wrote_name:
            out.append(f"name = {name}")
            wrote_name = True
        if not wrote_version:
            out.append(f"version = {version}")
            wrote_version = True
        while trailing_blanks:
            out.append(trailing_blanks.pop())

    for line in text.splitlines():
        section_match = _SECTION_RE.match(line.strip())
        if section_match:
            if section == "app":
                _flush_missing_app_keys()
            section = section_match.group(1).strip()
            if section == "app":
                saw_app = True
            out.append(line)
            continue
        key_match = _INI_KEY_RE.match(line)
        if key_match and section == "app":
            key = key_match.group(1).strip()
            if key == "name":
                out.append(f"name = {name}")
                wrote_name = True
                continue
            if key == "version":
                out.append(f"version = {version}")
                wrote_version = True
                continue
        out.append(line)

    if section == "app":
        _flush_missing_app_keys()

    if not saw_app:
        prefix = [
            "[app]",
            f"name = {name}",
            f"version = {version}",
        ]
        if out and out[0].strip():
            prefix.append("")
        out = prefix + out

    return "\n".join(out) + "\n"


def _with_version(text: str, version: str) -> str:
    """Return INI text with only the [app] version replaced; every other line stays as is."""
    out: list[str] = []
    section = ""
    wrote = False
    for line in text.splitlines():
        section_match = _SECTION_RE.match(line.strip())
        if section_match:
            section = section_match.group(1).strip()
            out.append(line)
            continue
        key_match = _INI_KEY_RE.match(line)
        if key_match and section == "app" and key_match.group(1).strip() == "version":
            out.append(f"version = {version}")
            wrote = True
            continue
        out.append(line)
    if not wrote and section == "app":
        out.append(f"version = {version}")
    return "\n".join(out) + "\n"


def _read_app_info() -> tuple[str, str]:
    """Read application name and version from config.ini, config.ini.example, or pyproject.toml."""
    default_name, default_version = _pyproject_meta()
    parser = _make_parser()
    for candidate in (
        PROJECT_ROOT / "config" / "config.ini",
        PROJECT_ROOT / "config" / "config.ini.example",
    ):
        if candidate.exists():
            parser.read(candidate, encoding="utf-8")
            if parser.has_section("app"):
                name = parser.get("app", "name", fallback="").strip() or default_name
                version = (
                    parser.get("app", "version", fallback="").strip()
                    or default_version
                )
                return name, version
    return default_name, default_version


def _ensure_dev_config(dry_run: bool = False) -> None:
    """Create dev config/config.ini from config.ini.example if missing."""
    dst = PROJECT_ROOT / "config" / "config.ini"
    src = PROJECT_ROOT / "config" / "config.ini.example"
    if dst.exists() or not src.exists():
        return
    pkg_name, pkg_version = _pyproject_meta()
    text = src.read_text(encoding="utf-8")
    if dry_run:
        print(f"dry-run: would create dev config: {dst}", flush=True)
        return
    dst.write_text(
        _with_app_values(text, pkg_name, pkg_version), encoding="utf-8"
    )
    print(f"Dev config created: {dst}", flush=True)


def _sync_version(dry_run: bool = False) -> None:
    """Raise the version of pyproject.toml, config.ini and config.ini.example to the maximum.

    Only `version` is written, never `name`. A non-numeric version (`dev` and
    similar) in any of the present files skips the whole stage with a message
    naming the files. After a write the lock file is checked read-only.
    """
    pyproject = PROJECT_ROOT / "pyproject.toml"
    ini_paths = [
        PROJECT_ROOT / "config" / "config.ini",
        PROJECT_ROOT / "config" / "config.ini.example",
    ]
    versions: dict[str, str] = {}
    pkg_version = _pyproject_version()
    if pyproject.exists():
        versions["pyproject.toml"] = pkg_version
    for path in ini_paths:
        if path.exists():
            parser = _make_parser()
            parser.read(path, encoding="utf-8")
            if parser.has_section("app"):
                versions[path.name] = parser.get("app", "version", fallback="dev")
    non_numeric = [
        f"{name} ({value})" for name, value in versions.items() if _semver_key(value) is None
    ]
    if non_numeric:
        print(
            "Version synchronization skipped, non-numeric version: "
            + ", ".join(non_numeric),
            flush=True,
        )
        return
    if not versions:
        print("Version synchronization skipped: no version carrier found", flush=True)
        return
    target = max(versions.values(), key=lambda value: _semver_key(value) or ())
    if dry_run:
        print(f"dry-run: would synchronize version to {target}", flush=True)
        return
    if pyproject.exists() and versions.get("pyproject.toml") != target:
        text = pyproject.read_text(encoding="utf-8")
        text = re.sub(
            r'^(version\s*=\s*")[^"]+(")',
            rf"\g<1>{target}\g<2>",
            text,
            count=1,
            flags=re.MULTILINE,
        )
        pyproject.write_text(text, encoding="utf-8")
    for path in ini_paths:
        if not path.exists():
            continue
        parser = _make_parser()
        parser.read(path, encoding="utf-8")
        if parser.get("app", "version", fallback="dev") != target:
            path.write_text(
                _with_version(path.read_text(encoding="utf-8"), target),
                encoding="utf-8",
            )
    print(f"Version synchronized: {target}", flush=True)
    _check_lock(dry_run=False)


def _check_lock(dry_run: bool) -> None:
    """Report whether uv.lock still matches pyproject.toml; the lock file is never written."""
    if not (PROJECT_ROOT / "uv.lock").exists() or not shutil.which("uv"):
        return
    if dry_run:
        print("dry-run: would run uv lock --check after a version write", flush=True)
        return
    result = subprocess.run(
        ["uv", "lock", "--check"], cwd=PROJECT_ROOT, capture_output=True, text=True, check=False
    )
    if result.returncode == 0:
        print("Lock file is current: uv lock --check", flush=True)
    else:
        advice = (result.stderr or result.stdout).strip().splitlines()
        print("Lock file is stale after the version write, run: uv lock", flush=True)
        for line in advice[-2:]:
            print(f"uv: {line}", flush=True)


def _ini_structure(text: str) -> dict[str, set[str]]:
    """Extract mapping of section names to key sets from INI text."""
    structure: dict[str, set[str]] = {}
    section = ""
    for line in text.splitlines():
        section_match = _SECTION_RE.match(line.strip())
        if section_match:
            section = section_match.group(1).strip()
            structure.setdefault(section, set())
            continue
        key_match = _INI_KEY_RE.match(line)
        if key_match and section:
            structure[section].add(key_match.group(1).strip())
    return structure


def _env_keys(text: str) -> list[str]:
    """Extract ordered list of environment variable names from .env text."""
    keys: list[str] = []
    for line in text.splitlines():
        key_match = _ENV_KEY_RE.match(line.strip())
        if key_match:
            keys.append(key_match.group(1))
    return keys


def _rebuild_ini(example_text: str, old_text: str, name: str, version: str) -> str:
    """
    Rebuild config.ini following example_text structure while preserving user values.

    Inline comments on value lines are stripped so values stay clean, and
    [app] name and version are guaranteed to be present and updated.
    """
    old_values: dict[str, dict[str, str]] = {}
    section = ""
    for line in old_text.splitlines():
        section_match = _SECTION_RE.match(line.strip())
        if section_match:
            section = section_match.group(1).strip()
            continue
        key_match = _INI_KEY_RE.match(line)
        if key_match and section:
            old_values.setdefault(section, {})[key_match.group(1).strip()] = (
                _strip_inline_comment(key_match.group(2))
            )
    out: list[str] = []
    section = ""
    for line in example_text.splitlines():
        section_match = _SECTION_RE.match(line.strip())
        if section_match:
            section = section_match.group(1).strip()
            out.append(line)
            continue
        key_match = _INI_KEY_RE.match(line)
        if key_match and section:
            key = key_match.group(1).strip()
            if section == "app" and key in ("name", "version"):
                value = name if key == "name" else version
            elif key in old_values.get(section, {}):
                value = old_values[section][key]
            else:
                value = _strip_inline_comment(key_match.group(2))
            out.append(f"{key} = {value}")
            continue
        out.append(line)
    return _with_app_values("\n".join(out) + "\n", name, version)


def _rebuild_env(example_text: str, old_text: str) -> str:
    """Rebuild .env following example_text keys while preserving existing user secrets."""
    old_values: dict[str, str] = {}
    for line in old_text.splitlines():
        key_match = _ENV_KEY_RE.match(line.strip())
        if key_match:
            old_values[key_match.group(1)] = key_match.group(2).strip()
    out: list[str] = []
    for line in example_text.splitlines():
        key_match = _ENV_KEY_RE.match(line.strip())
        if key_match and key_match.group(1) in old_values:
            out.append(f"{key_match.group(1)}={old_values[key_match.group(1)]}")
        else:
            out.append(line)
    return "\n".join(out) + "\n"


def _backup(path: Path) -> Path:
    """Rename path to a timestamped .bak_YYYY-MM-DD_HH-MM backup file."""
    stamp = datetime.now().strftime(_BAK_STAMP)
    backup = path.with_name(f"{path.name}.bak_{stamp}")
    if backup.exists():
        backup = path.with_name(f"{path.name}.bak_{stamp}-{datetime.now():%S}")
    path.rename(backup)
    return backup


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


def _atomic_write(path: Path, text: str, mode: int | None = None) -> None:
    """Write text to path atomically; pass 0600 for a file with secrets."""
    _atomic_write_bytes(path, text.encode("utf-8"), mode)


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
        for name in [item for item in archive.namelist() if "/data/skills/" in item]:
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
    """Update the packaged skills under the per-file manifest.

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
        print(f"dry-run: would update packaged skills: {counts}", flush=True)
        return
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(new_manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"Packaged skills updated: {counts}", flush=True)


def _migrate_config(dry_run: bool = False) -> None:
    """Migrate production config.ini to match config.ini.example structure."""
    prod = APP_DIR / "config" / "config.ini"
    example = PROJECT_ROOT / "config" / "config.ini.example"
    if not example.exists():
        return
    example_text = example.read_text(encoding="utf-8")
    pkg_name, pkg_version = _pyproject_meta()
    parser = _make_parser()
    parser.read_string(example_text)
    name = parser.get("app", "name", fallback="").strip() or pkg_name
    version = parser.get("app", "version", fallback="").strip() or pkg_version
    if not prod.exists():
        if dry_run:
            print(f"dry-run: would create {prod} from the example", flush=True)
            return
        _atomic_write(prod, _with_app_values(example_text, name, version))
        return
    old_text = prod.read_text(encoding="utf-8")
    if _ini_structure(old_text) == _ini_structure(example_text):
        new_text = _with_app_values(old_text, name, version)
        if new_text != old_text:
            if dry_run:
                print(f"dry-run: would update app values in {prod}", flush=True)
                return
            _atomic_write(prod, new_text)
        return
    old_structure = _ini_structure(old_text)
    new_structure = _ini_structure(example_text)
    added = sorted(
        f"{section}.{key}"
        for section, keys in new_structure.items()
        for key in keys - old_structure.get(section, set())
    )
    removed = sorted(
        f"{section}.{key}"
        for section, keys in old_structure.items()
        for key in keys - new_structure.get(section, set())
    )
    if dry_run:
        print(
            f"dry-run: would migrate {prod} with a timestamped backup",
            flush=True,
        )
        if added:
            print(f"dry-run: new keys: {', '.join(added)}", flush=True)
        if removed:
            print(f"dry-run: keys only in the old file: {', '.join(removed)}", flush=True)
        return
    backup = _backup(prod)
    _atomic_write(prod, _rebuild_ini(example_text, old_text, name, version))
    print(f"Config migrated, backup: {backup.name}", flush=True)
    if added:
        print(f"New keys: {', '.join(added)}", flush=True)
    if removed:
        print(f"Keys only in the old file: {', '.join(removed)}", flush=True)


def _migrate_env(dry_run: bool = False) -> None:
    """Migrate production .env to match .env.example key set."""
    prod = APP_DIR / ".env"
    example = PROJECT_ROOT / ".env.example"
    if not example.exists():
        return
    example_text = example.read_text(encoding="utf-8")
    if not prod.exists():
        if dry_run:
            print(f"dry-run: would create {prod} from the example with mode 0600", flush=True)
            return
        _atomic_write(prod, example_text, 0o600)
        return
    old_text = prod.read_text(encoding="utf-8")
    old_keys = _env_keys(old_text)
    example_keys = _env_keys(example_text)
    if set(old_keys) == set(example_keys):
        return
    added = [key for key in example_keys if key not in old_keys]
    removed = [key for key in old_keys if key not in example_keys]
    if dry_run:
        print(f"dry-run: would migrate {prod} with a timestamped backup", flush=True)
        if added:
            print(f"dry-run: new keys: {', '.join(added)}", flush=True)
        if removed:
            print(f"dry-run: keys only in the old file: {', '.join(removed)}", flush=True)
        return
    backup = _backup(prod)
    _atomic_write(prod, _rebuild_env(example_text, old_text), 0o600)
    print(f".env migrated, backup: {backup.name}", flush=True)
    if added:
        print(f"New keys: {', '.join(added)}", flush=True)
    if removed:
        print(f"Keys only in the old file: {', '.join(removed)}", flush=True)


def _verify_install() -> None:
    """Verify that the package is listed in `uv tool list` and available on PATH."""
    if not _is_tool_installed():
        print(f"Package {TOOL_NAME} not found after installation", flush=True)
        sys.exit(1)
    if not shutil.which(TOOL_NAME):
        print(
            f"Command not found in PATH. Add {PATH_HINT} to PATH",
            flush=True,
        )


def main() -> None:
    """Run package update and configuration migration."""
    dry_run = _parse_args()
    _check_constants()
    name, version = _read_app_info()
    print(f"{name} v{version}", flush=True)
    _check_install_source()
    _check_uv()
    if not _is_tool_installed():
        print(
            f"Package {TOOL_NAME} is not installed. "
            f"To install: python {_script_ref('install.py')}",
            flush=True,
        )
        return
    if not ARCHIVE:
        _ensure_dev_config(dry_run=dry_run)
        _sync_version(dry_run=dry_run)
    elif dry_run:
        print("dry-run: archive update, repository stage 0 is skipped", flush=True)
    source = _install_source() or "."
    if dry_run:
        print(f"dry-run: would clean uv cache for {TOOL_NAME}", flush=True)
        print(f"dry-run: would reinstall with: uv tool install {source} --force", flush=True)
    else:
        subprocess.run(["uv", "cache", "clean", TOOL_NAME], check=False)
        subprocess.run(
            ["uv", "tool", "install", source, "--force"],
            cwd=SCRIPT_DIR if ARCHIVE else PROJECT_ROOT,
            check=True,
        )
    _ensure_data_dirs(dry_run=dry_run)
    _copy_translations(dry_run=dry_run)
    _sync_packaged_skills(dry_run=dry_run)
    _migrate_config(dry_run=dry_run)
    _migrate_env(dry_run=dry_run)
    if dry_run:
        print(
            f"dry-run: would verify {TOOL_NAME} with uv tool list and PATH lookup",
            flush=True,
        )
        print("dry-run: no changes made", flush=True)
        return
    _verify_install()
    print("Update complete", flush=True)


if __name__ == "__main__":
    main()
