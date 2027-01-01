# Data Registries Index

Index of the `data/registries/` folder in `notify-mcp`: repository debt registry and its directory routing. The folder stores committed registry zones per `doc/standards/skill_data_standards.md`; the index maps files per `doc/standards/index_nav_standards.md` (03.03, 05.01) and does not duplicate registry content. Decision order when a rule is missing - `project_standards.md` (07.06).

---

## Mandatory Application

Tagging this file (`@data/registries/_index_registries.md`) means the agent must use the index when working with data registries:

1. Pick relevant files from the domain registry and routing map.
2. Open only relevant files, never the whole folder.
3. Update this index on any `data/registries/` composition change; the table maps files, it is not a second registry.

The index applies to any work with `data/registries/`, tagged or not.

---

## Registry

### debts

| File | Purpose | When to apply |
|---|---|---|
| `debts.md` | Repository debt registry maintained by the `glob-debts` CLI; schema and lifecycle in `doc/standards/debt_standards.md` | Read active rows before work; write only through the debt CLI |

---

## Routing Map

| Task topic | File |
|---|---|
| Debt registry: list active debts, record, triage, confirm, review, close, migrate | `debts.md` |

---

## Index Auto-Update

On any `data/registries/` composition change (add, remove, rename, purpose change):

1. Reread the folder and update the domain registry table: every file except this index and `.gitkeep` has a row.
2. Update the routing map per `index_nav_standards.md` (04).
3. Check versions (not applicable: local repository index).
4. Report what was added, changed, and removed.
