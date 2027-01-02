# Debt Registry. Version 5.4.3

<!-- standard-meta
summary: Canon for repository debt registry: storage, identity, schema, statuses, evidence, links, CLI, gate and legacy migration.
triggers: debt registry; debts.md; debt id; debt status; debt lifecycle; debt evidence; debt CLI; debt gate; debt duplicate; debt migration; legacy debts; manifest; debt triage; debt close
always: false
budget_lines: 521
-->

Canon for the repository debt registry: one committed file, one identity space, one lifecycle, one checker. A debt is a known deferred item with evidence, impact, and a decision or a recorded deferral reason. The registry is the only editable list of actionable debts in a repository. The document supplements `project_standards.md` and applies on top of it. Decision order when a rule is missing or ambiguous - `project_standards.md`, 07.06.

The registry is not a task tracker, an idea log, a session archive, or a second memory. It records debts that already have evidence; it does not collect intentions.

---

## Table of Contents

**01. Purpose and boundaries:** 01.01 Purpose - 01.02 Boundary with adjacent mechanisms - 01.03 Terms

**02. Storage and portability:** 02.01 Registry file - 02.02 Portability - 02.03 Write rules

**03. Record schema:** 03.01 Table - 03.02 Detail block - 03.03 Evidence - 03.04 Identity

**04. Lifecycle:** 04.01 Statuses - 04.02 Transitions - 04.03 Closing - 04.04 Review

**05. Classification:** 05.01 Classes - 05.02 Importance - 05.03 Deferred defect and TODO

**06. Links:** 06.01 Ledger - 06.02 CR and specification - 06.03 TODO - 06.04 Frozen state and risk registers

**07. Tooling and gate:** 07.01 CLI - 07.02 Checker - 07.03 Pre-commit gate

**08. Legacy migration:** 08.01 Sources - 08.02 Pipeline - 08.03 Dispositions - 08.04 Deduplication - 08.05 Cleanup and no duplication - 08.06 Verification and rollback

**09. Relations and versioning**

---

## 01.01. Purpose

*Mandatory.*

The registry answers five questions without reading chat, ledgers, or a defect sweep:

- what is open, blocked, or accepted, and how important it is;
- who owns an actionable debt and what closes it;
- what evidence proves the debt and the published number, with a measurement window;
- which CR, specification, or commit carries the work;
- when the owner reviews a risk or a blocked item.

One registry per repository, one identity space, one lifecycle. A debt exists as an object in the registry; every other artifact references its identity instead of retelling it.

---

## 01.02. Boundary with adjacent mechanisms

*Mandatory.*

| Mechanism | Boundary |
| --------- | -------- |
| Session ledger (`memory_standards.md`, 04.03) | the session handoff; its debt section carries identifiers and the next action, not the debt text |
| Change request (`change_request_standards.md`, 01.03) | path selection before execution; a debt may open a CR, a CR is not a debt registry |
| Specification (`project_standards.md`, 07.02) | the execution contract; acceptance criteria are copied from the debt row, the durable link is the spec |
| Lessons log (`project_standards.md`, 01.01.07) | transferable experience; a lesson is not a debt |
| Frozen baselines and canon counters (repository baseline files) | gate state with its own ratchet; the registry holds at most one aggregate row with a link and never copies counters |
| `SECURITY.md` and `doc/specs/overrides.md` | risk and deviation registers; a security risk stays in its register and is linked, not duplicated |
| `TODO` (`code_standards.md`, 01.02) | a planned change; a TODO may reference a debt identity, a defect is not a TODO |
| Agent memory (`memory_standards.md`, 01.01) | working context; memory is not debt state |

---

## 01.03. Terms

*Mandatory.*

- **Debt** - a confirmed deferred item with evidence and a removal or acceptance condition.
- **Suspected** - a finding traced to code but not measured or proven; the registry keeps it with a lower status, never as a closed item.
- **Legacy debt** - an item migrated from a ledger, a sweep, or an older registry; it keeps a legacy identity alias.
- **Frozen debt** - an entry of a baseline gate, for example a UI canon or naming baseline; it is a counter, not an action item.
- **Removal condition** - the verifiable statement that ends the debt; synonymous with acceptance for imported legacy rows.
- **Owner** - the role or user slug responsible for the next transition; never a secret or a personal contact.

---

## 02.01. Registry file

*Mandatory.*

- The registry is `data/registries/debts.md`, one file per repository, shared level, no host subfolder.
- The file is committed and pushed: `data/registries/` is a tracked exception in `.gitignore` (`project_standards.md`, 01.01; `skill_data_standards.md`, 02.01). A fresh clone carries the full registry.
- The file starts with a machine marker and an H1:

  ```markdown
  <!-- debt-registry: schema=1 -->
  # Registry: debts
  ```

- The registry is a domain of `data/registries/`; the directory index `data/registries/_index_registries.md` is mandatory when the directory exists, lists the registry, covers every domain of the directory with one section per domain, and maps files without duplicating the registry (`index_nav_standards.md`, 03.03, 05.01).
- The migration manifest `data/registries/debts-migration-<YYYYMMDD>.md` is committed next to the registry; it proves that every legacy source row was processed (08).
- The registry never lives in `tmp/`, `data/reports/`, `doc/change_requests/.arch/`, or `.arch/`: those paths are untracked or git-ignored and do not reach another machine.

---

## 02.02. Portability

*Mandatory.*

A clone on any machine must continue the work without local state:

- the registry, the CLI, the checker, the template, and the hook live in the repository; a mirror in `~/.config/opencode/skills/` is optional and never the source;
- the tool and the checker use the standard library and vendored helpers; no project dependency and no machine-local install;
- evidence paths are relative to the repository root, with forward slashes; no absolute path, home directory, drive letter, or `~` path;
- measurements use a committed SQL or script plus a measurement window and a mart stamp; a small extract may be committed, a large one is reproduced;
- the durable link is a specification and a commit; an archived CR is not a link target;
- no stored total is authoritative: the CLI computes the active count and the per-status breakdown; a hand-written count goes stale and conflicts;
- before a write, pull; allocate the identity from the pulled file; reject a duplicate identity and a duplicate item;
- a registry change is committed with the task; the session ends with a clean `git status` for the registry, as for the ledger (`memory_standards.md`, 05).

---

## 02.03. Write rules

*Mandatory.*

- The CLI is the only writer of table rows; manual table edits are rejected by the checker. Detail blocks may be edited by an agent or the owner and are schema-checked.
- Mutating commands support `--dry-run` and never prompt silently (`project_standards.md`, 03.01).
- Writes are atomic: a hidden temporary file in the same directory, flush, `os.fsync()`, `replace`; UTF-8 always.
- Console output follows `cli_output_standards.md`: `report` for a person, `agent` for an agent, `--porcelain` for a program; one channel, one format (01.01, 01.04).
- The registry contains no secrets, tokens, passwords, personal data, or host credentials (`project_standards.md`, 05.01).

---

## 03.01. Table

*Mandatory.*

The registry is one table sorted by identity. One row per debt; no multi-line cell; no blank line inside the table.

| Column | Content |
| ------ | ------- |
| `ID` | `D-<scope>-<YYYYMMDD>-<NN>` or a legacy identity (03.04) |
| `Class` | one value of 05.01 |
| `Importance` | `S1`, `S2`, `S3`, or `-` before `triaged` (05.02) |
| `Status` | one value of 04.01 |
| `Area` | a closed scope slug from the registry header, for example `dash`, `db`, `web`, `ops` |
| `Item` | one factual sentence; no path, no measurement, no solution |
| `Evidence` | a compact locator; the full proof is in the detail block (03.03) |
| `Opened` | `YYYY-MM-DD` of the original finding; kept on migration |
| `Review` | `YYYY-MM-DD` of the next review, or `-` |
| `Closed` | `YYYY-MM-DD` of the closing transition, or `-` |

The table is scanned through the CLI. The detail block is authoritative for context, impact, acceptance, owner, options, and history.

---

## 03.02. Detail block

*Mandatory for `triaged`, `in-work`, and `blocked`; optional elsewhere.*

The block follows the table, one block per open identity, in the table order:

```markdown
### D-dash-20261208-01

- Context: what is broken and why it is a debt rather than an immediate fix.
- Impact: the published number or contract that changes and how many screens or rows it touches.
- Acceptance: one verifiable statement; never "improve" or "review".
- Owner: `<role-or-user-slug>`.
- Options and decision: the alternatives and the selected one, when the owner chose.
- History: `YYYY-MM-DD - registered`; `YYYY-MM-DD - triaged by <owner>`; `YYYY-MM-DD - closed by <commit-or-test>`.
```

- The owner is mandatory from `triaged` onward; acceptance is mandatory for `triaged` and `in-work`, and a `blocked` row states the condition that unblocks it.
- The history is append-only; a status change without a history line is a schema error.
- A closed row keeps its table row forever; the detail block may be reduced to the closing history.

---

## 03.03. Evidence

*Mandatory.*

- **Locator:** `path:line` from the repository root; the file is tracked. For SQL, name the query file and its parameters; for a UI defect, name the template and the call site. A source retired during migration uses the manifest locator `line@<tag>` (08.02); that form is not registry evidence.
- **Number:** every published number carries a measurement window `YYYY-MM-DD..YYYY-MM-DD` and the mart snapshot stamp. Without a window the status is at most `suspected`.
- **Artifact:** a committed SQL or script reproduces the measurement; the script is the evidence. A small immutable extract may be committed as a fixture under `test/<domain>/` when the source cannot be re-read (`cli_data_standards.md`, 02.04); a large extract is reproduced, not attached.
- **Forbidden proof:** `tmp/`, `data/reports/`, `data/cache/`, `.arch/`, `~`, an absolute host path, a chat quote, a deleted file. The checker rejects such a locator in the `Evidence` column, and `open`, `suspect` and `edit` refuse it.
- **Closing proof:** a commit hash, a test path, or a measurement artifact. A commit cannot cite its own hash; the hash is written in the next commit, and the closing transition cites the existing commit, test, or measurement. The proof resolves: the checker verifies that the hash is a commit of this repository (`git cat-file -e`, which peels an annotated tag to its commit and refuses a blob or a tree) and that a test path or a measurement artifact is a tracked file of the tree or of the migration tag; a manifest `Closing proof` that does not resolve is a checker error.

---

## 03.04. Identity

*Mandatory.*

- New identity: `D-<scope>-<YYYYMMDD>-<NN>`.
- `scope` is a closed slug from the registry header: a repository or domain short name (`dash`, `db`, `web`, `ops`, `std`). It contains no hostname, user name, or personal data.
- `YYYYMMDD` is the registration date, not the historical finding date; the original date stays in `Opened`.
- `NN` is allocated from the maximum for the same scope and date after a pull; a duplicate identity is rejected by the checker.
- Legacy identity: an item imported from an older registry keeps its original identity as a `Legacy ID` alias; new references use the new identity, and lookup resolves both. The alias is recorded in the migration manifest (08.03) and stored in the detail block as `Legacy-ID`, so `show`, `edit` and the transitions accept either identity. The checker resolves a ledger line and a TODO against both identities too (06.01, 06.03).
- An identity is never reused. A merged row points to the canonical identity and keeps the merged identity as a tombstone in the manifest; a closed row keeps its identity forever.

---

## 04.01. Statuses

*Mandatory.*

| Status | Meaning | Required fields |
| ------ | ------- | --------------- |
| `suspected` | traced to code, not measured or proven | class, area, evidence locator |
| `open` | registered, no decision yet | class, area, evidence |
| `triaged` | confirmed and worth work | class, area, importance, evidence, owner, acceptance |
| `in-work` | a specification or a CR is open | owner, link to the spec or CR |
| `blocked` | waits for an external condition | reason, owner, review date |
| `accepted` | an accepted condition or limitation, not planned work | reason, review date |
| `closed` | the removal condition is met | closing proof, closed date |
| `rejected` | the owner decided not to act | date, reason |
| `duplicate` | merged into another identity | canonical identity |

`accepted` describes a condition the owner accepts, for example a limitation of an environment; it is not a synonym of `triaged`.

A `suspected` or `open` row may keep `-` in `Importance`; triage sets it (05.02).

---

## 04.02. Transitions

*Mandatory.*

- Main path: `suspected` -> `open` -> `triaged` -> `in-work` -> `closed`.
- `open` or `triaged` may go to `blocked`, `accepted`, `rejected`, or `duplicate` with a recorded reason.
- `blocked` returns to `triaged` when the external condition clears.
- `closed` is final; a regression opens a new debt with a `Related` link to the closed identity.
- Every transition is written to the detail block history with a date and the actor; the CLI writes the table and the history together.

---

## 04.03. Closing

*Mandatory.*

- A debt closes only with a commit, a test, or a measurement that satisfies the acceptance statement.
- The closing evidence is written into the row and the history; a close without evidence is a checker error.
- An imported `closed` row carries the manifest `Closing proof` (`commit <hash>`, `test <path>`, or `measurement <artifact>`) and a `Closed` date; `migrate import` writes the proof into the history as `closed by <proof>`. A migration source path is not a closing proof by itself.
- The closing commit is referenced by an existing hash, a test path, or a measurement artifact; the current commit is referenced by the next commit or by the spec, never by itself.
- A rejected debt records the date and the reason; a duplicate records the canonical identity.

---

## 04.04. Review

*Mandatory.*

- `Review` is mandatory for `blocked`, `accepted`, and a `risk` class debt; it is recommended for `triaged`.
- The default cadence is 90 days unless the owner sets another date.
- An overdue review is a checker warning, not a schema failure; the owner either re-dates the row or changes the status.
- A review changes the date, the status, or the evidence; a review that changes none of them is not a review.

---

## 05.01. Classes

*Mandatory.*

| Class | Meaning |
| ----- | ------- |
| `defect` | a visible error or a wrong published number |
| `data` | source data quality, a missing source, or a currency or rate gap |
| `contract` | shared screen or API semantics, for example an empty selection |
| `decision` | a rule the owner must set; no technical fix exists yet |
| `risk` | an accepted dependency, limitation, or exposure with a review date |
| `docs` | documentation that contradicts code or a published contract |
| `debt` | legacy generic class; new rows use a specific class |

A defect is not a debt by itself: `code_standards.md` 01.02 requires an immediate fix. Only a deferred defect enters the registry, and the deferral reason is mandatory in the detail block.

---

## 05.02. Importance

*Mandatory.*

- `S1` - distorts a published number, loses data, or breaks a contract with money or compliance impact.
- `S2` - visible behavior, a trap, or a wrong interaction on a screen.
- `S3` - cosmetics, documentation, or a low-impact hygiene item.

Importance is set at `triaged` and does not change silently; a change is recorded in the history. A `suspected` or `open` row may keep `-` in the cell until triage.

---

## 05.03. Deferred defect and TODO

*Mandatory.*

- A defect is fixed at once; a deferred defect is a registry row with a reason and an owner.
- `TODO` format: `TODO(owner): summary`; when the planned change is tied to a debt, `TODO(owner, D-<scope>-<YYYYMMDD>-<NN>): summary`.
- A TODO without an identity is not a debt; a TODO whose identity is missing, closed, or rejected is a checker error.
- A defect is never left as a TODO (`code_standards.md`, 01.02).

---

## 06.01. Ledger

*Mandatory.*

- The ledger section `## Debts` carries identifiers, the next action, and the count computed by the CLI; it does not retell the debt. The count is `active` = `open` + `triaged` + `in-work` + `blocked`, with the per-status breakdown; `suspected` and `accepted` are outside it.
- The form: `- D-<...> - <status> - <next action>`; a closed item may appear as `- D-<...> - closed`. A line names the new identity or its `Legacy-ID` alias; the checker resolves both (03.04). Both forms are checked in `active` ledgers; a `closed` or `superseded` ledger is a dated record and is not status-checked; a ledger without a status carrier counts as `active`. The carrier is the ledger row of `memory.md` (`memory_standards.md`, 04.01, 04.03) or the ledger's own `Status:` header line.
- The ledger is a session handoff, not a debt source: a new debt is opened in the registry and referenced from the ledger.
- Active debt rows are listed through the CLI before work: `python3 -B doc/skills/glob-debts/scripts/debt.py list --status open --status triaged --status in-work --status blocked`; a row is read with `show <id>`; `data/registries/debts.md` is never read whole.

---

## 06.02. CR and specification

*Mandatory.*

- A CR may be opened from a debt row; the CR header records `Debt: D-...` (`change_request_standards.md`, 03.01, 03.04).
- Taking a debt into work sets `in-work` and links the CR or the specification; a small debt may be executed directly per `change_request_standards.md`, 04.03.
- The durable link is the specification (committed) and the closing commit; a CR archived to `.arch/` is metadata, not a dependency.
- Acceptance criteria are copied from the debt row; a change to the acceptance returns the debt to `triaged`.

---

## 06.03. TODO

*Mandatory.*

See 05.03. The checker resolves the identity in a TODO against the registry, a `Legacy-ID` alias included (03.04); a TODO in a generated or vendored tree is out of scope.

---

## 06.04. Frozen state and risk registers

*Mandatory.*

- Baselines and canon counters keep their own gate and ratchet; the registry holds one aggregate `risk` row with a link to the baseline and never copies the counter.
- `SECURITY.md` and `doc/specs/overrides.md` remain separate registers; an overlapping item is linked, not duplicated.
- The link is bidirectional: the registry row names the source path and line, and the source carries one back-pointer with the aggregate identity (`D-...`). A `pointer` marker without a concrete identity is not a link; use the `aggregate link` action (08.03, 08.05).
- A frozen entry that becomes actionable gets its own debt row and a link back to the baseline; the baseline entry stays until the gate is updated.

---

## 07.01. CLI

*Mandatory.*

One command in the repository skill, not a per-repository copy of the logic:

- commands: `list`, `show`, `suspect`, `open`, `confirm`, `edit`, `triage`, `take`, `block`, `accept`, `close`, `reject`, `duplicate`, `review`, `migrate`;
- `list` filters by `--status`, `--class`, `--area`, `--importance`; `--summary` prints `active` and the per-status breakdown (06.01);
- `suspect` registers an unproven finding with class, area, item, and evidence; importance may stay `-` until triage;
- `confirm <id>` moves a `suspected` row to `open`; it is the only promotion of an unproven finding;
- `edit <id>` changes item, evidence, class, importance, area and the detail fields (context, impact, acceptance, owner, review, link, measurement); status, opened and closed dates stay with the transitions; review is editable; each edit appends an `edited: <fields>` history line;
- `migrate verify --manifest <path> [--post-import]` validates the manifest before import; `--post-import` cross-checks imported identities and merged canonicals against the existing registry. `debt_check.py` runs the cross-check after import;
- `migrate import --manifest <path>` writes the `imported`, `suspected`, `closed`, and `aggregate` manifest rows in one pass; the optional `Status`, `Owner`, `Acceptance`, `Review`, `Closed`, `Closing proof` and `Link` columns reproduce the lifecycle state; `--dry-run` validates without writing, and every conflict is reported before any write. A legacy registry is replaced in place when every legacy identity is named by the `Legacy ID` of a manifest row or by the `Canonical` of a `merged` row; a malformed legacy row stops the import, and a row of the registry source carries the `line@<tag>` locator because the file is replaced;
- formats: `report` for a person, `agent` for an agent, `--porcelain` for a program (`cli_output_standards.md`, 01.01, 01.04);
- `--dry-run` on every mutation (`project_standards.md`, 03.01); atomic write; exit `0` success, `1` runtime or finding, `2` usage or cannot evaluate;
- the CLI writes the table and the history; a manual table edit is rejected.

---

## 07.02. Checker

*Mandatory.*

The checker validates:

- the file header, the table schema, and the column count;
- identity format, uniqueness, legacy aliases, and no reuse;
- status, class, and importance sets; required fields per status;
- evidence format, forbidden zones (03.03), tracked paths, measurement window for a number;
- closing proof for `closed`, where a structured history proof that does not resolve is a warning; date and reason for `rejected`, canonical identity for `duplicate`; an imported `closed` row also requires a manifest `Closing proof` that resolves (03.03);
- owner and acceptance for `triaged` and `in-work`;
- review date for `blocked`, `accepted`, and `risk`;
- links to CR, specification, and commit; TODO identities;
- the ledger statuses, with an identity resolved through its `Legacy-ID` alias, and the ledger file set of the memory registry (`memory_standards.md`, 04.01, 04.03);
- manifest completeness for a migration: one disposition per row, unique source/locator pairs, summary counts against actual rows, resolvable locators including `line@tag` with a line matching the `Raw` cell, unique imported identities, lifecycle fields per status, closing proofs, zero `pending` (08.06), and, after `--post-import` or in the post-import checker, every `imported` identity and every `merged` canonical present in it; the duplicate gate (08.05);
- absence of secrets and personal data.

Exit `0` when clean, `1` when a finding exists, `2` when the checker cannot evaluate the input.

---

## 07.03. Pre-commit gate

*Mandatory where the debt skill is installed.*

- The checker runs on staged registry, manifest, ledger, and TODO changes and on a staged markdown file of an active path (`doc/specs/`, `doc/change_requests/`, `data/memory/`, `diag/`, `override/`, `SECURITY.md`) with `--staged`; a repository without the skill degrades to a warning.
- The gate is listed in the repository gate matrix where one exists; a new step requires its matrix row.
- A failing check blocks the commit; `--no-verify` is forbidden (`project_standards.md`, 06.01).
- The gate does not rewrite the registry; it only reports.
- Distribution: the check reaches a repository only when `hub-sync-skills` copies the `glob-debts` skill and `hub-sync-standards` copies the hook that contains this check. A standards-only sync leaves the check as a warning; a skills-only sync leaves the hook without the check.

---

## 08.01. Sources

*Mandatory.*

Legacy debt lives in several shapes; the migration handles all of them:

- an existing registry (`data/registries/debts.md`) with rows and identities;
- a table inside a specification, a defect sweep, or an audit report;
- a per-skill debt file with open and closed tables;
- prose in a session ledger, a run journal, memory, or a decision note;
- a frozen baseline, a canon counter, or a naming baseline;
- a risk register (`SECURITY.md`, overrides);
- a TODO or a plan item.

A frozen counter and a risk register are not imported row by row; they get a boundary and an aggregate link (06.04).

---

## 08.02. Pipeline

*Mandatory.*

1. **Freeze** - tag `pre-debts-migration`, push the tag, record the repository commits, run the inventory read-only.
2. **Inventory** - list every source with its file, row count, hash, and owner; a source without a count is not accepted.
3. **Extract** - write every candidate to the manifest with its raw text and locator; no source edit yet. The locator is `line` or `line@<tag>` read at the freeze tag.
4. **Disposition** - assign one value from 08.03 to every source row.
5. **Deduplicate** - exact, semantic, and cross-repository (08.04).
6. **Normalize evidence** - resolve paths and windows; downgrade an unresolvable item to `suspected`, never fabricate.
7. **Import** - write the registry and the manifest in one commit, or run `migrate import --manifest` with `--dry-run` first; the optional manifest lifecycle columns `Status`, `Owner`, `Acceptance`, `Review`, `Closed`, `Closing proof` and `Link` reproduce the state; the gate stays off. A legacy registry is replaced in place: every legacy row is a manifest row with its `Legacy ID`, whatever its disposition.
8. **Retire sources** - pointers, generated views, or historical markers (08.05) in a second commit.
9. **Verify** - counts, a fresh clone, a second agent, and the duplicate gate (08.06).
10. **Cutover** - enable the gate, the session entry, and the indexes; open one new debt through the CLI as a smoke test.

---

## 08.03. Dispositions

*Mandatory.*

Every source row receives exactly one disposition:

| Disposition | Meaning |
| ----------- | ------- |
| `imported` | a new registry row with a new identity |
| `merged` | a duplicate; the canonical identity is recorded |
| `closed` | a real closed debt with resolvable evidence; imported closed |
| `suspected` | unverified; imported with the `suspected` status |
| `not-a-debt` | a note, a rule, a feature, or an observation |
| `superseded` | obsolete; the reason is recorded |
| `out-of-scope` | another registry or an external system; a link is recorded: the `Source` locator for a completed document, the owning register named in `Reason` when it differs |
| `aggregate` | a baseline or a register gets one aggregate `risk` row with a bidirectional link; no row per entry |
| `pending` | migration not finished; the gate stays off |

A source row without a disposition blocks the migration. The manifest is the proof that nothing was lost. Every imported row records its legacy identity alias in the manifest `Legacy ID` column (03.04). For `closed`, the `Closing proof` column must satisfy 04.03; the source path alone is not a proof. The proof resolves in the repository or at the migration tag before the import writes. A manifest without the lifecycle columns creates `open` rows; a manifest with them reproduces the status, owner, acceptance, review and closing state.

---

## 08.04. Deduplication

*Mandatory.*

1. **Exact** - normalized item text, as in the existing run-record rule; the same normalized item in an active status is refused. Merge it, close it, or record it as `duplicate`; no flag bypasses the check.
2. **Semantic** - area, class, and key nouns; an agent proposes clusters, a human or the owner confirms. Similarity alone does not merge.
3. **Cross-repository** - the same essence in two repositories gets one canonical identity in the owning repository; the other keeps a `Related` link with `repo:ID`.

Merge policy: keep the earliest `Opened`, union the evidence, choose the strongest status, record every merged identity in the manifest, and keep one active row.

---

## 08.05. Cleanup and no duplication

*Mandatory.*

A second editable debt list is forbidden. After import every source has exactly one form:

| Source | After migration |
| ------ | --------------- |
| Active registry | migrated in place; no second file |
| Debt table in an active specification | replaced by a pointer to the registry; the full text stays in git and in the manifest |
| Per-skill debt file | imported; replaced by a generated view or a pointer |
| `## Debts` in an old ledger | historical; kept with a `historical` marker; the manifest and git preserve the text |
| Newest ledger | identifiers and the next action only; a `## Debts` section made of identity lines needs no marker |
| Report or run journal | historical with a marker; not read as a debt source |
| Baseline, naming, canon counter | boundary and one aggregate link; no row per entry |
| `SECURITY.md`, overrides | separate register with links, or imported as `risk` rows with a pointer |
| TODO | a pointer to an identity; never a bulk rewrite |
| `.arch/`, `tmp/`, `data/reports/` | not a migration target and not evidence |

A project risk table is not a debt list. It stays in place, each row receives a disposition (08.03), and an accepted risk links to the aggregate `risk` row; only a table of confirmed debts is imported and replaced by a pointer.

- Markers: `historical` for immutable history, `generated` for a view produced by the CLI, `pointer` for a section that names the registry with a concrete `D-...` identity. A bare pointer without an identity is not a pointer. A debt section is titled `Debts` or `Debt` exactly; a marker or an identity quoted inside a code block or another comment is not a marker.
- Source retirement actions: `pointer`, `generated`, `historical`, `aggregate link`, `removed`, `none` for a source that needs no edit; an `aggregate link` carries the aggregate identity (06.04).
- The duplicate gate scans active paths for a debt-like table or section without a marker and fails; history with a marker is not a duplicate. `.arch/`, `tmp/`, and the other excluded paths are not scanned.
- A generated view is allowed only from the CLI and carries `generated`; a hand-edited view is a duplicate.
- No debt artifact moves to `.arch/` or another git-ignored path.

---

## 08.06. Verification and rollback

*Mandatory.*

- Source count equals the sum of dispositions; `pending` is zero; every summary bullet matches the actual rows.
- Every imported identity is unique; every `merged` points to an existing canonical identity; every `closed` has a resolving closing proof; every locator resolves, including `line@tag`; no source/locator pair repeats.
- A second agent repeats the inventory and finds zero unassigned rows.
- A fresh clone runs the checker and `list`; `git status` is clean after the commit.
- The duplicate gate returns zero; a deliberately malformed row is blocked by the gate.
- Two commits: import and source retirement. A revert of the second restores the sources; a revert of the first returns the pre-migration state. Import and deletion never share one commit.
- A locator whose source left the tree after verification (retired, or archived under `data/memory/.arch/`) is pinned to the commit whose line matches its `Raw` cell (`line@<commit>`); this targeted re-pin is the only permitted edit of the read-only manifest and changes no disposition, identity or item.
- The pre-migration tag and the manifest are the recovery path.

---

## 09. Relations and versioning

| Document | Relation |
| -------- | -------- |
| `project_standards.md` | project structure and `data/` (01.01), atomicity and `--dry-run` (03.01), secrets (05.01), git and the gate (06.01), workflow (07.02), decision order (07.06), glossary (08.01) |
| `memory_standards.md` | ledger sections and the debt pointer (04.03), commit and push (05) |
| `change_request_standards.md` | CR source and the English `Debt` header field (01.03, 03.01, 04.03) |
| `code_standards.md` | deferred defect and TODO format (01.02) |
| `cli_output_standards.md` | `report`, `agent`, and `--porcelain` (01.01, 01.04) |
| `cli_data_standards.md` | `diag/`, `tmp/`, `test/` (02.01-02.04), CLI conventions (05.02) |
| `skill_data_standards.md` | `data/registries/` zone and shared level (01.02, 01.03) |
| `index_nav_standards.md` | session entry points (07.02) |

Standards package versioning is unified for all package documents; policy - `_index_standards.md`. Bump the version only on an explicit user request.
