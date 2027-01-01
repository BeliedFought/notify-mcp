# Grafana Subsystem Standards. Version 5.4.3

<!-- standard-meta
summary: Canon for repositories with a grafana subsystem: tree, dashboards, targets, sources, contracts, collectors, policy, alerts, deployment and secrets.
triggers: Grafana; grafana subsystem; dashboard v2; Grafana targets; logical sources; PostgreSQL contracts; Grafana migrations; collectors; collector modules; security policy schema; alerting schema; Grafana deployment; Grafana host installation; Grafana secrets
always: false
budget_lines: 520
-->

This document is the normative standard for any repository containing a `grafana/` subsystem. It applies on top of `doc/standards/project_standards.md`; core requirements remain in force unless this document explicitly adapts them. It defines the complete canonical tree, root boundaries, configuration and CLI adaptation, content contracts, PostgreSQL database contract, v2-only Grafana deployment commands, collector delivery, host bundle and secret contracts, and the boundary with the network resource map. No other subdirectory under `grafana/` is allowed without amending this standard. Do not add a hub template folder or a new `run/` domain for this subsystem. A repository with `grafana/` is a pure Grafana repository as defined in Section 01.02, and every mutation runs through repository commands with explicit consent.

---

## Table of Contents

**01. Canonical layout and hub canonization:** 01.01 Subsystem tree - 01.02 Root boundaries - 01.03 Path canonization map - 01.04 Repository initialization - 01.05 Configuration, localization, logging, retry and CLI - 01.06 Boundary with cfg-opencode owned external skill and MCP

**02. Content contracts:** 02.01 Identifiers and files - 02.02 Dashboards - 02.03 Target profiles - 02.04 Logical sources - 02.05 Collectors - 02.06 Contracts and knowledge - 02.07 Schemas and validation - 02.08 Target users

**03. Database contract:** 03.01 Database and naming rules - 03.02 Schemas and service tables - 03.03 Roles and privileges - 03.04 Bootstrap and two migration streams - 03.05 View contracts and compatibility - 03.06 Freshness journal - 03.07 Live verification - 03.08 Panel query rules

**04. Deployment and commands:** 04.01 Command set - 04.02 Plan, apply, verify, removal - 04.03 Last-applied state, drift and rollback - 04.04 Data source operation - 04.05 MCP and command roles

**05. Collector delivery and secrets:** 05.01 Remote installation - 05.02 Host paths, installed bundle and systemd units - 05.03 Collector runtime contract - 05.04 Secret storage and transfer - 05.05 Update, removal and data retirement

**06. Boundary with the network resource map**

---

> Normative sections 01 through 06 below define the complete canon. Section references in this document use the same numbering; when another standard is cited, its own section number is used.

## 01. Canonical layout and hub canonization

### 01.01. Subsystem tree

This is the complete canonical repository tree for any repository with a `grafana/` subsystem. Folders marked optional are created only when used. No other subfolder is allowed without an amendment to `grafana_standards.md`.

```text
grafana/
├── config/
│   ├── config.ini
│   ├── config.ini.example
│   └── translations.json
├── src/                              flat Python modules only, no subfolders
├── run/
│   ├── grafana_validate.py
│   ├── grafana_plan.py
│   ├── grafana_apply.py
│   ├── grafana_alert.py
│   ├── grafana_import.py
│   ├── grafana_verify.py
│   ├── grafana_remove.py
│   ├── grafana_secret.py
│   ├── grafana_user.py
│   ├── grafana_datasource.py
│   ├── source_bootstrap.py
│   ├── source_plan.py
│   ├── source_apply.py
│   ├── source_verify.py
│   ├── collector_plan.py
│   ├── collector_install.py
│   ├── collector_update.py
│   ├── collector_remove.py
│   ├── collector_retire.py
│   ├── collector_run.py
│   └── collector_verify.py
├── var/                              optional, not committed
│   └── system/
│       ├── log/
│       ├── cache/
│       ├── tmp/
│       └── state/
├── dashboards/
│   └── <domain>/<dashboard_id>.json
├── targets/
│   └── <target_id>.json
├── alerts/
│   └── <target_id>.json
├── users/
│   └── <target_id>.json
├── sources/
│   └── <source_id>/
│       ├── source.json
│       ├── migrations/
│       │   └── NNNN_<slug>.sql
│       └── contracts/
│           └── <view_name>.json
├── collectors/
│   └── <collector_id>/
│       ├── collector.json
│       ├── collect.py
│       ├── *.py                      optional sibling modules, package-free imports
│       ├── security_policy.json      optional policy data file
│       ├── migrations/
│       │   └── NNNN_<slug>.sql
│       └── README.md
├── knowledge/
│   └── <domain>.md
├── schemas/
│   ├── dashboard.schema.json
│   ├── target.schema.json
│   ├── source.schema.json
│   ├── collector.schema.json
│   ├── contract.schema.json
│   ├── user.schema.json
│   ├── security_policy.schema.json
│   └── alerting.schema.json
└── requirements.txt
```

The repository tree accepts only files listed for each content directory plus flat Python modules inside `grafana/src/` and command scripts inside `grafana/run/`. SQL placement overrides the default `sql/` layout of `project_standards.md` (03.02) and `cli_data_standards.md` (04.01): SQL constants live inside Python modules, migration files live in the per-stream `migrations/NNNN_<slug>.sql` folders of 03.04, and panel SQL is inline `rawSql` in v2 dashboard resources; there is no `grafana/src/sql/` folder, no root `sql/` folder, no `_index_sql.md`, and no Python package subfolder under `grafana/src/`. Migration naming and tracking use `NNNN_<slug>.sql` and `meta.migration_history` instead of `M<N>_<description>.sql` and `schema_version`. A dashboard file is a native Grafana v2 Dashboard resource JSON; it is not wrapped in a repository envelope. `grafana/var/` is never committed and the derived repository `.gitignore` excludes it. The generated file `grafana/config/installed.json` exists only inside an installed collector bundle selected host path from 05.02 and is never a repository file. The installed bundle additionally contains `grafana/config/translations.json`; the repository tree table for `grafana/config/` is not expanded by bundle-only files.

### 01.02. Root boundaries

A pure repository built around `grafana/` does not create root `src/`, `run/`, `config/` or `var/`. The following root directories and files stay at repository root because they belong to the repository and existing standards: `doc/` including `doc/standards/`, `doc/specs/` including `doc/specs/overrides.md`, and `test/`, `tmp/`, root `.venv/` ignored by git, and root `.python-version`. The dependency manifest is `grafana/requirements.txt`; no root `requirements.txt` is created. This is the subsystem adaptation of the core Python environment and dependency rules and is recorded in `grafana_standards.md`. Tests for the subsystem live under `test/grafana/` using names of the form `grafana_<type>_<action>.py` (`grafana_check_registry.py` and similar), follow the existing test canon and are indexed in `test/_index_test.md`; no separate `grafana/tests/` exists. Fixture repositories and dashboard inputs are created in temporary test directories at runtime, not in committed `test/grafana/fixtures/` subfolders. The standards package under `doc/standards/` is a read-only synchronized copy in `grafana-core`. The derived repository has `doc/specs/_index_specs.md` and a Russian `README.md` per the Human Contour; `AGENTS.md` and technical docs are English. Root `pyproject.toml` stores only static analysis configuration for ruff and mypy over `grafana/src`, `grafana/run` and `test/grafana`; dependencies and tool pins live in `grafana/requirements.txt`, and the file has no build sections. No local agent skill package, no `data/skills/` skill directory and no `data/skills/_index_skills_pl.md` exist in `grafana-core`; installation and configuration of the external `grafana-ops` skill and MCP belong to `cfg-opencode` under 01.06.

### 01.03. Path canonization map

| Path | Canon owner in the hub | Rule fixed there |
| --- | --- | --- |
| `grafana/` | `grafana_standards.md` plus a structure reference in `project_standards.md` 01.01 | Top-level autonomous subsystem defined by the standard |
| `.venv/`, `.python-version` | `grafana_standards.md`, Python environment adaptation | Root environment ignored by git and root Python version file; manifest is `grafana/requirements.txt` |
| `pyproject.toml` | `grafana_standards.md`, Python tooling adaptation | Root ruff and mypy configuration only; no build sections or dependencies |
| `grafana/config/` | `grafana_standards.md`, subsystem configuration section | Repository contains `config.ini`, `config.ini.example` and `translations.json` only |
| Installed bundle `grafana/config/installed.json` | `grafana_standards.md`, installed bundle section | Generated bundle-only non-secret config, never committed to repository |
| Installed bundle `grafana/config/translations.json` | `grafana_standards.md`, installed bundle section | Copy of repository translations in installed bundle |
| `grafana/src/` | `grafana_standards.md`, code placement section | Flat Python modules only, no subfolders; engine, validation, clients, retry and collector runtime |
| `grafana/run/` | `grafana_standards.md`, command table | The fixed script names listed in 01.01 and their actions |
| `grafana/var/` | `grafana_standards.md`, runtime section | Not committed; only `system/` with `log/`, `cache/`, `tmp/`, `state/` |
| `grafana/var/system/log/` | `grafana_standards.md`, runtime section | Plain English tool log `grafana.log` with configured rotation and keep count |
| `grafana/var/system/cache/` | `grafana_standards.md`, runtime section | Recomputable tool cache |
| `grafana/var/system/tmp/` | `grafana_standards.md`, runtime section | Temporary operation files removed after use |
| `grafana/var/system/state/` | `grafana_standards.md`, runtime section | `applied.json` last-applied dashboard state |
| `grafana/dashboards/<domain>/` | `grafana_standards.md`, dashboard section | One native Grafana v2 Dashboard resource JSON per file, file name equals `metadata.name` |
| `grafana/targets/` | `grafana_standards.md`, target profile section | One JSON target profile per target ID |
| `grafana/alerts/<target_id>.json` | `grafana_standards.md`, schema section and command table | Alerting definitions of one target: SMTP settings without the password, contact points, notification policy and rule groups |
| `grafana/users/<target_id>.json` | `grafana_standards.md`, target users section | One non-secret registry per target listing created human users with login, email, role and creation date; no passwords or tokens |
| `grafana/sources/<source_id>/source.json` | `grafana_standards.md`, logical source section | Source metadata, endpoint and role/secret references, no values |
| `grafana/sources/<source_id>/migrations/` | `grafana_standards.md`, source migration stream section | Ordered source DDL for `dashboard` views and grants |
| `grafana/sources/<source_id>/contracts/` | `grafana_standards.md`, contract section | One contract JSON per dashboard-facing view |
| `grafana/collectors/<collector_id>/` | `grafana_standards.md`, collector section | Manifest, fixed `collect.py`, optional sibling `*.py` modules and `security_policy.json` when present, migrations, `README.md` |
| `grafana/collectors/<collector_id>/migrations/` | `grafana_standards.md`, collector migration stream section | Ordered DDL inside existing `raw_<collector_id>` schema; schema itself is runner-created |
| `grafana/knowledge/` | `grafana_standards.md`, knowledge section | Domain knowledge Markdown |
| `grafana/schemas/` | `grafana_standards.md`, schema section | JSON schema definitions for subsystem descriptors, registries, `security_policy.schema.json` and `alerting.schema.json` |
| `grafana/requirements.txt` | `grafana_standards.md`, dependency section | Pinned Python runtime and test dependency list for the subsystem |
| `doc/specs/overrides.md` | `project_standards.md` 01.01.02 plus `grafana_standards.md` | Required targeted override row for privileged collector system-mode operations |
| `test/grafana/` | `grafana_standards.md` plus test canon | Test scripts `grafana_check_<topic>.py`; temporary fixtures only, no committed fixture subfolder |
| `test/_index_test.md` | `index_nav_standards.md` test index canon | Required index of repository reference tests |
| User collector install paths | `grafana_standards.md`, host layout section | `~/.local/share/grafana-core/collectors/<collector_id>/<version>/` and user systemd units |
| User installed bundle paths | `grafana_standards.md`, host bundle section | Fixed `grafana/` subset, `VERSION`, `installed.json` and bundled `translations.json` inside the version directory |
| Privileged collector install paths | `grafana_standards.md`, host layout section | `/opt/grafana-core/collectors/<collector_id>/<version>/` and system systemd units |
| Privileged installed bundle paths | `grafana_standards.md`, host bundle section | Same bundle layout under the system version directory |
| Local secret paths | `grafana_standards.md`, secrets section | `~/.config/grafana-core/secrets/` and `/etc/grafana-core/secrets/` |
| Installed staging and secret temp paths | `grafana_standards.md`, host layout and secret sections | `<install_dir>/<collector_id>/.staging/<version>.<random>/` mode 0700; `.<secret_name>.tmp.<random>` and `.<secret_name>.previous.<random>` in destination 0700 secret directory mode 0600 |

### 01.04. Repository initialization

A derived Grafana repository starts per `project_standards.md` 07.03 adapted by this standard for an autonomous subsystem: it creates `doc/specs/_index_specs.md`, `doc/specs/overrides.md` from the hub template, `.gitignore` with `grafana/var/` and `.venv/`, `.python-version`, and the test index when `test/` is created. The initial project commit is created before the standards package is synchronized with `hub-sync-standards`, so the package-managed pre-commit hook is transferred without a pre-created local override.

### 01.05. Configuration, localization, logging, retry and CLI

`grafana/config/config.ini` has `[app]` with `name = grafana-core`, SemVer `version = 0.1.0`, `language = en`; `[paths]` with `var_folder = var`; `[grafana]` with `timeout_seconds = 10`, `query_lookback_minutes = 60`, `query_interval_ms = 60000`, `query_max_data_points = 100`; `[retry]` with `retry_count = 3`, `retry_delay = 2`, `max_delay_seconds = 30`; `[logging]` with `file_level = INFO`, `keep_last = 10`; and `[collector]` with `probe_timeout_seconds = 120`. `config.ini.example` mirrors all keys without machine-specific or secret values. `translations.json` maps English message keys to English default strings and allows Russian values through `t()` and `[app] language`.

Inside `grafana/`, core config/output rules are adapted: configuration under `grafana/config/`, runtime under `grafana/var/system/{log,cache,tmp,state}/`, engine modules under flat `grafana/src/` including `config.py`, `localization.py`, `logger.py`, `exceptions.py`, `paths.py`, `errors.py`, `retry.py` and commands under `grafana/run/`. The shared retry helper follows core exponential backoff with `[retry]` keys and `Retry-After` on HTTP 429 and transient 5xx/connection failures; database connection retries use same counters for transient operational failures only. Logs are English plain text in `grafana/var/system/log/grafana.log` with secret filtering and `keep_last` bounded rotation policy. Console output follows repository output canon through `t()` with English default; every command provides `--help` through standard argument parser; exit code 0 is success, 1 is validation or operation failure, and 2 is usage, configuration or missing-confirmation failure. Secret values are never logged or printed in error excerpts. Domain exceptions form a hierarchy rooted at `ProjectError` in `grafana/src/exceptions.py` with `GrafanaError(ProjectError)` and specific subclasses; `ruff` and `mypy` are configured by root `pyproject.toml` and pinned in `grafana/requirements.txt`.

Installed collector runtime uses same modules but writes no files inside its version directory: its English plain logs go to standard error captured by journald for both user and system units, and it reads `translations.json` copied into its bundle. This installed-mode adaptation keeps verified bundle digest unchanged after every run.

### 01.06. Boundary with cfg-opencode owned external skill and MCP

Installation, configuration, update, secrets, OpenCode configuration and connection checks for the external Grafana workflow skill `grafana-ops`, `mcp-grafana` and `mcp-dbhub` belong exclusively to `cfg-opencode` in `arch-desktop-setup`. The external skill is installed at `~/.agents/skills/grafana-ops/SKILL.md`; this path and MCP names `grafana` and `dbhub` are the canonical external prerequisites checked by `grafana-core`. `grafana-core` does not contain a local skill package, skill index, MCP configuration file, installer or setup command, and its agents must not configure or install them from this repository. `grafana_validate.py --prerequisites` is a read-only prerequisite check: it verifies `~/.agents/skills/grafana-ops/SKILL.md` exists as a regular non-empty file and runs read-only `opencode mcp list`, requiring lines for `grafana` and `dbhub` showing connected; when either condition fails it exits non-zero with exact remediation pointing to `cfg-opencode` and mutates nothing. Agents run this check before using the external skill or MCP for discovery or prototyping; no fallback setup occurs. Repository `grafana/run/` commands other than `--prerequisites` never depend on MCP session or external skill and operate directly against API and database endpoints.

---

## 02. Content contracts

### 02.01. Identifiers and files

All logical identifiers for domains, targets, sources, collectors, dashboards, roles, views and secret names are lowercase ASCII snake_case matching `^[a-z][a-z0-9_]*$`; they are stable after first publication. A dashboard file name equals its `metadata.name`, a target file name equals its target ID, and source and collector directories equal their IDs. Repository descriptor JSON files (target, source, collector and contract) use lowercase snake_case keys and are closed objects: unknown top-level or nested keys are rejected. Native Grafana v2 Dashboard resources are not repository descriptor envelopes; they use Grafana's own schema keys such as `apiVersion`, `kind`, `metadata`, `spec`, `maxDataPoints`, `datasource`, `query`, `layout` and other camelCase native keys, which are accepted verbatim as pass-through. Content files are UTF-8 JSON without comments; Markdown files are UTF-8.

### 02.02. Dashboards

- Path: `grafana/dashboards/<domain>/<dashboard_id>.json`. The file is a native Grafana Dashboard resource with required values `apiVersion` equal to `dashboard.grafana.app/v2`, `kind` equal to `Dashboard`, object `metadata` with non-empty string `metadata.name` equal to the dashboard ID, object `metadata.annotations` that does not contain `grafana.app/folder` in the repository file, object `spec` with non-empty string `title`, object `elements` which may be empty and object `layout`. Classic top-level `panels`, `templating` or `gridPos` forms and any other API version are rejected.
- Dashboard titles and element titles are names shown in Grafana UI and used to generate URL slugs: `spec.title` and every present `spec.elements.<element_key>.spec.title` must contain ASCII characters only (Latin letters, digits and punctuation). Cyrillic and other non-ASCII characters are rejected by validation.
- Before authoring or translating a dashboard, the agent asks the user which language the dashboard content uses and follows the answer; when the user does not specify a language, use English. The chosen language applies to human-readable descriptions and labels, while logical identifiers, file names and dashboard and element titles remain ASCII.
- `spec.elements` is a flat map of elements keyed by element name; `spec.layout` references elements by name through layout items and does not nest additional elements inside rows or tabs. Supported panel query subset: every query object at `spec.elements.<element_key>.spec.data.spec.queries[*].spec.query` has `kind`, `group`, `version`, `datasource` and `spec` keys, where `datasource` is an object `{ "name": "<logical_source_id>" }` with no other keys and `spec.rawSql` is the panel PostgreSQL query string. These are the only accepted datasource reference shape and SQL location in repository dashboard resources; an element whose query does not match this shape fails validation. Datasource references elsewhere in elements or variables are rejected unless they are this exact query object field.
- Datasource-backed query variables are forbidden in this standard: any object in `spec.variables` carrying a `datasource` reference or a query object fails validation. Only static variables without datasource query execution are allowed. Native Grafana v2 fields other than query/datasource binding objects, including static variables, `timeSettings`, tags, links, annotations and layout kinds such as `GridLayout`, `RowsLayout` and `TabsLayout`, are preserved and accepted as pass-through subject to schema type validation. `metadata.name` is stable.
- Folder placement is target-specific: the repository dashboard file contains no `grafana.app/folder` annotation. Deployment resolution sets `metadata.annotations["grafana.app/folder"]` to target profile folder UID in memory and uses resolved resource for apply, drift comparison and state digest; repository file is never mutated.
- Each panel query `datasource.name` is a logical source identifier. Validation extracts every query together with its owning logical source and passes that source's contract view set into SQL validation; `check_panel_sql` is called with known views of that source. Resolver replaces `datasource.name` with target `datasources[source_id]` only when source is declared and bound; unbound or undeclared source fails before resolution.
- Validation rejects malformed JSON, v2 schema violations of required types, classic JSON or wrong `apiVersion`, missing or duplicate `metadata.name`, dashboard names outside lowercase ASCII snake_case, repository-provided folder annotation, non-ASCII dashboard or element titles, unsupported query object shape, datasource-backed variables, reference to undeclared or unbound logical source, literal token, password or credential-shaped literal, any query violating 03.08 for its declared source, and any freshness reference to undeclared collector.
- MCP may inspect dashboards and execute read-only queries for discovery; it does not create, update or delete dashboards even on a scratch target. Prototypes are written as repository files and deployed only through repository commands to a scratch or preview target. Exporting a live dashboard into repository is an import step; after file committed, repository copy is authoritative.

### 02.03. Target profiles

`grafana/targets/<target_id>.json` defines one Grafana deployment target. Fields are required unless marked optional; unknown keys are rejected:

| Field | Type and rules |
| --- | --- |
| `id` | String identifier matching the file name |
| `url` | String HTTP or HTTPS base URL without a trailing slash |
| `folder` | Object with required string `uid` and non-empty string `title`; target folder identified by UID and created only by explicit confirmation |
| `hosted_dashboards` | Array of unique dashboard ID strings; may be empty; order is declarative |
| `datasources` | Object mapping logical source IDs to non-empty string Grafana datasource UID; every key must be a declared source; every source referenced by a hosted dashboard must have a binding; extra bindings to declared sources are allowed |
| `datasource_endpoints` | Optional object mapping logical source IDs to objects with required non-empty string `host` and integer `port` in 1..65535; every key must be a declared source with a binding in `datasources`. When entry for a source is present, `grafana_datasource.py` uses this address in the Grafana datasource payload of this target instead of the source endpoint host and port; the source endpoint stays the operator and collector address |
| `credential_ref` | Local secret name holding the Grafana service account token; validated against local secret name rules before mutation |

Secrets are never values in the profile. A missing binding for a source referenced by a hosted dashboard, an unknown or undeclared datasource mapping key, a profile that lists an unknown dashboard or a folder UID whose live folder is absent is recorded by `plan` as an explicit issue; only the missing-folder issue may be overridden by explicit `grafana_apply.py --create-folder` confirmation. Other preflight issues always stop planning and apply before any target mutation. Removing a dashboard from `hosted_dashboards` does not delete it on the target.

### 02.04. Logical sources

`grafana/sources/<source_id>/source.json` defines one logical PostgreSQL source, one database and one owning domain. Required fields; unknown keys are rejected:

| Field | Type and rules |
| --- | --- |
| `id` | String identifier matching the directory name |
| `domain` | String identifier of the owning domain; `knowledge/<domain>.md` is required |
| `owner` | Non-empty string naming the human or team owner of the domain data, not a database role |
| `engine` | String literal `postgresql` |
| `endpoint` | Object with non-empty string `host`, integer `port` in 1..65535, and identifier string `database` |
| `db_roles` | Object with required identifier strings `bootstrap_admin`, `owner`, `reader`; `bootstrap_admin` names pre-existing cluster superuser and may be shared by sources on the same cluster; `owner` and `reader` names are unique across all sources and collectors in the repository |
| `secret_refs` | Object with required secret-name strings `bootstrap_admin`, `owner`, `reader`; each must be provisioned locally before matching operation |

Collector manifests add writer role name (`db_role`) and writer secret name under `secret_refs.writer`; writer role names are unique across all sources and collectors. There are no optional extra collector secret keys in this standard. `source_bootstrap.py` resolves all collectors whose `source` equals this source to create their writer roles. Secret values are never stored in `source.json`. One database belongs to exactly one logical source; validation rejects two source descriptors with the same endpoint tuple `(host, port, database)`. Cross-database joins are not allowed in dashboard queries; a combined picture across domains requires an aggregate relation owned by one domain or separate panels on separate datasources.

### 02.05. Collectors

`grafana/collectors/<collector_id>/collector.json` defines one collector. Required fields; unknown keys are rejected:

| Field | Type and rules |
| --- | --- |
| `id` | String identifier matching the directory name |
| `source` | Logical source ID whose database receives the data |
| `run_host` | Non-empty SSH host alias or `local` for the operator host |
| `service_mode` | String enum `user` or `system`; `system` is the explicit privileged mode |
| `schedule` | Non-empty string validated as a systemd `OnCalendar=` expression through `systemd-analyze calendar` |
| `persistent` | Boolean mapped to timer persistence setting |
| `max_age_seconds` | Integer greater than or equal to 1 |
| `db_role` | Writer PostgreSQL role name for the collector schema; unique across all sources and collectors |
| `secret_refs` | Closed object with only required `writer` secret name; no extra keys |

The directory contains `collector.json`, fixed `collect.py` entry point, `migrations/` and `README.md`. A collector may also carry sibling `*.py` modules imported package-free from the collector directory and an optional policy and data file `security_policy.json`. `collect.py` follows runtime context contract in 05.03. README documents raw tables, load behavior, idempotency keys, retention and manual replay steps. The collector does not own dashboard-facing contracts or `dashboard` schema objects. A collector ID whose retirement row exists in `meta.collector_retirement` cannot be reused.

### 02.06. Contracts and knowledge

Each dashboard-facing view has `grafana/sources/<source_id>/contracts/<view_name>.json`. Required fields; unknown keys are rejected:

| Field | Type and rules |
| --- | --- |
| `view` | String matching file name; base view names match `^[a-z][a-z0-9_]*$` and do not end with reserved `_v[0-9]+`; versioned views match `^[a-z][a-z0-9_]*_v(?:[2-9]|[1-9][0-9]+)$` |
| `purpose` | Non-empty string |
| `grain` | Non-empty string describing one row |
| `key_mode` | String enum `primary_key` or `event_stream` |
| `key` | Array of unique column-name strings; non-empty when `key_mode` is `primary_key`, empty when `event_stream` |
| `columns` | Non-empty ordered array of column objects with required string `name`, required `type`, required boolean `nullable`, required non-empty `description`, optional string `unit`, optional non-empty unique string array `enum` |
| `time_columns` | Array of unique column-name strings present in `columns` and having type `timestamptz`; may be empty |
| `freshness_collectors` | Array of unique collector IDs belonging to this source; freshness is required exactly when this array is non-empty, and an empty array means the view has no freshness check |

Column names are unique snake_case strings. Duplicate columns and duplicate enum codes are rejected. Allowed canonical types and their PostgreSQL catalog equivalents are fixed: `timestamptz` (`timestamp with time zone`), `date`, `bigint`, `integer`, `double precision`, `numeric`, `boolean`, `text`, `uuid`. `enum` is allowed only on a `text` column and holds non-empty unique string codes; referenced key and time columns must exist in `columns`. For a PostgreSQL view, `nullable` is a declarative consumer contract stating whether callers must handle NULL values; PostgreSQL views do not expose `NOT NULL` column constraints and live verification does not compare `nullable` against `pg_attribute.attnotnull`. Changing the declared `nullable` value is still a breaking contract change requiring a new versioned view. Domain knowledge lives in `grafana/knowledge/<domain>.md` and explains domain, available views, metric meanings, common filters, freshness and caveats; it links to collector README files instead of duplicating raw table descriptions.

### 02.07. Schemas and validation

`grafana/schemas/` contains machine-readable JSON schemas for v2 dashboard, target, source, collector, contract, user registry, collector security policy and alerting files; `security_policy.schema.json` validates the optional committed `security_policy.json` policy file when present, and `alerting.schema.json` validates each `grafana/alerts/<target_id>.json` in the same pipeline. Dashboard schema validates required v2 fields, rejects classic dashboard fields and wrong API version, and validates native pass-through structure types; descriptor schemas reject unknown keys. A single validation pipeline in `grafana/src/validate.py`, invoked by `grafana_validate.py`, validates the committed collector `security_policy.json` against `security_policy.schema.json` when the file is present and performs schema validation and semantic validation: unique IDs, unique application role names across sources and collectors while allowing shared pre-existing `bootstrap_admin`, unique source endpoint tuples `(host, port, database)`, name collisions, file naming, dashboard names in lowercase ASCII snake_case, ASCII-only dashboard and element titles, target user registries with declared target IDs, unique case-insensitive login and email, valid creation dates and closed non-secret entries, logical reference closure, logical source bindings, credential_ref and local secret-name syntax, contract columns, duplicate columns and enum codes, key/time references, freshness collector references, migration file naming and dependency/drop header syntax, collector `collector_run` migration presence, contract compatibility, `systemd-analyze calendar` schedule validation, and absence of credential-shaped literals in descriptors, dashboard JSON and knowledge Markdown (URI passwords, bearer strings and known token prefixes). Schema files and validation logic are versioned with project; changing a required field requires updating standard and both.

### 02.08. Target users

`grafana/users/<target_id>.json` is the optional non-secret registry of human Grafana accounts created for a target. Required fields; unknown keys are rejected:

| Field | Type and rules |
| --- | --- |
| `target` | String identifier matching the file name and a declared target |
| `users` | Array of user objects; each object is closed and has required `login` (Grafana login, ASCII pattern matching the user schema), `email` (non-empty address with one `@`), `role` (enum `Viewer`, `Editor`, `Admin`) and `created` (`YYYY-MM-DD` date) |

User logins and emails are unique case-insensitively within a registry file. No password, hash, token or other secret field is allowed in the registry, target profile or repository file.

- Repository commands and agents never create, modify, disable, delete or automatically provision Grafana human users, never choose login, email, role or password on the user's behalf, never enable self-registration (`GF_USERS_ALLOW_SIGN_UP` stays at its deployed value unless the user changes it), and never read, print, copy or use the Grafana bootstrap admin password from the container environment.
- Before creating or checking a user account, the agent reads `grafana/users/<target_id>.json` and the live target read-only. If the requested account is not recorded in the registry, the agent asks the user to create the account in Grafana UI; the user chooses login, email, role and password. If a live account is not recorded, the agent asks the user whether it is the account to record and never records it silently.
- After the user confirms creation, the agent verifies the live organization user through `grafana_user.py verify --target <target_id>` and records the matching non-secret `login`, `email`, `role` and `created` date in `grafana/users/<target_id>.json`. A missing, mismatched, disabled or unrecorded account is reported; the agent fixes the repository record only after user confirmation.
- The pre-existing Grafana `admin` login is a bootstrap account outside this registry and is ignored by verification.
- Human user passwords stay with the user and are never requested in chat, passed in argv, read by commands or stored in the repository or local secret store. Any machine secret needed by a command is provisioned only through `grafana_secret.py set <secret_name>` with hidden double-entry input into `~/.config/grafana-core/secrets/<secret_name>` mode 0600 in directory 0700; the agent checks only `status` and never reads the value back. The Grafana bootstrap admin password remains in the deployment environment and is never read or used by agents or repository commands.

---

## 03. Database contract

### 03.01. Database and naming rules

Every domain PostgreSQL database is created with `ENCODING 'UTF8' TEMPLATE template0` and `ALTER DATABASE ... SET timezone TO 'UTC'`; verification requires `pg_database.encoding = 6` and UTC session time zone. Time values use UTC. All contract time columns use `timestamptz`. Identifiers are unquoted lowercase snake_case. SQL in migrations, contracts and dashboard panels qualifies schemas explicitly. `public` contains no objects and grants no privileges to application roles or `PUBLIC`. Stable codes are stored in coded columns; localized labels are computed by dashboards or query layer, not stored in contract views. Each database holds objects of one logical source only. Database-level `PUBLIC` `CONNECT` and `TEMPORARY` privileges are revoked and application roles receive only `CONNECT`; reader and writer roles never receive `TEMP` or schema `CREATE`.

### 03.02. Schemas and service tables

| Schema | Contents | Owner | Allowed writers | Grafana reader access |
| --- | --- | --- | --- | --- |
| `meta` | Runner-owned tables `migration_history`, `contract_state` and `collector_retirement` | DDL owner role | None at runtime; only migration/apply/retire runner updates these tables under owner connection | None |
| `raw_<collector_id>` | Closed collector tables and canonical `collector_run` journal; schema created by runner | DDL owner role | Collector writer role, DML only in its own schema | None |
| `dashboard` | Only PostgreSQL views named by source contracts; schema created by runner | DDL owner role | None at runtime; views maintained by source migrations | `USAGE` on schema and `SELECT` on each contracted view |

Exact service table definitions are fixed by the standard:

```sql
CREATE SCHEMA IF NOT EXISTS meta;
CREATE TABLE IF NOT EXISTS meta.migration_history (
  stream text NOT NULL,
  version integer NOT NULL CHECK (version > 0),
  file_name text NOT NULL,
  checksum text NOT NULL CHECK (checksum ~ '^[0-9a-f]{64}$'),
  drops text[] NOT NULL DEFAULT '{}',
  applied_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (stream, version),
  UNIQUE (stream, file_name)
);
CREATE TABLE IF NOT EXISTS meta.contract_state (
  view_name text PRIMARY KEY,
  contract jsonb NOT NULL,
  checksum text NOT NULL CHECK (checksum ~ '^[0-9a-f]{64}$'),
  recorded_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS meta.collector_retirement (
  collector_id text PRIMARY KEY,
  source_id text NOT NULL,
  retired_at timestamptz NOT NULL DEFAULT now(),
  reason text NOT NULL
);
```

Contract checksum in `meta.contract_state` is SHA-256 over the canonical UTF-8 JSON serialization of the parsed contract object using `json.dumps(..., sort_keys=True, separators=(",", ":"), ensure_ascii=False)`; whitespace and key-order changes in the contract file do not change it. The runner, not a migration file, bootstraps `meta` tables under owner connection before applying any stream. Before applying a stream runner also creates stream content schema if absent under owner connection: `dashboard` for source stream and `raw_<collector_id>` for collector stream, each owned by owner role with all privileges revoked from `PUBLIC` and no `CREATE` for any application role. The same runner grants `USAGE` on `dashboard` to the source reader role and `USAGE` on `raw_<collector_id>` to that collector writer role, revoking those schema privileges from every other application role and from `PUBLIC`. Migration files never run `CREATE SCHEMA`. No migration file may alter, drop or write `meta`. No tables exist in `dashboard`. No dashboard-facing view lives in `raw_<collector_id>`. `public` schema has all privileges revoked from `PUBLIC` and no application-visible objects.

### 03.03. Roles and privileges

- `bootstrap_admin` is a pre-existing cluster-level PostgreSQL superuser role named in `source.json`; it is managed outside this subsystem, never created or altered by `source_bootstrap.py`, and its password is stored only in local secret store. Preflight checks that role exists and has `rolsuper = true` and stops before any change when absent or mismatched. It is not part of non-privileged application role set and is excluded from owner/reader/writer privilege assertions and from global application-role name uniqueness. Multiple sources on one cluster may name the same `bootstrap_admin`.
- One DDL owner role per database has `LOGIN`, is not a superuser, has no `CREATEDB`, `CREATEROLE`, `REPLICATION`, `BYPASSRLS` or role memberships, and owns database schemas, tables and views. Its password is used only by operator commands and never by deployed collectors or Grafana.
- One writer role exists per collector and has same non-privileged attributes and no role memberships. It has `USAGE` on `raw_<collector_id>` and DML rights on collector tables and run journal inside that schema. It has no `CREATE` on schema or database, no DDL, no database `TEMP`, and no access to `meta`, `dashboard`, `public` or another collector schema.
- One reader role exists per source for Grafana with same non-privileged attributes and no role memberships. It has database `CONNECT`, `USAGE` only on `dashboard` and `SELECT` only on contracted views. It has no database `TEMP`, no access to `raw_<collector_id>`, `meta` or `public`, and no DDL. Views are owned by owner role and execute with owner privileges, so view relation scope is separately restricted in 03.04 and verified in 03.07; direct reader grants alone are not sufficient.
- Verification fails when owner is superuser or has elevated attributes or memberships, when any application role can `SET ROLE` or inherit another role, when database `PUBLIC` still holds `CONNECT` or `TEMPORARY`, when another role holds default privileges that would grant future objects to reader or writer, when writer or reader has `TEMP`, when any expected database/schema/table/view object has owner different from owner role, or when any role has broader schema/table privileges than these rules allow.

### 03.04. Bootstrap and two migration streams

This migration layout is the subsystem override of `project_standards.md` (03.02) and `cli_data_standards.md` (04.01): files use `NNNN_<slug>.sql`, stream tracking uses `meta.migration_history`, and there is no root `sql/` or `_index_sql.md`.

`source_bootstrap.py` is reproducible one-time fresh-database operation. It connects with pre-existing superuser `bootstrap_admin` named by source and with owner/reader/writer secrets from local store, after checking source and collector descriptors and secret file permissions. Before any mutation it checks `bootstrap_admin` exists with `rolsuper = true`; inspects `pg_auth_members`, application role attributes, existing database ownership and encoding, direct database/schema/object grants to application roles or `PUBLIC`, and `pg_default_acl` entries for application roles or `PUBLIC`; any mismatch or excess grant/default ACL stops before change. A fresh database is created with `CREATE DATABASE ... OWNER <owner> ENCODING 'UTF8' TEMPLATE template0` and `ALTER DATABASE ... SET timezone TO 'UTC'`; an existing database must already be UTF-8 with UTC time zone and exact allowed grants. It creates missing owner, reader and writer roles first with exact non-privileged attributes, no memberships and passwords from local secrets, and does not create or alter `bootstrap_admin`. It then ensures database exists owned by owner role, revoking all database privileges from `PUBLIC`, granting `CONNECT` only to owner, reader and writer roles, and granting no `TEMPORARY` to reader or writer. It connects as owner through connection factory after database creation, revokes all privileges on schema `public` and creates no content schemas or objects there; runner bootstrap creates `meta`, `dashboard` and `raw_<collector_id>` schemas under owner connection before their streams. It is idempotent for already matching database. `source_plan.py` reports planned bootstrap issues, `source_bootstrap.py --dry-run` previews them, and `source_apply.py` refuses a database that has not passed bootstrap preconditions.

Collector stream `collector:<collector_id>` owns files in `grafana/collectors/<collector_id>/migrations/NNNN_<slug>.sql` and may create or alter only objects inside its existing `raw_<collector_id>` schema, including canonical `collector_run` table, and its role grants. Source stream `source:<source_id>` owns files in `grafana/sources/<source_id>/migrations/NNNN_<slug>.sql` and may create or alter only views inside existing `dashboard` schema and view grants; neither stream may create schemas or alter or write `meta`. Migration static guard enforces an allowed grammar per stream before apply:

- Collector stream allowed forms: plain `CREATE TABLE raw_<collector_id>.<table> (<column definitions>)` without `AS`, `LIKE`, `INHERITS` or `PARTITION OF`; `ALTER TABLE raw_<collector_id>.<table>` limited to `ADD COLUMN`, `DROP COLUMN`, `ALTER COLUMN ... SET/DROP DEFAULT`, `SET/DROP NOT NULL`, `TYPE`, `ADD CONSTRAINT`, `DROP CONSTRAINT` and `RENAME COLUMN`, rejecting `SET SCHEMA`, `RENAME TO`, `OWNER TO`, `SET TABLESPACE`, inheritance and partition commands; `CREATE INDEX` on its own raw table; `COMMENT ON` and `GRANT`/`REVOKE` DML only on own raw objects to declared writer role. It rejects `CREATE SCHEMA`, `CREATE DATABASE`, role DDL, extensions, DML, `DROP`, `TRUNCATE`, `meta` references, `dashboard` targets and every other statement.
- Source stream allowed forms: only `CREATE VIEW`, `CREATE OR REPLACE VIEW`, `COMMENT ON VIEW`, `GRANT`/`REVOKE` `SELECT` on `dashboard` views to declared reader role, plus explicit `DROP VIEW dashboard.<view>` named in the migration `drops` header. `ALTER VIEW` is rejected in full (`OWNER TO`, `SET SCHEMA`, rename, tablespace); `CREATE TABLE` and all raw/table/schema/database/role/extension DDL, DML, `meta` references and every other statement are rejected.
- Source view definitions may reference only relations in `dashboard` and `raw_<collector>` schemas of active collectors belonging to same source; they forbid `meta`, `public`, `pg_catalog`, `information_schema`, other source schemas and system relations. Repository static validation rejects forbidden non-raw schemas and keeps `raw_<id>` references syntactic; apply-time validation for pending source migrations uses current active collectors and rejects any raw reference not active for source; live verification inspects view definitions and `pg_depend` and rejects owner-owned views reading any forbidden or retired relation. Applied immutable migration files are not re-evaluated for active collector membership, so retiring a collector after its views are dropped does not break historical source files.
- Before collector plan, install or update mutates anything, it queries `meta.collector_retirement` through the owner connection and rejects a retired collector id; `source_bootstrap.py` also rejects retired ids before creating roles. After initial bootstrap, adding a new collector manifest requires rerunning `source_bootstrap.py` to create its missing writer role; collector plan/install/update preflight verifies the writer role exists with exact attributes and no memberships, and fails before migration or remote copy with exact remediation to rerun `source_bootstrap.py` when missing or mismatched.
- Each stream has its own command: `collector_install.py` and `collector_update.py` apply pending collector migrations for that collector under owner connection; `source_apply.py` applies pending source migrations only. `source_apply.py` refuses to apply source files when any dependency declared by pending source migration is unmet; it never applies collector stream files.
- `collector_retire.py` is explicit data retirement: after confirmation and repository checks, it connects as owner and in one transaction under database-wide `APPLY_LOCK_KEY` queries catalog dependencies for any object outside `raw_<collector_id>` depending on that schema or its objects and refuses before mutation if one exists, runs `DROP SCHEMA raw_<collector_id> RESTRICT`, deletes `meta.migration_history` rows for `collector:<collector_id>`, inserts `meta.collector_retirement` row, and commits all three atomically; never uses `CASCADE` and never drops a view or object outside the retired raw schema; rollback on failure leaves schema, ledger and retirement row unchanged, and source definitions remain intact. Preconditions: collector definition still present, no contract `freshness_collectors` references it, no active contract view references its schema, no pending source migration requires it, id not already retired, and installed runtime absence verified over `HostTransport` read-only (local or SSH check that target mode version directories and unit/timer files are absent and service/timer are inactive or not found; system-mode read-only check uses same guarded root protocol and override row). After retirement, repository definition removal is separate repository change; verification treats retirement row as requiring absent collector definition, absent schema and absent stream ledger rows, and rejects reuse of retired id.

The shared `meta.migration_history` stores one row per stream and version with stream name, numeric version, file name, SHA-256 checksum, declared drop names and application timestamp. Rules:

- Stream names are exactly `collector:<collector_id>` or `source:<source_id>`. Versions are ascending four-digit numeric prefixes; applied files are immutable and checksum mismatch fails before any change.
- Source migration files declare minimum versions of collector streams they depend on in header comment lines matching `^-- requires: ([a-z][a-z0-9_]*) >= ([0-9]{4})$`, read as collector id and minimum collector stream version. Dependency evaluation applies only to pending source migrations: a pending source migration whose dependency stream is missing or below minimum fails before any DDL; applied source migration rows are verified by checksum and file identity and are not re-evaluated after later collector retirement.
- Source migration files that intentionally drop old contracted view declare each view in header line matching `^-- drops: ([a-z][a-z0-9_]*)$`; parsed names are stored in `meta.migration_history.drops` when applied. Migrations with undeclared live drops are rejected by verification drift checks.
- Each migration runs in its own transaction under owner role. Before re-reading ledger and applying pending file, runner acquires one database-wide session advisory lock with fixed application key shared by both streams, holds it through plan recheck and all pending files, and releases it in finally block; an interrupted session releases lock automatically. Second concurrent apply waits or fails cleanly without applying behind first.
- Runner never drops or rewrites applied migration; new file required for every change. Runner, not migration files, bootstraps `meta` tables and `dashboard`/`raw_` schemas and records accepted contract state.
- `source_plan.py` and `collector_plan.py` show pending files, dependency failures and checksum failures without mutation. `source_apply.py` and collector install/update are mutating commands with `--dry-run` and explicit confirmation semantics from `project_standards.md`; DDL owner secret used for connections in these operations and collector writer or Grafana reader credentials never run migrations.
- `collector_install.py` and `collector_update.py` require source database bootstrapped and apply pending collector stream migrations before remote collector installation; after migrations they proceed with remote delivery and probe. `source_apply.py` is run separately before `source_verify.py`; live acceptance orders collector migrations before dependent source migrations.

### 03.05. View contracts and compatibility

A dashboard-facing view is valid only when its contract file exists, its live column list matches contract in order, name and canonical SQL type, and its view definition references only allowed relations. Contract rules:

- Only one additive change is compatible on same view name: appending one or more nullable columns at end of existing ordered list and adding matching column definitions to contract. Changes to existing column names, order, type, `nullable` declaration, unit, enum or description; changes to `purpose`, `grain`, `key_mode`, `key`, `time_columns`, `freshness_collectors` or `view`; and enum additions or removals are breaking changes.
- A breaking change requires a new versioned view name matching `^[a-z][a-z0-9_]*_v(?:[2-9]|[1-9][0-9]+)$` (`_v2`, `_v10`, `_v20` and so on) with its own contract file, while old view and contract remain until every dashboard migrated; base view names ending in reserved `_v[0-9]+` are rejected, including `_v1`.
- Dropping an old view is explicit source migration after contract file and dashboard references removed; never side effect of `source_apply`. `source_apply` runner removes `meta.contract_state` row only when contract file is absent, view is absent from live catalog, and an applied row in `meta.migration_history` for source stream has `applied_at` later than contract state `recorded_at` and lists that view in `drops`. Manual live drop without recorded drop migration never cleans state and is reported as drift.
- Before applying source migrations, `source_apply.py` compares every current contract against `meta.contract_state` and rejects non-additive change to existing view name before DDL. After applying source migrations, it records accepted current contracts in `meta.contract_state`; new versioned view or new view has no previous row and is recorded after migrations. `source_verify.py` fails when stored state diverges from current contract files.
- Query text in dashboard panel follows complete static and live SQL contract in 03.08 and is extracted from v2 `spec.elements` query objects.
- Coded columns list closed value set in `enum`; changing that set in any direction follows versioned view rule.

### 03.06. Freshness journal

Each collector schema `raw_<collector_id>` contains canonical table created by collector migration stream:

```sql
CREATE TABLE raw_<collector_id>.collector_run (
  run_id uuid PRIMARY KEY,
  collector_id text NOT NULL,
  started_at timestamptz NOT NULL,
  finished_at timestamptz,
  status text NOT NULL CHECK (status IN ('running', 'success', 'failed')),
  error text,
  CHECK (collector_id = '<collector_id>'),
  CHECK ((status = 'running' AND finished_at IS NULL) OR
         (status <> 'running' AND finished_at IS NOT NULL))
);
```

Owner role owns table and grants DML to writer role. Runtime records a run in three durable transactions: first insert row with status `running` and commit; then run collector data work in its own transaction; on success commit data transaction, then update same row to `status = 'success'` with `finished_at` and commit; on failure roll back data transaction, then update row to `status = 'failed'` with `finished_at` and sanitized error without secret values and commit, then fail non-zero. Process killed before final update leaves `running` row.

Freshness is defined by latest overall row for collector, ordered by `(started_at DESC, run_id DESC)`. Latest overall row must have `status = 'success'`, non-null `finished_at` within `max_age_seconds`, and no later failed or running row exists by that ordering. If failed or running row follows fresh success, freshness fails; if latest row is success but older than limit, freshness fails. Missing rows also fail. `source_verify.py` reports violating row status and timestamp. `source_plan.py` and `collector_plan.py` open a read-only owner connection, evaluate latest-overall-row freshness for every collector they report (contracts references for source plan and target collector for collector plan), print one `Freshness` line per collector with collector id, status, finished timestamp, max age and verdict, and exit non-zero when any verdict is stale, failed, running or missing; they mutate nothing.

### 03.07. Live verification

`source_verify.py` connects with owner role for catalog checks, reader role for read access probes, and every collector writer role for write/DDL denial probes. It receives owner, reader and writer connections from local secret store; never uses one role connection to infer another role effective privileges. It verifies:

- Bootstrap preconditions: `bootstrap_admin` exists as superuser when needed by bootstrap checks, expected database owner is owner role, database `pg_database.encoding = 6` and session time zone is `UTC`, application role attributes and no role memberships, database `PUBLIC` lacks `CONNECT` and `TEMPORARY`, reader and writer lack database `TEMP`, no excess direct grants or forbidden default ACL entries exist for application roles or `PUBLIC`, and schema `public` has no objects and grants no application privileges.
- Ownership: every expected `meta`, `dashboard` and `raw_<collector_id>` schema, every contracted view in `dashboard`, every collector table including `collector_run`, and every other expected object is owned by owner role; no view owned by reader, writer or superuser, and unexpected ownership or definer-related privilege path fails verification.
- Both migration streams match repository files and checksums; pending source dependency declarations are satisfied while applied migrations are checksum-verified without re-evaluating historical collector dependencies after retirement; every unauthorised live drop is reported as drift; collector retirement rows match absent definitions/schemas/ledger rows and no retired id is reused; and `meta.contract_state` matches current contracts with canonical checksum.
- Database has expected schemas; `dashboard` contains only views; every view has matching contract and exact ordered column names and canonical types; declared `nullable` is contract metadata and not compared against `pg_attribute.attnotnull`; view definitions and `pg_depend` show only allowed relations from 03.04, forbidding `meta`, `public`, catalogs and other source schemas.
- `raw_<collector_id>` schemas contain only expected objects and canonical `collector_run` table with expected columns; `public` has no application objects.
- Effective privileges and real probes: reader has `USAGE` only on `dashboard` (granted by runner) and `SELECT` on contracted views; writer has `USAGE` only on its own `raw_<collector_id>` (granted by runner) and DML on its objects; no application role has schema `CREATE` or `PUBLIC` privileges; reader SELECT probe of `dashboard` contracted views succeeds; reader probe of `raw_*` and `meta` fails; writer DML probe on own raw schema succeeds and is rolled back; writer DDL probe, writer read of `dashboard` and another collector schema, and `SET ROLE` or inherited privilege attempts fail; view definition dependency checks independently prove owner-owned views do not read forbidden schemas.
- Freshness of every collector referenced by contract satisfies 03.06 with latest-overall-row precedence.
- Sample contract queries generated as `SELECT <explicit ordered column list> FROM dashboard.<view> LIMIT 1` execute as reader and return contracted column set and types.

A verification failure exits non-zero and never mutates database.

### 03.08. Panel query rules

Static validation in `grafana/src/query_rules.py` enforces full SQL contract on every panel query extracted from v2 `spec.elements` query objects after treating Grafana macros as opaque value placeholders:

- Exactly one statement is allowed, optionally with one trailing semicolon; multiple statements separated by semicolons rejected. Statement is read-only `SELECT` or `WITH ... SELECT`; `INSERT`, `UPDATE`, `DELETE`, `MERGE`, `TRUNCATE`, `CREATE`, `ALTER`, `DROP`, `GRANT`, `REVOKE`, `COPY`, `CALL`, `DO`, `SET`, `VACUUM`, `ANALYZE`, `SELECT INTO`, `FOR UPDATE`, `FOR SHARE`, `LOCK` and data-modifying CTEs rejected.
- Every relation reference in `FROM` and `JOIN`, including nested subqueries and CTE bodies, is either unqualified reference to a CTE visible in current query scope or an unquoted lowercase snake_case schema-qualified `dashboard.<view>` relation matching declared contract for source. Schema-qualified CTE references, out-of-scope CTE references, unqualified non-CTE relation names, quoted identifiers, other schemas, `raw_*`, `meta`, `public`, table functions and `generate_series` rejected.
- CTE names are unquoted lowercase snake_case, must not start with `raw_`, must not equal `dashboard`, `meta` or `public`, and must not equal any contracted view name or table name visible in current query scope. A CTE reference is allowed only in query where that CTE name is defined; nested scopes do not leak CTE names except through parent query scope defined by SQL rules.
- Schemas, relations, columns and aliases are unquoted lowercase snake_case identifiers. Quoted identifiers rejected even when text matches contract. Unquoted identifiers case-fold as PostgreSQL folds them; uppercase unquoted identifiers normalized to lowercase before matching and rejected only when folded name does not match contract name.
- In `SELECT` projection, `*` and `alias.*` rejected. Aggregate argument stars such as `count(*)` allowed. Existing comments, dollar-quoted strings and single-quoted string literals ignored by token scanner and cannot disguise disallowed relations, keywords or projection stars.
- Grafana macros such as `$__timeFilter`, `$__timeGroup`, `$__timeGroupAlias` and `$__interval` allowed in value and expression positions only, never as relation name or schema. Template variables `$name` and `${name}` allowed only in value positions. Quoted identifiers, comments, string concatenation or template text cannot inject relation reference outside allowed relations.
- After template variables are resolved to concrete defaults for live preflight, the fully interpolated query is passed through the same `check_panel_sql` static check again before API execution; a variable default that injects a forbidden relation, another statement, comment escape or disallowed keyword fails preflight.

Before apply and during verify, command executes each panel query through target Grafana v2 datasource API against resolved reader datasource. Query preflight fixes time range to last 60 minutes ending at current request time (`now-60m` to `now`) and uses `intervalMs = 60000` and `maxDataPoints = 100`. Template variables resolved to default or current values declared in dashboard v2 model; variable without resolvable value is preflight failure, not silent pass. Reader role lacks access to `raw_*` and `meta`, so query that bypasses static checks still cannot read them through live execution. MCP may explore queries interactively but is not deployment gate.

---

## 04. Deployment and commands

### 04.01. Command set

All commands live under `grafana/run/` with exact names in 01.01 and follow subsystem config/output contract in 01.05, `--dry-run` where mutating, explicit confirmation and non-zero failure exits. Read-only commands print findings and leave repository, Grafana and databases untouched.

| Command | Action | Mutation |
| --- | --- | --- |
| `grafana_validate.py` | Run single validation pipeline for schemas, v2 dashboard format, IDs, roles, references, secrets absence, query rules, migration headers, collector run journal migration and contract consistency; `--prerequisites` runs read-only external skill and MCP readiness check and mutates nothing | None |
| `grafana_plan.py` | Compare resolved hosted v2 dashboards with selected targets, verify folder/datasource bindings, v2 API support and query execution, report drift against last-applied state and planned changes | None |
| `grafana_apply.py` | Apply selected target plan idempotently through v2 API; refuses drift without explicit force; creates missing folder only with explicit `--create-folder` confirmation | Grafana dashboards, optional folder |
| `grafana_alert.py` | Report SMTP settings without the password and synchronize contact points, notification policy, rule groups and rules with a target by UID; dry-run compares before `--yes` applies | Grafana alerting provisioning resources |
| `grafana_import.py` | Read one live v2 dashboard and save its normalized repository copy after confirmation; dry-run reads and validates without writing repository or state | Repository dashboard file, optional last-applied state |
| `grafana_verify.py` | Verify live v2 resource UIDs, folders, payloads, datasource health, panel query execution and contract execution | None |
| `grafana_user.py` | Verify declared human users in `grafana/users/<target_id>.json` against live organization users read-only; ignore pre-existing `admin`; report missing, mismatched, disabled and unrecorded accounts | None |
| `grafana_remove.py` | Delete one explicitly named repository-managed v2 dashboard from target after confirmation | Grafana dashboard resource |
| `grafana_secret.py` | Set, show status of or clear local user secret files with hidden input; supports `--dry-run`; system target secrets are provisioned only through collector commands | Local user secret store |
| `grafana_datasource.py` | Plan or explicitly create/update target datasource for one logical source using reader secret | Grafana datasource |
| `source_bootstrap.py` | Plan or explicitly bootstrap database, roles, database privileges and locked `public` schema for one source and its collectors | PostgreSQL cluster and database |
| `source_plan.py` | Show bootstrap issues, migration streams, pending dependency state, contract compatibility, checksum failures and read-only freshness verdicts for contract collectors; exits non-zero on freshness failure | None |
| `source_apply.py` | Apply pending source migrations and grants under owner role, compare and record accepted contract state; never applies collector stream | Database source stream, `meta.contract_state` |
| `source_verify.py` | Run live database bootstrap, ownership, view scope, contract, privilege, freshness and sample query verification with owner, reader and writer connections | None |
| `collector_plan.py` | Show pending collector migrations, remote install changes and read-only freshness verdict for the collector; exits non-zero on freshness failure | None |
| `collector_install.py` | Apply collector migrations, copy versioned collector bundle over SSH, install timer/unit and secret, run probe and switch to active | Database and remote host |
| `collector_update.py` | Apply collector migrations, validate desired secret; install new version only when content version is new, otherwise reuse matching existing version; rotate secret with backup, probe, switch unit atomically with secret/unit rollback | Database and remote host |
| `collector_remove.py` | Remove one installed collector unit and versions explicitly; leave database data and report leftover secrets; supports repeatable `--remove-secret <key>` validated against declared `secret_refs` | Remote host, optional named secret |
| `collector_retire.py` | Retire one collector data schema explicitly: require no contract/freshness references and removed runtime, drop `raw_<id>` schema, delete collector stream ledger rows, record `meta.collector_retirement`; never removes repository files | Database schema and meta retirement record |
| `collector_run.py` | Run one installed collector once through shared runtime, locally or on host; supports `--dry-run` and `--yes`; systemd unit uses `--installed-config <path> --yes` | Database data and run journal |
| `collector_verify.py` | Check installed version, timer state, user lingering where applicable, secret permissions, probe status and freshness without mutation | None |

Mutating commands `grafana_secret.py`, `source_bootstrap.py`, `source_apply.py`, collector install/update/remove/retire, `collector_run.py`, `grafana_datasource.py`, `grafana_apply.py` and `grafana_remove.py` support `--dry-run` validating inputs and printing planned actions without mutation. Interactive invocations require explicit confirmation; non-interactive invocations without `--yes` where confirmation required exit 2 without mutation. `collector_run.py --yes` is explicit non-interactive confirmation used by installed unit timer; `--dry-run` validates config, secret permissions, database connection and journal availability without calling `collect` or writing rows.

### 04.02. Plan, apply, verify, removal

`validate` and `plan` are read-only. `plan` prints per-target resolution of logical sources and v2 resources, missing bindings, folder status, datasource status, v2 API support, validation errors, query failures, drift details and exact changes apply would make. `plan` records missing-folder issue; `apply` refuses missing folder unless explicit `--create-folder` is confirmed, while all other preflight issues block apply regardless. `apply` requires selected target and applies only hosted dashboards; repeated apply of unchanged repository is no-op. Dashboard profile change never deletes live dashboards. `grafana_remove.py` names one dashboard and target explicitly, prints what it deletes and requires confirmation; it deletes only a repository-managed dashboard still defined in repository, so decommissioned dashboard removed from all targets while its file still exists and only then are its file and profile entry deleted. It refuses unknown/unmanaged UIDs. On successful explicit removal it atomically deletes that target and dashboard entry from `applied.json`; failed removal leaves state untouched. Data source changes performed only by separate `grafana_datasource.py`; folder creation only by explicit apply flag.

### 04.03. Last-applied state, drift and rollback

`grafana/var/system/state/applied.json` is operator-local, uncommitted state file shared by dashboard commands. It maps each target ID to each hosted dashboard ID and stores normalized digest of last applied resolved v2 Dashboard resource (including injected folder annotation and resolved datasource UIDs) and its applied folder UID, plus apply timestamp. Normalization strips server-managed volatile fields such as resource version, generation, timestamps and internal IDs the same way for live and expected models. State file written atomically after each successful dashboard create or update; failed operation leaves previous state untouched.

For each hosted dashboard, `plan` resolves repository v2 resource and target bindings in memory, fetches live v2 resource and normalized folder UID, and compares them with expected resolved model and stored last-applied entry. If live equals expected, item is unchanged; when applied state entry is missing in that equal case, plan reports state initialization and apply records the state entry without writing the target and without force, so a later repository update is treated as update. The state decision table is fixed: live absent and state absent is `new` and apply creates it without force; live absent with a stored state entry is drift and requires explicit `--force`; live present, state absent and live equal to expected is `state_initialization` and apply records the state entry without writing the target or requiring force; live present, state absent and live different from expected is drift and requires force; live present, state present, live equal to expected, and expected differing from last-applied is a legitimate repository or binding update and applies without force; live present, state present, and live digest differing from last-applied digest is drift requiring force. When force overwrites drift or removes a manually deleted stale state entry, state updates to the newly applied model or removes the stale entry as appropriate. Binding or folder annotation change is repository update because stored digest is over resolved resource, and never leaks into another target entry. Rollback uses repository history: revert definition or binding, then run plan and apply; no hidden server-side backup required.

### 04.04. Data source operation

`grafana_datasource.py` uses target profile, source endpoint (or the target `datasource_endpoints` entry for that source) and local reader secret to create or update target datasource with exact UID mapped by profile. It is separate explicit operation; dashboard plan and apply only verify mapped datasource exists and responds. Command reports planned datasource changes, requires confirmation and never writes secret values into repository files or logs. Folder handling separate: `grafana_plan.py` reports missing profile folders and `grafana_apply.py --create-folder` creates declared folder UID and title only with explicit confirmation.

### 04.05. MCP and command roles

MCP servers (`mcp-grafana` and DBHub) are interactive tools for current connected target and database: discovering existing dashboards, inspecting schemas, testing queries and prototyping. They are owned and configured by `cfg-opencode` under 01.06; `grafana-core` only checks readiness read-only. Repository commands own all persisted mutations, validation, deployment and verification and use direct Grafana resource API and PostgreSQL connections with target-selected local secrets. Command never depends on MCP server configuration of current session.

---

## 05. Collector delivery and secrets

### 05.01. Remote installation

`collector_install.py`, `collector_update.py` and `collector_remove.py` run on operator host from repository checkout. For remote `run_host`, command uses SSH transport abstraction; for `local`, same operations run on operator host. Installation order fixed: preflight local source/collector definitions, local secret permissions and target host requirements (Python 3 and importable `psycopg`); for user mode check target user lingering is enabled; require bootstrapped source database; apply pending collector migrations under owner connection and record them in `meta`; copy versioned installed bundle to target staging; verify bundle content digest; atomically rename staging to version directory; provision or validate secret; run probe through installed runtime; write unit and timer; reload systemd; enable timer; report success. Probe failure before unit enable removes new version and leaves no active unit. Remote host needs only installed bundle and its secret, not git checkout. Missing Python/`psycopg` or disabled user lingering preflight fails before copy or database change with exact remediation; system-mode privilege preconditions and override row checked under 05.02. SSH authentication and privilege escalation use `network_ops` and askpass policies; no degraded install allowed.

### 05.02. Host paths, installed bundle and systemd units

All host paths canonical and fixed by `grafana_standards.md`:

| Mode | Install directory | Unit and timer | Secret directory |
| --- | --- | --- | --- |
| User (`service_mode: user`) | `~/.local/share/grafana-core/collectors/<collector_id>/<version>/` | `~/.config/systemd/user/grafana-collector-<collector_id>.service` and `.timer` | `~/.config/grafana-core/secrets/` mode 0700, files 0600 |
| System (`service_mode: system`) | `/opt/grafana-core/collectors/<collector_id>/<version>/` root-owned | `/etc/systemd/system/grafana-collector-<collector_id>.service` and `.timer` | `/etc/grafana-core/secrets/` mode 0700 root, files 0600 |

Every installed `<version>/` directory has exact bundle layout: `grafana/src/` containing flat runtime modules required by `collector_run.py`; `grafana/run/collector_run.py`; `grafana/config/config.ini`; `grafana/config/translations.json`; `grafana/config/installed.json` with non-secret target metadata (`collector_id`, `source_id`, `install_mode`, `secret_path`, `unit_name`); `grafana/schemas/*.json`; `grafana/sources/<source_id>/source.json`; `grafana/collectors/<collector_id>/collector.json`, `collect.py`, every collector sibling `*.py` module and `security_policy.json` when present; and `VERSION` containing derived version string. No secrets, migrations, runtime `var/` or unrelated repository content copied into bundle. `<version>` derived from repository commit and collector content checksum, not hand-entered in manifest. After activation version directory is read-only from runtime perspective; installed collector runtime logs to stderr/journald and does not create or modify files inside version directory, so bundle digest stays unchanged after runs. Copy staging uses canonical `<install_dir>/<collector_id>/.staging/<version>.<random>/` directory owned by target service user or root in system mode, mode 0700, with files mode 0600/0700; before starting a new copy the command verifies ownership and mode of `.staging` and removes any leftover entries for that collector, and on failure removes its staging directory. Secret temporary and backup files use canonical sibling names `.<secret_name>.tmp.<random>` and `.<secret_name>.previous.<random>` in destination 0700 secret directory, mode 0600, correct owner, and are removed on success or rollback.

Unit working directory is `<bundle_root>/grafana`, and `ExecStart` uses absolute target Python path and absolute paths: `<absolute_python> <bundle_root>/grafana/run/collector_run.py --installed-config <bundle_root>/grafana/config/installed.json --yes`, where `<bundle_root>` is absolute version directory `<install_dir>/<collector_id>/<version>`; it contains no secret values or secret environment variables and never forms a duplicated `<version>/<version>` path. User units run as installing user with journal logging `StandardOutput=journal`, `StandardError=journal`; user-mode preflight requires `loginctl show-user <user> -p Linger` returns yes so timers run without an active login session, fails with remediation to enable lingering or choose system mode, and `collector_verify.py` rechecks lingering. System units explicitly set `User=root`, `Group=root`, `StandardOutput=journal`, `StandardError=journal`. Timer uses `OnCalendar=` and persistence from `schedule` and `persistent`.

System mode installed only through explicit privileged route and requires a targeted override row in `doc/specs/overrides.md` per `project_standards.md` 05.04 before any self-elevation; baseline row for `grafana-core` system-mode collector operations is created with user approval, and any target whose privilege class or askpass mechanism differs adds a per-target override row. Preflight verifies required override row exists and matches; target preflight over non-root SSH checks target askpass helper configured by `project_standards.md` 05.04 (`~/.local/bin/sudo-askpass.sh` or target-documented equivalent) is a regular executable file mode 0700 owner-only, password file mode 0600 non-empty where file helper used, and narrow `sudo -n -l` probe; missing/rejected askpass or missing override stops before any mutation with exact remediation and no retry. All root operations for `/opt/grafana-core/...`, `/etc/grafana-core/secrets/...` and `/etc/systemd/system/...` run in one guarded batched root program invoked through exact preflight prompt form `SUDO_ASKPASS=<helper> sudo -k -A -p "Password: " <python> -c <fixed non-secret helper>` over SSH; stdin carries a framed binary protocol with a 4-byte big-endian JSON operation-header length, the non-secret operation JSON, then for each secret slot a 4-byte big-endian length and opaque secret bytes referenced by index. The helper validates frame bounds and indices, runs all operations in the single privilege attempt, reads secrets only from stdin into destination 0700 atomic temp files, never logs secret bytes and never places them in argv or environment; rejected askpass is not retried and partial failure is cleaned by same root program. Read-only system verification and runtime-absence checks of `/opt`, `/etc/grafana-core` and `/etc/systemd/system` use the same guarded root protocol and override row. Remote host receives only writer role secret; DDL owner credentials never land on target host.

### 05.03. Collector runtime contract

`collect.py` exposes `def collect(ctx) -> None`. `load_collect_entry` inserts the collector directory into `sys.path` before executing `collect.py` and removes it afterwards, so sibling imports resolve package-free in both the repository and the installed bundle. Shared runtime creates `ctx` with `ctx.collector_id`, `ctx.source_id`, `ctx.conn` (a `psycopg` connection authenticated as writer role inside collector data transaction) and `ctx.now` UTC timestamp. There are no extra collector secrets in this standard; runtime receives writer secret only from target-local canonical secret file, passes it to `psycopg` in memory, and no password is placed in argv, environment variables, unit text, config files or logs. Runtime receives database endpoint and writer role from copied `source.json`, writes run journal rows in canonical `collector_run` table, and follows three durable transactions in 03.06. Runtime does not create or alter schema. `collector_run.py` is single one-shot execution command for operator-local collectors and remote probe execution through installed bundle; `--installed-config` loads generated `installed.json`, config, translations and runtime from bundle without repository checkout; in installed mode logs go to stderr/journald and no file written inside bundle. When invoked remotely it invokes installed runtime over `HostTransport`, not second implementation.

### 05.04. Secret storage and transfer

Local operator secrets and user target secrets live under `~/.config/grafana-core/secrets/<secret_name>` in 0700 directory with every secret file 0600; system target secrets live under `/etc/grafana-core/secrets/<secret_name>` with same modes and root ownership. `grafana_secret.py` manages only local user/operator secrets under `~/.config/grafana-core/secrets/`; it implements hidden double-entry input, replacement confirmation, status without printing values, `--dry-run` and atomic secure writes, never accepts a secret value in command-line argument and has no `--system` option. System target secrets under `/etc/grafana-core/secrets/` are provisioned and rotated only by collector commands through the guarded root protocol in 05.02. `source_bootstrap.py` and collector commands validate local secret files before mutation. Human Grafana user passwords are not stored by this subsystem and follow 02.08. The deployment environment Grafana bootstrap admin password is never read, logged, copied or used by agents or repository commands; a machine secret is provisioned only by the user with `grafana_secret.py set <secret_name>` hidden input and verified only with `status`.

Remote secret provisioning never puts value in argv, environment variables, unit text or logs. Operator sends value over SSH standard input to remote Python helper that runs under target privilege route when system mode required; helper creates temporary file in destination 0700 directory with randomized hidden name opened mode 0600, writes bytes from stdin, fsyncs, applies required owner UID/GID and 0600 mode, rejects symlinks and unexpected ownership, atomically renames to final secret path, and unlinks temporary file on any failure. No secret value written to temporary plaintext stream outside destination 0700 directory. Update validates desired writer credentials with source database from operator host before target mutation; then backs up previous secret content in sibling backup file in same destination 0700 directory mode 0600, atomically installs new secret, runs probe with new bundle and new secret while old unit stays active, and restores previous secret atomically on any probe, reload, unit switch or activation failure; success removes backup. Fresh install creates target secret only when absent; if absent creation fails or any later fresh-install step fails before activation, newly created secret file removed; if target secret exists with different value, fresh preflight fails before any mutation.

### 05.05. Update, removal and data retirement

`collector_update.py` first validates desired secrets and applies pending collector migrations; it copies new bundle into staging and checks checksum. If computed version directory is new, it atomically renames staging there; if same version directory already exists with matching bundle digest, it skips bundle replacement; if it exists with different digest, it fails before mutation. If desired writer secret differs, it backs up previous secret and atomically installs new target secret, then runs probe with current target bundle and new secret while old unit remains active; rotating a secret without changing collector content therefore updates the secret and probes the existing version without creating or overwriting a version directory. On probe success it writes new unit file to temporary file in unit directory, atomically renames over current unit file, runs `systemctl daemon-reload`, verifies unit references new version, and switches timer as needed; if probe, reload, unit switch, activation or verification fails it restores previous unit file if changed, reloads systemd, restores previous secret from sibling backup if changed, removes failed new version and backup, and leaves old version selected. Success removes backup. If old and new versions share still-valid same secret no backup needed. Fresh install writes unit files and enables timer only after probe succeeds; failure during unit write or enable removes newly written unit files, new version and newly created secret, leaving no active timer.

`collector_remove.py` stops and disables timer and service if active, removes unit and timer files for named collector, reloads systemd, removes installed version directories for that collector, reports leftover secret names without deleting unrelated secrets, and deletes only secrets named by repeatable `--remove-secret <key>` validated against that collector declared `secret_refs` keys after confirmation; it never drops database schema or data.

`collector_retire.py` is separate explicit data retirement after runtime removal. Preconditions: collector definition exists in repository, no contract `freshness_collectors` references collector, no contract view definition or dashboard references its raw schema, no pending source migration requires collector, collector is not already retired, installed runtime absence is verified read-only over `HostTransport` for target mode paths and service/timer state, and operator confirms irreversible drop. It connects as owner and in one transaction under database-wide `APPLY_LOCK_KEY` queries catalog dependencies for any object outside `raw_<collector_id>` depending on that schema or its objects and refuses before mutation if one exists, runs `DROP SCHEMA raw_<collector_id> RESTRICT`, deletes `meta.migration_history` rows for `collector:<collector_id>`, and inserts `meta.collector_retirement` row with collector id, source id, retirement time and reason; never uses `CASCADE` and never drops objects outside raw schema; rollback on failure leaves schema, ledger and retirement state unchanged; it never removes repository files. Standard workflow is run `collector_remove.py`, run `collector_retire.py`, then remove collector directory and stale references in a separate repository change. Verification treats retirement row as requiring absent collector definition, absent raw schema and absent stream ledger rows, rejects reuse of retired id, and reports drift if schema or collector definition reappears; collector plan/install/update and source_bootstrap reject retired ids before mutation by querying `meta.collector_retirement`.

---

## 06. Boundary with the network resource map

`arch-desktop-setup/data/registries/network-resources.md` remains independent discovery catalog read by `cfg-opencode` to offer MCP connections. `grafana-core` profiles and source definitions are self-contained and never read file from another repository. Catalog and `grafana-core` may both record same service address and port; duplication intentional and limited to endpoint discovery fields. When user adds or changes resource, agent updates catalog and profiles or sources together only as part of task, and no background synchronization required.

---
