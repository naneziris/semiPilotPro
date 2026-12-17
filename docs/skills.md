# The skill pack

semiPilot's interactive half is six skills (five current, one deprecated) next to OpenSpec's own (`/openspec-propose`, …) in the open [Agent Skills](https://agentskills.io) format — a folder
with a `SKILL.md` (YAML frontmatter + instructions) and supporting `references/`, `examples/`, `scripts/` and
`assets/`. The same folders work in VS Code Copilot chat, Copilot CLI and Claude Code.

| Skill | Use it to | Invoke |
|---|---|---|
| [`semipilot`](../skills/semipilot/) | **start here**: say what you want; it picks the path, drafts the change or goal, has it reviewed and records your `approve`. With an id, it picks up where that change stands | `/semipilot <what you want>` |
| [`semipilot-spec-critic`](../skills/semipilot-spec-critic/) | Gate 1: review an OpenSpec change (tagged scenarios, coverage, impact, size, risk tier); on your `approve`, record the hash-pinned approval with `semipilot spec approve` | `/semipilot-spec-critic [change-id]`, then `approve` |
| [`semipilot-run`](../skills/semipilot-run/) | preflight, the planner's questions, plan approval and task review, status, the review packet walk-through, rollback/resume, the merge request | `/semipilot-run review <feature>` |
| [`semipilot-scribe`](../skills/semipilot-scribe/) | after review: update cards, ADRs, dependencies, changelog from the plan's list | `/semipilot-scribe <feature>` |
| [`semipilot-knowledge`](../skills/semipilot-knowledge/) | bootstrap and maintain the knowledge layer; impact analysis; AGENTS.md | `/semipilot-knowledge bootstrap` |
| [`semipilot-refine`](../skills/semipilot-refine/) — **deprecated** | the v7 front end (`requirements.md`); replaced by `/openspec-propose` with the `semipilot` schema; removed in 0.7 | `/semipilot-refine <idea>` |

To write a change, use `/semipilot`, or OpenSpec's `/openspec-propose` (installed by `openspec init`) to do it by hand. Use `/openspec-apply-change`
on a semipilot change only when its proposal says `Delivery: interactive` (then prove it with `semipilot verify`);
otherwise `semipilot run` replaces it.

Every skill also triggers on its description, so "is this change ready?" or "update the cards for this change"
works without the slash command.

## How each harness finds them

`semipilot init` copies the pack into the project folder your chat reads:

| Chat | Project folder | Also reads | Invoke |
|---|---|---|---|
| VS Code Copilot chat | `.agents/skills/` | `.github/skills/`, `.claude/skills/` (Local harness) | `/semipilot-spec-critic …` |
| Copilot CLI | `.agents/skills/` | `.github/skills/`, `.claude/skills/` | `/semipilot-spec-critic …` |
| Claude Code | `.claude/skills/` | — | `/semipilot-spec-critic …` |

`--skills both` installs into both folders. Copilot CLI then sees each skill twice (identical content) — harmless.
Commit the folders: the skills are part of how the team works on the repository, and reviewable like code.

Personal install instead (every repository, just you): copy `skills/semipilot-*` to `~/.claude/skills/` (Claude
Code) or `~/.copilot/skills/` / `~/.agents/skills/` (Copilot).

## Install as a plugin

The repository can also be installed as a plugin. One `.claude-plugin/` folder serves both harnesses (Claude Code
calls a plugin source a "marketplace"; here it is just this repository):

```bash
# Claude Code
claude plugin marketplace add naneziris/semiPilotPro
claude plugin install semipilot@semipilot          # skills appear as /semipilot:semipilot-refine …

# GitHub Copilot CLI
copilot plugin install naneziris/semiPilotPro
```

The plugin carries the skills only. The unattended loop is the `semipilot` CLI — install it separately
(`pipx install …`); `semipilot-run` checks for it and says how.

## Standalone use

`semipilot-refine`, `semipilot-spec-critic` and `semipilot-knowledge` are useful without the CLI: a tagged,
critic-reviewed spec improves any agent's work, and the knowledge layer's `kb.py` is a single standard-library Python
file. `semipilot-run` needs the CLI; `semipilot-scribe` needs a knowledge layer.

## Keeping the pack consistent

`tests/test_skills.py` checks every skill against the Agent Skills format on every test run: `name` lowercase-kebab
and equal to the folder, `description` written as a trigger ("Use when …", 50–1024 characters), `SKILL.md` under 500
lines, every relative link resolving inside the skill, text files only, no symlinks or OS junk, no secret-like
strings, `kb.py` standard-library only. When you change a skill's version, bump `metadata.version` in every
`SKILL.md`, `src/semipilot/__init__.py` and `.claude-plugin/*.json` together — a test fails if they disagree.

## Writing your own variant

Skills are plain Markdown. To change one for your team, copy it under a new name (e.g. `acme-refine`) rather than
editing the installed copy — `semipilot init` replaces `semipilot-*` folders from another version on every upgrade. To change what the
*unattended* roles do, override them in `.semipilot/roles/<role>.md` or `.semipilot/prompts/<name>.md`
([configuration.md](configuration.md#prompt-and-role-overrides)).
