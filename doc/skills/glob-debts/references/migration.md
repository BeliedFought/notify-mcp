# Legacy Debt Migration

Practical reference for moving legacy debt sources into `data/registries/debts.md`. Canon: `doc/standards/debt_standards.md`, 08.

## Source shapes

- an existing `data/registries/debts.md`, including a run-record registry with legacy identities;
- a debt table in a specification, a defect sweep, or an audit report;
- a risk table (`## Риски`, `## Принятые риски`, `| Риск |`, `| Risk |`) - inventory it, but it is not imported row by row;
- a per-skill debt file with open and closed tables;
- prose in a session ledger, a run journal, memory, or a decision note;
- a frozen baseline, a canon counter, or a naming baseline;
- a risk register (`SECURITY.md`, overrides);
- a TODO or a plan item.

Frozen counters and risk registers are not imported row by row. They get a boundary and one aggregate link.

## Pipeline

1. **Freeze** - tag `pre-debts-migration`, push the tag, record the repository commits, run `migrate scan` read-only.
2. **Inventory** - list every source with its file, row count, hash, and owner.
3. **Extract** - write every candidate to the manifest with its raw text and locator. Do not edit sources yet. The locator is `line` or `line@<tag>` read at the freeze tag.
4. **Disposition** - assign one value from the table below to every source row.
5. **Deduplicate** - exact normalized item, then semantic cluster, then cross-repository essence.
6. **Normalize evidence** - resolve paths and windows; downgrade an unresolvable item to `suspected`; never fabricate.
7. **Import** - write the registry and the manifest in one commit, or run `migrate import --manifest` with `--dry-run` first; keep the gate off. A legacy registry (no `schema=1` marker) is replaced in place: every legacy row must be a manifest row that carries its identity in `Legacy ID` (a `merged` row may name it as the `Canonical` instead), otherwise the import refuses and lists the uncovered identities. `Sources found` in the Summary counts manifest rows, not files.
8. **Retire sources** - pointers, generated views, or historical markers in a second commit.
9. **Verify** - counts, a fresh clone, a second inventory, and the duplicate gate.
10. **Cutover** - enable the gate, the session entry, and the indexes; open one new debt through the CLI.

## Dispositions

| Value | Meaning |
| --- | --- |
| `imported` | a new registry row with a new identity |
| `merged` | a duplicate; the canonical identity is recorded |
| `closed` | a real closed debt with resolvable evidence |
| `suspected` | unverified; imported with the `suspected` status |
| `not-a-debt` | a note, a rule, a feature, or an observation |
| `superseded` | obsolete; the reason is recorded |
| `out-of-scope` | another registry or an external system; a link is recorded: the source locator for a completed document, the owning register in `Reason` when it differs |
| `aggregate` | a baseline or a register gets one aggregate `risk` row with a bidirectional link; no row per entry. The row carries the class `risk` and a `Link` to the register or the baseline; it imports like any other row |
| `pending` | migration not finished; the gate stays off |

A source row without a disposition blocks the migration. The manifest is the proof that nothing was lost. The `Legacy ID` column keeps the old identity alias (canon 03.04).

Importance follows the registry rule: `S1`, `S2`, or `S3` is required for every status except `suspected` and `open`.

## Deduplication

1. Exact: normalized item text; an active duplicate is refused.
2. Semantic: area, class, and key nouns; an agent proposes clusters, a human confirms. Similarity alone does not merge.
3. Cross-repository: one canonical identity in the owning repository; the other keeps a `Related` link with `repo:ID`.

Merge policy: keep the earliest `Opened`, union the evidence, choose the strongest status, record every merged identity in the manifest, keep one active row.

## Cleanup and no duplication

| Source | After migration |
| --- | --- |
| Active registry | migrated in place; no second file |
| Debt table in an active specification | replaced by a pointer with a concrete identity; the full text stays in git and the manifest |
| Project risk table in a specification | stays in place with a per-row disposition and an aggregate link; it is not a debt list |
| Per-skill debt file | imported; replaced by a generated view or a pointer |
| `## Debts` in an old ledger | historical; kept with a `historical` marker |
| Newest ledger | identities and the next action only; a `## Debts` section made of identity lines needs no marker |
| Report or run journal | historical with a marker; not read as a debt source |
| Baseline, naming, canon counter | boundary and one aggregate link |
| `SECURITY.md`, overrides | separate register with links, or `risk` rows with a pointer |
| TODO | a pointer to an identity; never a bulk rewrite |
| `.arch/`, `tmp/`, `data/reports/` | not a migration target and not evidence |

A source that needs no edit after the import takes the retirement action `none`.

A second editable debt list is forbidden. A generated view carries `generated`; a hand-edited view is a duplicate. The duplicate gate scans active paths and fails on a debt-titled section (`Debts` or `Debt` exactly) or a debt table without a marker; a heading that merely starts with the word, such as `### Debt re-review result`, is prose. A `pointer` marker is strong only when its section names a concrete `D-...` identity; a bare pointer is reported as a duplicate source. A marker or an identity quoted inside a code block or another comment counts neither. `.arch/`, `tmp/`, and the other excluded paths are not scanned.

`migrate scan` counts every line that mentions debt, defect, or risk, plus debt-titled sections, headings that name a debt word, and risk tables; `.arch/`, `tmp/`, and the other excluded paths are not scanned. The count is a candidate list for the inventory, not the inventory itself: read every hit and give each real row a disposition. The manifest holds one row per source line: a line that bundles several findings is one row, and the sub-items are enumerated in `Item` and `Reason`.

## Manifest

```markdown
<!-- debt-migration: schema=1 -->
# Debt migration manifest: YYYY-MM-DD

| Repository | Source | Locator | Raw | Disposition | New ID | Canonical | Reason | Evidence | Legacy ID | Class | Importance | Area | Item | Opened | Status | Owner | Acceptance | Review | Closed | Closing proof | Link |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| repo | `path` | 1 | raw text | imported | D-scope-YYYYMMDD-NN | - | reason | path:line | old-id | defect | S2 | dash | one sentence | 2026-12-08 | triaged | alice | A test proves it | - | - | - | spec/x.md |
```

`Locator` is `line` or `line@<tag>`; the tag is the pushed `pre-debts-migration` tag. `Class`, `Importance`, `Area`, `Item`, and `Opened` are required for `imported`, `suspected`, `closed`, and `aggregate` rows and are `-` elsewhere; an `aggregate` row also carries the class `risk` and a `Link` to the register or the baseline. `Status`, `Owner`, `Acceptance`, `Review`, `Closed`, `Closing proof` and `Link` are optional lifecycle columns: without them the row imports as `open`. A `closed` row requires a proof shaped `commit <hash>`, `test <path>` or `measurement <artifact>` and a `Closed` date. The proof resolves before the import writes: a hash is a commit of this repository (`git cat-file -e`; an annotated tag hash peels to its commit, a blob or a tree is refused), a path is a tracked file of the tree or of the `pre-debts-migration` tag, and a row of another repository is not verified here. Importance is `S1`, `S2`, or `S3` for every status except `suspected` and `open`. The checker validates the table; after import (`--post-import` or `debt_check.py`), every imported identity and merged canonical must match the registry; `migrate import` reports every conflict before it writes. A manifest with zero rows is refused: a repository without a legacy source gets the empty registry and no manifest. A row whose `Source` is the registry itself carries `<line>@<tag>`, because the import replaces that file and a plain line number would point into the new registry.

Validate before import:

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/debt.py migrate verify --manifest data/registries/debts-migration-YYYYMMDD.md
```

After import, `debt_check.py` cross-checks the manifest against the registry; `migrate verify --post-import` runs the same cross-check directly.

Import in one pass after a clean dry run:

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/debt.py migrate import --manifest data/registries/debts-migration-YYYYMMDD.md --dry-run
python3 ${CLAUDE_SKILL_DIR}/scripts/debt.py migrate import --manifest data/registries/debts-migration-YYYYMMDD.md
```

The manifest is read-only after verification. It is not a second registry.

## Verification and rollback

- Source rows equal the sum of dispositions; `Pending: 0`; every summary bullet matches the actual rows.
- Every imported identity is unique; every merged canonical exists; every closed row has a resolving proof; no source/locator pair repeats; every locator resolves, including `line@tag`; after `--post-import` or in the post-import checker, every imported identity and merged canonical is present in the registry; the manifest is a read-only import snapshot, so later lifecycle or field edits in the registry are not mismatches. A plain locator resolves against the current tree and falls back to the same source at the `pre-debts-migration` tag when the source changed or disappeared.
- A second agent repeats the inventory and finds zero unassigned rows.
- A fresh clone runs the checker and `list`; `git status` is clean.
- The duplicate gate returns zero; a deliberately malformed row is blocked.
- Two commits: import and source retirement. A revert of the second restores the sources; a revert of the first returns the pre-migration state.
- The pre-migration tag and the manifest are the recovery path.
