<!-- debt-registry: schema=1 -->
# Registry: debts

Project debt registry. Canon - `doc/standards/debt_standards.md`.
One row per debt; the identity space is global; identities are never reused.
Scopes: `<scope_1>`, `<scope_2>`, `<scope_3>`.

| ID | Class | Importance | Status | Area | Item | Evidence | Opened | Review | Closed |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| D-<scope>-<YYYYMMDD>-<NN> | <class> | <S1 / S2 / S3 or -> | <status> | <area> | <one_sentence_item> | `<path>:<line>` | <YYYY-MM-DD> | <YYYY-MM-DD or -> | <YYYY-MM-DD or -> |

`Scopes:` is the closed area list the CLI reads. The first `open` on an empty
registry writes a `Scopes:` line with its area; on a file created from this
template, either replace the placeholder list before the first write or delete
the `Scopes:` line, and the CLI writes it at the first write.

## Detail blocks

### D-<scope>-<YYYYMMDD>-<NN>

- Context: <what_is_broken_and_why_it_is_a_debt>
- Impact: <published_number_or_contract_and_scope>
- Acceptance: <one_verifiable_statement>
- Owner: <role_or_user_slug>
- Legacy-ID: <old_identity_or_->
- Options and decision: <options_and_selected_decision>
- History: `YYYY-MM-DD - registered`; `YYYY-MM-DD - triaged`; `YYYY-MM-DD - closed by <commit_or_test>`

## Rules for the editor

- The table is written by the CLI; a manual table edit is rejected by the checker.
- Table fields are corrected only by `debt.py edit`; each edit appends `edited: <fields>` to the history. `confirm` moves a `suspected` row to `open`.
- Detail blocks are edited by the agent or the owner and are schema-checked.
- Evidence: `path:line` from the repository root; a number needs a measurement window and a mart stamp.
- Importance is set at `triaged`; `suspected` and `open` may keep `-` in that cell.
- `triaged` and `in-work` require an owner and an acceptance statement.
- `closed` requires a commit, a test, or a measurement; a regression opens a new identity with a `Related` link.
- `blocked`, `accepted`, and `risk` require a review date.
- No secrets, tokens, passwords, personal data, or absolute host paths.
