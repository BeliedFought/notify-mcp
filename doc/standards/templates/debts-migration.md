<!-- debt-migration: schema=1 -->
# Debt migration manifest: <YYYY-MM-DD>

Migration of legacy debt sources into `data/registries/debts.md`. Canon - `doc/standards/debt_standards.md`, 08.
Source commits: `<repo>@<commit>`, `<repo>@<commit>`.
Actor: `<whoami>@<hostname>`.

Every source row has exactly one disposition. A row without a disposition blocks the cutover.
The manifest is read-only after verification; it is not a second registry.

| Repository | Source | Locator | Raw | Disposition | New ID | Canonical | Reason | Evidence | Legacy ID | Class | Importance | Area | Item | Opened | Status | Owner | Acceptance | Review | Closed | Closing proof | Link |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| <repo> | `<path>` | `<line_or_row>` | <raw_text> | <disposition> | D-<scope>-<YYYYMMDD>-<NN> or - | D-<canonical> or - | <reason> | <path:line or -> | <legacy_id or -> | <class> | <S1 / S2 / S3 or -> | <area> | <one_sentence_item> | <YYYY-MM-DD or -> | <status or -> | <owner or -> | <acceptance or -> | <YYYY-MM-DD or -> | <YYYY-MM-DD or -> | <commit_or_test_or_measurement or -> | <link or -> |

`Locator` is a line number in the source at the frozen state. When the source is
retired and the line no longer resolves in HEAD, write `<line>@<tag>` with the
tag created in the freeze step (`pre-debts-migration`) and push the tag.

`Legacy ID` keeps the old identity alias. `Class`, `Importance`, `Area`, `Item`,
and `Opened` are required for `imported`, `suspected`, `closed`, and `aggregate`
rows; other dispositions write `-`. `migrate import` reads these columns and writes the
registry rows in one pass.

A legacy registry is replaced in place: every legacy row is a manifest row that
carries its identity in `Legacy ID`, whatever the disposition. A row whose
`Source` is the registry uses the locator `<line>@<tag>`, because the import
replaces that file and a plain line number would point into the new registry.

An `aggregate` row is imported too: it carries the class `risk`, a `Link` to the
register or the baseline, and an `Evidence` locator of that register.

`Status`, `Owner`, `Acceptance`, `Review`, `Closed`, `Closing proof` and `Link`
are optional lifecycle columns: without them the row imports as `open`. A
`closed` row requires a `Closing proof` shaped `commit <hash>`, `test <path>` or
`measurement <artifact>` and a `Closed` date; the source path alone is not a
proof. Importance is `S1`, `S2`, or `S3` for every status except `suspected` and
`open`. `migrate import` reports every conflict before it writes.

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
| `aggregate` | a baseline or a register gets one aggregate `risk` row with a bidirectional link |
| `pending` | migration not finished; the gate stays off |

## Summary

- Sources found: `<n>`
- Imported: `<n>`
- Merged: `<n>`
- Closed: `<n>`
- Suspected: `<n>`
- Not a debt: `<n>`
- Superseded: `<n>`
- Out of scope: `<n>`
- Aggregate: `<n>`
- Pending: `<n>` (must be 0 at cutover)

## Source retirement

| Source | Action | Marker |
| --- | --- | --- |
| `<path>` | `<pointer|generated|historical|aggregate link|removed|none>` | `<marker_or_none>` |

A `pointer` action requires an actual link to the registry in the source file.
Without that link the source is `historical`, and a baseline or a security
register uses `aggregate link` to the single aggregate `risk` row.

## Verification

- Source rows equal the sum of dispositions; every summary bullet matches the rows.
- Every imported identity is unique; every canonical identity exists; no source/locator pair repeats; when the registry exists, every imported identity and every merged canonical is present in it.
- Every locator resolves, including `line@tag`; every closed row has a commit, a test, or a measurement.
- A second inventory finds zero unassigned rows.
- The duplicate gate returns zero.
- A fresh clone runs the checker and `list`; `git status` is clean.
