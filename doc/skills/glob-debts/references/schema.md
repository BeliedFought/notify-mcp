# Debt Registry Schema

Practical reference for the registry produced and validated by `scripts/debt.py` and `scripts/debt_check.py`. Canon: `doc/standards/debt_standards.md`.

## File

```markdown
<!-- debt-registry: schema=1 -->
# Registry: debts

Scopes: dash, db, web.

| ID | Class | Importance | Status | Area | Item | Evidence | Opened | Review | Closed |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| D-dash-20261208-01 | defect | S2 | open | dash | Empty selection reads as all | web/templates/dash/batch_control.html:120 | 2026-12-08 | - | - |

## Detail blocks

### D-dash-20261208-01

- Context: The server treats an empty list as no filter.
- Impact: The empty selection is unreachable on five screens.
- Acceptance: An empty selection returns an empty result.
- Owner: alice
- History: `2026-12-08 - registered`
```

The table is machine-owned. The detail blocks are owner-editable and checker-validated.

## Identity

`D-<scope>-<YYYYMMDD>-<NN>`:

- `scope` - a lowercase slug from the `Scopes:` line, no hostname.
- `YYYYMMDD` - the registration date, not the historical finding date.
- `NN` - the next free sequence for the same scope and date.
- Legacy identities keep an alias in the migration manifest and in the detail block as `Legacy-ID`; `show`, `edit` and the transitions resolve both identities, and the checker resolves a ledger line and a TODO the same way. An identity is never reused.

## Table columns

| Column | Rule |
| --- | --- |
| `ID` | identity; unique; never reused |
| `Class` | one of the class set |
| `Importance` | `S1`, `S2`, `S3`, or `-` before `triaged` |
| `Status` | one status value |
| `Area` | a scope slug from the registry header |
| `Item` | one factual sentence; no path, measurement, or solution |
| `Evidence` | compact `path:line`; the full proof is in the block |
| `Opened` | original finding date |
| `Review` | next review date or `-` |
| `Closed` | closing or decision date or `-` |

## Classes

| Class | Meaning |
| --- | --- |
| `defect` | visible error or wrong published number |
| `data` | source data quality, missing source, rate or currency gap |
| `contract` | shared screen or API semantics |
| `decision` | a rule the owner must set |
| `risk` | accepted dependency, limitation, or exposure |
| `docs` | documentation contradicts code or contract |
| `debt` | legacy generic class; new rows use a specific class |

## Statuses

| Status | Required |
| --- | --- |
| `suspected` | class, area, evidence locator |
| `open` | class, area, evidence |
| `triaged` | importance, owner, acceptance, evidence |
| `in-work` | owner, spec or CR link |
| `blocked` | reason, owner, review date |
| `accepted` | reason, review date |
| `closed` | closing proof, closed date |
| `rejected` | decision date, reason |
| `duplicate` | decision date, canonical identity |

`accepted` is an accepted condition or limitation, not planned work. `triaged` is the state that means the work is worth doing. `suspected` and `open` may keep `-` in `Importance`; triage sets it.

## Importance

- `S1` - distorts a published number, loses data, or breaks a money or compliance contract. Requires `window=YYYY-MM-DD..YYYY-MM-DD`.
- `S2` - visible behavior, a trap, or a wrong interaction.
- `S3` - cosmetics, documentation, or low-impact hygiene.

## Evidence

- `path:line` from the repository root; the file is tracked.
- A retired migration source is cited in the manifest as `line@<tag>`; that form is not registry evidence (canon 08.02).
- A number needs a measurement window and a mart stamp in the detail block.
- A committed SQL or script reproduces the measurement; a small immutable fixture may live under `test/<domain>/`.
- `tmp/`, `data/reports/`, `data/cache/`, `.arch/`, `~`, absolute paths, and chat quotes are not evidence: the checker rejects such a locator in the `Evidence` column, and `open`, `suspect` and `edit` refuse it.
- A closing proof is an existing commit hash, a test path, or a measurement. The proof resolves: the hash is a commit of this repository (`git cat-file -e <hash>^{commit}` peels an annotated tag to its commit and refuses a blob or a tree), and a path is a tracked file of the tree. A structured history proof that does not resolve is a warning. In a manifest, a `Closing proof` that does not resolve is an error, and a test path or a measurement artifact may resolve at the `pre-debts-migration` tag instead. The current commit cites itself in the next commit.

## Detail block

- `Context`: what is broken and why it is a debt.
- `Impact`: the published number or contract and its scope.
- `Acceptance`: one verifiable statement; never "improve" or "review".
- `Owner`: a role or user slug.
- `Legacy ID`: the old identity alias for an imported row.
- `Link`: a spec or CR link for `in-work`; the register or baseline for an aggregate `risk` row.
- `Measurement`: window and mart stamp for a number.
- `Options and decision`: the alternatives and the selected one.
- `Canonical`: the target identity for `duplicate`.
- `History`: append-only dated transitions.

## Common checker findings

- missing schema marker or table header;
- invalid or duplicate identity;
- invalid class, importance, or status;
- missing evidence, a path that does not exist, or a path in a forbidden zone, an absolute path or a `~` path;
- `triaged` or `in-work` without owner or acceptance;
- `in-work` without a link;
- `closed` without a closing proof or date, or with a structured closing proof in the history that does not resolve (warning);
- `rejected` or `duplicate` without a decision date;
- overdue review (warning);
- `S1` without a measurement window;
- duplicate active item;
- orphan detail block;
- TODO or ledger identity that does not exist, or points to a closed or rejected row;
- possible secret in the registry;
- migration manifest with pending rows, a duplicate source/locator pair, a summary count that differs from the rows, an unresolvable locator, a duplicate imported identity, an importing row without a new identity, a lifecycle field missing for its status, an importance missing for a status other than `suspected` or `open`, a closed row without a `Closing proof` or with one that does not resolve, an `aggregate` row without the class `risk` or without a `Link`, or, when the registry exists, an imported identity or merged canonical that is absent from it;
- a legacy registry that is still in place (`State: legacy, migration pending`);
- a second editable debt source: a debt-titled section or a debt table in an active path without a `historical`, `generated`, or `pointer` marker, or a `pointer` marker whose section names no `D-...` identity.
