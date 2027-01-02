# Agent Memory (data/memory). Version 5.4.3

<!-- standard-meta
summary: Canon for agent memory data/memory: scopes, closed file list, memory index, topic files, session ledger and lifecycle.
triggers: agent memory; data memory; memory.md; decisions.md; env.md; preferences.md; session ledger; ledger status; ledger lifecycle; session compact; handoff; memory criterion; memory admission
always: false
budget_lines: 213
-->

Canon for persistent AI agent memory: two scopes (project and session), a closed file list, strict structure, and rules for reading and updating. The document supplements `project_standards.md` and applies on top of it. Decision order when a rule is missing or ambiguous - `project_standards.md`, 07.06.

---

## Table of Contents

**01. Purpose and scopes:** 01.01 Purpose - 01.02 Scopes - 01.03 Boundary with adjacent mechanisms

**02. Placement and lifecycle:** 02.01 Placement and committability - 02.02 Creation and filling

**03. Closed file list**

**04. File structure:** 04.01 memory.md index - 04.02 Topic files - 04.03 Session ledger

**05. Maintenance rules**

**06. Reading memory**

**07. Relations and versioning**

---

## 01.01. Purpose

*Mandatory.*

Agent memory is persistent context passed between sessions, agents, and tools: accepted decisions with rationale, facts about the project environment, user preferences in the project context. Without memory every agent and every session starts from scratch and accumulates context again. The entry point is the `memory.md` index; memory is read at session start and updated during work. Memory does not replace standards, specifications, and git history - it stores working context that has no place in those artifacts. Project memory holds only knowledge that every agent working in the repository needs on every session; a fact that matters to one task, one session or one machine does not enter it (01.03).

---

## 01.02. Scopes

*Mandatory.*

| Scope | Path | Commit |
| ----- | ---- | ------ |
| Project | `<repo>/data/memory/` | yes - exception `!data/memory/` in `.gitignore` (`project_standards.md`, 06.01) |
| Session | `<session-dir>/data/memory/` | per session folder rules (`project_standards.md`, 01.01.01) |

- Project memory is shared by all agents, sessions, and tools working with the repository; git transport makes it shared across all clones
- Session memory is the working context of a specific session: draft decisions and observations before they are judged against the criterion of 01.01 and moved to project memory
- The file list and structure are identical for both scopes

---

## 01.03. Boundary with adjacent mechanisms

*Mandatory.*

- The lesson journal `data/knowledge/lessons.md` (`project_standards.md`, 01.01.07) is not part of memory: it is transferable experience for other projects, records are only appended, and capture is done by the `glob-mine-lesson` skill. A lesson is never written to memory; a decision that becomes a lesson moves to the journal and is removed from memory (05)
- The session ledger (`ledger-YYYYMMDD.md`, 04.03) is a session handoff stored beside the memory files for transport; the registry lists it so that the gate can check it, and it is not a memory file. It is read by the session that continues the work while its status is `active`, it stays a dated record source where a standard or a skill names it as one, and nothing enters project memory from it except through the criterion of 01.01
- Records of one task, one session or one machine (`diag/`, registries, specifications, the lesson journal) are not project memory: a fact from them enters project memory only when every agent needs it on every session
- Skill runtime data - zones `data/registries/`, `data/journals/`, `data/state/` (`doc/standards/skill_data_standards.md`) - is not memory: zones store task data, memory stores agent context
- Project configuration - `config/` and `.env` (`project_standards.md`, 01.02): code operation parameters, not agent knowledge
- Specifications and CR - `doc/specs/`, `doc/change_requests/`: task contract, not accumulated context
- `AGENTS.md` - permanent instructions; memory - changing context. Separation: a rule goes to AGENTS.md, a state fact goes to memory
- MCP memory servers and vector stores are not canonized: memory content is grepped and diffed by git

---

## 02.01. Placement and committability

*Mandatory.*

Project memory lives in `data/memory/` at the repository root; session memory - in the session folder `data/memory/`. The `data/` directory is ignored by git as a whole; for project memory the exception `!data/memory/` is added (`.gitignore` template - `project_standards.md`, 06.01). Secrets, keys, and personal data are not written to memory (05) - memory committability is safe.

---

## 02.02. Creation and filling

*Mandatory.*

Memory is created on the first write, not at project initialization: the `data/memory/` directory and the `memory.md` index appear when content exists. A repository can live without memory indefinitely; the absence of the directory is not a standard discrepancy. The first write of any type creates the corresponding topic file and registers it in the index.

---

## 03. Closed file list

*Mandatory.*

The list is closed: other file names in `data/memory/` are forbidden. Extending the list is an edit to this standard, not an agent initiative.

| File | Purpose | Requirement |
| ---- | ------- | ----------- |
| `memory.md` | Index: file registry, current state, working rules | mandatory when memory exists; entry point |
| `decisions.md` | Journal of decisions and choices with rationale | on the first decision record |
| `env.md` | Environment facts common to every machine of the repository: paths, versions, project specifics | on the first environment fact |
| `preferences.md` | User preferences in the project context | on the first preference record |
| `ledger-YYYYMMDD.md` | Session ledger: a session handoff stored beside the memory files for transport; the registry lists it so that the gate can check it, and it is not a memory file. It carries the outcome, facts, decisions, debts and next steps of one session, for continuing the work after a compact | on the first session compact |
| `archive/decisions-<YYYYMMDD>.md` | Archive of decisions records split from `decisions.md` by the rule of 05; tracked, searched by topic, never read at session start | when `decisions.md` exceeds 300 records |

---

## 04.01. memory.md index

*Mandatory.*

Memory does not keep its own SemVer: change history is in git. The index structure is three fixed sections in the order below; custom sections are forbidden:

```markdown
# Memory: <repo-or-session>

## File registry

| File | Status |
|------|--------|
| decisions.md | maintained |
| env.md | maintained |
| preferences.md | empty |
| ledger-20261214.md | active, session ledger of 2026-12-14 |

## Current state

<current_state>

## Rules

- reading: index + the top of decisions.md + env.md; preferences.md - by task relevance
- updates: at the end of a task step; lessons go to data/knowledge/lessons.md, not here
- canon: doc/standards/memory_standards.md
```

The "File registry" section lists all files of the list with their actual status (`maintained` / `empty`); files with status `empty` are present in the registry only if created. A ledger file carries its ledger status instead of `maintained`: `active`, `closed` or `superseded` (04.03); a description may follow the status after a comma. Archive decision files `archive/decisions-<YYYYMMDD>.md` carry no File registry row. The "Current state" section is up to 5 lines: the standing state of the project that every agent needs (open work streams, what is next); the state of one session or one machine stays in the ledger. Memory records are written in English; Russian is used only on an explicit request for a named document.

---

## 04.02. Topic files

*Mandatory.*

The file heading is `# <topic>` (Decisions, Environment, Preferences). Records have the form:

```markdown
## YYYY-MM-DD - short title

- essence: <decision-or-fact>
- rationale: <rationale>
```

- New records are added at the top of the file
- One record - one thought; narrative and multi-paragraph text are forbidden
- Implementation details reference artifacts (spec, commit, CR) instead of retelling them

---

## 04.03. Session ledger (ledger-YYYYMMDD.md)

*Mandatory.*

The session ledger is the handoff of one long session that runs through compacts: it carries the state across a compact, is written when the session compact is being prepared and is read first by the next session. A session that ends without a compact writes no ledger: a standing decision goes to `decisions.md`, a change of the standing project state goes to `memory.md` (`## Current state`), everything else stays in the project records. One file per date; repeated compacts of the same date append a new numbered stage section instead of rewriting the earlier ones.

- The heading is `# Session Ledger YYYY-MM-DD - <topic>`.
- The sections: a one-line outcome; facts that must not be relearned; the work done (dated stage subsections); checks; debts (identifiers and the next action, not the debt text); next steps; the session commits.
- The ledger is an agent document: English strictly; quoted labels of user decisions and interface options stay in the original language as data.
- A debt is registered in `data/registries/debts.md` (`debt_standards.md`); the ledger section `## Debts` carries `- D-... - <status> - <next action>` and the open count computed by the CLI. The ledger is a handoff, not a second debt registry.
- A `## Debts` section made only of identity lines, counts and markers needs no marker. Any other debt-like list under `data/memory/` carries `<!-- debts: historical -->` (immutable history) or `<!-- debts: generated -->` (a CLI view); a `<!-- debts: pointer -->` marker must name a concrete `D-...` identity. A debt-like section without a marker is a second editable debt source and fails `debt_check.py` (`debt_standards.md`, 06.01, 07.02, 08.05).
- The compact updates the ledger and nothing else: it never starts new stage work.
- The ledger status stands in the `memory.md` registry: `active` - the long session is running and the file is its current handoff; `superseded` - an earlier file of the same session, replaced by a newer file of that session; `closed` - the work is finished and the user has confirmed the completion
- The first compact of a session opens the file with `active`. A compact on a later date opens the new file and sets the previous file of that session to `superseded`. After the user confirms completion, the agent sets every ledger of that session to `closed` in the same change and never on its own judgement
- A new work batch on a date that already has a closed ledger of the same session appends a new numbered stage to that dated file and sets its status line back to `active`; the earlier stages stay unchanged
- A `closed` or `superseded` ledger contributes no current state. A fact that must outlive the session moves to its home before the close. An open debt stays in the registry and does not keep a ledger open: the ledger is a handoff, not a second debt registry. A ledger stays a dated record source where a standard or a skill names it as one. A `closed` or `superseded` ledger moves to `data/memory/.arch/` (git-ignored; the content stays in git history) and its row leaves `memory.md` in the same change; a ledger cited as evidence by a debt row stays in `data/memory/`. The folder is not read at session start. A ledger returns from the archive through git history (`git checkout <commit> -- <path>`), its row and the status `active` in the same change, when a new work batch falls on its date.
- The `Session machine:` line carries the stable identity of the machine the session ran on: host, machine class, OS, desktop. The current network and other session-scoped state are never written there; the network is read at session start from the project registries and the live machine, never from a ledger

---

## 05. Maintenance rules

*Mandatory.*

- Update at the end of a task step or the whole task, not in the middle of work; draft records at the end of a step are allowed in session memory
- A write to project memory is performed by one agent at the moment a step completes - step completion is the merge point; parallel accumulation happens in session memory
- Contradicting records do not coexist: a new record on the same topic edits or replaces the old one in the same change
- Duplicates are forbidden: a repeated record on the same topic supplements or replaces the existing one
- When `decisions.md` exceeds 300 records, records older than the newest 60 move to `data/memory/archive/decisions-<YYYYMMDD>.md` (tracked, searched by topic, never read at session start).
- A decision that becomes a transferable lesson is recorded in the `data/knowledge/lessons.md` journal (`project_standards.md`, 01.01.07, `glob-mine-lesson` skill) and removed from memory
- Secrets, keys, and personal data are forbidden
- A user request to update the ledger, or the bare word for the ledger in any language, means the session compact is being prepared: update the session ledger (04.03), then commit and push - the ledger is a git document of the repository
- A ledger is closed only after the user has confirmed that the work of its session is complete; the close is the last write of that session and follows the commit of its work
- `env.md` does not contain machine-identifying information (host names, users, addresses, serial numbers): the file is committed and must be suitable for a public repository; machine specifics go to the project override (`doc/specs/overrides.md`) or `diag/<hostname>/`

---

## 06. Reading memory

*Mandatory.*

- Mandatory minimum at session start (when the directory exists): `memory.md`, `decisions.md`, `env.md`. At session start the top of `decisions.md` is read up to 30 records or 12 KB, whichever comes first (`grep -n '^## ' data/memory/decisions.md` lists the record starts); an older record is searched by topic and never read whole.
- When session ledgers exist, the newest `ledger-YYYYMMDD.md` is read first at session start: it is the handoff of the previous session. An older ledger is read only while its status is `active`; a `closed` or `superseded` ledger contributes no current state, and when the newest ledger is `closed` it is opened first only to confirm its status. The active ledger is read by its newest stage sections; an earlier stage is searched by heading.
- `preferences.md` is read per the index registry when the task involves interaction with the user
- For a resumable session, session memory is read first, then project memory
- The agent tells the user that memory has been read and what was added at the end of the work

---

## 07. Relations and Versioning

| Document | Relation |
| -------- | -------- |
| `project_standards.md` | project structure and `data/` (01.01), sessions and session memory (01.01.01), `.gitignore` template (06.01), lesson journal (01.01.07) |
| `index_nav_standards.md` | AGENTS.md skeleton - the memory line in "Session Entry Points" (07) |
| `skill_anthropic_standards.md` | boundary with the configuring skill state snapshot (03.05) |
| `skill_data_standards.md` | boundary between memory and skill runtime data zones (01.03) |

Standards package versioning is unified for all package documents; policy - in `doc/standards/_index_standards.md`. Bump the version only on an explicit user request.
