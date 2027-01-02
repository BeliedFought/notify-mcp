# Deploy Standards. Version 5.4.3

<!-- standard-meta
summary: OS-agnostic deployment canon for Variant A installed CLI, Variant B solution runtime and Variant C remote-distributed CLI.
triggers: deployment variant; packaging Python CLI; uv tool install; project root; solution runtime; solution.json; deployment state; lifecycle verify; remote distributed CLI; self-updating CLI; channel trust; version environments; update rollback; install script; update migration
always: false
budget_lines: 828
-->

This document defines OS-agnostic deployment rules for three variants: an installed Python CLI tool (Variant A), a file-based solution runtime (Variant B) and a remote-distributed self-updating Python CLI tool (Variant C). It supplements `doc/standards/project_standards.md` and applies on top of it. All core requirements remain in force unless this document explicitly overrides them.

"Deployment Variants" below states the purpose of each variant and the selection rule. Sections 01-05 cover Variant A, the `uv tool` pipeline for a Python CLI; packaging rules 01.01-01.03 and `PROJECT_ROOT` rules 02.01-02.02 also apply to Variant C unless section 07 or an overlay overrides them. Section 06 covers Variant B: a solution, a file-based installation unit with its own scripts, state and verification. Section 07 covers Variant C: a standalone Python CLI built and installed from a named remote archive into isolated per-version environments and updated without keeping a repository checkout. A repository may use one variant, several variants or all three for separate artifacts.

OS specifics of Variants A and C (data paths, install flow, shell commands) live in overlay documents:

- `deploy_lin_standards.md` - installation on Linux
- `deploy_win_standards.md` - installation on Windows

Apply this document together with the relevant overlay. Variant B uses XDG defaults on every platform (06.05) and needs no overlay.

---

## Table of Contents

**Overview:** Deployment Variants

**01. Prerequisites and build:** 01.01 Mandatory project conditions - 01.02 `pyproject.toml` structure - 01.03 Packaging non-Python files (01.03.01 MANIFEST.in - 01.03.02 package-data in pyproject.toml - 01.03.03 Accessing data files in code - 01.03.04 Rules)

**02. Code and data separation:** 02.01 PROJECT_ROOT swap in config.py - 02.02 Building paths from PROJECT_ROOT

**03. Install scripts:** 03.01 Install scripts - general rules - 03.02 Diagnostic block for AI agents - 03.03 install.py reference - 03.04 update.py reference

**04. Name and version:** 04.01 Application version and config migration on update

**05. Maintenance rules:** 05.01 Entry point - 05.02 Developer mode - 05.03 Uninstall - 05.04 Pre-release checklist

**06. Solution runtime (Variant B):** 06.01 Contract and factory layout - 06.02 `solution.json` - 06.03 Installed layout - 06.04 Lifecycle - 06.05 Relation to Variant A - 06.06 Reference implementation

**07. Remote-distributed CLI (Variant C):** 07.01 Contract and entry points - 07.02 Source, channel and trust - 07.03 Layout and platform paths - 07.04 Update lifecycle - 07.05 Non-interactive and agent behavior - 07.06 Configuration migration and packaged skill - 07.07 Optional tool-specific client integration - 07.08 Testing and pre-release checklist - 07.09 Reference implementation

**08. Relations and versioning:** 08.01 Related documents - 08.02 Versioning

---

## Deployment Variants

The package defines three deployment variants. All install a repository artifact into user directories, keep the repository as the source of truth and leave installed artifacts free of repository paths. They differ in the installation unit, the installer and the update source:

| Aspect | Variant A - installed tool | Variant B - solution runtime | Variant C - remote-distributed CLI |
|---|---|---|---|
| Unit | One Python package: `pyproject.toml`, pinned dependencies, `[project.scripts]` entry point | One solution: `run/solutions/<solution>/solution.json` and its lifecycle scripts | One standalone Python package built from a named remote archive; `pyproject.toml` and package tooling, no repository checkout remains |
| Installer | `uv tool install` from `run/deploy/install.py` and `run/deploy/update.py` | `install.py`, `update.py`, `uninstall.py` and `verify.py` of the solution | `run/deploy/bootstrap.sh` or `bootstrap.ps1`, isolated per-version Python environment (`uv` or `venv`), installed update command |
| Artifacts | Wheel in an isolated tool venv; one CLI command on `PATH` | Scripts, command wrappers, skill payload, templates and documentation | Immutable version directories under the platform data root, atomic `current` pointer, stable launcher, previous version retained for rollback |
| User data | `~/.config/<tool>/` with `config.ini` and `.env` | State in `~/.local/state/<solution>/state.json`, commands in `~/.local/bin/` | Config, secrets, logs and structured data in `PROJECT_ROOT` (platform config root); versions in the platform data root; runtime state in the platform state root |
| Sections | 01-05 and the OS overlays | 06 | 07 and the OS overlays |

**Selection rule:**

- Use Variant A when the repository ships one Python CLI as a package with dependencies and installs it from the repository or a wheel (`uv tool` pipeline); this is the default repository-based packaging.
- Use Variant B when the repository ships scripts or commands without a package, mixes bash and Python, or ships several independently versioned artifacts.
- Use Variant C when one standalone Python CLI is distributed from a named remote source (release tag, pinned commit or tracked branch) and updates in place without keeping a repository checkout. Variant C uses `pyproject.toml` and package tooling and does not use `solution.json`, payload globs or file-based solution wrappers. It reuses Variant B's state and verification semantics (07.03) without sharing Variant B's file-based runtime.
- Variants may coexist: a repository that ships a Python tool and additional scripts installs the tool per Variant A or C and the scripts per Variant B. Each artifact follows exactly one variant.

The variant is chosen by the payload, not by repository size or language count. A repository without `pyproject.toml` cannot use Variant A or C; a repository without `run/solutions/` cannot use Variant B. Reference implementations exist for all variants and illustrate the contracts; they are examples, not requirements (06.06 and 07.09 name examples).

---

## 01.01. Mandatory project conditions

*Mandatory.*

Before installation the project must meet these requirements:

1. **Root module with an entry point** - a `main()` function in a file (for example `main.py` or `cli.py`). Call it via `if __name__ == "__main__": main()`; no module-level side effects. `main()` must not hold logic directly - parse arguments, initialize configuration, delegate execution (per the core standard).
2. **All imports through packages** - `from src.xxx import <name>`. No `sys.path` hacks, no relative imports outside the package, no dynamically built import paths. The `src` import package is the same in both modes (packaging - 01.02): in development mode code lives in the repository `src/`, in installed mode in `site-packages/src/` of the isolated tool venv.
3. **`__init__.py`** in every directory imported as a package. Empty file, no initialization code.
4. **All dependencies pinned** in `requirements.txt` with exact versions (`==`).

---

## 01.02. pyproject.toml structure

*Mandatory.*

`pyproject.toml` lives in the project root. It is the only build configuration file.

```toml
[build-system]
requires = ["setuptools>=68.0"]
build-backend = "setuptools.build_meta"

[project]
name = "tool-name"
version = "1.0.0"
requires-python = ">=3.12"
dependencies = [
    "requests==2.32.3",
]

[project.scripts]
tool-name = "main:main"

[tool.setuptools]
packages = ["src"]
py-modules = ["main"]
```

**Section notes:**

- **`[build-system]`** - defines the build tool and its dependencies. An explicit declaration guarantees identical behavior on every machine regardless of the pip/setuptools version.
- **`[project.scripts]`** - creates the CLI command. Format: `command_name = "module:function"`; the module is written as imported after installation: the root orchestrator `main` or a package module `src.xxx`. The wrapper script lands in the user directory after installation. Example: `tool-name = "main:main"` creates the `tool-name` command that calls `main()` from the root `main.py`.
- **`[tool.setuptools]`** - packages the flat structure of the core standard: `packages = ["src"]` packages the whole `src/` directory as the `src` import package, `py-modules = ["main"]` adds the root orchestrator `main.py`. After installation site-packages contains `src/` and `main.py`; imports `from src.xxx import <name>` work unchanged in both modes.
- The distribution name (`name`) does not affect import names: it is package metadata for pip/uv. The import package is `src` both in the repository and in site-packages; the generic name collision is excluded because the tool is installed into an isolated venv (`uv tool install`, 05.02).

**Rules:**

- `pyproject.toml.version` is the package metadata source (pip/uv); the displayed application version is `config.ini [app].version` (04.01). Version sync is the agent's responsibility at commit.
- Distribution name (`name`) - lowercase Latin letters, digits, hyphens only. No underscores; the wheel filename normalizes hyphens to underscores (`tool_name-1.0.0-*.whl`).
- The CLI command name (`[project.scripts]`) matches the distribution name: overlay install scripts use one `TOOL_NAME` for the command, distribution and `uv tool` entry (`deploy_lin_standards.md`, 02.03; `deploy_win_standards.md`, 04.04).
- `requires-python` - the minimum version actually tested with the project, not lower than the Python 3.12 baseline (`project_standards.md`, 01.07).
- Pin **runtime dependency** versions (`[project] dependencies`) with `==`, same as `requirements.txt`. Build dependencies (`[build-system] requires`) use `>=`; the pinning rule does not apply to them.
- Commit a current lockfile `uv.lock`: `uv lock --check` must be clean before release (05.04). Limitation: `uv tool install` builds the tool environment from `pyproject.toml`, the project lockfile does not participate in installation - the lockfile ensures rebuild reproducibility and tree audit, not the installation itself; strict reproducible package deployment uses `uv sync --frozen` from the project (applied in `web_standards.md`).
- `requirements.txt` and `pyproject.toml` must stay synchronized: identical packages and versions in both files. Check before every commit: compare both dependency lists and confirm each `requirements.txt` line has a matching `dependencies` line in `pyproject.toml`.

---

## 01.03. Packaging non-Python files

*Optional - only when the project contains SQL, templates or other non-Python data.*

If the project contains SQL files, templates or other non-Python data, include them explicitly in the distribution. By default setuptools packages only `.py` files.

Recommended approach - runtime assets inside the package: the `[tool.setuptools.package-data]` section includes files in the wheel, plus `MANIFEST.in` controls sdist contents.

### 01.03.01. MANIFEST.in

*Mandatory when packaging non-Python files.*

`MANIFEST.in` lives in the project root next to `pyproject.toml`. It defines which additional files enter the sdist (source distribution). Without it non-Python files are absent from the sdist and installation from it fails.

Example `MANIFEST.in` for a project with SQL files:

```
recursive-include src/sql *.sql
recursive-include config *.example
```

**Directives:**

- `include` - include files by glob pattern relative to the project root
- `recursive-include dir pattern` - recursively include files from a directory
- `exclude` / `recursive-exclude` - exclude files
- `global-include` / `global-exclude` - apply a pattern to the whole tree

Details: https://packaging.python.org/en/latest/guides/using-manifest-in/

### 01.03.02. package-data in pyproject.toml

*Mandatory when packaging non-Python files.*

Runtime assets read by the installed tool (SQL files per `project_standards.md`, 03.02; `cli_data_standards.md`, 04.01) live inside the `src` import package: `src/sql/` with the same `ddl/`, `queries/`, `dml/`, `migrations/` subfolders and `_index_sql.md`. For Variant A and C deployable projects this placement overrides the root `sql/` location of `project_standards.md` (03.02) and `cli_data_standards.md` (04.01): in development mode the package sits in the repository `src/`, in installed mode in site-packages of the isolated venv, and code reads files the same way.

The `[tool.setuptools.package-data]` section includes files inside the package in the wheel (with pyproject.toml configuration `include-package-data = true` is the default):

```toml
[tool.setuptools.package-data]
src = [
    "sql/ddl/*.sql",
    "sql/queries/*.sql",
    "sql/dml/*.sql",
    "sql/migrations/*.sql",
    "sql/_index_sql.md",
]
```

File inclusion condition (setuptools documentation): the file is selected by `package-data` or by `MANIFEST.in` with `include-package-data = true`, and is not excluded by `exclude-package-data`.

Do not use `[tool.setuptools.data-files]` (files outside the package, relative to the install prefix, for example `share/tool-name/`): after wheel installation there is no supported reliable way to obtain such files; the setuptools/PyPA recommendation is runtime data inside the package.

Templates used by overlay install scripts (`config/config.ini.example`, `config/translations.json`) stay in the root `config/` folder: install and update scripts copy them from the repository or archive; they are not wheel runtime assets.

### 01.03.03. Accessing data files in code

*Mandatory when packaging non-Python files.*

Access package assets through `importlib.resources`; the path is identical in development and installed modes:

```python
from importlib.resources import files

sql_content = (
    files("src")
    .joinpath("sql", "ddl", "create_users.sql")
    .read_text(encoding="utf-8")
)
```

Do not build asset paths from `sys.prefix`, `__file__` of neighboring modules or the current working directory.

**Approach:** runtime assets of the installed tool (SQL, DDL, query templates) - inside the package via `package-data` + `MANIFEST.in`; configuration templates - the root `config/` folder, installed by overlay scripts. Do not use `[tool.setuptools.data-files]`.

### 01.03.04. Rules

*Mandatory when packaging non-Python files.*

- Do not package data files needed only in development mode (examples, test data). Package only files required by the installed tool
- Verify data availability after `uv tool install .`: inspect wheel contents with `unzip -l dist/<tool_name>-<version>-*.whl` - files must be inside the package path (`src/sql/`)
- Do not use relative paths with `..` in `package-data` and `importlib.resources` - behavior depends on the setuptools version and archive format
- When adding new data file types, update `MANIFEST.in` and `[tool.setuptools.package-data]` in `pyproject.toml`
- Do not use `[tool.setuptools.data-files]`: files outside the package have no supported reliable retrieval after wheel installation

---

## 02.01. PROJECT_ROOT swap in config.py

*Mandatory.*

After installation code lives in `site-packages/`, while configs, logs and secrets must be user-accessible. The solution is swapping `PROJECT_ROOT` in `src/config.py` by run mode. In both modes the file lives in the `src` import package (`<repo>/src/config.py` or `site-packages/src/config.py`), so `parents[1]` is the root of the respective tree.

The reference `src/config.py` (core standard, 01.04) does not change. When preparing a project for installation, add a mode check and the `PROJECT_ROOT` swap:

- **Development mode** (run from the repository): `PROJECT_ROOT = Path(__file__).resolve().parent.parent` - as in the core standard, unchanged.
- **Installed mode** (`uv tool install`): `PROJECT_ROOT = <OS-CONFIG-ROOT> / "tool-name"`. The root depends on the OS:
  - Linux: `XDG_CONFIG_HOME / "tool-name"` (default `~/.config/tool-name/`) - see `deploy_lin_standards.md`
  - Windows: `APPDATA / "tool-name"` (usually `C:\Users\<user>\AppData\Roaming\tool-name\`) - see `deploy_win_standards.md`

Template: `doc/standards/templates/config.py`. Copy it to `src/config.py` and uncomment the deploy block for the target OS; the template ships the Variant A blocks and the separate Variant C blocks commented out. Variant C blocks also define `DATA_DIR` and `STATE_DIR` (section 07 and the platform overlays).

**Contract:**

- Exports `PROJECT_ROOT`, `ENV_PATH`, `CONFIG_PATH`, `config`, `APP_NAME`, `APP_VERSION`; `config` is a `ConfigParser` with `inline_comment_prefixes=(";", "#")`. Variant C blocks also export `DATA_DIR` and `STATE_DIR`; Variant A exports only the base list.
- `ENV_PATH = PROJECT_ROOT / ".env"`; load it with `load_dotenv(ENV_PATH, override=False)` only when it exists
- `CONFIG_PATH = PROJECT_ROOT / "config" / "config.ini"`; read it when it exists
- `APP_NAME` / `APP_VERSION` come from `[app]` with fallbacks (name - empty or tool name, version - `dev`)
- No imports from other project modules, no side effects beyond loading `.env` and `config.ini`

The mode marker is the presence of `.git/` next to `src/`. If the directory exists, this is a repository clone and development mode applies. If not (code runs from `site-packages/` after installation), installed mode applies.

One `.git/` check is enough; do not use `importlib.metadata`:

- Under `uv tool install` code runs from an isolated venv without `.git/` - installed mode.
- When run from the repository (regardless of a system-wide install) `.git/` exists - development mode.
- Under `uv pip install -e .` code runs from the repository, `.git/` is present - development mode.
- In CI/CD from the repository `.git/` exists - development mode, correct for tests.

Replace `tool-name` with the actual tool name. All other `config.py` logic (`.env` loading, `config.ini` reading) stays unchanged - it works with `PROJECT_ROOT`, which already points to the required directory.

---

## 02.02. Building paths from PROJECT_ROOT

*Mandatory.*

Build every path in code from `PROJECT_ROOT` (as in the core standard):

```python
from src.config import PROJECT_ROOT

config_path = PROJECT_ROOT / "config" / "config.ini"
log_dir = PROJECT_ROOT / "log"
env_path = PROJECT_ROOT / ".env"
```

In development mode `PROJECT_ROOT` points to the repository root. In installed mode it points to the user data directory (per OS). Code using `PROJECT_ROOT / "config" / "config.ini"` and `PROJECT_ROOT / "log"` works unchanged in both modes.

**Rules:**

- Do not use `Path.cwd()` or `os.getcwd()` to resolve data paths.
- Do not hardcode absolute paths.
- Use `pathlib.Path` for all path operations.
- On first run in installed mode, create directories with `path.mkdir(parents=True, exist_ok=True)`.

---

## 03.01. Install scripts - general rules

*Mandatory.*

Install scripts live in `run/deploy/`. The script set depends on the platform (see the overlay). General rules for all scripts:

- Each script performs exactly one task and no subcommands. The only supported command-line option is `--dry-run` (validates inputs and prints the planned actions without mutation, exits `0`); any other argument prints usage and exits `2`. Mutating isolated deploy scripts in this class (run/deploy install.py, update.py, package.py and their archive copies) support `--dry-run`; Variant C bootstrap scripts and Variant B lifecycle scripts follow the same rule (07.01, 06.01).
- Scripts do not depend on other project modules - no imports from `src/`, no logger.
- Output goes through `print()` as an exception to the general rule.
- Install scripts are a separate operator class, not `agent`: they print for the person who runs the installer, keep the marker ban below, and do not use the skill helper or the `agent` line contract. A script whose stdout a wrapper reads follows `cli_output_standards.md` 01.04 instead.
- Output lines must not start with bracketed level markers (`[i]`, `[!]`, `[*]`).
- Each script starts with the AI-agent diagnostic block (03.02).

---

## 03.02. Diagnostic block for AI agents

*Mandatory.*

Each script in `run/deploy/` serves a double role: an executable script for the user and a skill for an AI agent. If the user tags the file without explanation (for example `@run/deploy/install.py`), the agent must diagnose the state, perform the required actions and report the result.

The script must start with a comment block containing AI-agent instructions.

**Block structure:**

1. **Activation condition** - when the AI agent must run the check (usually - the user references the file without explanation).
2. **Install state check** - whether the package is installed and whether sources match.
3. **Actions by result** - install, update or report that everything is current.

Concrete block templates (with OS commands) live in the overlays `_lin.md` / `_win.md`.

**Block rules:**

- The file list for `diff` / `fc` checks must include all key project modules - `main.py`, `src/config.py`, `src/logger.py` and every file from `src/` and `run/` that affects tool behavior.
- Put commands on separate lines - the agent (and the user) must be able to copy them verbatim.
- Replace `tool-name` with the actual tool name.
- Do not include script logic in the block - only check instructions.
- The agent decides independently, without asking the user about next steps.
- The block in the reference templates is the summary form; the block templates of the overlays (`deploy_lin_standards.md`, 02.02; `deploy_win_standards.md`, 04.02) are the platform form of the same block and are an allowed platform difference under 03.03 and 03.04.
- Windows specifics: mark commands explicitly - the agent has no direct access to the Windows machine, the user runs these commands.

---

## 03.03. install.py reference

*Mandatory.*

Reference source - `doc/standards/templates/install.py`; copy it to `run/deploy/install.py`. The same file serves the repository deploy and the unpacked archive: it detects the layout (no `pyproject.toml` two levels up means the archive root) and takes the install source from there. Platform differences are limited to constants (`APP_DIR`, shell hints, command directory, `TOOL_NAME`) and the diagnostic block (03.02); the procedure order and code are otherwise shared by Linux and Windows. The overlay sets the constants and steps (`_lin.md` / `_win.md`, platform substitution table; Windows archive scenario - `_win.md`, 04.04, 05.01). The script is isolated (03.01) and prints through `print(message, flush=True)`.

**Contract:**

- **Placeholders** - `TOOL_NAME`, `<OS_CONFIG_ENV>`, `<OS_CONFIG_DEFAULT>`, `<UV_INSTALL_HINT>`, `<PATH_HINT>`; `APP_DIR` per the overlay table; `PROJECT_ROOT` is detected by the script (the repository root two levels up, or the archive root). An unsubstituted constant (`tool-name`, a `<...>` placeholder, a relative `APP_DIR`) stops the script with exit `1` before any work
- **Input** - repository root with `pyproject.toml` (direct deploy) or unpacked archive with the single wheel in `dist/` (Windows scenario); the mandatory sources `config/config.ini.example` and `.env.example` next to it (a missing one is exit `1`); `uv` on `PATH`; optional `--dry-run` only, no other CLI arguments
- **Behavior** - check the constants, `uv`, the install source and the mandatory sources; if `uv tool list` already shows `TOOL_NAME` in the first column, print the update hint and return; otherwise run `uv tool install .` in `PROJECT_ROOT` (archive: `uv tool install <wheel>`); create `APP_DIR` with mode `0700` (an existing directory is tightened) with `config/` and `log/`; copy `config.ini.example` to `config.ini` and `.env.example` to `.env` only when the target is missing; set `.env` mode `0600`; copy `translations.json` from the install source when it exists (a project may keep its catalog in SQLite); report the command path or the PATH hint
- **Dry run** - `--dry-run` validates the constants, the install source, `uv` and the mandatory sources, reports the installed state, and prints the planned install, directory creation, config copy, permission, translations copy and packaged skill lines without mutation; exits `0`
- **Packaged skill state** - when the tool ships a packaged skill (`src/data/skills/<name>/`, or the same tree inside the archive wheel), the installer materializes it into `~/.agents/skills/<name>/` and writes the per-file manifest to `APP_DIR/state/packaged-skills.json` (`skill_anthropic_standards.md`, 03.07): a map keyed by skill name, each entry a map of the relative path to `{sha256, mode}` with the mode as an octal string; bytecode artifacts are excluded. This machine-local state is not committed and survives update and uninstall; Variant A has no uninstall script, so an uninstall leaves the packaged skill files and the manifest in place and a later install or update reuses the manifest
- **Exit codes** - `0` success, already installed or dry run; `1` unsubstituted constants, missing `uv`, install source or mandatory sources, failed `uv tool install`; `2` invalid arguments
- **Output** - `print(message, flush=True)`; no imports from `src/`, no logger

The template ships helpers `_script_ref`, `_parse_args`, `_check_constants`, `_check_uv`, `_install_source`, `_check_install_source`, `_check_sources`, `_make_private_dir`, `_ensure_data_dirs`, `_copy_if_missing`, `_copy_translations`, `_is_tool_installed`, `_sha256`, `_file_sha256`, `_atomic_write_bytes`, `_packaged_skill_files`, `_sync_packaged_skills`, `_print_dry_run` and `main`; preserve their behavior when adapting. The usage line names the script relative to the repository (`run/deploy/install.py`) or by its file name in the archive.

---

## 03.04. update.py reference

*Mandatory.*

Reference source - `doc/standards/templates/update.py`; copy it to `run/deploy/update.py`. The same file serves both layouts: the archive (detected as in 03.03) skips the repository-bound stage 0 and reinstalls from the single wheel in `dist/`. Platform differences are limited to constants (`APP_DIR`, shell hints, command directory, `TOOL_NAME`) and the diagnostic block (03.02); the procedure order and code are otherwise shared by Linux and Windows. The overlay sets the constants and steps (`_lin.md` / `_win.md`, platform substitution table; Windows archive scenario - `_win.md`, 04.04, 05.05). The script is isolated (03.01) and prints through `print(message, flush=True)`.

**Update order:**

1. Check `pyproject.toml` and `uv`.
2. Check that the package is installed. If not, report and exit (install with `run/deploy/install.py`).
3. Create the dev config `config/config.ini` from `config.ini.example` when absent, substituting `name`/`version` from `pyproject.toml` (canon - 04.01, stage 0).
4. Sync the version across `pyproject.toml`, `config/config.ini` and `config/config.ini.example` by SemVer - raise all three to the maximum value (canon - 04.01, stage 0); only `version` is written. A non-numeric version (`dev` and similar) in any of the present files skips the whole stage with a message naming the files. After a write run `uv lock --check` and print its verdict; the script never writes the lock file.
5. Clean the cache: `uv cache clean tool-name`. Without this, with an unchanged `pyproject.toml` version, `uv tool install . --force` installs the cached wheel instead of rebuilding from current sources - code changes never reach the installed package.
6. Reinstall: `uv tool install . --force`.
7. Update `translations.json` in the data directory (copy from the install source when it exists).
8. Update the packaged skills under the per-file manifest (`skill_anthropic_standards.md`, 03.07): package-owned files are replaced when their bytes differ, user-owned and user-modified files are preserved and reported.
9. Migrate prod `config.ini` and prod `.env` by the algorithm in 04.01 (structure comparison, backups, value transfer).
10. Verify the installation briefly (`uv tool list`, command on `PATH`) and report the result.

**Contract:**

- **Input** - repository root with `pyproject.toml` (direct deploy) or unpacked archive with the single wheel in `dist/` (Windows scenario), `uv` on `PATH`; optional `--dry-run` only, no other CLI arguments; an unsubstituted constant is exit `1`
- **Behavior** - helpers `_parse_args`, `_check_constants`, `_check_install_source`, `_pyproject_meta`, `_ensure_dev_config`, `_sync_version`, `_with_version`, `_check_lock`, `_migrate_config`, `_migrate_env`, `_sync_packaged_skills`, `_verify_install`; config migration uses `_ini_structure`, `_rebuild_ini`, `_backup`, `_atomic_write`; env migration uses `_env_keys`, `_rebuild_env`; the packaged skills use `_packaged_skill_files`, `_sha256`, `_file_sha256`, `_atomic_write_bytes`
- **Dry run** - `--dry-run` validates the constants, the install source, `uv` and the installed state, computes the planned dev config, version sync, cache clean, reinstall, translations copy, packaged skill and config/.env migration lines, prints them without writes, backups, cache clean, reinstall or chmod, and exits `0`
- **Safety** - atomic writes: a hidden temporary file in the same directory, created with the target mode (`0600` for `.env` and for every secrets file), flushed and `fsync`ed, then `replace` over the target; the temporary file is removed on failure (`project_standards.md`, 03.01); backups named `<file>.bak_YYYY-MM-DD_HH-MM` (seconds suffix on collision) are never deleted by the script; secrets are never printed
- **Packaged skill state** - when the tool ships a packaged skill, the updater reads and updates the manifest at `APP_DIR/state/packaged-skills.json` (shape - 03.03) following `skill_anthropic_standards.md` (03.07): a target file with no manifest entry is user-owned, a target file whose hash differs from the entry is user-modified - both are preserved and reported as conflicts, an unchanged package-owned file is replaced when the packaged bytes differ, an absent package-owned file is recreated
- **Exit codes** - `0` success, package absent (with install hint) or dry run; `1` unsubstituted constants, missing `uv` or install source, failed reinstall or failed post-install verification; `2` invalid arguments
- **Output** - `print(message, flush=True)`; report synced version, backup names, added keys and old-only key names (never values)

New `config.ini` and `.env` are assembled from the example text with substituted values (section order, key order and template comments are preserved); `ConfigParser.write()` is not the sole write method.

---

## 04.01. Application version and config migration on update

*Mandatory.*

The application name and version shown to the user (logs, console) live in `config/config.ini`, section `[app]` (`name` and `version`). This is the single source for all modes - development and installed.

The version in `pyproject.toml` (`version`) is package metadata (pip/uv) only and is not displayed. Version sync between `pyproject.toml` and `config.ini` is the agent's responsibility; the agent offers to update both at commit (core standard, 01.03).

```python
from src.config import APP_NAME, APP_VERSION
```

The install script `update.py` runs a single migration algorithm on update. **This section is the algorithm canon**; overlay documents (`deploy_lin_standards.md`, 03.05; `deploy_win_standards.md`, 05.05) contain only platform paths, template sources and commands.

**Stage 0 - version sync in the repository (direct repository deploy only).** Compare versions in `config/config.ini` (`version` in `[app]`), `pyproject.toml` (`version`) and `config/config.ini.example` by SemVer; write the maximum value to all three files - `version` only, `name` is never written by the stage. A non-numeric version (`dev` and similar) in any of the present files skips the whole stage with a message naming the files. After a write run `uv lock --check` and print its verdict; the script never writes the lock file. The migration algorithm starts from the dev config `config/config.ini`. If it is absent, create it from `config/config.ini.example` with `name`/`version` from `pyproject.toml`. Archive deployment skips this stage: the version is fixed in the wheel on the build machine.

**Stage 1 - prod `config.ini` migration.** The source of the new structure is `config.ini.example`.

Compare section and key sets only (user values do not affect the migration decision).

If structures match:
- update only `app.name` and `app.version` from the source when they differ, without renaming

If structures differ:
1. Rename the current file to `config.ini.bak_YYYY-MM-DD_HH-MM` (history accumulates; on name collision add a seconds suffix)
2. Create a new `config.ini` from the example text (section/key order and template comments preserved)
3. Substitute old file values for matching keys
4. For new keys (present in example, absent in old) - take the example value
5. `app.name` and `app.version` always come from the source, never from the old file
6. Keys present only in the old config and absent from the example - do not migrate (they remain in `.bak`)
7. Print to console: backup name, added keys and the names of keys only in the old file (no secrets)

If the prod config does not exist yet, create it by copying the example (`name`/`version` from the example).

**Stage 2 - prod `.env` migration.** The source of the new structure is `.env.example`.

Compare key sets only (values/secrets are neither compared nor printed).

If key sets match - leave the file untouched.

If they differ:
1. Rename the current file to `.env.bak_YYYY-MM-DD_HH-MM`
2. Create a new `.env` from the example keys
3. Transfer old values for matching keys
4. For new keys - take the example value (often empty)
5. Keys present only in the old `.env` - do not migrate (they remain in `.bak`); report the list of key names without values

If the prod `.env` does not exist yet - copy the example.

**Stage 3 - `translations.json`.** Always update by copying from the install source.

**Rules:**

- Preserve user values of matching keys during migration; the new structure always comes from the example
- The script never deletes backups
- Write the new file from the example template with value substitution, not with a bare `ConfigParser.write()` as the sole assembly method
- Write critical files (`config.ini`, `.env`) atomically: a hidden temporary file created with the target mode, flushed and `fsync`ed, then `rename` over the target (`project_standards.md`, 03.01) - an interrupted write leaves no corrupted file
- Compare key sets only: a renamed key leaves the old one in `.bak` and takes the new one from the example; comment-only example changes do not trigger migration

---

## 05.01. Entry point

*Mandatory.*

The `main()` function must not hold logic directly. Its job is to parse arguments, initialize configuration and delegate execution:

```python
import logging
from pathlib import Path

from src.config import PROJECT_ROOT, APP_NAME, APP_VERSION
from src.localization import t
from src.logger import console_message, get_logger


def main() -> None:
    logger = get_logger(Path(__file__).stem, log_dir=PROJECT_ROOT / "log")
    logger.info("Started %s v%s", APP_NAME, APP_VERSION)
    console_message(
        logging.INFO,
        t("msg.app_started", name=APP_NAME, version=APP_VERSION),
    )
    args = parse_args()
    init_config()
    run(args)


if __name__ == "__main__":
    main()
```

---

## 05.02. Developer mode

*Optional - for debugging without installation.*

For debugging without installation use `uv` in editable mode. An active venv is required. The venv activation command depends on the OS (see the overlay):

```bash
# activate the venv (Linux: source .venv/bin/activate; Windows: .venv\Scripts\activate)
uv pip install -e .
```

This installs the package in editable mode - code changes apply immediately without reinstall. Code runs from the repository (`.git/` present), so `PROJECT_ROOT` points to the repository root (development mode).

**Difference between `uv` modes:**

- `uv tool install .` - isolated CLI command installation for daily use. The package goes into a separate venv, the command is globally available.
- `uv pip install -e .` - installation into the current venv for development. Requires an activated venv; code changes apply immediately.

---

## 05.03. Uninstall

*Optional.*

```bash
uv tool uninstall tool-name
```

The user data directory is not touched when the package is removed - the user deletes it manually if needed. The exact data path depends on the OS (see the overlay).

---

## 05.04. Pre-release checklist

*Mandatory.*

Common items (OS-specific items are in the overlay for the target OS):

1. All dependencies are listed in `pyproject.toml` with exact versions (`==`).
2. `requirements.txt` and `pyproject.toml` are synchronized (identical packages and versions).
3. The version in `pyproject.toml` is updated.
4. The `[app]` section in `config.ini` contains correct `name` and `version`.
5. `__init__.py` exists in every imported package.
6. The `PROJECT_ROOT` swap in `config.py` uses the correct tool name.
7. Install scripts use the correct tool name (`TOOL_NAME`).
8. `.gitignore` contains setuptools build artifacts (`*.egg-info/`, `dist/`, `build/`) and on Windows `*-install.zip` ready installation archives; they must not enter the repository.
9. Data files (SQL, templates) are available after installation.
10. The lockfile is current: `uv lock --check` runs clean.

---

## 06. Solution runtime (Variant B)

Section 06 defines Variant B: a file-based installation unit for scripts, command wrappers and mixed bash and Python artifacts, installed without a Python package. It is independent of Variant A (sections 01-05) and Variant C (section 07): a repository may use one variant, another, or several. The boundary between the variants is in 06.05.

---

## 06.01. Contract and factory layout

*Mandatory when the repository ships a solution.*

A solution is the unit of installation. The repository is the factory: it holds sources, contracts and scripts; installed artifacts contain no repository paths. A solution installs files into user directories, keeps its state under `~/.local/state/`, and exposes commands through `~/.local/bin/`.

The unit is not a wheel: a solution installs scripts, skills, templates and documentation together with a state record that makes the installation verifiable. The same solution installs identically on every machine; machine-specific values live in the solution configuration, not in the installed files.

Factory layout:

```
run/solutions/<solution>/
  solution.json
  install.py
  update.py
  uninstall.py
  verify.py
  migrations/NNNN_<slug>.py
run/solutions/_lib/solution.py
run/solutions/verify.py
```

- `<solution>` - lowercase Latin name with hyphens. It matches the `name` field and the installed directory names.
- `install.py`, `update.py`, `uninstall.py`, `verify.py` - one action per script (03.01). Documented flags are allowed; subcommands are not. Mutating lifecycle scripts `install.py`, `update.py` and `uninstall.py` support `--dry-run` (validate inputs and print the planned actions without writes, exit `0`); `verify.py` is read-only.
- `migrations/NNNN_<slug>.py` - forward-only migrations, applied once each, in numeric order. `NNNN` is a four-digit counter; `<slug>` is a short English description.
- `run/solutions/_lib/solution.py` - shared helper: repository and user paths, state read and write, sha256 and mode records, the atomic `current` switch, command wrappers, side-effect materialization.
- `run/solutions/verify.py --all` - aggregate verification of every solution in the repository. It exits non-zero when any solution is not `CURRENT`.

## 06.02. `solution.json`

*Mandatory.*

`solution.json` is the single declaration of a solution. No other file in the factory describes the payload.

| Field | Type | Meaning |
|-------|------|---------|
| `name` | string | Solution name, lowercase Latin with hyphens; matches the directory and the installed paths |
| `version` | string | SemVer of the payload; the installed version directory name |
| `description` | string | One line, English, no trailing period |
| `owner_skill` | string | Skill that documents, audits and maintains the solution |
| `dependencies` | array | Required binaries: `binary` and an optional `version` check |
| `payload` | array | Files and directories: `source`, `target`, optional `mode` |
| `payload_globs` | array | Bulk copy: `source_glob`, `target_dir` |
| `commands` | array | Command wrappers: `name`, `entry`, optional `args` |
| `side_effects` | array | Files outside the version directory: `target` with `$HOME`, and `content` or `template` |
| `docs` | object | Documentation: `readme` (Russian human guide) and `agent` (English agent instructions) |

Rules:

- `source` and `template` are repository-relative paths; `target` is an absolute path or a `$HOME`-based path.
- `payload[].mode` is an octal string (`"0755"`); omit it for regular files.
- `payload_globs` covers trees that change file by file (skills, script collections); `payload` covers named files whose presence is part of the contract.
- `dependencies[].version` is a shell command and an expected pattern; a failing check blocks install and update.
- `commands[].entry` is the path inside the installed version directory; `args` prepends fixed arguments.
- `side_effects[].content` is literal text; `template` names a repository file whose `$HOME` placeholders are substituted at install time. The two are mutually exclusive.
- `docs.readme` and `docs.agent` are installed as `README.md` and `AGENT.md` in the version directory.

## 06.03. Installed layout

*Mandatory.*

```
~/.local/share/<solution>/<semver>/
  <payload files and directories>
  README.md
  AGENT.md
  VERSION
~/.local/share/<solution>/current -> <semver>
~/.local/state/<solution>/state.json
~/.local/bin/<command>
```

- A version directory is immutable after install. Only `current` changes between versions.
- `VERSION` holds the installed SemVer in one line; it is the fast source for `--version`.
- `README.md` is the human guide, `AGENT.md` the agent guide; both come from `docs` and are never edited in place.
- A command wrapper resolves its target through `current`, so one switch updates every command of the solution. A wrapper intercepts `--version` and prints the installed version without starting the tool.
- Wrappers are plain scripts with mode `0755`; they are recorded in state as side effects.

`state.json` is the machine record of an installation:

| Field | Meaning |
|-------|---------|
| `version` | Installed SemVer |
| `source_commit` | Repository commit the payload was built from |
| `files` | Map `path -> {sha256, mode}`; `mode` is octal |
| `dependencies` | Resolved dependency names and detected versions |
| `applied_migrations` | Migration ids already applied, in order |
| `installed_at` | ISO 8601 UTC timestamp of the install or the last successful update |

## 06.04. Lifecycle

Each mutating lifecycle script supports `--dry-run`: it validates `solution.json`, dependencies and state, prints the planned action lines without writing files, wrappers, side effects or state, and exits `0`.

**`install.py` - install.**

1. Read and validate `solution.json`; fail on an unknown field or a missing source.
2. Check dependencies: binary presence, then the optional version check.
3. Build the payload into a new version directory: copy `payload` and `payload_globs`, add `README.md`, `AGENT.md`, `VERSION`.
4. Verify the sha256 of every copied file against the build result; abort before touching `current`.
5. Switch `current` atomically: create the new symlink under a temporary name, then `replace` the old one.
6. Materialize command wrappers in `~/.local/bin/` and side effects, then write `state.json`.

Exit `0` on success, `1` on a failed step, `2` on invalid input or a failed precondition.

**`update.py` - update.**

1. Read `solution.json` and `state.json`; compare versions and file hashes.
2. No difference - report `CURRENT`, exit `0`. The run is idempotent.
3. Difference - run the install pipeline into a new version directory.
4. Apply pending migrations once each, in numeric order, and record them in state. An applied migration never runs again.
5. Keep the previous version directory; prune versions older than two after a successful update and a successful verification.
6. Rebuild wrappers and side effects from the new version, then write state.

**`uninstall.py` - uninstall.**

1. Read state. No state - report `MISSING`, exit `0`.
2. Remove command wrappers and side-effect files recorded in state.
3. Remove every version directory and the `current` symlink.
4. Remove `state.json` and the empty solution directories.

Uninstall never touches user data, keys, profiles or registries. VPN profiles, certificates, keys and resource registries survive an uninstall; the solution only removes what it created.

**`verify.py` - verify.**

Compare three sources: repository canon, `state.json`, and disk. One object per line in `report`, one `key=value` pair per fact in `--porcelain` (`cli_output_standards.md`, 02.02.01).

| Outcome | Meaning |
|---------|---------|
| `CURRENT` | Canon, state and disk agree |
| `MISSING` | No state or no version directory: the solution is not installed |
| `STALE` | The repository version is newer than the installed version |
| `DRIFT` | Same version, but a repository hash differs from the state hash: the canon changed in place |
| `MODIFIED` | A file on disk differs from its state hash: a local edit |
| `INCOMPLETE` | A recorded file, wrapper or side effect is absent, or a recorded migration is pending |
| `TAMPERED` | A file mode or installation metadata (`VERSION`, `source_commit`, `installed_at`) differs from the state record |

- Exit codes: `0` every object is `CURRENT`, `1` any other outcome, `2` usage or precondition error.
- `--porcelain` emits `solution=<name>` and `outcome=<outcome>` pairs for automation.
- `--state-only` compares state and disk without a repository. It reports `MISSING`, `MODIFIED`, `INCOMPLETE` and `TAMPERED`; `STALE` and `DRIFT` need the canon.
- The aggregate `run/solutions/verify.py --all` runs the same comparison for every solution and exits with the worst result.

## 06.05. Relation to Variant A

*Mandatory.*

Solutions are file-based bash and Python artifacts. The `uv tool` pipeline of Variant A (01-05) does not apply: no `pyproject.toml`, no wheel, no `uv tool install`, no `config.ini` migration, no `PROJECT_ROOT` swap. Variant C (section 07) is a packaged Python CLI distributed from a remote source; like Variant A it uses `pyproject.toml`, package tooling and the `PROJECT_ROOT` swap, but it does not use `solution.json`, payload globs or file-based solution wrappers. A mixed repository keeps the deploy paths separate: Variant A serves the repository-installed packaged CLI, Variant B serves the scripts and command wrappers, and Variant C serves the remote-distributed packaged CLI.

- Install and update scripts follow the general rules of 03.01: one task per script, isolation from project modules, output through `print()`, and the AI-agent diagnostic header of 03.02.
- The application version comes from `solution.json` and from the installed `VERSION` file, not from `config.ini` (04.01 does not apply to solutions).
- Platform paths use XDG defaults; the overlay documents (`deploy_lin_standards.md`, `deploy_win_standards.md`) name the platform equivalents.

## 06.06. Reference implementation

*Informative - an example, not a requirement.*

`arch_desktop_setup` ships solutions `vpn-adguard` (AdGuard VPN CLI) and `vpn-openvpn` (private OpenVPN contour) and is a reference example. Any repository that follows 06.01-06.05 is conformant. Copy the structure, the state schema and the verify outcomes, not the payload.

---

## 07. Remote-distributed CLI (Variant C)

Section 07 defines Variant C: a standalone Python CLI built from a named remote source into isolated per-version environments and updated without keeping a repository checkout. It uses the canonical flat `src/` import package of 01.01 and reuses the packaging rules 01.01-01.03 and the `PROJECT_ROOT` rules 02.01-02.02; sections 03-05 describe the Variant A install and update scripts and are replaced by this section for Variant C. Variant C is separate from Variant B (section 06): it uses `pyproject.toml` and package tooling, and does not use `solution.json`, payload globs or file-based solution wrappers. Platform paths, launchers and bootstrap commands live in the overlays `deploy_lin_standards.md` and `deploy_win_standards.md`.

---

## 07.01. Contract and entry points

*Mandatory.*

- `run/deploy/bootstrap.sh` (Linux) and `run/deploy/bootstrap.ps1` (Windows) are thin fetch scripts. They resolve the configured channel, download the archive, extract it safely, create an isolated per-version Python environment (`uv` or `venv`) and install the package into the version directory; no repository checkout remains after installation. Both scripts support `--dry-run`: they validate the channel and prerequisites and print the planned version directory, launcher and state writes without downloading or mutating, and exit `0`; other arguments exit `2`.
- The bootstrap installs a stable launcher on the conventional command path and writes the machine record described in 07.03.
- Configuration, secrets and machine-local data survive install, update and rollback.
- The installed tool provides an update entry point; `update --check` is read-only and the apply path follows 07.04.
- An update never requires a repository clone, a checkout or an editable install.

---

## 07.02. Source, channel and trust

*Mandatory.*

- The repository URL and the channel (release tags, pinned commit or tracked branch) are recorded in project documentation and installer metadata. The installer never follows an arbitrary URL supplied by the model or a tool call.
- Downloads use HTTPS with certificate validation, a trusted host and same-policy redirects only.
- The downloaded archive is verified against the recorded commit id or the release checksum or signature where the channel provides one; a mismatch is rejected before extraction.
- A release channel may move only upward; automatic updates never downgrade to an older unapproved version.
- Tracking a moving branch (for example `main`) requires explicit user consent, a documented trust warning, an off switch and a bounded check interval.
- A private repository injects credentials from the machine-local secret store or a credential helper, never through the URL, argv, a committed configuration file or logs.
- Verification failure preserves the working version and exits non-zero.

---

## 07.03. Layout and platform paths

*Mandatory.*

- Immutable version directories live under the platform data directory; an atomic `current` pointer selects the active version; a stable launcher lives on the conventional command path. The previous version is retained for rollback and older versions are pruned after a successful update and verification.
- Configuration (`config/config.ini`, `.env`, `log/`, structured data) belongs to `PROJECT_ROOT` as in Variant A. Versions and runtime state use the platform data and state roots defined by the overlays.
- `templates/config.py` documents the Variant C `DATA_DIR` and `STATE_DIR` additions for Linux and Windows; Variant A behavior remains unchanged.
- `state.json` in the platform state directory is the machine record of the installation and reuses Variant B's state semantics with these fields:

| Field | Meaning |
|-------|---------|
| `name` | Installed distribution and command name |
| `version` | Installed SemVer |
| `source_commit` or `release_id` | Recorded source commit or release identity the archive came from |
| `files` | Map `path -> {sha256, mode}` of installed package and launcher files; `mode` is octal |
| `skill_files` | Map of relative path inside the installed skill root `~/.agents/skills/<name>/` to `{sha256, mode}` of the packaged skill files; `mode` is an octal string; when a tool ships several packaged skills, the field is keyed by `<name>` at the top level; absent when no packaged skill is shipped (`skill_anthropic_standards.md`, 03.07) |
| `applied_migrations` | Migration ids already applied, in order |
| `installed_at` | ISO 8601 UTC timestamp of the install or the last successful update |

- Verification reports the Variant B outcomes adapted to a remote distribution: `CURRENT`, `MISSING`, `INCOMPLETE`, `MODIFIED` and `TAMPERED`; `STALE` is defined only for channels where remote comparison is available. `DRIFT` applies only when a local source tree is supplied for comparison.
- Windows updates never replace files held open by a running process; the switch applies to the next process.

---

## 07.04. Update lifecycle

*Mandatory.*

1. Enforce the configured cooldown and take the update lock so two updates cannot run concurrently.
2. `update --check` reads remote metadata and changes nothing on disk.
3. Download the archive to a temporary location and verify it per 07.02 before extraction.
4. Extract with path-traversal and symlink-safe rules: reject absolute entries, `..` components and links that escape the staging directory.
5. Create the new per-version environment and run the staging smoke check: import the package, print the version and load configuration without printing secrets.
6. Switch `current` atomically only after the smoke check succeeds.
7. On any failed check, roll back to the previous installed version or release id and preserve the working version.
8. Write a sanitized update journal entry with the old and new versions, source identity, outcome and error summary; never write credentials.
9. Return a nonzero exit code on a network, verification or smoke-check failure while the currently installed version remains working.

---

## 07.05. Non-interactive and agent behavior

*Mandatory.*

- `update --check` mutates nothing.
- Automatic background update never blocks server or CLI startup and applies to the next process.
- A manual update command runs the same lifecycle as automatic update.
- Update failures do not break the currently installed version.
- Uninstall removes only files and launchers recorded as created by the tool and keeps user configuration, secrets and data unless an explicit purge is requested; packaged skill files follow the manifest rules of `skill_anthropic_standards.md` (03.07).

---

## 07.06. Configuration migration and packaged skill

*Mandatory.*

- Update never overwrites user configuration, secrets or data.
- Schema migrations are idempotent, numbered, recorded in state and applied once each, in numeric order.
- A packaged skill shipped inside the installed tool follows `skill_anthropic_standards.md` (03.07), including the per-file manifest and the preservation of user-modified files on update and uninstall; the manifest is the `skill_files` field of `state.json` (`deploy_standards.md`, Section 07.03).

---

## 07.07. Optional tool-specific client integration

*Mandatory when the tool exposes a client integration.*

When the tool has a client integration, the installer may register its own entry using a stable launcher path with fixed arguments and no secret values, only for known client formats. It preserves user files and never corrupts commented or invalid configuration; when automatic editing is unsafe it prints a manual block instead. Uninstall removes only its own entry. This section is generic and does not require MCP registration; MCP client registration and handshake verification belong to `mcp_server_standards.md` (07.01-07.03).

---

## 07.08. Testing and pre-release checklist

*Mandatory.*

Linux and Windows CI cover:

- platform paths, directory creation and launcher resolution;
- encodings and non-ASCII payloads, including a Windows console code page;
- isolated environment variables and temporary directories with short and long paths;
- archive tamper rejection, path-traversal rejection and symlink-safe extraction;
- an unreachable source, a failed smoke check and rollback preserving the working version;
- idempotent repeated updates, lock contention and cooldown;
- private-repository credential injection without exposure in URL, argv or logs;
- optional client registration preserving comments and invalid configuration files.

The manual pre-release checklist includes a clean-machine install, a channel update, a rollback check and an uninstall that keeps user configuration and data.

---

## 07.09. Reference implementation

*Informative - an example, not a requirement.*

`BeliedFought/notify-mcp` is an implementation example of Variant C. Any repository that follows 07.01-07.08 is conformant. Copy the structure, the state schema and the verification outcomes, not provider names or the payload.

---

## 08. Relations and versioning

## 08.01. Related documents

| Document | Relation |
|----------|----------|
| `doc/standards/project_standards.md` | Core standard; this document applies on top of it (project structure, configuration, code) |
| `deploy_lin_standards.md` / `deploy_win_standards.md` | OS overlays for Variants A and C: platform paths, install scripts, launchers and commands; applied together with this core |
| `deploy_docker_standards.md` | Adjacent standard: Docker infrastructure (network, volumes, port publication); applies to container deployment instead of this core |
| `web_standards.md` | Adjacent standard: web applications (FastAPI + nginx); this core does not apply to web applications (boundary - `web_standards.md`, 12.02) |
| `doc/standards/_index_standards.md` | Standards package registry and routing map |

---

## 08.02. Versioning

Standards package versioning is unified for all package documents. The versioning policy, registry and routing map live in `doc/standards/_index_standards.md`. Bump the package version only on an explicit user request (see _index_standards.md).

---
