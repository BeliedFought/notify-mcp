# CLI Output Standards. Version 5.4.3

<!-- standard-meta
summary: Canon for script and CLI output: report, agent, plain and porcelain formats, color, key-value blocks, result classes and language.
triggers: CLI output; script output; report output; agent output; plain output; porcelain output; color control; key-value block; result classes; error output; output language; progress output; batch report
always: false
budget_lines: 558
-->

This document is the canon for console output of scripts, command-line tools, and skills. It defines the named output formats, the structured `report`, the compact `agent` stream, the clean `plain` stream, the machine-readable `--porcelain` mode, color control, and the language default. It supplements `project_standards.md` and `console_ui_standards.md` and applies on top of them. Core requirements remain in force unless this document explicitly overrides them.

Priority: language and typography - `project_standards.md` (04.03); interactive frame - `console_ui_standards.md`; output format - this document.

---

## Table of Contents

**01. Formats:** 01.01 Named formats and defaults - 01.02 Boundaries between formats - 01.03 Message style - 01.04 Agent stream

**02. Structured report (`report`):** 02.01 Layout - 02.02 Key-value block (02.02.01 Compound values) - 02.03 Steps - 02.04 Result and errors (02.04.01 Result detail) - 02.05 Color - 02.06 Examples - 02.07 Batch report (table and sections)

**03. Clean stream (`plain`):** 03.01 Line format - 03.02 Logs and parsing - 03.03 Progress

**04. Machine-readable (`porcelain`):** 04.01 Contract - 04.02 Stability

**05. Language and Localization:** 05.01 English default and Russian opt-in - 05.02 `t()` and translations

**06. Relations and Versioning:** 06.01 Related documents - 06.02 Versioning

---

## 01.01. Named formats and defaults

The package has six named output formats. A script or application selects one format per output channel.

| Name | Human label | Class | Purpose | Default |
|------|-------------|-------|---------|---------|
| `report` | Structured report | human | Snapshot of an object's state: header, key-value pairs, steps, `Result` | Yes, for human-facing output |
| `agent` | Agent stream | machine (agent) | Compact facts for an agent reading stdout: `Label: value`, no timestamp, no markers, no decoration; the exit code is the verdict | Default when the consumer is an agent; option otherwise |
| `plain` | Clean stream | log and parsing | Chronological lines `YYYY-MM-DD HH:MM:SS [marker] message`, no color, no frames | Yes, for logs and parsing |
| `menu` | Interactive menu | human, TTY | Frame with menu on top, body in the middle, `[>]` at the bottom | Option |
| `rich` | Rich console | human, TTY | Styled tables, `Live`, progress, role colors | Option |
| `porcelain` | Machine-readable | machine | `key=value` lines, no header, no alignment, no color | Option, CLI flag `--porcelain` |

Rules:

- `report` is the default for human-facing output and the default `get_logger()` mode.
- `agent` is the format of a script whose stdout an agent reads. The consumer selects it; the script author does not. It is not a `get_logger()` mode (01.04).
- `plain` is the clean mode for logs and streams. It is always the format of the log file, regardless of the console mode.
- `menu` and `rich` are interactive TTY modes. An entry point selects them explicitly.
- `porcelain` is a CLI flag, not a `get_logger()` mode. It is the default contract for automation; a script that already exposes `--json` keeps that explicit flag.
- Outside an interactive context, `menu` and `rich` degrade to `plain`, not to `report`.
- One channel - one format. Do not mix `report` and `porcelain` on the same stdout, and do not mix `agent` and `plain` on the same stream.
- `report` is never written to a log file, a pipe, or an artifact consumed by a program.
- `plain` is never used as the human status report when `report` is available.
- A script may support several formats. The primary consumer decides the default; a direct human run keeps `report`, an agent read uses `agent`, and a program contract stays `--porcelain` or `--json`.

## 01.02. Boundaries between formats

| Output | Consumer | Format |
|--------|----------|--------|
| Status snapshot of an object | Person | `report` |
| Script stdout read by an agent | Agent | `agent` |
| Log file, chronological stream | Person or parser | `plain` |
| Automation, scripts, pipelines | Program | `porcelain` |
| Interactive menu screen | Person in a TTY | `menu` or `rich` |

- The consumer decides the format, not the implementation convenience and not the script author.
- A human report with a final `Result` line is `report`. A stream of timestamped events is `plain`. A short list of facts for an agent is `agent`.
- A file that a program reads is `porcelain`. If a program must read a log, it parses the `plain` prefix, not the human report.
- A script that serves both a person and an agent supports both `report` and `agent`; the skill body calls `agent` (the default when the consumer is the agent), and a direct human run requests `report`.
- Color is allowed only in `report`, `menu`, and `rich`. `agent`, `plain`, and `porcelain` emit plain bytes.

## 01.03. Message style

Rules for the message text of every console line: after the marker in `plain`, after the object header in `report`, in CLI help, prompts, and `echo` output. The line format (timestamp, marker, alignment) is set by the format sections; this section governs only the message text.

**Language.** English by default (05.01); Russian is allowed through the project locale or override. This rule covers `report`, `plain`, `menu`, and `rich`; `agent` output is English strictly, with no `t()` and no override (01.04). One output channel - one language per run: do not mix prose languages inside one message or one run. Identifiers, paths, branch names, tool names, and git terms stay Latin in both languages (`master`, `uv`, `doc/standards/`, `dry-run`); transliteration is forbidden.

**Common rules (both languages).**

- Sentence case: the first word of a message is capitalized; identifiers, paths, and tool names keep their own case.
- No trailing period, no exclamation marks, no emoji.
- No separator lines (`=====`, `-----`, `---`).
- Headers and statuses use the `Label: value` pattern: capitalized label, colon, space, value (`Project: vpn_list`, `Package version: 5.2.0`; `Проект: vpn_list`, `Версия пакета: 5.2.0`).
- Labels inside dash list items stay lowercase (`- suggestion: update (python run/deploy/update.py)`, `- предложение: обновить (python run/deploy/update.py)`).
- Reasons go lowercase after a colon: `Commit skipped: merge in progress` / `Коммит пропущен: merge в процессе`.
- Plan and item lines keep the dash form `- <object> - <result>` (`- cli_data_standards.md - created (5.2.0)` / `- cli_data_standards.md - создан (5.2.0)`).
- Recommendations are imperatives or "requires + noun", not past tense: `requires removal from the repo`, `move to data/skills/`, `set metadata.topic` / `требуется удаление из репо`, `переместить в data/skills/`, `задайте metadata.topic`.
- A path may lead a line as a label (`doc/skills/ext: sync aggregate, skipped`); every other lowercase start is a violation.
- Status labels are short present-tense words, not verbs of result (`differs`, `matches` / `отличается`, `совпадает`).

**Closed verb set.** Action results use past tense only from the closed set below. Adding a verb is a change to this standard, not a per-script choice.

| English | Russian (base form) |
|---------|---------------------|
| created | создан |
| updated | обновлен |
| removed | удален |
| skipped | пропущен |
| pushed | отправлен |
| failed | не выполнен |
| checked | проверен |
| loaded | загружен |
| renamed | переименован |
| replaced | заменен |
| migrated | перенесен |
| preserved | сохранен |
| installed | установлен |
| deployed | развернут |
| copied | скопирован |

Russian base forms are masculine; gender and number agree with the subject (`папка создана`, `зеркало удалено`).

**Examples.**

```
2026-11-10 10:00:00 [i] Source files (project_standards):
2026-11-10 10:00:00 [i] Package version: 5.2.0
2026-11-10 10:00:00 [i] Commit: 7b52214 on master, pushed
2026-11-10 10:00:00 [i] Коммит пропущен: merge в процессе
```

The verb set covers action results. State words, `report` result words (02.04), and step values (02.03) follow their own sections.

## 01.04. Agent stream

*Mandatory for a script whose stdout an agent reads.*

`agent` is the sixth named format. The consumer selects it: when a skill body, a wrapper, or another agent reads a script's stdout, the script prints `agent`. A command a person runs directly keeps `report`; a log or parse stream keeps `plain`; a program contract keeps `--porcelain` or `--json`. A script may support several formats and switch on the call.

Line classes:

| Class | Form | Channel |
|-------|------|---------|
| Summary, optional, last line | `<Operation>: <n> <noun>, <n> <noun>` | stdout |
| Fact | `<Label>: <value>` | stdout |
| Per-item failure in a batch | `- <object> - failed (<reason>)` | stdout |
| Human report path | `Report: <path>` | stdout |
| Fatal error | `error: <text>` | stderr |

Rules:

- Line form: `<Label>: <value>`, sentence case, no trailing period.
- No timestamp, no `[i]` / `[*]` / `[!]` markers, no color, no padding, no `Result` line, no blank lines, no frames, no progress.
- One line is one fact. A label, an operation, and a value stay on one line; newlines and carriage returns inside them become spaces. A missing value is `-`.
- The summary follows the facts of its operation; a run normally ends with it. A first-line summary would force buffering every fact and would lose them on a fatal error.
- The summary requires at least one count; a summary with no parts is a usage error (`2`).
- Per-item failures stay visible; success lines are aggregated into the summary.
- The exit code is the verdict: `0` success, `1` defect, `2` usage error.
- English strictly: no `t()`, no locale, no project override (05.01).
- Paths, names, and values keep their own characters.
- `--help` and usage text are exempt: full English text, not `agent`.
- No interactive prompts on stdout.
- `agent` is not a `get_logger()` mode. It is a script stdin/stdout format, like `porcelain`, and never shares one stream with `plain`.

Examples:

```
- arch_vm_setup - failed (git push rejected)
Sync standards: 22 repos, 21 updated, 1 failed
```

```
bashrc-source: applied
sudoers: unavailable (no root read path)
Report: diag/pchm02/reports/recon.md
Recon: 19 positions, 17 applied, 1 unavailable
```

The canonical helper implements this section: `doc/standards/templates/agent_output.py` and `doc/standards/templates/agent_output.sh`. A skill package that uses the format carries a byte-identical copy in `<skill>/scripts/agent_output.py` or `.sh`; the canonical file is edited only in `doc/standards/templates/`, copies are never edited. The Python API is `say`, `summary`, `failed`, `report_path`, and `error`; the shell helper exposes the same names, with preformatted parts for `summary`.

## 02.01. Layout

A `report` is a human-readable snapshot of one object or operation. Layout top to bottom:

1. Header: one line with the object name.
2. Key-value block: one pair per line, two-space indent, key column 16 characters.
3. Steps: `[n/m] key value` for multi-stage work.
4. Result: `Result` and a state word.
5. Errors: `error: <text>` on stderr.

Rules:

- Header: short English noun phrase, for example `OpenVPN machine channel`, `OpenVPN PKI`, `VPN profile`.
- No blank lines inside a report. Separate the report from the next output with one blank line. No separator lines (`=====`, `-----`, `---`).
- No trailing period on any line.
- The report ends with the `Result` line. Do not add text after it.
- Keep the key column stable across a script so values align vertically.
- Do not print timestamps in a report. Time belongs to `plain`. A measured duration after the state word is not a timestamp: it follows 02.04.01.

## 02.02. Key-value block

- Line: two spaces, key, padding to 16 characters, value.
- Localized labels: when a label is longer than 14 characters, the project widens the key column to the longest label plus a two-space gap and records the width in `spec_ui.html` (for example 18 for the Russian `Локальные копии`, 15 characters). The value column stays the same in every row of the report.
- Key: short English label, one or two words, capital first letter, for example `Service`, `Tunnel`, `Profile`, `Server`, `Route`.
- Value: the observed value, no trailing period. Paths, addresses, unit names, and state words are allowed. A multi-part value follows 02.02.01.
- A missing value is `-`, not an empty string.
- Do not hide the state word behind color. The word is the carrier of meaning; color is an accent.
- Example:

```
OpenVPN machine channel
  Service         openvpn-client@hm
  State           active (running)
  Tunnel          tun0, 10.8.0.14/24
  Server          203.0.113.10:443
```

### 02.02.01. Compound values

*Mandatory.*

One report line answers for one object; the value is a list of facts. Facts are separated by a comma and a space. Comma is the only top-level separator.

- A fact answers one question. Litmus: if joining the parts with "and" yields two independent statements, they are two facts.
- Inside a fact: a `key value` pair with a space (`dev tun0`, `metric 100`, `via 10.8.0.1`); a parenthesized qualifier (`hm (home)`, `split tunnel (site LAN only)`); a number with unit (`4.346 ms`, `1.0 s`); compound tokens: address with port (`172.17.1.37:3389`), CIDR (`10.8.0.14/24`), path, URL, unit name with `@` (`openvpn-client@hm`); registered composite phrases: ping summary (`3 packets transmitted, 3 received, 4.346 ms avg`), permissions (`600 root:root`), name with version (`adguardvpn-cli 1.8.2`).
- A registered composite phrase is one fact; its internal commas belong to the phrase and do not start a new fact.
- Nesting is marked by parentheses, not by a second level of commas.
- Order from the main object to details.
- Forbidden as separators between facts: `|`, `;`, `->`, dash, slash, ellipsis. Slash, hyphen, dot, colon and `@` are allowed inside a fact.
- No trailing period.
- `--porcelain` is exempt: raw space-separated tokens, machine contract (04.01).

Application:

| Key | Value example |
|-----|---------------|
| `Tunnel` | `tun0, 10.8.0.14/24` |
| `Server` | `<host>, <ping phrase>` |
| `Host` | `<host>, <ping phrase>` |
| `Site route` | `<target>, via <gateway>, dev <iface>` |
| `Default route` | `<gw>, dev <iface>, metric <n>, unchanged` |
| `Profile` | `<path>, 600 root:root` |
| `Policy` | `dport 3389, lookup 117, present` |
| `Service` | `openvpn-client@hm, started` |
| `Site` | `hm (home)` |
| `Mode` | `split tunnel (site LAN only)` |
| `CLI` | `adguardvpn-cli 1.8.2` |
| `Version` | `repo 1.0.0, deployed 1.0.0` |
| `Dependencies` | `openvpn 2.6.19, systemctl ok` |
| `Result` | `UP in 5 s`, `SKIPPED because <reason>`, `CHECK next <command>` - the detail set is 02.04.01, not a fact list |

The site route fact list carries no `src` and no `uid`: address selection belongs to the kernel, not to the report.

## 02.03. Steps

- Step line: two spaces, `[n/m]`, space, key padded to 16 characters, value.
- `n` and `m` are decimal counters. Pad `n` to the width of `m` only when the total has two or more digits: `[2/4]`, `[03/12]`.
- One step per completed stage. Do not print a step before the stage starts.
- Step values are short state words or facts, for example `checked`, `started`, `installed`, `skipped`.
- Steps are optional. A report with one observation may contain only the header, the key-value block, and `Result`.

## 02.04. Result and errors

- Result line: two-space indent, `Result` padded to 16 characters, then a state word and at most one detail (02.04.01) - the value column matches the key-value block (02.02).
- A state word belongs to one of four classes:

| Class | Meaning | Words |
|-------|---------|-------|
| Snapshot | the current state of the object | `UP`, `DOWN`, `CONNECTED`, `CURRENT`, `COMPLETE` |
| Transition | what the command did to the object | `INSTALLED`, `DEPLOYED`, `BUILT`, `ISSUED`, `REVOKED`, `GENERATED`, `INITIALIZED`, `MIGRATED`, `APPLIED`, `STORED`, `KEPT`, `REMOVED`, `WRITTEN`, `DONE`, `OK`, `UP`, `DOWN` |
| No-op | the requested state was already in place, or nothing was changed | `ALREADY`, `NOT RUNNING`, `PLANNED` |
| Attention | a person or a next command must act | `SKIPPED`, `CHECK`, `WARNINGS`, `PARTIAL`, `FAILED`, `GAPS`, `DISCONNECTED`, `ABSENT` |

A localized report keeps the four classes and translates the words. Recommended Russian set:

| Class | Russian words |
|-------|---------------|
| Snapshot | `ТЕКУЩЕЕ`, `СОЕДИНЕНО`, `ЗАВЕРШЕНО` |
| Transition | `УСТАНОВЛЕНО`, `РАЗВЕРНУТО`, `СОБРАНО`, `ВЫДАНО`, `ОТОЗВАНО`, `СФОРМИРОВАНО`, `ИНИЦИАЛИЗИРОВАНО`, `ПЕРЕНЕСЕНО`, `ПРИМЕНЕНО`, `СОХРАНЕНО`, `УДАЛЕНО`, `ЗАПИСАНО`, `ВЫПОЛНЕНО`, `ОК`, `ВВЕРХ`, `ВНИЗ` |
| No-op | `УЖЕ`, `НЕ ЗАПУЩЕНО`, `ЗАПЛАНИРОВАНО` |
| Attention | `ПРОПУЩЕНО`, `ПРОВЕРКА`, `ПРЕДУПРЕЖДЕНИЯ`, `ЧАСТИЧНО`, `ОШИБКА`, `ПРОБЕЛЫ`, `ОТКЛЮЧЕНО`, `ОТСУТСТВУЕТ` |

The label `Result` is localized (`Результат`). A project records the exact set it uses in `spec_ui.html`; the class, not the word, decides the detail and the color.

- A word that fits several classes (`UP`, `DOWN`, `OK`) takes its class from the command: a status command prints the snapshot, a connect, start, stop, or apply command prints the transition.
- A project may extend a class in its method. The class, not the word, decides the detail and the color.
- Exit codes: `0` success, `1` runtime error, `2` usage or precondition error (`project_standards.md`, 05.03).
- `agent` output (01.04) has no `Result` line: the fact lines and the exit code carry the verdict, and a fatal error goes to stderr as `error: <text>`.
- Errors go to stderr as one line: `error: <text>`. No traceback, no raw subprocess output, no stack trace.
- One reason - one place. When the report block carries the failure reason as a key-value row (for example `Reason`), the stderr line is not printed: the report is the only carrier. The stderr line is required when the report carries no reason row or no report is printed.
- The report may end with `Result FAILED` and a non-zero exit code.
- The `Result` line is always present in a `report`, including on failure.

### 02.04.01. Result detail

*Mandatory.*

After the state word a report may print one detail. The detail set is closed:

| Form | Class | Meaning | Example |
|------|-------|---------|---------|
| `in <n> s` | transition | duration of the transition | `UP in 5 s`, `DOWN in 1 s`, `OK in 12 s` |
| `because <reason>` | no-op, attention | why the object is not in the requested state | `SKIPPED because the active router is the server itself` |
| `next <command>` | attention | one command that resolves a `CHECK` or `WARNINGS` state | `CHECK next journalctl -u openvpn-client@hm -n 50` |

Localized forms: `за <n> с`, `потому что <reason>`, `далее <command>`. The label `Result` is localized together with the state word and the detail (`Результат ВЫПОЛНЕНО за 42 с`). One report never mixes languages.

Rules:

- One detail per line, and the detail class must match the state class. A snapshot state carries no detail.
- `in <n> s` is mandatory for a transition the command waits for and whose end is an externally observable state: a connection established or dropped, a service, unit, or interface up or down, an install that then reports the service state, a deploy that then reads the target back. The detail describes the transition the command performed.
- A command whose work is local file or CPU work prints the state word alone: a bundle built, a certificate issued, configuration files written, a directory migrated.
- A no-op and a failed precondition print no duration.
- A status command that only observes prints the state word alone, even when it spends seconds on probes.
- The timer starts before the first action of the transition and stops before the `Result` line. It covers neither the header, nor the key-value block, nor the probes that follow the action.
- `in <n> s` is whole seconds with a space before the unit: `0 s`, `5 s`, `12 s`. No sign, no decimal part, no other unit.
- `<reason>` is a short noun phrase or clause: no trailing period, no colon, no command, no second cause. A second cause becomes a key-value row above the `Result` line.
- `<command>` is one runnable command or one unit name, printed exactly as the user should run it, without a trailing period.
- Site, host, path, count, and version are object data: they belong to a key-value row, never to the detail.
- The detail never starts a second sentence and never repeats the state word.

## 02.05. Color

Roles:

| Element | Style |
|---------|-------|
| Header | Bold bright yellow `1;93` |
| Keys | Dim `2` |
| Success: the object reached the requested state, the transition completed, or the no-op confirmed it (`UP`, `CONNECTED`, `ALREADY`, `NOT RUNNING`, `PLANNED`, `DEPLOYED`, `INSTALLED`, `BUILT`, `ISSUED`, `REVOKED`, `GENERATED`, `INITIALIZED`, `MIGRATED`, `APPLIED`, `STORED`, `KEPT`, `REMOVED`, `WRITTEN`, `DONE`, `OK`, `CURRENT`, `COMPLETE`) | Green `32` |
| Attention: the command finished but the object needs a person or a next command (`SKIPPED`, `CHECK`, `WARNINGS`, `PARTIAL`, `GAPS`, `DISCONNECTED`, `ABSENT`) | Yellow `33` |
| Failure: the transition or the check failed (`FAILED`, and `DOWN` when the command reports a broken channel) | Red `31` |
| Neutral value | Default |

The color follows the class of the word in that report, not the letters of the word. `DOWN` after a successful stop is green, `DOWN` of a broken channel is red, and the key-value block above the `Result` line carries the state that disambiguates them. A script never colors by a tool-specific table: it maps the class from 02.04.

Control order, highest first:

1. `--color=auto|always|never`.
2. `CLI_COLOR=auto|always|never`.
3. `NO_COLOR` and `FORCE_COLOR`: non-empty `NO_COLOR` disables, non-empty `FORCE_COLOR` (not `0`) enables; `NO_COLOR` wins on conflict.
4. Auto: enabled only when stdout is a TTY, `TERM` is not `dumb`, and `CI` is empty.

Additional rules:

- Errors are colored only when stderr itself is a TTY.
- A pipe, a file, a CI log, and a log file receive plain bytes.
- Color is never the only carrier of meaning. The state word always stays.
- `--color` and `CLI_COLOR` are the only per-tool controls. Do not add tool-specific color variables.

## 02.06. Examples

Human report:

```
OpenVPN machine channel
  Service         openvpn-client@hm
  State           active (running)
  Tunnel          tun0, 10.8.0.14/24
  [1/3] profile         checked
  [2/3] service         started
  [3/3] route           installed
  Result          UP
```

Failure:

```
OpenVPN machine channel
  Service         openvpn-client@hm
  State           inactive (dead)
  Profile         /etc/openvpn/client/hm.conf
  Result          DOWN
```

Failure without a reason row in the block: the stderr line is the only carrier (02.04):

```
OpenVPN machine channel
  Service         openvpn-client@hm
  Result          DOWN
```

```
error: profile /etc/openvpn/client/hm.conf is missing
```

Transition with a duration:

```
AdGuard VPN channel
  CLI             adguardvpn-cli 1.8.3
  Location        HELSINKI
  Direct address  90.154.8.226
  Server          201.8.95.91, tcp 443, 3 samples, 39.3 ms avg
  Result          UP in 5 s
```

Snapshot of the same object, no duration:

```
AdGuard VPN status
  CLI             adguardvpn-cli 1.8.3
  Location        HELSINKI
  Mode            SELECTIVE, 1248 exclusions
  Tunnel          tun0
  Result          CONNECTED
```

No-op with a reason:

```
OpenVPN router client
  Site            dc (dacha)
  Router          rtrdc01 (192.168.1.140)
  Result          SKIPPED because the active router is the dc server itself
```

Attention with a next command:

```
OpenVPN machine channel
  Site            hm (home)
  Service         openvpn-client@hm, active (running)
  Tunnel          no address within 20 s
  Result          CHECK next journalctl -u openvpn-client@hm -n 50
```

## 02.07. Batch report (table and sections)

*Applies to one operation over many objects: a backup run, a sync, a batch install.*

Layout top to bottom:

1. Header (02.01).
2. Key-value block with the operation parameters (02.02).
3. One data table (optional): the objects and their status columns.
4. Section blocks (optional): archive result, problem groups. A block is a title plus key-value rows or `- item` lines.
5. `Result` (02.04), always last.

Rules:

- One table per report. Do not repeat the table as a summary and do not add a second table.
- Section blocks: only non-empty; fixed order recorded in `spec_ui.html`; the title may carry a count in parentheses (`Clone failures (1)`).
- Blank lines: exactly one before every section title, table title, and the `Result` line; none inside a block. This is the only exception to 02.01.
- The table follows `console_ui_standards.md` 03.02 for column alignment and status columns.
- The report is human-only: the log gets `plain` records, never the report (03.02).
- Interactive rich batch frames are `console_ui_standards.md` 04.04; this section owns the structured report form.
- `Result DONE in <n> s` is the clean run; `Result PARTIAL` is a completed run with problem sections; `Result FAILED` is a fatal error; `Result SKIPPED` is a no-op with a reason row.
- A project records the key column width, table columns, status map, problem section order, and result words in `spec_ui.html`.

Example:

```
GitHub Update & Backup v2.1.6
  Local copies      /home/believe/Dev/Scripts
  Archive           /home/believe/DiskG/Backup/GitHub
  Repositories      20, public 17, private 3

Repositories
<table with Repository, Changed, Size, Branch, Clone, Copy>

Archiving
  File              github_backup_2026-11-20_07-23-00_pchm02.zip
  Size              123.4 MB
  Source            950.0 MB

  Result            DONE in 42 s
```

## 03.01. Line format

`plain` is the clean stream format for logs and parsing.

- Line: `YYYY-MM-DD HH:MM:SS [marker] message`.
- Marker: `[!]` for error or critical, `[i]` for info or debug, `[*]` for warning.
- Monochrome. No ANSI, no frames, no separator lines, no screen clearing, no progress bar.
- One record per line. The traceback of `logger.exception()` is the one multi-line record: the first line carries the prefix, the traceback lines follow without one (`project_standards.md`, 04.06). A list uses a localized section title followed immediately by `- item` lines, no leading spaces, no blank line between the title and the items, exactly one blank line between adjacent blocks, and an optional summary line.
- Separate logical stages in `plain` console and log files with one blank line (`\n\n`).
- A table prefers lines, lists, and summaries; use `tabulate` only when a tabular structure is required (`grid`, `simple`, `pipe`, `outline`; text left, numbers right) with a localized title line immediately before the table.
- English by default. A Russian line is allowed only through the project locale (`05.01`) on the console stream; a log file record is English (`project_standards.md`, 04.06).
- No trailing period on a record.
- The timestamp is the output moment. A script inserts it itself when it has no logger.

## 03.02. Logs and parsing

- The log file always uses `plain`, regardless of the console format.
- A log record is stable: fixed-width timestamp, space, marker, space, message.
- A parser reads the prefix, not the human report. Do not parse `report`, `menu`, or `rich` output.
- Machine data that must be reliable goes through `porcelain`, not through log text.
- A log file never contains ANSI, colors, frames, prompts, or screen clearing.
- Secrets are masked before the record is written (`project_standards.md`, 05.01).

## 03.03. Progress

- Long loops may use `\r` progress on stdout (`project_standards.md`, 04.07.01). The progress line and its erase sequence `\r\033[K` are the single exception to the ban on screen clearing in 03.01, and only while stdout is a terminal; a piped or redirected stream receives no progress output.
- Clear the progress line before the final summary and on `SIGINT` or `SIGTERM`.
- Progress is never written to the log.
- Progress is not part of `report`; use `report` steps for a stage snapshot.

## 04.01. Contract

`--porcelain` is the machine-readable mode.

- One `key=value` pair per line.
- No header, no alignment, no color, no blank lines, no decorations.
- Keys: lowercase English snake_case, stable across versions.
- Values: raw text without quotes unless the value itself contains a space or `=`; never spans lines.
- Errors: `error=<text>` on stderr.
- Exit codes: `0`, `1`, `2` (`project_standards.md`, 05.03).
- Example:

```
site=hm
profile_state=present
service=openvpn-client@hm
service_state=active
tunnel=tun0
tunnel_addr=10.8.0.10
server_replies=yes
result=up
```

## 04.02. Stability

- The key set is a contract. Adding a key is compatible; renaming or removing a key is a breaking change.
- The order of keys is stable for a given command.
- Document the keys in the script help or the skill reference.
- Automation reads `--porcelain`, never the human report and never the log text.
- A script that supports `--porcelain` keeps the human `report` as the default.

## 05.01. English default and Russian opt-in

- English is the default language for all user-facing output: scripts, CLI, `report`, `menu`, `rich`, `--help`, and GUI widgets.
- Russian is allowed through `t()`, `[app] language`, `LANGUAGE`, or a project override (`project_standards.md`, 04.01, 04.03). It is an option, not a forbidden language.
- Documentation, specifications, `doc/guides/` installation and service documents, and change requests default to English with Russian opt-in on request; chat and `README.md` stay Russian (`project_standards.md`, 04.03).
- A report artifact written to a file for a person - a Markdown report and its HTML render - is Russian (`project_standards.md`, 04.03); the console `report`, the `plain` stream, and the `agent` facts stay English.
- The package does not cement a single language: a project may ship Russian UI, but the default catalog and the examples are English.
- Skill scripts follow the same rule: English default, Russian allowed by project override, except `agent` output, which is English strictly with no `t()` and no override (01.04).
- Message style for both languages - `01.03` of this document.
- Typography applies to both languages: hyphen-minus `-` only, no em dash or en dash, no ellipsis, no emoji, no exclamation marks, no non-breaking or narrow spaces, no trailing period on status or error lines.

## 05.02. `t()` and translations

- Applications use `t(key, *, count=None, **kwargs)` for user-facing strings (`project_standards.md`, 04.01).
- The default catalog is English. Russian is an optional translation loaded by the locale.
- Scripts without a localization layer print literal English.
- Do not put a marker inside a `t()` string.
- Do not use `t()` for technical log records; logs are English literals (`project_standards.md`, 04.06).
- A project that ships Russian UI records the choice in `doc/specs/overrides.md` and keeps the English catalog as the fallback.

## 06.01. Related documents

| Topic | Document |
|-------|----------|
| Core output, language, logging, modes, exit codes | `project_standards.md` (04.01-04.07, 05.03) |
| Interactive menu and rich frame, roles, `spec_ui.html` | `console_ui_standards.md` |
| Skill scripts and package self-sufficiency | `skill_anthropic_standards.md` (03.03) |
| Agent-facing script stdout | 01.04 of this document; `skill_anthropic_standards.md` (03.03); `opencode_tool_standards.md` (03.01) |
| Custom tool output and errors | `opencode_tool_standards.md` (03.01-03.03) |
| CLI flags, `--help`, `--dry-run` | `cli_data_standards.md` (05.02) |
| Russian text quality for documentation | `human_text_standards.md` |

## 06.02. Versioning

The package uses one SemVer. The versioning policy, registry, and routing map are in `doc/standards/_index_standards.md`. Bump the package version only on an explicit user request.
