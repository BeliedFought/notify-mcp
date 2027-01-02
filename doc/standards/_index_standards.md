# Standards Package Index. Version 5.4.3

<!-- standard-meta
summary: Entry point to the standards package: document registry, routing map, versioning policy and metadata schema.
triggers: standards package index; which standard applies; route task to standard; standards versioning policy; package version bump; standards metadata search; list standards
always: true
budget_lines: 176
-->

Entry point to the standards package. Tag this file to make an agent load only the documents relevant to the current task. Each overlay applies on top of `project_standards.md` for its project class.

Unified package SemVer (see "Versioning Policy"). The version in this index, in every `doc/standards/*.md` H1, in `AGENTS.md`, `CLAUDE.md`, and `README.md` is the same value.

Decision priority when a rule is missing or ambiguous: `project_standards.md` (Section 07.06).

---

## Mandatory Application

Tagging this file (`@doc/standards/_index_standards.md`) means **mandatory application** of the package, not mere familiarization. The agent:

1. Picks relevant documents from the routing map below.
2. Loads and applies their requirements to the current task.
3. Passes the requirements to subagents; subagents apply them to the same extent.
4. Verifies compliance before reporting completion.

The standards apply whenever work touches the project, tagged or not. Subagents apply them on par with the main agent.

---

## Document Registry

| Document | Load when |
|---|---|
| `project_standards.md` | Always; core changes (structure, config, output, security, git, workflow) |
| `cli_data_standards.md` | Data or CLI project (SQLite mart, diagnostics, sessions, SQL, `run/`) |
| `network_ops_standards.md` | Network or system work (retries, SSH, DPI/routing/SMB, mutations) |
| `code_standards.md` | Writing or reviewing code; linter setup |
| `console_ui_standards.md` | Menu/rich UI, batch CLI, console mockups |
| `cli_output_standards.md` | Script and CLI console output: named formats including `agent`, `report`, batch report with a table, `plain`, `porcelain`, color, key-value alignment and compound values, result classes and detail forms, language |
| `deploy_standards.md` | Choosing a deployment variant; packaging a Python tool (Variant A); solution runtime (Variant B): factory, state, lifecycle, verify; remote-distributed self-updating CLI (Variant C): channel trust, per-version environments, update, rollback |
| `deploy_lin_standards.md` | Installing on Linux (Variants A and C) |
| `deploy_win_standards.md` | Installing on Windows (Variants A and C) |
| `deploy_docker_standards.md` | Docker services, ports, logs, backups |
| `deploy_hyperv_standards.md` | Hyper-V VM deployment |
| `web_standards.md` | Building or deploying a web app |
| `grafana_standards.md` | Repositories with a `grafana/` subsystem: canonical tree, v2-only dashboards, targets, logical sources, PostgreSQL contracts and migrations, collectors including sibling modules, the security policy schema and the alerting schema, deployment commands, host installation and secrets |
| `skill_anthropic_standards.md` | Creating, updating, migrating a skill; frontmatter `purpose` and `topic` fields; reference table of contents; deploy targets; packaged skill inside an installed tool |
| `skill_data_standards.md` | Skill writes registries, journals, state, cache; English zone formats; the registry zones index `data/registries/_index_registries.md` |
| `opencode_tool_standards.md` | Creating or revising custom tools |
| `mcp_server_standards.md` | Building or reviewing a custom MCP server: protocol and stdio contract, tool schemas, safety, skill, installation, client registration, tests |
| `index_nav_standards.md` | Creating or editing an index or the `AGENTS.md` skeleton (07.06), including the project-override memory model entry; setting skill purpose or topic fields; the guides index `doc/guides/_index_guides.md` |
| `memory_standards.md` | Reading or updating agent memory; the memory admission criterion; the session ledger, its lifecycle and statuses, reopening a closed ledger on the same date, and the compact |
| `debt_standards.md` | Registering, classifying, closing, reviewing, and migrating debts in `data/registries/debts.md`, including the in-place replacement of a legacy registry and the aggregate row for a register |
| `change_request_standards.md` | Creating, tracking, archiving a CR |
| `repo_info_doc_standards.md` | Writing or updating `README.md` |
| `software_doc_standards.md` | Writing an installation guide for `doc/guides/` (English); document section catalog, English target headings, H1 version and bump rules |
| `human_text_standards.md` | Writing any human-facing Russian text (specifications, CRs, and doc/guides documents are English by default) |
| `human_text_dict_standards.md` | Editing Russian text (stop words) |
| `human_text_dict_ai_standards.md` | Editing Russian text (AI markers) |
| `human_text_allowlist_standards.md` | Choosing a replacement |
### Reference Code Templates (`doc/standards/templates/`)

Synced with `doc/standards/` (read-only in derivative repos). Load a template only when creating or auditing the matching project file.

| Template | Purpose |
|---|---|
| `config.py` | `PROJECT_ROOT`, `config`, `APP_NAME`, `APP_VERSION`; Linux XDG and Windows AppData deploy variants; Variant C `DATA_DIR` and `STATE_DIR` blocks |
| `config.ini.example` | Canonical `config.ini` sections and keys |
| `localization.py` | `t(key, *, count=None, **kwargs)` UI localization; English default, Russian opt-in |
| `logger.py` | Dual-channel logger: English `%s` logs, English-default console (`report`/`plain`/`menu`/`rich`), `_SecretFilter`, rotation |
| `progress.py` | `plain`-mode progress line helpers; terminal only |
| `exceptions.py` | `ProjectError` base class and domain error subclasses |
| `agent_output.py` | Canonical `agent` output helper: `say`, `summary`, `failed`, `report_path`, `error`; copied byte-identically into skill packages |
| `agent_output.sh` | Shell variant of the `agent` output helper with the same names and output |
| `preflight.py` | Sync prerequisite gate: tool presence, secret and askpass resolution, single-attempt install marker; copied byte-identically into the sync skill packages |
| `sudo-askpass.sh` | File askpass wrapper of the preflight elevation route (project_standards.md, 05.04); shipped alongside preflight.py |
| `gitignore.template` | Base `.gitignore` for a project and the hub: harness state, data zones, quarantine |
| `install.py` | CLI installer: repository or archive layout, private `APP_DIR`, mandatory sources, packaged-skill manifest |
| `update.py` | CLI updater: version sync with lock check, atomic config/.env migration, packaged-skill update |
| `debts.md` | Debt registry skeleton: header marker, table columns, detail block with Legacy-ID, statuses |
| `debts-migration.md` | Legacy migration manifest skeleton: source, locator (`line` or `line@tag`), disposition, identity, legacy alias, import columns, evidence |

Archive rule: `.backup/<version>/` holds cold snapshots of prior package versions and is never read by agents unless explicitly requested.

---

## Routing Map

| Task topic | Document (section) |
|---|---|
| Project structure, folder layout, `.arch/` archiving, `.trash/` quarantine, overrides, lessons log (`data/knowledge/lessons.md`) | `project_standards.md` (01.01) |
| Agent memory `data/memory/` | `memory_standards.md` |
| Session ledger, session compact, session handoff | `memory_standards.md` (04.01, 04.03, 05, 06) |
| Debt registry: storage, identity, schema, statuses, lifecycle, closing proofs, evidence, links, CLI, gate, migration, distribution; index `data/registries/_index_registries.md` | `debt_standards.md` (01-09) |
| Sessions `SESSION.md` (English template and statuses, Russian files transitional); local SQLite mart and modes; `diag/`/`tmp/`/`test/`; SQL layout, migrations, `schema_version`; `run/` entry points and CLI | `cli_data_standards.md` |
| Configuration, `[app]` identity and SemVer, paths/`PROJECT_ROOT`, startup validation, dependencies, `.venv`, pip mirror | `project_standards.md` (01.02-01.07); `glob-cfg-pip` |
| DB/API/Ollama settings, SMTP; GitHub SSH discovery | `project_standards.md` (02.01-02.06) |
| Retry/liveness, SSH hosts and embedded targets, DPI/DNS/SNI/IPv6/CDN/SMB, system config mutation patterns | `network_ops_standards.md` |
| Idempotency, atomic writes, `--dry-run`, non-interactive confirmation | `project_standards.md` (03.01) |
| Localization `t()`, markers, logger and mode wiring, GUI | `project_standards.md` (04.01, 04.02, 04.06-04.08) |
| Output formats (`report`, `agent`, `plain`, `porcelain`), message style, color, batch report | `cli_output_standards.md` (01-05) |
| CLI output: formats, `agent`, batch report, `plain`, `--porcelain`, message style, color, key-value and result details, language, Russian reports | `cli_output_standards.md` (01-05); `project_standards.md` (04.04, 04.07) |
| Language split and contours (chat, README, docs, guides, memory, sessions, skill zones), typography, logging, report artifacts | `project_standards.md` (04.03, 04.06); `cli_output_standards.md` (05); `human_text_standards.md` |
| GUI startup validation and `tkinter` | `project_standards.md` (04.08) |
| Console UI frame, keys and menu layout, roles, tables, batch progress with stage switching and closing before the report block, `spec_ui.html` | `console_ui_standards.md` |
| Secrets: `.env`, machine-local store, resolution order, `secret --set`, askpass exception, input validation, SQL/subprocess/TLS/path safety, sudoers | `project_standards.md` (05.01); `skill_anthropic_standards.md` (03.03); `code_standards.md` (05.07) |
| Exceptions, shutdown, exit codes, privileged levels and routes, batching | `project_standards.md` (05.02-05.04); `skill_anthropic_standards.md` (03.04) |
| Git, `.gitignore`, English commits, dynamic author, pre-commit gate (standards, run-record, debt registry) and its local override in a derived repository | `project_standards.md` (06.01); `debt_standards.md` (07.03) |
| `README.md` (Russian) and `AGENTS.md` (English); index and `CLAUDE.md` policy | `project_standards.md` (06.02); `repo_info_doc_standards.md`; `index_nav_standards.md` (07) |
| AGENTS.md typography layer: static block, machine layer, where rules live | `index_nav_standards.md` (07.04-07.06); `project_standards.md` (04.03) |
| Debugging discipline and 3-fix rule | `project_standards.md` (06.03); `superpowers:systematic-debugging` |
| Testing priorities and reference tests; mask and pytest or standalone rules | `project_standards.md` (06.04); `cli_data_standards.md` (02.04) |
| Workflow, delegation, task classification, clarification, specs and plans, screenshots, `ДЕЛАЙ`/`GO`, initialization, audit, standards editing, decision cascade | `project_standards.md` (07) |
| Package glossary and versioning; human document version | `project_standards.md` (08.01); this index; `software_doc_standards.md` (04.02) |
| Code naming and slugs, comments/TODO, Python, JS/TS and plugins, HTML/CSS, Shell, PowerShell/batch, JSON/TOML/YAML/SQL, linters | `code_standards.md` (01-08) |
| Deploy variant selection: packaged Python CLI versus remote-distributed CLI versus file-based solution, mixed repository | `deploy_standards.md` (Deployment Variants) |
| Deploy CLI (Variant A): packaging, `PROJECT_ROOT`, install/update contracts, config/.env migration; Linux and Windows overlays | `deploy_standards.md` (01-05); `deploy_lin_standards.md`; `deploy_win_standards.md` |
| Solution runtime (Variant B): factory layout, `solution.json`, installed layout, lifecycle, verify outcomes, relation to Variant A | `deploy_standards.md` (06) |
| Remote-distributed CLI (Variant C): channel trust, versioned environments, layout, update, rollback, integration; overlays | `deploy_standards.md` (07); `deploy_lin_standards.md`; `deploy_win_standards.md` |
| Docker compose, ports, ufw and DOCKER-USER, logs, backups, service docs, host overrides | `deploy_docker_standards.md` (01-06) |
| Hyper-V Linux VM deployment and maintenance | `deploy_hyperv_standards.md` |
| Web app structure, FastAPI, nginx fronts, systemd/Docker, TLS, update/rollback, runtime data, UI base | `web_standards.md` |
| Grafana subsystem: tree, dashboards, targets, users, sources, contracts, migrations, collectors, schemas, bundle, deployment, secrets, skill/MCP boundary | `grafana_standards.md` (01-06) |
| Skill `SKILL.md` layout, frontmatter, types, categories, status, scripts, root commands, legacy cleanup, discovery, package check, deploy targets | `skill_anthropic_standards.md` (01-05); `superpowers:writing-skills` |
| Skill runtime data zones and formats (English; registry zones index `data/registries/_index_registries.md`) | `skill_data_standards.md`; `index_nav_standards.md` (03.03, 05.01) |
| Packaged skill in an installed tool: source path, manifest, update and uninstall, machine-local runtime data | `skill_anthropic_standards.md` (01.03, 03.07); `skill_data_standards.md`; `deploy_standards.md` (03.03, 03.04, 07) |
| Local skills and skill indexes | `skill_anthropic_standards.md` (01.03); `index_nav_standards.md` (06.02) |
| Custom OpenCode tool vs skill vs MCP server; plugin V2, schema, output, permissions | `opencode_tool_standards.md`; `mcp_server_standards.md` |
| Custom MCP server: stdio protocol, schemas and errors, adapters, config and secrets, safety, agent skill, install, client registration, tests | `mcp_server_standards.md` (01-08); `opencode_tool_standards.md` (01.02) |
| Index skeleton, registry, routing map, auto-update | `index_nav_standards.md` (03-06) |
| Specifications index composition: root and init file types | `index_nav_standards.md` (06.03) |
| Change requests: create, review, transfer to spec, archive | `change_request_standards.md` |
| `README.md` structure and file table; `doc/guides/` placement; installation document structure and its H1 version | `repo_info_doc_standards.md`; `project_standards.md` (01.01); `software_doc_standards.md`; `index_nav_standards.md` (06.07) |
| Russian text genres, speech styles, writing and self-check | `human_text_standards.md` |
| Russian stop words, AI markers, preferred constructions and replacements; text overrides | `human_text_dict_standards.md`; `human_text_dict_ai_standards.md`; `human_text_allowlist_standards.md`; `human_text_standards.md` (05.03) |
| Plan-file style | `superpowers:writing-plans` |

## Versioning Policy

The package uses one SemVer `MAJOR.MINOR.PATCH` for every document. Individual document versions are abolished.

Header format for every document: `# <document_name>. Version X.Y.Z`. No dates in headers; the actual change date lives in git history. The optional `<!-- standard-meta` comment block after the H1 is body metadata, not part of the header.

- **PATCH** - wording clarifications, typo fixes, formatting, example updates, additions to existing lists.
- **MINOR** - new sections, rules, or requirements inside existing documents; structural changes inside a document.
- **MAJOR** - adding or removing package documents, incompatible structure or requirement changes, changed document purpose or scope, model changes.

**Bump only on explicit user request.** Editing `doc/standards/` content never bumps the version by itself.

On an explicit bump request: choose PATCH/MINOR/MAJOR unless the user named the level, then set one value in this index, every `doc/standards/*.md` H1, the H1 of `doc/skills/_index_skills_hub.md`, `AGENTS.md`, `README.md`, and `CLAUDE.md`. All present locations must match. `doc/skills/_index_skills_repo.md` of a derived repository follows at the next `hub-sync-standards` run, which rewrites its H1 with the package. Updating the registry and routing map is mandatory on any package file change.

---

## Standard Metadata

Every top-level `doc/standards/*.md` document carries a machine-readable metadata comment block immediately after the H1 and before the intro:

```markdown
<!-- standard-meta
summary: One factual English sentence describing the document scope.
triggers: task topic phrase; synonym phrase; another phrase
always: false
budget_lines: 172
-->
```

- `summary` is one English sentence; `triggers` are semicolon-separated English task phrases and synonyms used by the finder; `always` is `true` only for `_index_standards.md` and `project_standards.md`; `budget_lines` is the hard ceiling of physical lines measured by `len(text.splitlines())` including the metadata block, set to the actual count after an approved edit.
- The block stays in English, contains no section references and no double hyphen sequence inside a field value.
- Document triggers are the machine entry point of `find`; the registry and routing map above stay the human-readable routing and are updated in the same change as the document metadata. On a difference the document text wins and both are corrected.
- Lookup helper, synced read-only to derived repositories: `python3 doc/standards/scripts/standards_find.py find <task words>` returns candidate sections with line ranges and approximate token counts; `show <document#section>` prints one section; `show <document>` prints the outline; `tokens` reports per-document and cold-start token estimates; `--check` validates metadata and budgets. The pre-commit gate enforces `budget_lines` on the staged blob of every staged `doc/standards/*.md` with `len(text.splitlines())`: a document over budget or without the metadata block after the H1 blocks the commit (`project_standards.md`, 06.01). The cold start equals the mandatory session entry set: `AGENTS.md`, `doc/standards/_index_standards.md`, the skills index (`_index_skills_hub.md` in the hub, `_index_skills_repo.md` in a receiver), `doc/specs/_index_specs.md`, `data/memory/memory.md`, `data/memory/env.md`, the top of `data/memory/decisions.md` (up to 30 records or 12 KB, whichever comes first, counted by `## ` records), every active `data/memory/ledger-YYYYMMDD.md`, and the active debt list through `doc/skills/glob-debts/scripts/debt.py list`; a missing item contributes zero. The package test runner `python3 doc/standards/scripts/run_skill_tests.py` runs every skill `tests/` directory and the standards script tests, each in its own interpreter, and exits 1 when a suite fails or no test was executed.
- Token estimate is `ceil(characters / 4)`; section counts exclude metadata, document counts include it. `find` returns keyword candidates by triggers, headings and body text; synonyms belong in `triggers`.

## Index Auto-Update

Tagging this file without a concrete task triggers auto-update: read every `doc/standards/*.md` except this index, extract name/scope/version, refresh the registry and routing map, verify one package version across standards and root files, and report changes and mismatches. The pre-commit gate requires this index in the same commit when a heading line, the H1 or the `summary`/`triggers`/`always` metadata of a document changes, or a document is added or deleted; a wording change inside a section leaves the index valid (`project_standards.md`, 06.01).
