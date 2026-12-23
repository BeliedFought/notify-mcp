---
name: notify-mcp
description: Use when the user asks to send a notification, message, email, Telegram post, Bitrix24 message or Firefox bookmark through notify-mcp tools; covers addressing by id, broadcast preview before send, absolute attachments, Firefox url and title requirements, closed Firefox profiles, secrets handling and safe error recovery.
metadata:
  version: 0.1.0
  status: stable
---

# notify-mcp

Use the `notify-mcp` MCP tools (`list_channels`, `list_directory`, `send`,
`preview_broadcast`, `send_broadcast`) or the equivalent CLI commands to deliver
notifications and bookmarks. The server uses a per-machine address book; raw
recipient addresses in tool arguments are rejected.

## Workflow

1. Call `list_channels` to see which channels are configured and which
   capabilities each channel supports.
2. Call `list_directory` to discover recipient, target and list ids. Never
   invent ids or pass raw email addresses, Telegram chat ids, Bitrix24 dialog
   ids or webhook URLs in tool calls.
3. Use `send` for one recipient or target id. Pass `text`, `subject`, `url`,
   `format`, `template`, `variables`, `channels` and `attachments` only with
   values supported by the selected channel. `format` is `plain` (default),
   `markdown` or `html`; check `capabilities.formatting` from
   `list_channels` (mail supports all three and sends plain plus HTML parts).
4. For a mailing, always call `preview_broadcast` first. Review destinations,
   counts, skipped entries and errors. Call `send_broadcast` with the returned
   `broadcast_id` only after the preview is valid and the user agrees. Retrying
   the same `broadcast_id` resends only destinations that failed earlier.
5. If a secret is missing, has permissions wider than 0600 or is rejected, ask
   the user to fix the secret file or environment variable. Never print, quote
   or ask for token values, passwords or webhook URLs in chat.

## Channel rules

- Telegram accepts text and attachments. With one attachment and text up to
  1024 characters the text becomes the document caption.
- Yandex Mail accepts a subject, text and attachments over SMTP SSL.
- Bitrix24 accepts text and attachments through an incoming webhook.
- Firefox bookmarks are target-only, need a non-empty `text` as title and a
  non-empty `url` starting with `http://` or `https://`, and reject
  attachments. Firefox must be closed while the target profile is updated;
  notify-mcp backs up `places.sqlite` before writing. If the profile lock
  exists, ask the user to close Firefox and retry.

## Attachments

Attachments must be absolute paths to existing regular files. Directories,
relative paths, symlinks that do not resolve to regular files, and paths
outside configured `allowed_roots` are rejected before any network call.
Preview records size and SHA-256; if a file changes or disappears before
`send_broadcast`, the send is blocked until a new preview is made.

## Templates and broadcasts

Templates live in the configured templates directory and can define text,
subject and url. Placeholders such as `{{name}}` and `{{id}}` are rendered per
destination. Broadcast sends are deduplicated by destination; one recipient
with duplicate addresses receives one copy. Treat preview errors as blocking:
fix configuration or content and preview again.

## Errors and updates

- Tool errors return `isError: true` with a sanitized explanation. Report the
  error to the user without retrying blindly; fix configuration, missing ids,
  invalid attachments or closed Firefox first.
- Never edit installed files under the versioned data directory, launcher or
  installed skill by hand. Use the installed launcher's CLI:
  `notify-mcp update --check` to inspect, `notify-mcp update` to update,
  `notify-mcp version` for the version line.
- Self-update is checked automatically at server start when enabled; a failed
  update rolls back to the previous version. Do not change client MCP config
  files that contain comments or invalid JSON automatically; print the manual
  fragment and ask the user.
