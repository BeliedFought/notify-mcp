# Repository Skills Index. Version 5.4.3

Entry point for `doc/skills/` in `notify-mcp`: lists global (`glob-*`, `glob_*`) and project (`pg-*`, `pg_*`) skills. Load this index rather than the full directory and use the routing map to open relevant skills. Decision order when norms are absent - `project_standards.md`, Section 07.06.

---

## Mandatory Application

Tagging this file requires applying relevant skills, not merely reading the index:

1. Identify relevant skills via the routing map
2. Open the matched skill files and follow their instructions
3. Apply relevant skills whenever a matching task arises, even without explicit tagging

---

## Anthropic Agent Skills (SKILL.md)

| Skill (dir) | Class | Scope | Version | Purpose |
|-------------|-------|-------|---------|---------|
| `glob-audit-repository` | global | Audit (`audit`) | 2.6.4 | Performs a two-level audit and repair of a repository against the standard, honoring recorded project overrides - a subagent checks the codebase, the agent classifies deviations, runs the reverse check of doc/specs/spec_ui.html, agrees changes with the user, applies them, and updates documentation |
| `glob-audit-skeptic-review` | global | Audit (`audit`) | 1.0.4 | Sends a design, plan, or proposed edit to a fresh strict skeptic subagent and applies its verdicts before implementation or reporting |
| `glob-cfg-pip` | global | Configuration (`cfg`) | 1.2.4 | Finds a working PyPI mirror, measures candidate response times, and writes the selected mirror to pip.conf when pypi.org is unreachable |
| `glob-debts` | global | - | 0.2.15 | Manages the repository debt registry: one file, one identity space, one lifecycle, and legacy migration. |
| `glob-mine-lesson` | global | Knowledge Mining (`mine`) | 1.0.4 | Records a lesson in the lesson journal data/knowledge/lessons.md - transferable experience from project work: a technique, a library or environment trap, a non-obvious solution and its reason |
| `glob-skill-deploy` | global | Skills (`skill`) | 1.3.3 | Deploys an Anthropic Agent Skills skill from doc/skills/<name>/ to live tool directories - opencode, Cursor (project or personal), by copy or symlink (--link) |
| `glob-skill-migrate-anthropic` | global | Skills (`skill`) | 1.9.9 | Validates and repairs Anthropic Agent Skills packages (a <name>/SKILL.md directory with scripts and data templates), converts legacy plain skills found in sibling repositories into SKILL.md packages, and checks repository-wide package completeness - type, category, prefix, location, frontmatter fields |
| `glob-update-indexes` | global | Update (`update`) | 1.8.5 | Rebuilds the repository local indexes by the index_nav_standards.md canon - the skills index _index_skills_repo.md, the specifications index doc/specs/_index_specs.md, and the local skills index data/skills/_index_skills_pl.md (when the directory exists) |

---

## Routing Map

Maps task topics to skills (`index_nav_standards.md`, Section 04).

| Task Topic | Skill |
|------------|-------|
| Audit a repo against the standard, find gaps, check compliance, reverse spec_ui, audit before release | `glob-audit-repository` |
| Sends a design, plan, or proposed edit to a fresh strict skeptic subagent and applies its verdicts before implementation or reporting | `glob-audit-skeptic-review` |
| Configure pip, choose a PyPI mirror, fix package download errors, speed up dependency installation | `glob-cfg-pip` |
| debt registry, open debts, triage a debt, close a debt, review a debt, verify debts, migrate legacy debts | `glob-debts` |
| Records a lesson in the lesson journal data/knowledge/lessons.md - transferable experience from project work | `glob-mine-lesson` |
| Deploy a skill to opencode or Cursor, install a skill, make a skill available to an agent | `glob-skill-deploy` |
| Migrate a legacy skill to SKILL.md, convert to the Anthropic format, validate or repair a skill, check all skills | `glob-skill-migrate-anthropic` |
| Update local indexes, refresh the skill or specification list, rebuild indexes after doc/skills, doc/specs, or data/skills changes | `glob-update-indexes` |

---

## Index Auto-Update

On any change to `doc/skills/` (adding, removing, renaming, or updating skill
frontmatter), rebuild this index with `glob-update-indexes` and report added, updated,
and removed entries. Refine purposes and routing map topics in the skill frontmatter
(`metadata.purpose`, `metadata.topic`), not in the generated cells - the next rebuild
replaces them; wording rules - `index_nav_standards.md` (Sections 03.03, 04). Sections
outside the canonical skeleton are preserved and appended after this section.
