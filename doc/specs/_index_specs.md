# Specifications Index

Entry point to `doc/specs/` in `notify-mcp`. Lists the active specification and routes tasks to it.

---

## Mandatory Application

Tagging this file means: pick files from the registry and map, open only relevant files, and update the index on any `doc/specs/` composition change.

---

## Root Files Registry

| File | Type | Purpose |
|---|---|---|
| `spec_notify_mcp.md` | Module specification | Canonical layout, paths, configuration, install state, skill manifest, MCP connection check and verification of notify-mcp |
| `spec_ui.html` | UI mockup | Console UI reference for the plain JSON CLI and MCP stdio output: output point map, role palette, frames, JSONL journal fragments and project method (layout version 1.0.0) |

---

## Routing Map

| Task topic | File |
|---|---|
| notify-mcp layout, configuration, deployment, skill packaging, tests | `spec_notify_mcp.md` |
| Console UI reference: output map, JSON output frames, journal fragments, project method | `spec_ui.html` |

---

## Index Auto-Update

On any `doc/specs/` composition change, update the registry and routing map.
