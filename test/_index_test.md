# Test Index

Entry point to `test/` in `notify-mcp`. The tests are offline unit suites with temporary directories and isolated environment variables; they use the standard library `unittest` classes and run under pytest in CI and locally.

---

## Mandatory Application

Tagging this file or changing code in a covered area means: pick the suites from the registry and routing map, run them, and update this index on any `test/` composition change.

---

## Registry

### core/

| Path | Purpose | When to apply |
|------|---------|---------------|
| `core/test_attachments.py` | Attachment path, root, size and SHA-256 validation | Changes to `src/attachments.py`, channel attachment handling |
| `core/test_broadcast.py` | Broadcast preview, idempotency, partial retry and state files | Changes to `src/service.py` broadcast paths, `src/journal.py` |
| `core/test_channel_contract.py` | Channel registry, capabilities and adapter contract | Changes to `src/channels/`, channel contract |
| `core/test_cli.py` | CLI parser, commands, MCP connection check, JSON output and errors | Changes to `src/cli.py`, `main.py` |
| `core/test_cli_init.py` | `init` layout/config creation and version output | Changes to `src/cli.py`, `src/config.py`, `src/paths.py` |
| `core/test_directory.py` | Address book parsing, validation and cross-references | Changes to `src/directory.py`, address-book schema |
| `core/test_journal.py` | JSONL event journal append and read | Changes to `src/journal.py` |
| `core/test_formatting.py` | Plain, Markdown and HTML rendering for channel content | Changes to `src/formatting.py`, mail HTML multipart output |
| `core/test_mcp_server.py` | MCP stdio JSON-RPC handshake, connection check, tools, schemas, errors and UTF-8 | Changes to `src/mcp_server.py`, tool contract |
| `core/test_paths_config.py` | Variant C paths, `config.ini` parsing, legacy JSON fallback and secret resolution | Changes to `src/paths.py`, `src/config.py`, secret handling |
| `core/test_secret_setup.py` | Numbered channel schema, counters, secret provisioning CLI/API and setup wizard | Changes to `src/config.py`, `src/secret_store.py`, `src/setup_wizard.py` |
| `core/test_service_send.py` | Direct send routing, channel selection, templates and validation | Changes to `src/service.py` send paths |
| `core/test_templates.py` | Template loading, variables and rendering | Changes to `src/templates.py` |

### channels/

| Path | Purpose | When to apply |
|------|---------|---------------|
| `channels/test_bitrix24.py` | Bitrix24 webhook calls, rate limit, uploads and retries | Changes to `src/channels/bitrix24.py` |
| `channels/test_firefox.py` | Firefox profile discovery, bookmark folder creation and SQLite backup | Changes to `src/channels/firefox.py` |
| `channels/test_mail.py` | Yandex Mail SMTP SSL delivery and MIME attachments | Changes to `src/channels/mail.py` |
| `channels/test_telegram.py` | Telegram Bot API text/document delivery and caption rules | Changes to `src/channels/telegram.py` |

### deploy/

| Path | Purpose | When to apply |
|------|---------|---------------|
| `deploy/test_installer.py` | Installer layout, launchers, skill manifest, client registration and bootstrap scripts | Changes to `run/deploy/`, `src/updater.py`, client registration |
| `deploy/test_updater.py` | Archive verification, per-version environments, state, update lock, rollback and skill preservation | Changes to `src/updater.py`, `src/config.py`, update flow |

---

## Routing Map

| Task topic | Suites |
|------------|--------|
| Attachment validation and limits | `core/test_attachments.py`, channel suites |
| Broadcast preview, idempotency and partial retry | `core/test_broadcast.py`, `core/test_service_send.py` |
| Channel adapter behavior | `test/channels/` and `core/test_channel_contract.py` |
| CLI and output contracts | `core/test_cli.py`, `core/test_cli_init.py`, `core/test_mcp_server.py` |
| Configuration, paths, secrets and address book | `core/test_paths_config.py`, `core/test_directory.py`, `core/test_templates.py` |
| MCP protocol and tool schema | `core/test_mcp_server.py` |
| Install, deploy Variant C, update, rollback and skill manifest | `deploy/test_installer.py`, `deploy/test_updater.py` |

---

## Index Auto-Update

On any `test/` composition change, list the new directory contents, update the registry and routing map, and report added, changed and removed entries.
