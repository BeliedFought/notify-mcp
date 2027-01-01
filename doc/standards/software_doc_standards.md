# Software Installation Document Standards. Version 5.4.3

<!-- standard-meta
summary: Template for software installation and configuration guides in doc/guides with English section headings and H1 version rules.
triggers: software installation guide; doc guides; installation document; guide section headings; guide section catalog; document version; software documentation
always: false
budget_lines: 305
-->

A single template for documents describing software installation and configuration. Each document is one `.md` file with bash blocks. Skip optional sections without leaving empty headings.

The standard is intended for documentation repositories that describe software or system setup and installation. Each document covers one application or infrastructure component and follows a single section structure. A repository based on this standard contains a set of such documents, providing uniform formatting and reproducible installation procedures.

It supplements `doc/standards/project_standards.md` and applies on top of it. All core standard requirements remain in force unless this document explicitly overrides them. An installation document is written in English (`project_standards.md`, 04.03): the title, the section headings, the prose, and the comments inside bash blocks. Technical identifiers (package names, commands, paths, configuration keys) stay Latin. The documents live in `doc/guides/<topic>/<app>.md` of a derived repository; the directory is not created in the hub.

The catalog below names every section and its target heading; the headings are English. The document body follows `human_text_standards.md` only where an owner explicitly requests Russian; English text follows the micro rules of `project_standards.md` 04.03.

---

## Table of Contents

**01. General rules:** 01.01 General formatting rules

**02. Section catalog:** 02.01 Section catalog (02.01.01 Heading - 02.01.02 Description - 02.01.03 Dependencies - 02.01.04 Installation - 02.01.05 Launch - 02.01.06 Verification - 02.01.07 Removal - 02.01.08 Configuration - 02.01.09 Troubleshooting - 02.01.10 Update - 02.01.11 Usage - 02.01.12 References)

**03. Scheme:** 03.01 Reference scheme

**04. Relations and versioning:** 04.01 Related documents - 04.02 Versioning

---

## 01.01. General formatting rules

*Mandatory.*

- All commands are inside bash blocks only (triple backticks with `bash`), except in the `References` section
- Comments inside blocks are concise, English (`project_standards.md`, 04.03), capitalized, without emoji
- Privileged commands (pacman, system file sed, systemctl) go through `sudo`, with a comment about the root requirement
- Do not use hardcoded user names and hostnames; use `"$(whoami)"` and `"$(hostname)"`
- Install packages from official repositories through `pacman`, from AUR through `yay`
- Skip optional sections without content, without leaving empty headings
- Do not use Obsidian markup (callouts, `[[...]]` links)

---

## 02.01. Section catalog

*Mandatory.*

Target document sections follow strictly in the specified order. The numbering below is for the target installation document.

| Canon term | Target heading in the document |
| ----------- | ------------------------------- |
| Description | no heading (1-3 sentences after the H1) |
| Dependencies | `## Dependencies` |
| Installation (<mode>) | `## Installation (<mode>)` |
| Launch | `## Launch` |
| Verification | `## Verification` |
| Removal | `## Removal` |
| Configuration | `## Configuration` |
| Troubleshooting | `## Troubleshooting` |
| Update | `## Update` |
| Usage | `## Usage` |
| References | `## References` |

### 02.01.01. Heading

*Mandatory.*

```
# <app_name>. Version X.Y.Z
```

The H1 is the application name as it is used, followed by the document version (04.02); the target section is `Heading`.

### 02.01.02. Description

*Mandatory.*

Target section: no H2 heading; a brief software purpose, 1-3 sentences, placed immediately after the H1.

### 02.01.03. Dependencies

*Optional.*

Heading: `## Dependencies`.

Required packages, runtimes, enabled repositories. State only when additional components are needed that are not pulled in automatically as dependencies.

### 02.01.04. Installation

*Mandatory.*

Heading: `## Installation (<mode>)`.

The installation mode is stated in parentheses in the section heading.

Allowed modes:

| Mode | Package manager |
| ---- | --------------- |
| `pacman` | Official repositories |
| `AUR` | AUR through yay |
| `makepkg` | Manual AUR build |
| `npm` | npm (global installation) |
| `pip` | pip (global/user) |
| `Flatpak` | Flatpak |
| `curl` | Installation script download |
| `GUI` | Graphical installer |

Rules:

- For project tools installed per the deploy standard (a system tool through `uv tool`), the installation section describes the steps of `deploy_standards.md` and the platform overlay documents; the package manager modes in the table are for third-party applications
- If an application can be installed from several sources, each method gets a separate `## Installation (<mode>)` section
- Additional packages (fonts, plugins) required for full operation are included in the same section as separate blocks with comments
- Groups of related utilities (disk utilities, fonts) - all packages in one block; with different sources - several blocks
- If an application requires a system service, `systemctl enable --now` is included in the same installation block
- For user services - `systemctl --user enable --now` likewise in the installation block
- If the application requires group membership, `usermod -aG` is included in the installation block with a comment about the required re-login

### 02.01.05. Launch

*Mandatory.*

Heading: `## Launch`.

The application launch command or a reference to the launch method (GUI applications through the menu, services through systemctl).

### 02.01.06. Verification

*Mandatory.*

Heading: `## Verification`.

A command that verifies the version, status, or operability. It must give an unambiguous answer: whether the package is installed and which version.

Rules:

- The preferred method is `--version`
- If the application does not support `--version` - `pacman -Q <package>`
- For services - `systemctl status <service>`
- For loadable modules - `lsmod | grep <module>`

### 02.01.07. Removal

*Mandatory.*

Heading: `## Removal`.

The package removal command. Use `pacman -Rns` (or `yay -Rns` for AUR) to remove the package, unneeded dependencies, and configs.

Rules:

- If configs are stored in user directories, add their cleanup commands (`~/.config/`, `~/.local/share/`, `~/.cache/`)

### 02.01.08. Configuration

*Mandatory.*

Heading: `## Configuration`.

Standard configuration file paths. State all relevant locations.

Typical paths:

| Location | Purpose |
| -------- | ------- |
| `~/.config/<app>/` | User configs (XDG) |
| `~/.local/share/<app>/` | User data |
| `~/.cache/<app>/` | Cache |
| `/etc/<app>/` | System configs |
| `~/.<app>rc` | RC file in the home directory |
| `~/.<app>/` | Hidden directory in the home directory (legacy format) |

Rules:

- If the configuration requires target environment settings (Wayland, KDE, NVIDIA), state them here with an explanation
- Place wrapper scripts in `~/.local/bin/`
- `.desktop` files go to `~/.local/share/applications/`
- Autostart goes to `~/.config/autostart/`
- If a custom systemd service is required, include its creation in this section

### 02.01.09. Troubleshooting

*Optional.*

Heading: `## Troubleshooting`.

Known problems and their solutions in the target environment. Each fix is a separate `### <symptom>` subsection with a symptom description and solution.

### 02.01.10. Update

*Optional.*

Heading: `## Update`.

State only when the update method differs from the standard `pacman -Syu` / `yay -Syu`.

### 02.01.11. Usage

*Optional.*

Heading: `## Usage`.

Examples of typical commands, aliases, shortcuts. For CLI/TUI utilities and applications with non-obvious controls.

Rules:

- Single commands go in one bash block
- Multi-step procedures go in a separate bash block with step comments

### 02.01.12. References

*Optional.*

Heading: `## References`.

Useful links to documentation, Wiki pages, AUR pages. Format as a regular list, not a bash block.

---

## 03.01. Reference scheme

*Mandatory.*

The scheme shows the target headings from the table in 02.01. Target document section order:

```
# <app_name>. Version X.Y.Z
(Description - no heading, 1-3 sentences)

## Dependencies              (optional)
## Installation (<mode>)    (mandatory)
## Launch                   (mandatory)
## Verification             (mandatory)
## Removal                  (mandatory)
## Configuration            (mandatory)
## Troubleshooting          (optional)
## Update                   (optional)
## Usage                    (optional)
## References               (optional)
```

Minimal document (mandatory sections only; target headings from 02.01):

````
# <app_name>. Version X.Y.Z

Application description.

## Installation (pacman)

```bash
sudo pacman -S <package>
```

## Launch

```bash
<package>
```

## Verification

```bash
<package> --version
```

## Removal

```bash
sudo pacman -Rns <package>
```

## Configuration

```bash
~/.config/<package>/
```
````

---

## 04.01. Related documents

| Document | Relation |
| -------- | -------- |
| `doc/standards/project_standards.md` | Core standard; this document applies on top of it (documentation and comments) |
| `doc/standards/repo_info_doc_standards.md` | README and human document canon; boundary between README and installation documents |

---

## 04.02. Versioning

Two version layers exist and they are independent.

**Human instructional documents.** Every document starts with `# <Title>. Version X.Y.Z`. The title is the application or component name as it is used; the version is the version of the document itself, not the package version.

- **PATCH** - wording and examples: clarified sentences, fixed typos, updated command and version examples.
- **MINOR** - new sections or rules inside the document.
- **MAJOR** - changed purpose or incompatible restructuring: removed or renamed sections that readers and external links rely on.

Bump the document version on a material content change. The version lives in the H1 only: no separate version block, no date in the header. A document without a version in its H1 receives `Version 1.0.0` at its first edit after this rule. A move or rename of the file is not a content change and does not bump the version; the existing number stays. A document version never follows the package version automatically, and the package version never follows a document.

**Standards package.** The package keeps its own unified SemVer for all package documents. Versioning policy, registry, and routing map - in `doc/standards/_index_standards.md`. Bump the package version only on an explicit user request (see `_index_standards.md`).
