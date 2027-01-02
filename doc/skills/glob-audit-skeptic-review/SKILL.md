---
name: glob-audit-skeptic-review
description: Sends a design, plan, or proposed edit to a fresh strict skeptic subagent and applies its verdicts before implementation or reporting. Use when a proposal is ready for the owner, before a question batch or a GO request, and when a skill run must report Knowledge and Improvements lines
metadata:
  version: 1.0.4
  status: stable
  type: hub_glob
  category: audit
  category_name: Audit
---

# Strict skeptic review of a proposal

Every proposal goes to a fresh strict skeptic before it is implemented, reported, or offered to the owner. The skeptic is a separate read-only subagent with a clean context: it re-verifies the author's facts against the code, the canon, and the real data, and returns one verdict per proposal item. The author applies the verdicts first; nothing moves to the owner on the author's confidence alone.

## When to use
- A design, plan, or proposed edit is ready and not yet implemented
- A question batch for the owner is about to be sent, or a `ДЕЛАЙ` / `GO` is about to be requested
- A user skill run ends and the Run experience block is due
- The proposal looks too small to check, or an earlier point already reviewed a similar design

## Instructions
1. Write the brief from the template below: the proposal as numbered items, every author-verified fact marked "re-verify, do not trust" with file, line, and command pointers, the implementation state with both commits, and one "must not happen" probe per item.
2. Dispatch one fresh subagent (`general`, read-only) with the brief. Never reuse a subagent that wrote the proposal. The brief goes to the skeptic before it goes to the owner.
3. Apply the verdict list item by item: `confirmed` keeps the item, `partial` applies the named corrections, `refuted` drops the item with the reason recorded. For code already shipped a `partial` or `refuted` verdict means a follow-up fix commit before the point is reported. A refuted fact is corrected in the brief, the proposal, and the ledger.
4. Record the applied verdicts in the ledger under the point, then send the question batch and wait for `ДЕЛАЙ` or `GO`.
5. At the end of the task print the Run experience block. The skeptic's Knowledge and Improvements lines are part of it; before any skill edit from them a second fresh skeptic confirms each line, and only `confirmed` lines are applied.

### Brief template

```text
You are a fresh strict skeptic reviewing a proposed design. Read-only in the repository: edit, create, stage or commit nothing there; scratch files go to the agent temp directory and are removed after. Repository: <path> (HEAD <sha>, tree <clean|dirty>). Reply in English.
## Context
<canon and decisions the proposal relies on, with file paths>
## Facts verified by the author
- <fact> (re-verify, do not trust: <file:line> for code and canon; <command> for a claim about real data)
- Sibling consumers of each file under review: <derived repositories, installed tools, sibling skills> with the version of each sibling copy that differs from the hub, and the hook gates that scan the same files (`.githooks/pre-commit`)
## Proposed design
- <item id>: <change>
## Implementation state
<not implemented | implemented at <commit>; review the shipped code>
## Your task
For each item return `confirmed`, `refuted` or `partial` with the reason and the evidence. Then "Missed constraints" and "Recommended changes". Probes: <one "must not happen" probe per item, plus domain probes: real data, derived repositories, Windows, tests, canon rules not cited, documentation drift, git state parity>.
```

### Verdict contract

The skeptic returns a verdict line per item (`confirmed` / `refuted` / `partial` with the reason and the evidence), then `Missed constraints` (what the proposal did not consider, each with evidence), then `Recommended changes` (the smallest correct alternative per finding). A verdict without evidence from the code, the canon, or a run is not a verdict. A positive probe alone is weak evidence: the decisive findings come from a negative probe, such as a hook that refuses or a dependency that raises.

### Probes the brief names

- Re-read the cited lines; run the cited commands read-only
- Confirm every debt identifier a brief cites against the registry with `debt.py --root <repo> show <id>` (`--root` before the subcommand) instead of trusting an identifier written from memory; the CLI allocates a new identity's scope from its area (`--area debts` gives `D-debts-...`), older rows can keep another scope, so only `show` decides
- Check the canon (`doc/standards/*.md`) and the tests for a contradiction
- Run a prototype over the real data when the claim is about data
- Probe what the brief did not name: derived repositories on older packages, Windows, intent-to-add, test placement
- In a sibling, run the read-only hub copy of a script (a dry-run, a check, a count) from the sibling root or with the root as the argument, never the lagging sibling copy; never `check_package.py`, which writes bytecode and removes caches in its target
- Read the gates of the repository hook (`.githooks/pre-commit`) and check every rule a gate owns over the same files against the design before the verdict: a gate may own a rule the proposal moves or contradicts; run the hook only on an already staged state with `PYTHONDONTWRITEBYTECODE=1`, or in a scratch clone under the agent temp directory, never by staging in the repository
- When the reviewed change alters script behavior, check that the owning `SKILL.md` and every canon statement named in the diff match the new behavior (prerequisites, steps, completion criteria, restrictions), not only the tests
- For a change touching hooks, sync scripts or git gates, establish which git state each check reads (working tree, live index, HEAD, the temporary index a path-limited commit creates) and verify the implementation reads the same state
- Record the repository HEAD at the start and at the end of the review; when HEAD changed during the review (another session committed), re-run the affected checks and name the commit each verdict reflects

## Examples

1. "готов дизайн пункта N" -> brief with numbered items and negative probes, verdict list, corrections applied, question batch, then `ДЕЛАЙ` / `GO`
2. The author wants to skip the review for a one-line fix -> the review still runs; the brief is shorter, the contract is the same

## References

- `data/memory/preferences.md` in the hub - the owner preference this skill encodes
- `superpowers:writing-skills` - the skill form rules (description, body)
