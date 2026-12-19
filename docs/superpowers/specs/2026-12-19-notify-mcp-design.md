# notify-mcp design

## Intent

One standalone local MCP server lets agents send notifications and addressed mailings through Yandex Mail, Telegram and Bitrix24. The package is its own public GitHub repository, installs into Linux and Windows without depending on another repository checkout, updates itself from fresh commits on `main`, and is registered as a mandatory component of `cfg-opencode`.

## Goals

- Single MCP server with one tool surface; channels are adapters behind a common contract.
- Built-in channels: `telegram`, `mail`, `bitrix24`, `firefox`. Matrix is a later adapter, optional dependency, no core change.
- Firefox channel creates bookmarks in a chosen Firefox profile, in `Other Bookmarks` or a nested folder under a selected root.
- Per-machine address book: recipients, targets, lists, templates, secrets. Nothing is bundled or synchronized by the package.
- Addressed notifications and personalized broadcasts with preview, idempotency, rate limits and skips.
- Attachments from local absolute paths for all three channels, with limits and capability checks.
- Linux and Windows installers, stable launcher, versioned installs, rollback.
- Automatic update when `main` on GitHub has a new commit, plus manual `update`, `update --check`, `version`.
- Agent skill shipped inside the package and installed by the installer.
- `cfg-opencode` item `mcp-notify` in category `base` installs and registers the server as mandatory.

## Non-goals

- Web UI, open/click tracking, inbound reply processing, built-in scheduler, per-channel accounts per recipient, raw ad-hoc addresses outside the address book, downloading attachments from URLs, Matrix in the first release.

## Constraints

- Python stdlib only for the base package. `requires-python >= 3.11`.
- Linux config in `$XDG_CONFIG_HOME/notify-mcp` or `~/.config/notify-mcp`; state in `$XDG_STATE_HOME/notify-mcp` or `~/.local/state/notify-mcp`; data (versions, launcher, install metadata) in `$XDG_DATA_HOME/notify-mcp` or `~/.local/share/notify-mcp`.
- Windows config in `%LOCALAPPDATA%\notify-mcp\config`; state in `%LOCALAPPDATA%\notify-mcp\state`; data in `%LOCALAPPDATA%\notify-mcp`.
- Environment overrides: `NOTIFY_MCP_CONFIG_DIR`, `NOTIFY_MCP_STATE_DIR`, `NOTIFY_MCP_DATA_DIR`.
- Secrets live in files with mode 0600 on POSIX and a current-user-only ACL on Windows, or come from environment variables; they never appear in `opencode.jsonc`, config, logs, tool output or commits.
- The server starts and answers MCP `initialize`/`tools/list` with an empty or missing config and address book.

## Approaches considered

1. Ready-made MCP servers plus config. Rejected: no unified address book, broadcasts, preview or attachments model; two third-party supply chains.
2. CLI and skill without MCP. Rejected: user asked for an MCP server and one structured tool surface.
3. Own package with core, CLI and MCP entry point. Chosen.
4. Separate MCP server per channel. Rejected: agent would learn a new tool per channel and Matrix would multiply config drift.

## Architecture

- `notify_mcp.paths`: platform path resolution and mode helpers.
- `notify_mcp.config`: load `config.json`, channel settings, `{file:...}` secret resolution from config-relative paths, attachment and update settings.
- `notify_mcp.directory`: load `directory/recipients/*.json`, `directory/targets/*.json`, `directory/lists/*.json`; global id uniqueness across the three kinds; cross-reference validation; per-entity diagnostics with file and field.
- `notify_mcp.templates`: template files `templates/<id>.json` with `subject` and `text`, `{{var}}` rendering plus built-ins `{{id}}` and `{{name}}`.
- `notify_mcp.attachments`: resolve absolute paths, reject directories and relative paths, resolve symlinks, optional `allowed_roots`, compute size and SHA-256, enforce per-channel limits.
- `notify_mcp.channels`: registry with channel specs (capabilities, address schema, target schema, limits, required secret) and four adapters: Telegram, mail, Bitrix24, Firefox bookmarks.
- `notify_mcp.broadcast`: expand lists into destinations, deduplicate, render preview, store preview and sent state, send only from a preview id, resume only unsent/failed destinations.
- `notify_mcp.journal`: append-only JSONL event log in state dir without secrets or file content.
- `notify_mcp.mcp_server`: newline-delimited JSON-RPC 2.0 over stdio implementing `initialize`, `notifications/initialized`, `ping`, `tools/list`, `tools/call`.
- `notify_mcp.updater`: installed SHA metadata, `git ls-remote` check of `refs/heads/main`, archive download, extraction safety, smoke check in a new version directory, atomic `current` pointer switch, rollback, cooldown and lock.
- `notify_mcp.cli`: `init`, `validate`, `list-channels`, `send`, `broadcast preview|send`, `mcp`, `update [--check|--auto]`, `version`.
- `install.sh`, `install.ps1`, `scripts/install_local.py`: bootstrap and local install, stable launchers, client registration, skill copy.
- `skills/notify-mcp/SKILL.md`: bundled trigger and usage guidance.

## Address book

IDs are file stems, globally unique across recipients, targets and lists, `[a-z0-9][a-z0-9_-]*`. Recipient file:

```json
{"name": "Owner", "active": true, "addresses": [
  {"channel": "mail", "address": "owner@yandex.ru"},
  {"channel": "telegram", "chat_id": "123456789"},
  {"channel": "bitrix24", "user_id": "42"}
]}
```

Target file: `{"name": "...", "channel": "telegram", "kind": "channel", "chat_id": "-100..."}`; adapter validates adapter-specific fields and kinds. List file:

```json
{"name": "Clients", "channels": ["mail"], "targets": ["tg-news"],
 "members": {"ivan": {"channels": ["mail"]}, "anna": {"active": false}}}
```

Member `active: false` is per-list unsubscribe. Recipient or address `active: false` mutes globally. Channels default order: member `channels`, then list `channels`, then all channels present in the recipient addresses; only active, configured channels are used.

## Tools

- `list_channels()` returns each built-in channel with configured flag, capabilities and limits.
- `list_directory()` returns recipients, targets and lists with id, name, channels and active state.
- `send(to, text, subject?, url?, channels?, attachments?)`: `to` is a target id or recipient id. Target sends once; recipient sends to each active configured selected address. No raw addresses. `url` is required by the Firefox channel and rejected for channels without `url` capability.
- `preview_broadcast(list, text?, template?, variables?, subject?, url?, attachments?)`: expands, validates attachments and channel capabilities, renders samples, returns `broadcast_id` and blocks on unsupported, oversized or invalid destinations.
- `send_broadcast(broadcast_id)`: sends only a stored preview, returns per-destination results, never resends a successful destination for the same id.

Tool failures return MCP tool error (`isError: true`) with actionable text, including available ids on unknown aliases.

## Channel contract and behaviour

Adapter capabilities: `subject`, `attachments`, `url`, `formatting`; methods `validate_address`, `validate_target`, `send`. Shared result records have channel, destination, status (`ok`, `failed`, `skipped`), detail and provider ids. `OutboundMessage` carries `text`, `subject`, `url` and attachments.

- Telegram: Bot API over `urllib`; `sendMessage` for text, `sendDocument` multipart for files. With one file and text up to 1024 characters, text is the document caption; otherwise text is a separate message. Target kinds `channel` and `chat` use `chat_id`.
- Mail: SMTP SSL (`smtplib`, `email.message.EmailMessage`), default host `smtp.yandex.ru`, port 465; subject, UTF-8 text, base64 attachments with MIME type from `mimetypes`.
- Bitrix24: incoming webhook URL from secret file. `im.message.add` with `DIALOG_ID` (user id for personal dialog, target `dialog_id` for chat/channel). File upload through `disk.folder.uploadfile` base64 then attach returned id. Configurable throttle default 1 request per second and limited retry on 429/5xx.
- Firefox bookmarks: target-only channel, no recipient addresses, no attachments, no subject, requires `url` and a non-empty title in `text`. Capabilities `attachments: false`, `subject: false`, `url: true`, formatting `"plain"`. Target fields: `profile` (name in `profiles.ini`, `default` for `Default=1`, or `default-release` from `Install*` `Default=`; empty means default), `root` one of `other` (default, GUID `unfiled_____`), `menu` (`menu________`), `toolbar` (`toolbar_____`), `mobile` (`mobile______`), optional `folder_path` list of folder titles created under the root when missing. Config `channels.firefox` has `enabled` true, optional `profiles_root` override, `timeout_seconds` 5. Default profile roots: Linux `~/.mozilla/firefox`, Windows `%APPDATA%\Mozilla\Firefox`, macOS `~/Library/Application Support/Firefox`; environment `NOTIFY_MCP_FIREFOX_PROFILES_ROOT` overrides. URLs must start with `http://` or `https://`. Adapter refuses when the profile lock (`lock` or `parent.lock`) exists, while Firefox is running. Before writing it copies `places.sqlite` to state `firefox-backups/<profile>-places.sqlite.bak` and uses one immediate SQLite transaction: create missing folder rows, reuse existing `moz_places` row for the URL or insert one, insert a `moz_bookmarks` type 1 row with a generated 12-character Firefox GUID at the end of the folder, or skip with `skipped` if the same URL already exists directly in that folder. Never modifies existing bookmarks.

## Attachments and broadcast safety

Paths must be absolute, existing regular files; symlinks resolve to real path; optional `allowed_roots`; size and SHA-256 computed before send; channel limits checked before any network call. Preview lists path, name, size, SHA-256 and blocks when a channel lacks attachment support or limits are exceeded.

## Install, update and cfg-opencode integration

- GitHub repository `BeliedFought/notify-mcp`, license MIT.
- Installer copies `src/notify_mcp` into `data_dir/versions/<sha>/notify_mcp`, writes `install.json` and `current`, installs stable launcher (`notify-mcp` on Linux, `notify-mcp.cmd` plus `launcher.py` on Windows), ensures config directories, copies bundled skill to agent skill directories and registers MCP in detected clients where safe (pure JSON configs; commented JSONC is reported, not rewritten).
- Updater: checks `git ls-remote` SHA, downloads GitHub archive, extracts with path traversal protection, copies into new version dir, smoke checks import and CLI version, switches `current` atomically, keeps previous version for rollback. On server start with auto update enabled and cooldown elapsed it spawns `update --auto` detached; current session continues on old version. Lock prevents concurrent updates.
- `cfg-opencode` item `mcp-notify` is category `base`, server name `notify`, command is the stable launcher with argument `mcp`, installs through the package installer if missing, reports version/SHA and update check, but does not own updates because the package self-updates. Connection check must pass with an empty address book. The skill belongs to the package installer, no second copy in the archive.
- Firefox targets may be used in broadcast lists as channel targets; the `url` argument is rendered through the same placeholder variables as text and is required when any expanded destination uses the Firefox channel.
