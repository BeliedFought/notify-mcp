---
name: glob-update-indexes
description: Rebuilds the repository local indexes by the index_nav_standards.md canon - the skills index _index_skills_repo.md, the specifications index doc/specs/_index_specs.md, and the local skills index data/skills/_index_skills_pl.md (when the directory exists). Regenerates the canonical skeleton (intro, mandatory application, registries, routing map, auto-update), preserves sections outside it, derives every skill cell from the frontmatter (no carry-forward of previous index wording), keeps hand-maintained specification purposes and map rows for live files, skips an empty registry table, and checks index structure against the canon checklist; supports targeted rebuilds with --skills, --specs, and --local-skills. Use when asked to update local indexes, refresh the skill or specification list, or after changes in doc/skills/, doc/specs/, or data/skills/
metadata:
  version: 1.8.5
  status: stable
  type: hub_glob
  category: update
  category_name: Update
  topic: Update local indexes, refresh the skill or specification list, rebuild indexes after doc/skills, doc/specs, or data/skills changes
---

# Rebuild Repository Local Indexes

Global skill (prefix `glob-`), distributed to every repository. Works only on the local repository and knows nothing about cross-repo state. In the `project_standards` hub the summary skills index `_index_skills_hub.md` is maintained by `hub-sync-indexes`, and the hub `doc/specs/_index_specs.md` is a reference template; in the hub this skill rebuilds only `data/skills/_index_skills_pl.md` (when the directory exists).

The skill rebuilds three repository indexes by the navigation canon `index_nav_standards.md`: `doc/skills/_index_skills_repo.md` - the skills directory entry point, `doc/specs/_index_specs.md` - the specification registry with a subfolder summary, and `data/skills/_index_skills_pl.md` - the local skills index (slug `pr_loc`; built when `data/skills/` exists, including in the hub). The script generates the full canonical skeleton: an intro pointing to 07.06, mandatory application, registries, a routing map (initial fill from descriptions), and an auto-update section. It preserves sections outside the canonical skeleton and emits them after the auto-update section, keeps previous routing-map rows for live objects, and skips an empty registry table. After rebuilding, the skill checks the generated index structure against the canon checklist and refines purposes and the routing map. The skill edits only these indexes and never the skills, specifications, standards, or their indexes.

## When to Use

- The user asks to update or refresh repository local indexes (skills, specifications, or local skills)
- A skill in the root `doc/skills/`, a file in `doc/specs/`, or a skill in `data/skills/` was added, removed, or renamed
- A skill frontmatter changed (`name`, `description`, `metadata.type`, `metadata.category`, `metadata.category_name`, `metadata.version` for Anthropic; `id`, `description`, `auto_apply`, `version`, `type`, `category`, `category_name` for legacy plain) - in `doc/skills/` or `data/skills/`
- The user tagged `@doc/skills/_index_skills_repo.md`, `@doc/specs/_index_specs.md`, or `@data/skills/_index_skills_pl.md` without a concrete task

## Instructions

### Preconditions

- Run from the repository root
- At least one of the folders exists: `doc/skills/`, `doc/specs/`, `data/skills/`; in the `project_standards` hub only `data/skills/` is rebuilt
- The preflight gate is mandatory: it checks the tool set (`git`, `python3`, `whoami`, `hostname`) and the askpass environment, and stops before any repository change when it cannot be satisfied; an install happens only when a tool is missing

### Procedure

1. Run the package script from the repository root:

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/update_indexes.py
```

   To rebuild only selected indexes, pass one or more flags: `--skills`, `--specs`, `--local-skills`. With no flags the script rebuilds all applicable indexes (in the hub - only the local skills index). Add `--dry-run` to preview the result: the script runs the full rebuild and validation, prints the planned state of each index, and writes nothing.

2. The script rebuilds indexes in the canonical skeleton:
   - `doc/skills/_index_skills_repo.md`: the H1 carries the standards package version read from `doc/standards/_index_standards.md` (`index_nav_standards.md`, Section 03.02); intro, mandatory application, skill registry (class, scope, version, purpose, when to apply), a SKILL.md directories section, a routing map (initial topics from skill descriptions), auto-update; legacy flat `*.md` skills are listed until migration;
   - `doc/specs/_index_specs.md`: intro, mandatory application, root file registry with types, the `init/` section, a `doc/specs/<project>/` subfolder summary, a routing map (by known file types), auto-update;
   - `data/skills/_index_skills_pl.md` (when the directory exists, in any repository including the hub): intro, mandatory application, a registry of flat skills and SKILL.md directories (class - local, scope from `category` / `metadata.category`), a routing map, auto-update. The registry table is omitted when no flat skills exist; sections outside the canonical skeleton are preserved and emitted after the auto-update section.
3. The script fills a skill purpose from `metadata.purpose`, else from the full first sentence of `description` (no length cap, no mid-phrase cut), else `-`. The first-sentence rule applies to an explicit `metadata.purpose` too: a generated purpose cell is a pointer to the first sentence, later sentences are dropped and the full text lives in the skill, and a single sentence is never truncated (`index_nav_standards.md`, 03.03). A map topic comes from `metadata.topic`, else from the purpose head before the first colon; with no colon the topic repeats the purpose and the script prints a warning. A previous index value is never carried forward: a generated index cell is not a storage for edited wording (`index_nav_standards.md`, 03.03), so a lasting purpose or topic goes into the frontmatter before the rebuild. For specifications the script preserves previously filled `Purpose` values unchanged, including any longer hand-written cell; new files and subfolders get `-`. After the run, fill specification purposes manually (for `spec_ui.html` state the mockup SemVer per `console_ui_standards.md`). Existing custom routing-map rows for live files are preserved.
4. Check the generated index structure against the `index_nav_standards.md` canon checklist:
   - full skeleton (Section 03.01): intro pointing to 07.06, mandatory application, registry, routing map, auto-update, preserved additional sections after auto-update;
   - registry (Section 03.03): every row is an existing file; every directory object is present; purposes are factual, without evaluations or history;
   - map (Section 04): topics phrased as user tasks, no vague wording ("other", "misc"), every registry object covered by at least one row, links point to existing objects;
   - the pointer to `project_standards.md` 07.06 is present;
   - script warnings: a purpose ending with a stop word, a topic repeating its purpose, and a frontmatter value that is not a plain YAML scalar (a colon and a space, a comment indicator, a flow collection). Fix such a row through `metadata.purpose` or `metadata.topic` in the skill frontmatter, not in the generated cell; fix a non-plain value in its own frontmatter key, because YAML parsers reject it while the index builder still reads the raw line.
   Fix deviations in the indexes; report anything that cannot be fixed.
5. Refine routing-map topics that repeat their purpose: phrase them as user tasks and add trigger synonyms in `metadata.topic` (canon - `index_nav_standards.md`, Section 04). Edit the frontmatter, not the generated index.
6. In the `project_standards` hub the script skips `_index_skills_repo.md` and `_index_specs.md` (reason in the log) and rebuilds only `data/skills/_index_skills_pl.md`.
7. Report to the user: what went into each index, structure check results, and paths to updated files.

### Frontmatter Fields for Indexes

Both fields are optional:

- `metadata.purpose` (Anthropic `SKILL.md`) or top-level `purpose` (legacy flat skill) - overrides the first sentence of `description`; must be a complete factual sentence, cut only at a sentence boundary; the index cell keeps its first sentence whole and drops later sentences
- `metadata.topic` (Anthropic `SKILL.md`) or top-level `topic` (legacy flat skill) - sets the routing-map topic from the user task perspective with trigger synonyms; overrides the colon-head fallback

Generated index cells are not a storage for manual edits: the next rebuild replaces them. Put a lasting wording into the frontmatter.

## Completion Criteria

- Generated indexes match the `index_nav_standards.md` canon skeleton (Section 03.01): intro, mandatory application, registry, routing map, auto-update, then preserved additional sections
- Sections outside the canonical skeleton survive a rebuild and are emitted after `## Index Auto-Update`; an empty registry table is not emitted
- A second run on unchanged sources produces an empty diff
- `--dry-run` reports each index as `would be updated` or `unchanged` and writes nothing; a preview of unchanged sources changes no file
- `doc/skills/_index_skills_repo.md` matches the actual root skills, project `pg-*` skills in subfolders, and SKILL.md directories; index files (`_index_*.md`) are not listed
- `doc/specs/_index_specs.md` matches the actual `doc/specs/` composition: root files with types, the `init/` section, and a subfolder summary
- `data/skills/_index_skills_pl.md` (when the directory exists) matches the actual `data/skills/` composition: flat skills and SKILL.md directories
- The Section 04 structure check is complete: topics phrased as tasks, full object coverage, no vague wording
- Purposes of new specification files and subfolders are filled manually after the rebuild; skill purposes come from `metadata.purpose` or the full first sentence of the description, and a generated cell keeps the first sentence whole (never truncated, later sentences dropped)
- In the hub the skill rebuilds only `data/skills/_index_skills_pl.md` and reports the skipped indexes
- The user receives a report for each generated index with structure check results

## Root Commands and Execution Confirmation

Privileged operations in this skill are limited to installing missing packages from the preflight gate (`pacman`). Application levels:

- manual path: the script prints the exact `sudo pacman -S --needed <packages>` command and exits `1`; the user runs it and confirms the result;
- level 3 (file askpass): under the active `doc/specs/overrides.md` row, the script installs the missing packages itself with `sudo -k -A -p "Password: "` through `~/.local/bin/sudo-askpass.sh`; the password file `~/.config/sudo-pass` (0600) is never read, printed or created by the agent;
- level 0: not provided by the script; it never prompts on a terminal, so without an override it stops on the manual path.

In a derived repository this route needs its own level 3 row in that repository's `doc/specs/overrides.md`; without that row a missing tool stops the run with the manual command and nothing is installed.

Waiting rules: after the manual command the agent does not treat it as executed, waits for explicit user confirmation or an objective check (`pacman -Q <package>`, `command -v <tool>`), and does not move to the next step before that. The outcome is reported only from a confirmed or verified state.

## Examples

1. User: "update the indexes" -> the agent runs the script, rebuilds the indexes, checks the structure, and reports.
2. A specification `spec_export.md` was added to `doc/specs/` -> the agent regenerates the index; a row with type "Task or module specification" appears in the registry and map; the purpose is filled manually.
3. A directory `pl-report/SKILL.md` was added to `data/skills/` -> the script includes it in `_index_skills_pl.md` (in any repository, including the hub); the purpose comes from `metadata.purpose` or the first sentence, the map topic from `metadata.topic` or the colon head, and unmatched rows are reported as warnings.

## Restrictions

- Deleting repository files and folders - move to `.trash/<slug>_<YYYYMMDDHHMM>/` (quarantine, `project_standards.md` 01.01.06), never delete; purge `.trash/` only on explicit user request
- In the `project_standards` hub the summary skills index is maintained by `hub-sync-indexes`, and `doc/specs/_index_specs.md` is a reference template; only `data/skills/_index_skills_pl.md` is rebuilt in the hub
- Edit only `doc/skills/_index_skills_repo.md`, `doc/specs/_index_specs.md`, and `data/skills/_index_skills_pl.md`; never change skills, specifications, standards, or their indexes
- No cross-repo synchronization - local repository only

## Chat Style

User-facing chat text is Russian prose in this project. Identifiers stay in English verbatim: command names, subcommands, element names, file paths, table values and registry keys are not translated. In one enumeration keep one style: either the literal identifiers or fully Russian words without identifiers; never mix the two forms (wrong: "recon, план, таблица"; right: "recon, plan, table" or "разведка, план, таблица").

The cycle stage names are identifiers: `state` and its synonym `recon`, `plan`, `apply`, `verify`, `snapshot`, `report`, and the `legacy` element. None of them is replaced by a Russian word inside an identifier enumeration. A consent or confirmation step between `plan` and `apply` belongs to `plan` and is not a stage of its own (wrong: "state -> plan -> согласование -> apply"; right: "state -> plan -> apply -> verify -> snapshot -> report"). When the whole enumeration is Russian, the stages read exactly "разведка, план, применение, проверка, снапшот, отчет".

## References

- `scripts/update_indexes.py` - index rebuild in the canonical skeleton; run from the repository root
- `doc/standards/index_nav_standards.md` - navigation document canon: index skeleton and routing-map rules (skills indexes - Section 06.02)
- `doc/standards/project_standards.md` (Section 07.06) - agent decision order when a rule is missing
