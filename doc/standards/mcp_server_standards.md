# MCP Server Standards. Version 5.4.3

<!-- standard-meta
summary: Rules for custom MCP servers: stdio protocol, schemas, errors, adapters, config, secrets, safety, skill, installation, registration and tests.
triggers: MCP server; Model Context Protocol; stdio JSON-RPC; tools list; tool schema; MCP config; MCP secrets; MCP adapter; MCP safety; MCP skill; MCP installer; MCP client registration; MCP tests
always: false
budget_lines: 246
-->

This document defines rules for custom Model Context Protocol (MCP) server development in derived repositories: scope and choice, the stdio protocol contract, tool schemas and errors, architecture, configuration, conditional safety rules, the agent skill, installation and client registration, and tests. It supplements `doc/standards/project_standards.md` and applies on top of it. All core requirements remain in force unless this document explicitly overrides them.

Third-party MCP server configuration belongs to the consuming agent or configuration skill; this document governs servers developed and maintained in a repository. A ready MCP server is connected through configuration, while a custom server follows this document.

---

## Table of Contents

**01. Scope and choice:** 01.01 Scope and applicability - 01.02 Choosing a custom MCP server

**02. Protocol and contract:** 02.01 Protocol and stdio contract - 02.02 Tool schemas and errors

**03. Architecture:** 03.01 Architecture and provider adapters

**04. Data and destinations:** 04.01 Configuration and secrets - 04.02 Machine-local domain data - 04.03 External destinations and aliases

**05. Safety for external actions:** 05.01 External sends and mutations - 05.02 Bulk and irreversible operations - 05.03 Local-file inputs - 05.04 Network providers - 05.05 Application data stores

**06. Agent experience:** 06.01 Agent skill and discoverability

**07. Deployment:** 07.01 Installation and launcher - 07.02 Client registration - 07.03 Connection verification

**08. Testing:** 08.01 Testing and compatibility

**09. Relations and versioning:** 09.01 Related documents - 09.02 Versioning

---

## 01.01. Scope and applicability

*Mandatory.*

This document governs any custom MCP server developed in a derived repository, regardless of transport or consumer topology. Local stdio is the default transport; a remote transport follows `web_standards.md` and `network_ops_standards.md` in addition to this document.

Apply this standard when:

- a custom MCP server is created, reviewed or extended in a repository;
- tools, resources or prompts are exposed through the Model Context Protocol to one or more MCP clients;
- an installer registers an MCP server in a client configuration;
- existing MCP server code is aligned with the standards package.

Connection of a third-party MCP server to an agent is configuration, not server development: it stays with the consuming agent or configuration skill. Connection is configuration; development of a custom server follows this document.

---

## 01.02. Choosing a custom MCP server

*Mandatory.*

A custom MCP server is justified when functionality must be available to more than one MCP client, when the domain has an external contract independent of one agent, or when a ready external server cannot provide the required operations. If the operation is tied to repository code and data and only one agent consumes it, a custom opencode tool (`opencode_tool_standards.md`) is preferable: fewer moving parts, and the repository controls the contract. If the operation is a repeatable method with scripts, a skill (`skill_anthropic_standards.md`) is the default.

A server with no external consumers, no shared domain core and no need for MCP discovery is a duplication sign: choose a tool or a skill instead.

---

## 02.01. Protocol and stdio contract

*Mandatory.*

A stdio MCP server uses newline-delimited JSON-RPC 2.0 over standard input and output:

- input and output are UTF-8; all non-protocol output goes to stderr or the log file, never to stdout;
- Windows console code pages must not corrupt non-ASCII payloads; the process configures its own UTF-8 streams, not the calling batch wrapper;
- the server handles `initialize`, `notifications/initialized`, `ping`, `tools/list` and `tools/call`;
- request ids are echoed unchanged; notifications receive no response;
- blank input lines are ignored;
- the server answers `initialize`, `tools/list` and discovery tools with missing or empty user configuration and without secrets;
- malformed JSON and unknown methods return the standard JSON-RPC error codes.

A test covers the handshake, a malformed frame, an unknown method and an empty configuration.

---

## 02.02. Tool schemas and errors

*Mandatory.*

- Every tool has a JSON Schema input contract with strict rejection of unknown arguments.
- A tool failure returns a structured tool error with an actionable sanitized message; raw tracebacks, internal paths and credentials never reach the client.
- Error messages state what failed and how to fix the input or configuration; they do not expose provider secrets or raw requests.
- Tool names and schemas stay stable when a provider or channel is added.

---

## 03.01. Architecture and provider adapters

*Mandatory.*

- One server per external domain.
- When several providers or channels exist, use a shared core plus provider adapters behind one contract: capabilities, limits, validation and operation. Keep the MCP transport and any CLI as thin shells over the same core.
- Prefer the official SDK or a standard-library protocol implementation covered by conformance tests.
- Adapters own provider-specific fields and never leak them into the core model.
- Tool names and schemas stay stable when a provider is added.

---

## 04.01. Configuration and secrets

*Mandatory.*

- Application settings follow `config/config.ini` (`PROJECT_ROOT`) and machine-local `.env` or secret files of `project_standards.md` (05.01).
- Secrets stay out of logs, tool output, error chains, tests and repository files.
- Paths and data zones follow the deployment variant (`deploy_standards.md`, Variant A or C).
- MCP client configuration contains no secret values. Where an external client requires a value, use the client's `{file:...}` secret reference or another supported indirection; the server's own machine-local secret store remains the primary source.

---

## 04.02. Machine-local domain data

*Mandatory when the server keeps structured domain records.*

Structured domain records are separate schema-validated files under the tool's machine-local directory, per machine and not committed. Validation errors name the file and field. The server starts and answers discovery with these records missing or empty, without secrets.

---

## 04.03. External destinations and aliases

*Conditional - only when the server exposes externally addressed actions.*

Destinations come from an explicit local allow-list or address book. The model passes named aliases; raw free-form destinations are rejected unless free-form addressing is the documented purpose of the operation.

---

## 05.01. External sends and mutations

*Conditional - only when the server exposes external sends or mutations.*

Validate every destination, capability, template, path and limit before the first external call. Any validation error blocks the whole operation before any external side effect occurs.

---

## 05.02. Bulk and irreversible operations

*Conditional - only when the server exposes bulk, destructive or irreversible operations.*

- A read-only preview returns an opaque operation id.
- Execution runs only by that operation id.
- Repeated operation ids are handled idempotently.
- Per-destination results are persisted atomically.
- A retry sends only destinations that failed; previously succeeded destinations are not repeated.

---

## 05.03. Local-file inputs

*Conditional - only when the server accepts local files.*

Accept absolute regular-file paths after symlink resolution. Check an optional allowed-root restriction, size, SHA-256 and provider limits before sending.

---

## 05.04. Network providers

*Conditional - only when the server calls network providers.*

Set timeouts, respect provider rate limits, use capped retries with backoff and avoid unbounded loops. A failed network operation preserves local state and returns a sanitized error.

---

## 05.05. Application data stores

*Conditional - only when the server reads or writes an application data store.*

Prefer the application's supported API. If direct storage writes are unavoidable, detect the application lock, back up before writing, write transactionally and skip duplicates without modifying existing records.

---

## 06.01. Agent skill and discoverability

*Mandatory when the agent needs a workflow or safety method beyond the tool contract.*

Ship a skill following `skill_anthropic_standards.md`. It covers when to use the server, prerequisites, configuration first, preview before bulk actions where applicable, path and secret rules, and error handling. Tool descriptions stay self-contained without the skill. The packaged-skill source location and the install, update and uninstall lifecycle are owned by `skill_anthropic_standards.md`; there is one source of truth.

---

## 07.01. Installation and launcher

*Mandatory.*

Installation, launcher and update follow `deploy_standards.md` Variant A or C. Client configuration receives a stable launcher command or absolute path with arguments; it contains no secret values, and secret indirection follows 04.01.

---

## 07.02. Client registration

*Mandatory.*

- The installer registers only known client formats and preserves existing entries.
- It never corrupts commented or invalid configuration; when automatic editing is unsafe it prints a manual block instead.
- Removal removes only the server's own client record and keeps user configuration, secrets and data unless an explicit purge is requested.

---

## 07.03. Connection verification

*Mandatory.*

A connection check verifies the protocol handshake and `tools/list`, not only the presence of a configuration record.

---

## 08.01. Testing and compatibility

*Mandatory.*

Tests cover:

- protocol handshake, tool schema validation and error mapping;
- provider contract tests with a fake transport;
- secret redaction, including exception chains;
- conditional safety features when present: preview, idempotency, partial retry, attachment mutation;
- startup with missing or empty configuration;
- configuration and domain-record validation;
- file-system and encoding behavior on Linux and Windows CI.

Tests are offline, use temporary directories, pass isolated environment variables explicitly and never touch the real home directory or real credentials.

---

## 09.01. Related documents

| Document | Purpose |
| -------- | ------- |
| `doc/standards/project_standards.md` | Core project rules: configuration, secrets, output, security; this standard applies on top of it |
| `doc/standards/opencode_tool_standards.md` | OpenCode custom tool contract and choice between tool, skill and MCP |
| `doc/standards/deploy_standards.md` | Deployment variants A and C, installer and updater contracts, client integration boundaries |
| `doc/standards/skill_anthropic_standards.md` | Agent skill format, packaged-skill location and lifecycle |
| `doc/standards/skill_data_standards.md` | Skill runtime data rules |
| `doc/standards/code_standards.md` | Code writing canon and platform rules |
| `doc/standards/cli_output_standards.md` | Console output formats for any CLI shell over the same core |
| `doc/standards/_index_standards.md` | Standards package registry and routing map |

---

## 09.02. Versioning

Standards package versioning is unified for all package documents. Versioning policy, registry and routing map live in `doc/standards/_index_standards.md`. Bump the package version only on an explicit user request.
