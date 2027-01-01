# Change Requests Index

Index of the `doc/change_requests/` folder in `notify-mcp`. Entry point: the active request registry and the routing map. Archived requests (`.arch/`) are not listed; their slugs still count in new-slug uniqueness checks. Skeleton, registry, and routing map - `index_nav_standards.md` (03, 04, 05.01, 06). Request canon - `doc/standards/change_request_standards.md`. The agent maintains this index manually on every folder composition change; `glob-update-indexes` does not regenerate it.

Decision order when a rule is missing - `project_standards.md` (07.06).

---

## Mandatory Application

Tagging this file (`@doc/change_requests/_index_change_requests.md`) means the agent must use the index when working with change requests:

1. Pick relevant files from the registry and routing map.
2. Open only relevant files, never the whole folder.
3. Update this index on any `doc/change_requests/` composition change.

The index applies to any change-request work, tagged or not.

---

## Request Registry

| File | Topic | Status | Execution |
|---|---|---|---|

No active request.

---

## Routing Map

| Task topic | File |
|---|---|
| Create, maintain, agree, transfer to a spec, or archive a CR; CR folder index | canon - `doc/standards/change_request_standards.md` |

---

## Auto-Update

On any `doc/change_requests/` composition change (create, status change, transfer to a spec, archive, reject):

1. Update the registry: composition, topics, statuses, execution.
2. Refresh the routing map per `index_nav_standards.md` (04).
3. Report what was added, changed, transferred, or rejected.
