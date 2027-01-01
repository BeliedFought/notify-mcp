# notify-mcp canonical alignment

## Scope

Standalone local MCP server and CLI for notifications and broadcasts through Telegram, Yandex Mail, Bitrix24 and Firefox bookmarks. It is a public GitHub repository distributed without a checkout, installed per `deploy_standards.md` Variant C, and registered by `cfg-opencode` as the mandatory item `mcp-notify`.

## Layout

- Flat `src/` import package (`src/__init__.py`, domain modules, `src/channels/`) with relative imports and `from src...` external imports; root `main.py` is the CLI entry point declared in `pyproject.toml`.
- Packaged agent skill source: `src/data/skills/notify-mcp/SKILL.md`, declared in `[tool.setuptools.package-data]` under the `src` key, included in `MANIFEST.in` and excluded from repository skill indexes.
- Deploy scripts: `run/deploy/bootstrap.sh`, `run/deploy/bootstrap.ps1` and `run/deploy/install.py`; installed versions contain an isolated per-version Python environment and flat `src/`.
- Tests: `test/<domain>/` with pytest; `test/_index_test.md` routes the suites.
- Documentation: `doc/standards/` synced from the hub, `doc/specs/`, `AGENTS.md` from the hub skeleton, `README.md` in Russian.

## Configuration and machine data

- `PROJECT_ROOT` (Variant C config root): Linux `$XDG_CONFIG_HOME/notify-mcp` or `~/.config/notify-mcp`; Windows `%APPDATA%\notify-mcp`.
- `DATA_DIR`: Linux `$XDG_DATA_HOME/notify-mcp` or `~/.local/share/notify-mcp`; Windows `%LOCALAPPDATA%\notify-mcp`; holds immutable `versions/<sha>/` and the atomic `current` pointer.
- `STATE_DIR`: Linux `$XDG_STATE_HOME/notify-mcp` or `~/.local/state/notify-mcp`; Windows `%LOCALAPPDATA%\notify-mcp\state`; holds `state.json`, journals, update state, previews and sent state.
- Application settings: `PROJECT_ROOT/config/config.ini` with the canonical numbered channel instances `<type>-NN` (`mail-01`..`mail-99`, `telegram-01`..`telegram-99`, `bitrix24-01`..`bitrix24-99`, `firefox-01`..`firefox-99`), persistent `[counters]` sections, and no legacy unnumbered channel sections. Secrets: `secrets/` files with mode `0600`, provisioned through `notify-mcp secret --set <channel>` (hidden double entry or `--empty` for manual filling), never in client configuration, logs or tool output. Content formatting is shared in `src/formatting.py`: `plain` (default), `markdown` and `html`; mail renders `multipart/alternative` plain plus HTML and advertises all three in `capabilities.formatting`, other channels currently support `plain` and reject other formats before delivery.
- Address book and templates remain structured domain data under `PROJECT_ROOT`: `directory/{recipients,targets,lists}/*.json`, `templates/<id>.json`.
- Stable launchers: `~/.local/bin/notify-mcp` (Linux), `%USERPROFILE%\.local\bin\notify-mcp.cmd` plus `DATA_DIR\launcher.py` (Windows); the `.cmd` file is ASCII and calls the recorded Python interpreter.

## Installed state and skill manifest

`STATE_DIR/state.json` records `name`, `version`, `source_commit`, file hashes and modes of the installed version tree, `applied_migrations`, `installed_at`, `updated_at`, `previous_sha` and `skill_files` (per-file relative path, mode and SHA-256). Update preserves user-modified skill files and reports conflicts; configuration, secrets and user data live outside the version tree and survive update and rollback.

## Verification

- `python3 -m unittest discover -s test -v` (pytest also collects `test/<domain>/` in CI on Linux and Windows Python 3.11 and 3.13).
- MCP connection check: `notify-mcp check` starts the stdio server as a child process (`main.py mcp`), sends `initialize`, `notifications/initialized` and `tools/list`, and validates the echoed protocol version, server name, absence of a notification response and the expected tool names. It prints JSON (`ok`, `protocol_version`, `server`, `tools` on success; `ok: false` and `error` on failure) and exits 0 or 1 without external network access; offline tests cover success, wrong protocol, missing tools, malformed output, nonzero exit and a response to a notification.
- Bootstrap syntax: `bash -n run/deploy/bootstrap.sh`.
- Hub gate: `.githooks/pre-commit` (activated with `git config core.hooksPath .githooks`) and `doc/standards/` synced read-only from the hub.
- `cfg-opencode` integration tests: `python3 -m unittest discover -s data/skills/cfg-opencode/tests -v` in `arch-desktop-setup`.
