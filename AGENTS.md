<!-- START static -->
# AGENTS.md

Standard version: 5.4.3

This file contains instructions for AI agents working with this project.

## Session Entry Points

- `@doc/standards/_index_standards.md` - standards package index (registry, routing map, package version); read it first
- `@doc/skills/_index_skills_repo.md` - repository skills index
- `@doc/specs/_index_specs.md` - specifications index
- `data/memory/memory.md`, `data/memory/decisions.md`, `data/memory/env.md` - agent memory minimum when `data/memory/` exists and the project override does not define another memory model; update it after significant decisions. At session start the top of `decisions.md` is read up to 30 records or 12 KB, whichever comes first; an older record is searched by topic and never read whole
- `data/memory/ledger-YYYYMMDD.md` (the newest) - the session handoff when ledgers exist; a user request to update the ledger means the session compact: update the ledger, then commit and push (canon - `doc/standards/memory_standards.md`, 04.03 and 05). The active ledger is read by its newest stage sections; an earlier stage is searched by heading. A `closed` or `superseded` ledger moves to `data/memory/.arch/` (git-ignored; the content stays in git history) and its row leaves `memory.md` in the same change; a ledger cited as evidence by a debt row stays in `data/memory/`
- `data/registries/debts.md` - the project debt registry when the repository keeps one; active debt rows are listed through the CLI before work: `python3 -B doc/skills/glob-debts/scripts/debt.py list --status open --status triaged --status in-work --status blocked`; a row is read with `show <id>`; the registry is never read whole; write only through the debt CLI (canon - `doc/standards/debt_standards.md`)
- Ignore `.backup/`, `.trash/`, `.arch/`, `.opencode/` unless the user explicitly asks
- Tagging an `@_index_*.md` file without a task runs its index auto-update procedure

## Language & Typography Matrix

| Contour | Artifacts | Language |
| --- | --- | --- |
| Human | Chat responses, `README.md` | Russian |
| Documentation | Machine overrides, memory records, `doc/specs/`, implementation plans, `doc/change_requests/`, installation and service documents (`doc/guides/`) | English by default; Russian opt-in on request |
| Report artifact | `*-report-YYYY-MM-DD.md` and its HTML render, checkup, audit, benchmark, battery, tuning and sync summaries (`lang="ru"`) | Russian |
| User-facing output | Console strings, `report`, `menu`/`rich`, GUI widgets, `--help` through `t()` | English by default; Russian opt-in |
| Agent and code | `AGENTS.md`, `CLAUDE.md`, standards, indexes, skills, code, comments, docstrings, technical logs (`logger.*`), commit messages, subagent communication | English |

Typography applies to all contours: hyphen-minus `-` only (no em dash or en dash), letter `е` without diaeresis in Russian text, no ellipsis, no emoji, no exclamation marks, no non-breaking or narrow spaces. User-facing output defaults to English; Russian is allowed through `t()`, `[app] language`, `LANGUAGE`, or a project override. Report artifacts, `README.md`, and chat are Russian; documentation, `doc/guides/` installation and service documents, specifications and change requests default to English with Russian opt-in on request. User-facing text follows `doc/standards/human_text_standards.md`; the machine override is `~/.config/opencode/AGENTS.md`; the core rule is `project_standards.md` (04.03). This block is self-sufficient and keeps the rules for sessions where the machine layer is absent. When the machine layer is present, it takes precedence over this block; the two texts must not contradict. Do not remove the rules as duplicates.

The language split in the table above is self-sufficient and applies when the machine layer is absent. When the machine layer is present, its `## Language` section takes precedence on conflict; the two texts must not contradict.

## Development Process

- Use the superpowers skills: `brainstorming` (design exploration and task classification), `writing-plans` (specs and implementation plans), `test-driven-development`, `systematic-debugging`, `subagent-driven-development` or `executing-plans`, `verification-before-completion`, `writing-skills`.
- Classify work as Spike, Bounded, or Architectural before implementation; ratchet up when hidden complexity appears.
- Write specifications and plans in English; keep them in `doc/specs/` (`init/` before MVP, `spec_<module>.md` after).
- Delegate isolated search, audit, and verification work to subagents; briefs and answers are English, the user summary is Russian.
- Fact-checking cascade: local code and standards -> `context7` MCP -> `github` MCP -> web search for exact error text -> ask the user when unverifiable.

## Safety, Git & Boundaries

- Mutate code or the system only after the execution trigger `ДЕЛАЙ` or `GO`; design-stage approvals inside `brainstorming` do not replace it.
- Delete repository files only by moving them to `.trash/<slug>_<YYYYMMDDHHMM>/` with `MANIFEST.md`; exceptions: `tmp/` contents, git-native mirror/package synchronization, and `.trash/` purged only on explicit request.
- Run `sudo`, `su`, and `pkexec` only per the privilege levels in `project_standards.md` (05.04); never hardcode secrets.
- Git: one `master` branch; English Conventional Commits `<type>(<scope>): <imperative summary>`; authorship from `whoami` and `hostname`; no AI mention; never bump the package version without an explicit request.
- `CLAUDE.md` mirror: maintained permanently in the hub; deleted by default in derived repositories unless a repo override exists.
<!-- END static -->

<!-- START repo-specific -->
## Repository Specifics: notify-mcp

### Purpose

Local MCP server and CLI for notifications and addressed broadcasts through Telegram, Yandex Mail (SMTP SSL), Bitrix24 and Firefox bookmarks, with a per-machine address book, templates, attachments, previews, idempotent broadcasts and self-update from `master`. Full behavior and configuration are in `README.md`; the active module specification is `doc/specs/spec_notify_mcp.md`.

<!-- START generated-commands -->
Sources: `README.md`, `pyproject.toml`, `.github/workflows/tests.yml`; the repository is deployed per `deploy_standards.md` Variant C.

- Run tests with pytest (CI installs pytest; local stdlib runner `python3 -m unittest discover -s test -v` also works because suites use unittest classes): `python3 -m pytest test -q`
- Package syntax check: `python3 -m compileall -q src run main.py`
- Check bootstrap syntax on POSIX: `bash -n run/deploy/bootstrap.sh`
- Install from a checkout on Linux: `bash run/deploy/bootstrap.sh`; on Windows: `powershell -ExecutionPolicy Bypass -File .\run\deploy\bootstrap.ps1`
- Local installer invocation: `python3 run/deploy/install.py --source <repo-root> --sha <commit-sha>`
- Installed CLI: `notify-mcp init|setup|secret|validate|check|list-channels|list-directory|send|broadcast|mcp|update|version`; update check `notify-mcp update --check`; MCP connection check `notify-mcp check`; MCP client command is `<launcher> mcp`
- Activate pre-commit after cloning (before the first commit, on every machine): `git config core.hooksPath .githooks`
- Sync `doc/standards/` and `.githooks/pre-commit` only from the `project-standards` hub with `hub-sync-standards`; never edit `doc/standards/` here
<!-- END generated-commands -->

### Structure

- Flat `src/` import package: `src/config.py` owns `PROJECT_ROOT`, `DATA_DIR`, `STATE_DIR` and config/secret loading; `src/service.py` is the shared core; `src/cli.py` and `src/mcp_server.py` are thin shells; `src/channels/` holds provider adapters behind one contract; `src/updater.py` owns archive verification, per-version environments, state and rollback.
- The canonical config is `PROJECT_ROOT/config/config.ini` (template `config/config.ini.example`); legacy `PROJECT_ROOT/config.json` remains readable for migration. Secrets live in `PROJECT_ROOT/secrets/` files with mode `0600`, `.env` or environment variables; never put secret values in client config, logs, tool output or tests.
- Address book JSON files (`directory/{recipients,targets,lists}/`) and templates (`templates/`) are per-machine structured domain data under `PROJECT_ROOT`; they are not committed and are not bundled into the package.
- Packaged agent skill source is `src/data/skills/notify-mcp/SKILL.md`; the installer materializes `~/.agents/skills/notify-mcp/` and records a per-file manifest in `STATE_DIR/state.json`. Updates preserve user-modified files and report conflicts; uninstall removes only unchanged package-owned files.
- Installed layout: immutable `DATA_DIR/versions/<sha>/` with flat `src/` and per-version `venv/`; atomic `DATA_DIR/current` pointer; `STATE_DIR/state.json` in the platform state root; stable launchers `~/.local/bin/notify-mcp` (Linux) and `%USERPROFILE%\.local\bin\notify-mcp.cmd` (Windows, ASCII wrapper calling a recorded Python interpreter).
- `run/deploy/bootstrap.sh` and `run/deploy/bootstrap.ps1` are thin fetch scripts; `run/deploy/install.py` copies the version tree, creates its environment, installs the skill and registers the client entry. Tests live in `test/<domain>/`; `test/_index_test.md` is the routing index.
- Change requests live in `doc/change_requests/`; `doc/change_requests/_index_change_requests.md` is the manual routing index of incoming CRs.
- `cfg-opencode` in `arch-desktop-setup` owns the mandatory `mcp-notify` item and expects the launcher path, `STATE_DIR/state.json` (`source_commit`), skill path and `run/deploy/bootstrap.*` URLs above.

### Specifics

- Do not reintroduce named-package `src/notify_mcp/`, root `scripts/` or root `tests/`: the hub canon requires flat `src/`, `run/deploy/` and `test/<domain>/`.
- `STATE_DIR/state.json` uses `source_commit` (or `release_id`) and file hashes/modes; `install.json` is obsolete.
- The package has no runtime third-party dependencies; keep `dependencies = []` and use only the standard library in `src/` and `run/deploy/`.
- Client registration edits only known config formats, preserves comments and invalid files, and never writes secrets; the `notify` server command is `[<absolute launcher path>, "mcp"]`.
- Keep `README.md` in Russian (human contour) and documentation/code/AGENTS.md in English. Match `python3 -m compileall` and bootstrap syntax checks before reporting completion.
- The MCP server must answer `initialize` and `tools/list` with missing or empty configuration and no secrets; tests are offline and use temporary directories and isolated environment variables.
- Upstream repository: `https://github.com/BeliedFought/notify-mcp`; local author from `whoami`/`hostname`, no AI attribution, never push without an explicit request.
<!-- END repo-specific -->

## References

- doc/standards/_index_standards.md - standards registry and versioning policy
- doc/standards/mcp_server_standards.md - custom MCP server canon
- doc/standards/deploy_standards.md - Variant C remote-distributed CLI canon
- doc/standards/skill_anthropic_standards.md - packaged skill lifecycle and skill format
- doc/specs/_index_specs.md - specifications index
- doc/specs/spec_notify_mcp.md - canonical alignment specification
- README.md - user guide (Russian)
- https://agents.md - canonical format
