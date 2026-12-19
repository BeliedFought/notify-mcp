# Specifications Index. Version 1.0.0

Entry point to `doc/specs/` in `notify-mcp`. Lists the active specification and routes tasks to it.

---

## Mandatory Application

Tagging this file means: pick files from the registry and map, open only relevant files, and update the index on any `doc/specs/` composition change.

---

## Root Files Registry

| File | Type | Purpose |
|---|---|---|
| `spec_notify_mcp.md` | Module specification | Canonical layout, paths, configuration, install state, skill manifest and verification of notify-mcp |

---

## Routing Map

| Task topic | File |
|---|---|
| notify-mcp layout, configuration, deployment, skill packaging, tests | `spec_notify_mcp.md` |

---

## Index Auto-Update

On any `doc/specs/` composition change, update the registry, routing map and this version header.
