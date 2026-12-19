# notify-mcp Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build and publish the standalone `notify-mcp` Python package with Telegram, Yandex Mail, Bitrix24 and Firefox bookmarks channels, a per-machine address book, broadcasts, attachments, cross-platform installers and self-update from GitHub.

**Architecture:** stdlib-only Python package under `src/notify_mcp` with a shared core (paths, config, directory, templates, attachments, channels, broadcasts, journal), a CLI, and a newline-delimited JSON-RPC MCP stdio server. Four channel adapters share a registry contract: Telegram, Yandex Mail, Bitrix24 and Firefox bookmarks. Installers copy each release into `versions/<sha>` behind a stable launcher; the updater downloads fresh `main` commits, smoke-checks them in a new directory, switches the `current` pointer atomically and rolls back on failure.

**Tech Stack:** Python 3.11+ stdlib only, `unittest`, GitHub Actions, bash and PowerShell installers.

**Spec:** `docs/superpowers/specs/2026-12-19-notify-mcp-design.md`

## Global Constraints

- Python stdlib only, `requires-python >= 3.11`; no runtime dependency in `pyproject.toml`.
- Linux paths: config `$XDG_CONFIG_HOME/notify-mcp` or `~/.config/notify-mcp`; state `$XDG_STATE_HOME/notify-mcp` or `~/.local/state/notify-mcp`; data `$XDG_DATA_HOME/notify-mcp` or `~/.local/share/notify-mcp`.
- Windows paths: config `%LOCALAPPDATA%\notify-mcp\config`; state `%LOCALAPPDATA%\notify-mcp\state`; data `%LOCALAPPDATA%\notify-mcp`.
- Environment overrides: `NOTIFY_MCP_CONFIG_DIR`, `NOTIFY_MCP_STATE_DIR`, `NOTIFY_MCP_DATA_DIR`.
- Secrets are files 0600 on POSIX (reject group/other bits) and never appear in config, logs, tool output, tests or commits. Errors sanitize tokens, passwords and webhook URLs.
- The server must answer MCP `initialize` and `tools/list` with missing or empty config and address book.
- Address book ids match `^[a-z0-9][a-z0-9_-]*$` and are unique across recipients, targets and lists.
- Attachments accept only absolute paths to regular files; relative paths, directories and paths outside `attachments.allowed_roots` when configured are rejected.
- Sends use only address book ids; raw addresses in tool calls are rejected.
- Every task runs `python3 -m unittest discover -s tests -v` from the repository root and commits with an English Conventional Commit.
- No script edits files in the real home directory; tests pass temporary paths or override environment variables.

## Review Focus

- A secret file with mode 0644 or containing whitespace/newlines must be rejected or trimmed without leaking the value in the error, expected: safe error names only the path or env variable.
- A list where one recipient has multiple addresses on the same channel or appears in both `members` and through a duplicate target must yield one delivery per unique destination, expected: no double sends.
- Attachments changed or deleted between preview and `send_broadcast`, expected: preview SHA-256 mismatch blocks the send before any network call.
- A partially failed broadcast retried with the same `broadcast_id` must not resend destinations already marked `ok`, expected: only failed destinations are retried.
- A corrupt JSONC OpenCode config or a config with comments must not be rewritten or truncated by the installer, expected: skipped with a printed manual block.

---

### Task 1: Package scaffold, platform paths, config, CLI init

**Files:**
- Create: `pyproject.toml`, `src/notify_mcp/__init__.py`, `src/notify_mcp/__main__.py`, `src/notify_mcp/paths.py`, `src/notify_mcp/config.py`, `src/notify_mcp/cli.py`
- Test: `tests/test_paths_config.py`, `tests/test_cli_init.py`

**Interfaces:**
- Produces: `paths.config_dir()/state_dir()/data_dir()/bin_dir() -> Path`; `paths.ensure_dir(path, mode=0o700)`, `paths.ensure_private_file(path, text)`, `paths.private_file_problem(path) -> str | None`, `paths.secure_dir(path)` (POSIX chmod, Windows best-effort `icacls` current user only); `config.SecretError`, `config.ConfigError`, `config.default_config() -> dict`, `config.load_config(config_root: Path | None = None) -> dict`, `config.resolve_secret(settings: dict, key: str, config_root: Path, env_var: str = "") -> str`, `cli.main(argv: list[str] | None = None) -> int`.
- `default_config()`: keys `channels` (`telegram`: enabled true, `token_file` "secrets/telegram-token"; `mail`: enabled true, host "smtp.yandex.ru", port 465, security "ssl", username "", from "", `password_file` "secrets/yandex-password"; `bitrix24`: enabled true, `webhook_file` "secrets/bitrix24-webhook", rate_limit_per_sec 1.0, upload_folder_id ""), `attachments` (`allowed_roots` [], `max_file_bytes` 26214400, `max_total_bytes` 26214400), `broadcast` (`rate_limit_per_sec` 1.0), `update` (`auto` true, `check_interval_hours` 6, `repo_url` "https://github.com/BeliedFought/notify-mcp.git", `ref` "refs/heads/main"); channel `firefox` defaults `enabled` true, `profiles_root` "", `timeout_seconds` 5 (add it in Task 7 if Task 1 already landed without it).
- `load_config`: missing file returns `default_config()`; merge defaults with file per channel; reject non-object root, unknown top-level keys? keep only type checks on known objects and numeric ranges; errors include field names.
- `resolve_secret`: env var when set and non-empty wins; else read `settings[key]` path relative to `config_root`; must be a plain regular file; on POSIX reject mode bits `& 0o077`; strip surrounding whitespace; empty raises `SecretError`; error text never contains the value.

- [ ] Write failing tests: env override paths on Linux/Windows via `os.name`/`sys.platform` monkeypatch and explicit env vars; secret file 0600 accepted, 0644 rejected, env override accepted, missing file error; config defaults and invalid type; `notify-mcp init` creates config/state/directory/templates/secrets and default config idempotently without overwriting an existing config; `notify-mcp version` prints `notify-mcp 0.1.0 (dev)`.
- [ ] Run tests and confirm failure.
- [ ] Implement the modules and argparse subcommands `init`, `version` (reserve `mcp`, `validate`, `list-channels`, `send`, `broadcast`, `update` in later tasks).
- [ ] Run `python3 -m unittest discover -s tests -v`; expect PASS.
- [ ] Commit: `feat(core): add package scaffold, paths, config and init`.

### Task 2: Per-machine address book

**Files:**
- Create: `src/notify_mcp/directory.py`
- Test: `tests/test_directory.py`

**Interfaces:**
- Produces: `DirectoryError`; dataclasses `Recipient(id, name, active, addresses: list[dict])`, `TargetEntity(id, name, channel, kind, raw: dict)`, `ListEntity(id, name, channels, targets: list[str], members: dict[str, dict])`, `AddressBook(recipients, targets, lists, config_root: Path)`; `ID_PATTERN`; `load_directory(config_root: Path) -> AddressBook`; `validate_directory(config_root: Path) -> list[str]`; `normalize_directory(config_root)` not needed.
- Files: `directory/recipients/<id>.json`, `directory/targets/<id>.json`, `directory/lists/<id>.json`. Missing directories yield empty book. Every JSON error names file path and field.
- Recipient: `name` optional string default id, `active` bool default true, `addresses` non-empty list of objects each with string `channel`, optional bool `active`; agent-specific keys validated later by channel adapter `validate_address`.
- Target: `channel` string, `kind` string, keys validated by adapter `validate_target` on the whole raw dict; `name` optional.
- List: optional `channels` list of channel strings, optional `targets` list of target ids (duplicate ids are an error), optional `members` object mapping recipient id to object with optional `channels` list of strings and optional `active` bool default true. References to missing recipient or target ids are errors.
- IDs globally unique across the three kinds. `validate_directory` returns sorted list of all errors; `load_directory` raises `DirectoryError("; ".join(errors))` when non-empty. Lazy import `notify_mcp.channels.validate_address/validate_target` when module available; if `ImportError` skip adapter validation so this task is independently testable.
- Tests include cross-kind duplicate id rejected, filename id regex, list references, duplicate target, member defaults, adapter hook called when present.

- [ ] Write failing tests, implement, run suite, commit `feat(directory): add per-machine address book`.

### Task 3: Templates and attachments

**Files:**
- Create: `src/notify_mcp/templates.py`, `src/notify_mcp/attachments.py`
- Test: `tests/test_templates.py`, `tests/test_attachments.py`

**Interfaces:**
- `templates.TemplateError`; dataclass `Template(id, subject: str, text: str)`; `load_template(config_root: Path, template_id: str) -> Template`; `list_templates(config_root: Path) -> list[str]`; `render(text: str, variables: dict[str, object]) -> str` replaces `{{ name }}` tokens with `str(value)`, unknown token raises `TemplateError` naming the token, extra variables are ignored.
- `attachments.AttachmentError`; dataclass `Attachment(path: str, name: str, size: int, sha256: str, content_type: str)`; `resolve_attachments(paths: list[str], allowed_roots: list[str] | None = None) -> list[Attachment]`. Reject empty list elements, relative paths, missing files, non-regular files after symlink resolution, duplicate basenames, roots violation using `os.path.commonpath`; content type via `mimetypes.guess_type` fallback `application/octet-stream`; sizes computed from disk, SHA-256 streamed in chunks.
- Separate helper `check_limits(attachments: list[Attachment], max_file_bytes: int, max_total_bytes: int) -> list[str]` returns human-readable limit errors.

- [ ] Write failing tests including relative path, directory, symlink to file, symlink escaping allowed root, duplicate basename, MIME fallback, limit errors; template missing variable and nested braces.
- [ ] Implement, run suite, commit `feat(content): add templates and attachment resolver`.

### Task 4: Channel contract, registry and Telegram adapter

**Files:**
- Create: `src/notify_mcp/channels/__init__.py`, `src/notify_mcp/channels/base.py`, `src/notify_mcp/channels/telegram.py`
- Test: `tests/test_channel_contract.py`, `tests/test_telegram.py`

**Interfaces:**
- `base.py`: `ChannelError(Exception)`; dataclasses `Capabilities(subject: bool, attachments: bool, formatting: str)`, `Limits(max_file_bytes: int, max_total_bytes: int)`, `Capabilities` also has `url: bool = False`; `OutboundMessage(text: str, subject: str = "", url: str = "", attachments: list[Attachment] = field(default_factory=list))`, `Destination(channel: str, address: dict, label: str, recipient_id: str | None = None, recipient_name: str = "")`, `DeliveryResult(channel: str, destination: str, status: str, detail: str = "", message_ids: list[str] = field(default_factory=list))`. Status is `ok`, `failed` or `skipped`.
- Adapter classes expose `name`, `capabilities() -> Capabilities`, `limits(config: dict, config_root: Path) -> Limits`, `configuration_problem(config: dict, config_root: Path) -> str | None`, `validate_address(address: dict) -> list[str]`, `validate_target(target: dict) -> list[str]`, `send(address: dict, message: OutboundMessage, config: dict, config_root: Path) -> DeliveryResult`.
- `channels/__init__.py`: `CHANNEL_NAMES = ("telegram", "mail", "bitrix24", "firefox")`, `get_channel(name) -> adapter` raising `ChannelError` for unknown/unimplemented, `validate_address(channel, address) -> list[str]`, `validate_target(channel, target) -> list[str]`, `channel_limits(name, config, config_root) -> Limits`, `channel_capabilities(name) -> Capabilities`, `channel_configuration_problem(name, config, config_root) -> str | None`. Lazy imports keep missing later adapters isolated during earlier tasks.
- Telegram: `capabilities` subject false, attachments true, formatting "plain"; limits default 50 MiB per file and 50 MiB total; address requires non-empty string `chat_id`; target requires `kind` in `("channel", "chat")` and non-empty string `chat_id`; `configuration_problem` checks `token_file` via `resolve_secret`; send uses `urllib.request.urlopen` timeout 30 to `https://api.telegram.org/bot<token>/<method>`.
  - No attachments: POST form `chat_id`, `text` to `sendMessage`.
  - Attachments: send each via multipart `sendDocument` field `document`; if one attachment and text length <= 1024, set `caption`; otherwise send all documents and then `sendMessage` for text if text non-empty.
  - Return message ids as strings from response `result.message_id`. On HTTP/network/API error raise `ChannelError` with sanitized text (token replaced by `***`). Empty text without attachments rejected in `send` with `ChannelError`.
- Tests stub `urllib.request.urlopen` capturing Request objects; parse multipart boundary to assert filename and caption; test 1024/1025 split, two files with caption on first only and separate text message, token redaction, validation.

- [ ] Write failing tests, implement base, registry and Telegram, run suite, commit `feat(telegram): add channel contract and Telegram adapter`.

### Task 5: Yandex Mail adapter

**Files:**
- Create: `src/notify_mcp/channels/mail.py`
- Modify: `src/notify_mcp/channels/__init__.py`
- Test: `tests/test_mail.py`

**Interfaces:**
- `name = "mail"`; capabilities subject true, attachments true, formatting "plain"; limits default 25 MiB file and total, respecting `attachments.max_file_bytes`/`max_total_bytes` only as upper safety in service, adapter constants are source limits.
- Address: object with bare email string `address`, validate non-empty, single address without whitespace/control characters and with one `@` and a dot in domain? Keep `parseaddr` check and reject display names/newlines; target requires `kind == "mailbox"` and same `address`.
- `configuration_problem`: username/from non-empty, port int 1..65535, security in `("ssl",)`, `password_file` resolves via `resolve_secret(..., env_var="NOTIFY_MCP_YANDEX_PASSWORD")`.
- `send`: `smtplib.SMTP_SSL(host, port, timeout=30)`; login username/password; `EmailMessage` with `From`, `To`, `Subject` (omit subject header if empty), UTF-8 plain text body; attachments added via `add_attachment(data, maintype, subtype, filename=name)` split from `content_type`; `send_message(message, from_addr=from_addr, to_addrs=[to_addr])`; return `DeliveryResult` with `message_id` from header if present else empty. Catch `smtplib.SMTPException`/`OSError`, raise `ChannelError` sanitized (never password).
- Tests mock `smtplib.SMTP_SSL`, assert login, recipients, MIME parts and decoded attachment bytes, UTF-8 subject, header injection rejected, configuration problem and password redaction.

- [ ] Write failing tests, implement, run suite, commit `feat(mail): add Yandex SMTP adapter`.

### Task 6: Bitrix24 adapter

**Files:**
- Create: `src/notify_mcp/channels/bitrix24.py`
- Modify: `src/notify_mcp/channels/__init__.py`
- Test: `tests/test_bitrix24.py`

**Interfaces:**
- `name = "bitrix24"`; capabilities subject false, attachments true, formatting "plain"; limits default 20 MiB file and total.
- Address requires non-empty string `user_id`. Target requires `kind` in `("chat", "channel")` and non-empty string `dialog_id`.
- `configuration_problem`: `webhook_file` resolves via `resolve_secret(..., env_var="NOTIFY_MCP_BITRIX24_WEBHOOK")`; URL starts with `https://`; optional `upload_folder_id` string if attachments are used is validated at send time with a clear `ChannelError`.
- REST helper `rest_call(webhook: str, method: str, payload: dict, rate_limit_per_sec: float) -> dict` posts JSON to `webhook.rstrip("/") + "/" + method`, timeout 30, throttles calls in-process with module clock `time.monotonic` and `time.sleep`, retries at most twice on HTTP 429/5xx with short backoff. Parse JSON; an `error` field raises `ChannelError` with method and sanitized description (never URL/token).
- `send`: for each attachment require `upload_folder_id` from channel settings, call `disk.folder.uploadfile` with `{"id": folder_id, "data": {"NAME": name}, "fileContent": base64}` and collect `result["ID"]`; then `im.message.add` with `{"DIALOG_ID": dialog_id, "MESSAGE": text, "ATTACH": [{"ID": id}, ...]}` (omit `ATTACH` when empty). Destination label prefix `bitrix24:user:` for address, `bitrix24:<kind>:` for target. Result message id from `result["MESSAGE_ID"]` or `result["ID"]`.
- Tests use fake `rest_call`/monkeypatched module functions, assert payload shapes, user vs chat dialog ids, attachment upload chain, retry/throttle with fake clock/sleep, URL redaction, missing folder id error.

- [ ] Write failing tests, implement, run suite, commit `feat(bitrix24): add Bitrix24 webhook adapter`.

### Task 7: Firefox bookmarks adapter

**Files:**
- Create: `src/notify_mcp/channels/firefox.py`
- Modify: `src/notify_mcp/channels/base.py` (add `url` to `Capabilities` and `OutboundMessage`), `src/notify_mcp/config.py` (default `firefox` channel settings), `src/notify_mcp/channels/__init__.py`
- Test: `tests/test_firefox.py`

**Interfaces:**
- `name = "firefox"`; capabilities subject false, attachments false, url true, formatting "plain"; limits no attachments (still return `Limits` with zero or large constants, unused). `validate_address` always returns error `"firefox channel accepts targets only"`. `validate_target(raw)` requires `channel == "firefox"`, `kind == "folder"`, optional string `profile`, `root` in `("other", "menu", "toolbar", "mobile")` default `"other"`, optional `folder_path` list of non-empty string folder titles with no path separators and no duplicates within one path? path is list so nested folders with same name allowed only if deeper; reject empty string entries; reject `..`? titles are arbitrary but reject control characters.
- `configuration_problem(config, config_root)`: channel enabled; resolve profiles root from env `NOTIFY_MCP_FIREFOX_PROFILES_ROOT`, else config `channels.firefox.profiles_root` (expanduser if set), else platform default (`os.name == "nt"` -> `%APPDATA%/Mozilla/Firefox`; `sys.platform == "darwin"` -> `~/Library/Application Support/Firefox`; else `~/.mozilla/firefox`). Problem when root is not a directory. Missing `profiles.ini` is not a channel-level problem (target profile is resolved at send/preview target validation? keep configuration_problem just root). `resolve_profile(root: Path, name: str) -> Path` parses `profiles.ini` with `configparser` (read as utf-8, interpolation None to survive `%` in paths): `[ProfileN]` has `Name`, `Path`, `IsRelative` (default 1), `Default` (1); `[Install*]` may have `Default` naming a relative path under root. `name == ""` or `"default"` picks first `Default=1` profile, else first `[Install*]` default directory matching a profile, else first `[Profile*]`; otherwise match exact `Path`, `Name`, or last path component; resolve relative to root when `IsRelative=1`, absolute otherwise (still must exist); profile directory must exist and contain `places.sqlite`. Errors name available profiles.
- `check_profile_lock(profile_dir: Path) -> str | None`: returns reason when `lock` or `parent.lock` exists (refuse while Firefox is running).
- SQLite write helper `add_bookmark(db_path: Path, root: str, folder_path: list[str], url: str, title: str, backup_path: Path) -> tuple[str, str]` returns `(status, detail)`; `url` must start `http://` or `https://` (use `urllib.parse.urlsplit`, require scheme and netloc) and title non-empty after strip, reject newline? allow normal title but strip; create backup copy before opening write (mkdir parent 0700, shutil.copy2); connect with `sqlite3.connect(db_path, timeout=timeout_seconds)` `isolation_level=None`; `BEGIN IMMEDIATE`; verify tables `moz_bookmarks` and `moz_places` exist else rollback and raise `ChannelError`; root GUID map `{"other": "unfiled_____", "menu": "menu________", "toolbar": "toolbar_____", "mobile": "mobile______"}` -> `SELECT id FROM moz_bookmarks WHERE guid=? AND type=2`; walk `folder_path`: `SELECT id FROM moz_bookmarks WHERE parent=? AND type=2 AND title=?` (oldest/first by id), insert folder when missing with `id` auto, `type=2`, `parent`, `position = COALESCE(MAX(position),-1)+1` among siblings, `title`, `dateAdded`, `lastModified` in microseconds since epoch, `guid` generated 12 chars from alphabet `abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_`, `syncStatus=1`, `syncChangeCounter=1`; check duplicate direct child bookmark `SELECT b.id FROM moz_bookmarks b JOIN moz_places p ON p.id=b.fk WHERE b.type=1 AND b.parent=? AND p.url=?`; if exists return `("skipped", "bookmark already exists")` without changes (rollback/commit no-op); else find existing `moz_places` id by `url` or insert into `moz_places(url, title, dateAdded, lastModified, rev_host, guid, url_hash, frecency, syncStatus, syncChangeCounter)` using columns existing in schema dynamically? Tests create a minimal Places schema; real Firefox schema has NOT NULL columns with defaults. To stay compatible, insert only `url, title, dateAdded, lastModified, frecency=1` and let schema defaults fill rest? Real `moz_places` might require `rev_host`, `guid`, `url_hash`, `origin_id`? Safer: inspect `PRAGMA table_info(moz_places)` and include defaults for NOT NULL columns without default? That is complex. Implement compatibility helper that inserts `url, title, dateAdded, lastModified, frecency=1, rev_host=reverse host, guid=<generated>, url_hash=<stable non-zero hash computed as first 8 bytes of sha256 big-endian signed>, syncStatus=1, syncChangeCounter=1` if those columns exist (check table_info and filter payload to existing columns). `origin_id` nullable. Commit. On any sqlite error rollback and raise `ChannelError` sanitized without SQL rows.
- `send(address, message, config, config_root)`: address raw target dict, resolve profile and lock, require non-empty `message.url`, title from `message.text.strip()`, require no attachments (ChannelError if message.attachments), call `add_bookmark`; backup directory from `state_dir`? Adapter signature lacks state_dir. Use `paths.state_dir()/firefox-backups` unless env; tests override env. Return `DeliveryResult(channel="firefox", destination=<resolved target label>, status=status, detail=detail, message_ids=[])`; status `skipped` on duplicate, `ok` on added. Label should be deterministic from address e.g. `firefox:<profile>:<root>:/<folder path>`.
- Tests create temp `profiles.ini` with default and named profiles, minimal `places.sqlite` tables with columns enough for adapter, verify bookmark in `unfiled_____` Other Bookmarks, nested folder creation under `toolbar_____`, existing `moz_places` reused, duplicate skipped no count change, lock file refusal, missing places/table error, bad URL/title/attachments rejected, profile selection by `default`, name, path, missing profile lists available, backup created, Firefox-format GUID length/charset, positions increment, config problem for missing profiles root, env override works.

- [ ] Write failing tests, implement, run suite, commit `feat(firefox): add Firefox bookmarks channel`.

### Task 8: Direct sends, broadcast preview/send, journal

**Files:**
- Create: `src/notify_mcp/journal.py`, `src/notify_mcp/service.py`
- Test: `tests/test_service_send.py`, `tests/test_broadcast.py`, `tests/test_journal.py`

**Interfaces:**
- `journal.append_event(state_dir: Path, event: dict) -> None` appends JSONL with UTC `ts` to `state/events.jsonl`; creates dirs 0700; best-effort 0600 file; event caller must not pass secrets; `journal.read_events(state_dir) -> list[dict]`.
- `service.ServiceError(Exception)`.
- `service.list_channels_data(config_root=None) -> dict`: keys `channels` list of `{name, configured, problem, capabilities, limits}`.
- `service.list_directory_data(config_root=None) -> dict`: recipients, targets, lists summaries with id, name, active/channels/addresses counts, list member/target counts; no secrets.
- `service.send_message(to, text="", subject="", url="", template=None, variables=None, channels=None, attachments=None, config_root=None, state_dir=None) -> dict`: `to` must be an existing recipient or target id in the directory (not both); raw emails/chat ids rejected. Recipient expansion uses address book channel selection; target sends once to its channel/kind/raw address. Template variables merged with recipient/target built-ins `id` and `name`; `text`, `subject` and `url` are rendered from templates/arguments. Capability checks: attachments require `capabilities.attachments`; non-empty url requires `capabilities.url` and Firefox requires non-empty url; empty text without attachments/url is invalid; subject non-empty on channel without subject capability is ignored? use rule: non-empty subject is allowed only when at least one destination supports subject or simply omitted per channel; channel capability checks require attachments false to block and url false to block, subject mismatch is not blocking. Attachments resolved once and validated per destination against channel capabilities and limits and against config `attachments.max_file_bytes`/`max_total_bytes` (effective limit is the smaller of adapter and config limits; config `allowed_roots` enforced). All destinations validated before first send; if any destination invalid, raise `ServiceError` with all problems and send nothing. Each destination result is a `DeliveryResult` dict; adapter exceptions become `failed` results with sanitized detail. Append journal event per destination (no body text, only ids, channel, status, attachment names/sizes/sha256) and summary event. Return `{"ok": bool(all ok), "results": [...], "attachments": [...]}`.
- `service.resolve_content(text, subject, template, variables, config_root) -> tuple[text_template, subject_template, url_template, variables_merged]`: require non-empty `text` or `template` or `url` (Firefox target missing text title/url is caught by destination validation); template file may provide `subject`, `text` and `url` defaults overridden by explicit args; variables must be string-keyed and values converted to str; template rendering happens per destination.
- `service.preview_broadcast(list_id, text="", subject="", url="", template=None, variables=None, attachments=None, config_root=None, state_dir=None) -> dict`: expand list. Channels selection per recipient: member `channels`, else list `channels`, else all channels in recipient addresses; only addresses with `active` and recipient `active` and member `active`, only selected channels that are configured (`configuration_problem` None). Unselected/unconfigured/inactive produce `skipped` entries with `id`, `channel`, `reason`. Targets added once regardless of recipient. Unique destination key is `(channel, canonical address JSON without active)`; duplicates skipped with reason `duplicate`. Per destination check capability attachments/url, limits and non-empty required fields (Firefox url and title, text-only channels need text); template render errors are blocking errors. `broadcast_id = sha256(canonical JSON of {list_id, text_template, subject_template, url_template, variables, attachment [name,size,sha256], destination keys})[:16]`. Save preview JSON (including rendered templates, variables, attachment absolute paths and hashes, destination dicts, skipped, errors, `ok`) to `state/previews/<id>.json` mode 0600; `ok = not errors`. Return `{broadcast_id, ok, counts: {by_channel, destinations, skipped}, destinations, skipped, errors, samples: [{channel, label, id, subject, text, url}]}` with samples limited to first 3 per channel.
- `service.send_broadcast(broadcast_id, config_root=None, state_dir=None) -> dict`: load preview; missing raises `ServiceError`; if not `ok` raise `ServiceError` naming errors; state file `state/sent/<id>.json`. Existing sent record with all destinations `ok` (and skipped destinations counted non-failed) returns `{"ok": True, "already_sent": True, "results": <stored>}` without adapter calls. Re-resolve attachments from stored paths and compare SHA-256/size with preview; any mismatch/missing raises `ServiceError` before any send. For destinations without an `ok`/`skipped` result, render template with destination built-ins (`id`, `name` = recipient or target id/name, list variables), call adapter; persist sent record atomically after each destination; append journal event per destination and summary. Return `{ok, already_sent: False, results: all destination result dicts, errors: []}`; `ok` false when any failed. `preview`/`sent` files written via temp file + `os.replace`; dirs 0700.

- [ ] Write failing tests covering the Review Focus items: duplicate addresses/targets, per-list unsubscribe vs global mute, channel defaults, raw address rejection, blocking before any adapter call, partial retry only failed, changed attachment hash, journal has no text/secrets, preview samples.
- [ ] Implement, run suite, commit `feat(broadcast): add direct sends, broadcasts and journal`.

### Task 9: MCP stdio server and complete CLI

**Files:**
- Create: `src/notify_mcp/mcp_server.py`
- Modify: `src/notify_mcp/cli.py`, `src/notify_mcp/__main__.py`
- Test: `tests/test_mcp_server.py`, `tests/test_cli.py`

**Interfaces:**
- `mcp_server.serve(stdin=None, stdout=None, stderr=None) -> int`: newline-delimited JSON-RPC 2.0, ignore empty lines, echo `id`; notifications get no response. Methods: `initialize` (protocolVersion `"2024-11-05"`, capabilities `{"tools":{"listChanged": False}}`, serverInfo `{"name": "notify-mcp", "version": __version__}`), `notifications/initialized` (no reply), `ping` -> `{}`, `tools/list`, `tools/call`. Unknown method -> error `-32601`; unknown tool -> tool error result `isError: true`; invalid params -> JSON-RPC error `-32602` or tool error with clear text.
- Tools and input schemas: `list_channels` (no args), `list_directory` (no args), `send` (`to` required string, `text` string, `subject` string, `url` string, `template` string, `variables` object of strings, `channels` array of strings, `attachments` array of absolute path strings), `preview_broadcast` (`list` required string, otherwise same content/attachments args including `url`), `send_broadcast` (`broadcast_id` required string). Reject unknown top-level tool arguments with clear tool error. Tool success result content is one text item with JSON `ensure_ascii=False`; tool exceptions become `isError: true` text from sanitized exception.
- CLI commands complete: `validate` prints directory/config errors and exits 1 on problems; `list-channels`; `send` flags `--to`, `--text`, `--subject`, `--url`, `--template`, `--var KEY=VALUE` repeatable, `--channel` repeatable, `--attach` repeatable; `broadcast preview` same content flags plus `--list`; `broadcast send ID`; `mcp`; `version`; outputs JSON for data commands and exit codes 0 ok, 1 failed/blocked, 2 usage. `mcp` calls `updater.maybe_spawn_auto_update()` best-effort when available then `serve()`.
- Tests run `python3 -m notify_mcp mcp` with temp env dirs, complete handshake, assert tool names and schemas, call `list_channels`/`list_directory` with empty config (must succeed), call `send` unknown id gets `isError` true naming available ids, malformed JSON gets parse error; CLI parser tests.

- [ ] Write failing tests, implement, run suite, commit `feat(mcp): add stdio MCP server and CLI commands`.

### Task 10: Installer, launcher, skill, client registration, self-update

**Files:**
- Create: `src/notify_mcp/updater.py`, `src/notify_mcp/data/skills/notify-mcp/SKILL.md`, `scripts/install_local.py`, `install.sh`, `install.ps1`
- Modify: `src/notify_mcp/cli.py`
- Test: `tests/test_updater.py`, `tests/test_installer.py`

**Interfaces:**
- `updater.UpdateError`; `github_head_sha(repo_url, ref, timeout=10) -> str` runs `git ls-remote <repo_url> <ref>` with timeout, parses first tab-separated SHA, raises `UpdateError` on failure; `download_archive(sha, repo_url, dest_dir) -> Path` fetches `https://github.com/BeliedFought/notify-mcp/archive/<sha>.tar.gz` with `urllib.request.urlopen` timeout 30 and safely extracts rejecting absolute paths, `..`, symlinks/hardlinks, more than 10000 members; returns extracted root containing `src/notify_mcp`; `smoke_check(version_parent: Path) -> None` runs `sys.executable -c` importing `notify_mcp` from `version_parent` and checking `__version__` equals package metadata; `install_tree(source_package_dir, versions_dir, sha) -> Path` copies package into `versions_dir/<sha>/notify_mcp` ignoring `__pycache__`, replacing only that version dir via temp + replace; `switch_current(data_dir, sha, previous_sha=None)` atomic `current` file and updates `install.json`; `read_install_metadata(data_dir) -> dict`; `install_skill(package_dir, home) -> Path` copies bundled `notify_mcp/data/skills/notify-mcp/SKILL.md` to `<home>/.agents/skills/notify-mcp/SKILL.md` atomically; `update(auto=False, data_dir=None, config_root=None, state_dir=None, repo_url=None, ref=None) -> dict` implements cooldown when auto (state `update.json` `last_check` epoch vs config `update.check_interval_hours`; auto disabled returns `{"status":"disabled"}`), lock file via `os.open(O_CREAT|O_EXCL)` in state dir with stale lock removal over 10 minutes, head compare with installed SHA, download/install/smoke/switch, prune version dirs keeping current and previous, copy skill on success, append journal `update` event, and on any exception restore previous `current` if switched and write journal `update_failed` then raise `UpdateError`; `maybe_spawn_auto_update() -> None` checks config auto and cooldown hint cheaply then spawns detached `[sys.executable, "-m", "notify_mcp", "update", "--auto"]` with `start_new_session=True` POSIX or `DETACHED_PROCESS|CREATE_NO_WINDOW` Windows, swallows spawn errors.
- `scripts/install_local.py`: `install(source_root: Path, sha: str, python_exe: str, home: Path | None = None, paths_override: dict | None = None) -> dict` copies `src/notify_mcp` to versions, writes metadata/current, writes stable launcher: POSIX `<bin>/notify-mcp` executable Python script using `#!/usr/bin/env python3`, reads data dir/current, inserts `versions/<sha>` into `sys.path`, calls `notify_mcp.cli.main()`; Windows `<bin>/notify-mcp.cmd` CRLF calling `"<python_exe>" "<data>/launcher.py" %*` plus `launcher.py`; creates config dirs via CLI `init` logic; registers clients best-effort and reports statuses; prints summary JSON.
  - `register_opencode(home, server: dict) -> dict`: path `~/.config/opencode/opencode.jsonc`; if absent create object with `mcp.servers.notify = {"type": "local", "command": [launcher, "mcp"], "disabled": False}`; if existing pure JSON (after whitespace only, `json.loads` succeeds) merge and write atomically; if JSONC with comments or invalid JSON skip with reason and do not touch; backup existing as `.bak` once? Skip backup extra; atomic write preserves mode.
  - `register_claude(home, command: list[str]) -> dict`: `~/.claude.json` pure JSON merge `mcpServers.notify = {"command": command[0], "args": command[1:]}`; invalid skip.
  - `register_codex(home, command: list[str]) -> dict`: append `[mcp_servers.notify]\ncommand = "..."\nargs = ["mcp"]\n` to `~/.codex/config.toml` if no `[mcp_servers.notify]` section; quote with JSON-style escaping (valid TOML basic string), idempotent.
  - Skill copy always to `~/.agents/skills/notify-mcp/SKILL.md`.
- `install.sh`: bash strict mode, `REPO_URL="https://github.com/BeliedFought/notify-mcp.git"`, `REF="refs/heads/main"`, require `git`, `python3`, `curl`, `tar`; resolve SHA via `git ls-remote`, temp dir with trap cleanup, download `https://github.com/BeliedFought/notify-mcp/archive/<sha>.tar.gz`, extract, run `python3 <root>/scripts/install_local.py --source <root> --sha <sha>`. `install.ps1`: same with `python`, `Invoke-WebRequest`, zip archive and `Expand-Archive`, executes `python <root>\scripts\install_local.py`.
- `cli.py update`: `--check` prints `{installed, remote, update_available}` without changing anything (network error exit 1); default and `--auto` call `updater.update(auto=...)`, print JSON; exit 0 on current/updated/skipped/disabled, 1 on failure.
- Tests: fake `git` via local bare repo or stub subprocess; tar extraction traversal rejected; smoke check on temp tree; update current/updated/failure rollback using monkeypatched archive download; cooldown and lock; launcher generated for POSIX runs `--version` through subprocess in temp paths; Windows cmd CRLF content asserted; registration creates/merges/skips commented JSONC and invalid JSON untouched; Codex block idempotent; skill copied and refreshed; shell script syntax `bash -n install.sh`.

- [ ] Write failing tests, implement, run suite, commit `feat(install): add installers, launchers, registration and self-update`.

### Task 11: Documentation, CI, packaging and end-to-end verification

**Files:**
- Create: `README.md`, `LICENSE`, `.gitignore`, `.github/workflows/tests.yml`
- Modify: `pyproject.toml` (package data includes `data/skills/**`, classifiers, MIT metadata, optional entry script `notify-mcp = notify_mcp.cli:main`)
- Test: run existing suite plus manual end-to-end.

- [ ] Write `README.md` in Russian following the repository typography rules (hyphen only, no letter ё, no ellipsis, no emoji/exclamation, no NBSP): purpose, install Linux and Windows, `notify-mcp init`, configuring Telegram bot in a channel, Yandex app password, Bitrix24 incoming webhook/dialog ids/upload folder id, Firefox profile/root/folder bookmarks with Firefox closed and backup location, address book schema examples, templates including `url`, attachments limits, CLI and MCP usage, auto-update and rollback, security, agent skill, troubleshooting table.
- [ ] Write `SKILL.md` in English with trigger description for when to use notify-mcp tools, address book first, preview before broadcast, attachments absolute paths, Firefox bookmarks need url/title and a closed Firefox profile, no secrets in chat, error handling; include YAML frontmatter `name: notify-mcp` and a precise trigger `description`.
- [ ] Add `.github/workflows/tests.yml` running `python3 -m unittest discover -s tests -v` on ubuntu-latest and windows-latest with Python 3.11 and 3.13, `bash -n install.sh` on ubuntu.
- [ ] `chmod +x install.sh scripts/install_local.py`; `.gitignore` covers `__pycache__/`, `*.pyc`, `.superpowers/`, `build/`, `dist/`, `*.egg-info/`.
- [ ] Verify: `python3 -m unittest discover -s tests -v` PASS; `python3 -m notify_mcp --help` shows commands; install into a temporary HOME via env overrides `HOME`/`XDG_*`/`NOTIFY_MCP_*`, run installed launcher `mcp` handshake from a Python subprocess, confirm `list_channels` and `list_directory` work with empty config and `version` prints SHA.
- [ ] Commit `docs: add README, skill, CI and packaging metadata`.
