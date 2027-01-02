---
name: glob-mine-lesson
description: Records a lesson in the lesson journal data/knowledge/lessons.md - transferable experience from project work: a technique, a library or environment trap, a non-obvious solution and its reason. An entry pairs a concrete context with a generalized lesson for a class of situations. Use when the user asks to record a lesson, write down a technique or experience, or when the agent finds knowledge useful for other projects (зафиксировать урок, записать урок, отметить прием или опыт)
metadata:
  version: 1.0.4
  status: stable
  type: hub_glob
  category: mine
  category_name: Knowledge Mining
---

# Record a lesson in the journal

Adds transferable experience to the repository lesson journal `data/knowledge/lessons.md` (journal canon - `project_standards.md`, section 01.01.07). The journal is the knowledge accumulation point for enriching the standards hub: candidate collection from a project is done by the `hub-mine-knowledge` skill in the hub. The skill only adds entries and changes nothing else in the repository.

## When to use

- The user asks to record a lesson, write down a lesson or experience, or note a technique
- Transferable knowledge is found during work: a technique, a library or environment trap, a non-obvious solution - something useful in other projects
- The user explicitly invokes the skill by the name `glob-mine-lesson`

## Instructions

1. Read `doc/standards/_index_standards.md` and apply the standards found there; text requirements for an entry are in `project_standards.md` (section 04.03)
2. Before writing, run `git check-ignore -q data/knowledge/lessons.md`. When the path is ignored, refuse to write and report the fix: add the three template lines `!data/knowledge/`, `data/knowledge/*`, `!data/knowledge/lessons.md` (`doc/standards/templates/gitignore.template`) to `.gitignore`
3. Check whether `data/knowledge/lessons.md` exists; if not, create the directory `data/knowledge/` and the file from the header template below
4. When the journal exists, check its format before appending: the header lines match `Lesson journal`, `project_standards.md` and `01.01.07` under a normalized comparison (case, punctuation and backticks ignored), and every numbered entry (`## <NN>. <title>`) carries the six field names `Date`, `Source`, `Context`, `Lesson`, `Class`, `Hub candidate` under the same comparison. Dated entries in the topic-file form are left as they are and the numbered entry is appended after them. On a mismatch stop and report it to the user instead of writing
5. Form a "context - lesson" pair:
   - context - the specifics of the situation in the canon form `<file/commit/OS>`: file and line, commit, OS or task; no host names, addresses or machine-specific paths
   - lesson - a generalized statement for a class of situations (architecture, OS family, library version range, device class); without machine and user names, addresses, and paths of a specific machine
6. Apply the value test: will the lesson recur in the next project. Knowledge tied only to this environment instance is a candidate for a project override (`doc/specs/overrides.md`, section 01.01.02), not for the journal; offer this option to the user instead of an entry
7. Determine the lesson class: rule (a norm missing from the standards package), example (a reference code or configuration fragment), dictionary (text dictionary additions), skill (a repeatable procedure)
8. Append the entry to the end of the journal using the template; the number is the next sequential one
9. Tell the user the entry number and summary; commit - on the user request or per repository rules

## Templates

File header on creation:

```markdown
# Lesson journal

Portable project experience; canon - project_standards.md, section 01.01.07
```

Entry template:

```markdown
## <NN>. <title>

- Date: <YYYY-MM-DD>
- Source: <source>
- Context: <context>
- Lesson: <lesson>
- Class: rule | example | dictionary | skill
- Hub candidate: yes | no
```

## Examples

1. User: «зафиксируй урок» after solving a driver problem -> the agent records the context with the device class and driver version, and the lesson as a flag requirement for the whole device class on this architecture; class "rule", hub candidate - yes
2. The agent finds a library workaround not described in the documentation -> offers the user to record a lesson, and after confirmation adds an entry with class "example"

## Restrictions

- The skill only adds entries to `data/knowledge/lessons.md`; existing entries are not edited or deleted; it refuses to write when `git check-ignore -q data/knowledge/lessons.md` succeeds
- Journal archiving - only on an explicit user request
- Deleting repository files and folders means moving them to `.trash/<slug>_<YYYYMMDDHHMM>/` (quarantine, `project_standards.md` 01.01.06), never deletion; clean `.trash/` only on an explicit user request

## Chat Style

User-facing chat text is Russian prose in this project. Identifiers stay in English verbatim: command names, subcommands, element names, file paths, table values and registry keys are not translated. In one enumeration keep one style: either the literal identifiers or fully Russian words without identifiers; never mix the two forms (wrong: "recon, план, таблица"; right: "recon, plan, table" or "разведка, план, таблица").

The cycle stage names are identifiers: `state` and its synonym `recon`, `plan`, `apply`, `verify`, `snapshot`, `report`, and the `legacy` element. None of them is replaced by a Russian word inside an identifier enumeration. A consent or confirmation step between `plan` and `apply` belongs to `plan` and is not a stage of its own (wrong: "state -> plan -> согласование -> apply"; right: "state -> plan -> apply -> verify -> snapshot -> report"). When the whole enumeration is Russian, the stages read exactly "разведка, план, применение, проверка, снапшот, отчет".

## References

- `doc/standards/project_standards.md` - section 01.01.07: lesson journal canon
- `doc/skills/hub-mine-knowledge/` - knowledge collection from the journal and codebase for hub enrichment (hub only)
- `doc/standards/skill_anthropic_standards.md` - skill package format and quality requirements
- `superpowers:writing-skills` - skill authoring and review guidance
