---
name: glob-debts
description: Manages the repository debt registry in data/registries/debts.md. Use when the user asks to list active debts, record a suspected finding, register a deferred defect or risk, triage, take, block, accept, close, reject, merge, review, edit, or confirm a debt, verify the registry schema, or migrate and import legacy debt sources into the registry.
allowed-tools: Bash(python3 ${CLAUDE_SKILL_DIR}/scripts/debt.py *), Bash(python3 ${CLAUDE_SKILL_DIR}/scripts/debt_check.py *)
disable-model-invocation: true
metadata:
  version: 0.2.14
  status: stable
  type: hub_glob
  purpose: Manages the repository debt registry: one file, one identity space, one lifecycle, and legacy migration.
  topic: debt registry, open debts, triage a debt, close a debt, review a debt, verify debts, migrate legacy debts
---

# Debt Registry

Manage `data/registries/debts.md` for the current repository. The registry is the only editable list of actionable debts; every other artifact references a debt identity instead of retelling the debt. The CLI is the only table writer; the checker validates the schema, evidence, links, and migration manifest.

Canon: `doc/standards/debt_standards.md`.

Interpreter: the examples use `python3`. On Windows, where `python3` may be a
Microsoft Store alias that does not run, use `python` or `py -3`; the scripts
need Python 3.10 or newer.

## When to use

- At session start, read active debts before planning.
- Register a confirmed deferred defect, data issue, contract gap, decision, risk, or docs mismatch.
- Triage, take, block, accept, close, reject, merge, or review a debt.
- Validate the registry before a commit.
- Inventory legacy debt sources and verify a migration manifest.

## Instructions

1. Read before writing:

   ```bash
   python3 ${CLAUDE_SKILL_DIR}/scripts/debt.py --format agent list --status open --status triaged --status in-work --status blocked
   ```

2. Register only a debt with evidence. A defect is fixed at once; a deferred defect enters with a deferral reason. Use `suspect` for an unproven finding (class, area, item, and `path:line` evidence; importance may stay `-`) and `open` for a registered debt. `confirm` moves a suspected row to `open`. Evidence is a tracked `path:line` under the repository root: `open`, `suspect` and `edit` refuse a path under `tmp/`, `data/reports/`, `data/cache/` or `.arch/`, an absolute path, or a `~` path.
3. Triage requires an importance, an owner, and one verifiable acceptance statement. Taking work sets `in-work` and records a spec or CR link. A blocked or accepted item needs a review date. Correct a wrong field with `edit`; it appends `edited: <fields>` to the history.
4. Close only with a commit, a test, or a measurement. The proof must resolve: the hash is a commit of this repository (`git cat-file -e`; an annotated tag hash peels to its commit, a blob or a tree is refused) and a test path or a measurement artifact is a tracked file of the tree. The closing proof goes into the history; a structured proof there that does not resolve is a checker warning. A regression opens a new identity with a related link.
5. Validate before a commit:

   ```bash
   python3 ${CLAUDE_SKILL_DIR}/scripts/debt_check.py --format report
   ```

   The checker also validates the ledger statuses and the ledger file set of `data/memory/memory.md` (`memory_standards.md`, 04.01, 04.03), independently of the debt registry, and that every manifest closing proof and every `Evidence` locator resolves outside the forbidden zones. A ledger line or a TODO that names a `Legacy-ID` alias resolves to its row like the new identity. Ledger lines in both forms are status-checked only in `active` ledgers; a `closed` or `superseded` ledger is a dated record and is not status-checked, and a ledger without a status carrier (the `memory.md` row or the ledger's own `Status:` header line) counts as `active`. A staged deletion of a ledger whose row is removed in the same commit is accepted when the ledger was not `active`; while the row stays in the staged `memory.md` the deletion is refused. Under `--staged` it sees deletions and type changes of the registry, a manifest, `memory.md` and the ledgers named there, and reports a deleted registry, manifest, memory registry or listed ledger and any non-regular index entry as named findings.

6. Never hand-edit the table. The detail blocks may be edited by the owner; the checker validates them.
7. A legacy registry without the `<!-- debt-registry: schema=1 -->` marker is read-only. Inventory it, verify the migration manifest, and run `migrate import --dry-run` before writing: the import replaces the legacy file in place when every legacy row is named by the `Legacy ID` of a manifest row.
8. The registry contains no secrets, tokens, personal data, or absolute host paths.
9. Every writing command holds the lock file `.git/locks/glob-debts.lock` for its whole read-modify-write, so two CLI runs at the same time serialize: identities stay unique and no row is lost. The lock file lives under the git directory of the repository, which is never committed and exists in every clone; a root without `.git` keeps it next to the registry. `list` and `show` take no lock.

## Commands

- `list` filters by `--status`, `--class`, `--area`, `--importance`; `--summary` prints `active` and the per-status breakdown.
- `show <id>` prints one row and its detail block.
- `suspect` registers an unproven finding; `open` registers a row; `confirm` moves a suspected row to `open`; `triage`, `take`, `block`, `accept`, `close`, `reject`, `duplicate`, `review` move it through the lifecycle.
- `edit <id>` corrects item, evidence, class, importance, area and the detail fields; status, opened and closed dates stay with the transitions, review is editable. `--legacy-id <D-host-YYYYMMDD-NN-NN>` on `open`, `suspect` and `edit` writes the Legacy-ID alias of a migrated row (`-` clears it); a malformed alias is refused. `accept` and `close` refuse a row without importance.
- `migrate scan` inventories debt-like and risk-like sources; `migrate verify --manifest <path>` validates a manifest before import (`--post-import` cross-checks it against the registry); `migrate import --manifest <path>` writes the `imported`, `suspected`, `closed` and `aggregate` rows after a `--dry-run`, replaces a legacy registry in place, validates the resulting registry and reports every conflict before writing; the lifecycle columns reproduce status, owner, acceptance, review and closing state.
- Every mutation supports `--dry-run`.
- Output formats: `--format report` for a person, `--format agent` when an agent reads stdout, `--format porcelain` for a program. The default is `report`.
- Exit codes: `0` success, `1` runtime or finding, `2` usage or cannot evaluate.

## Examples

1. Register a deferred defect:

   ```bash
   python3 ${CLAUDE_SKILL_DIR}/scripts/debt.py open --class defect --importance S2 --area dash --item "Empty selection reads as all" --evidence web/templates/dash/batch_control.html:120 --context "The server treats an empty list as no filter" --owner alice
   ```

2. Triage and close:

   ```bash
   python3 ${CLAUDE_SKILL_DIR}/scripts/debt.py triage D-dash-20261208-01 --owner alice --acceptance "An empty selection returns an empty result"
   python3 ${CLAUDE_SKILL_DIR}/scripts/debt.py close D-dash-20261208-01 --test test/dash/dash_check_empty_selection.py
   ```

## References

- `references/schema.md` - read before adding or validating a row: columns, statuses, required fields, evidence, and identity.
- `references/migration.md` - read before inventorying or migrating legacy debt sources.
- `scripts/debt.py` - call for every registry read and write.
- `scripts/debt_check.py` - call for validation and the pre-commit gate.
