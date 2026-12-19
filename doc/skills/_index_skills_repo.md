# Repository Skills Index. Version 5.4.2

Entry point for `doc/skills/` in `notify-mcp`: the repository has no global (`glob-*`), project (`pg-*`) or local (`data/skills/`) skills. The packaged agent skill for this tool lives in `src/data/skills/notify-mcp/SKILL.md` and is installed by the package; it is excluded from repository skill discovery and indexes (`skill_anthropic_standards.md`, 01.03 and 03.07). Decision order when norms are absent - `project_standards.md`, Section 07.06.

---

## Anthropic Agent Skills (SKILL.md)

| Skill (dir) | Class | Scope | Version | Purpose |
|-------------|-------|-------|---------|---------|
| - | - | - | - | no repository skills |

---

## Routing Map

| Task Topic | Skill |
|------------|-------|
| - | no repository skills |

---

## Index Auto-Update

On any change to `doc/skills/`, rebuild this index with `glob-update-indexes` when the skill package is available. This repository keeps no repository skills; the packaged skill source is `src/data/skills/notify-mcp/`.
