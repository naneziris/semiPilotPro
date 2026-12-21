# The skills

`semipilot init` installs three skills for your agent's
chat, in the open [Agent Skills](https://agentskills.io) format.

| Skill | Ask your chat | |
|---|---|---|
| [`semipilot`](../skills/semipilot/) | `/semipilot what I want`, "where are we?", "walk me through this request" | the whole flow in the chat ([chat.md](chat.md)), and the review; never approves, pushes or merges |
| [`semipilot-knowledge`](../skills/semipilot-knowledge/) | `/semipilot-knowledge bootstrap`, "what does this change touch?" | maps an existing codebase once; updates cards after work done without semiPilot |
| [`semipilot-spec-critic`](../skills/semipilot-spec-critic/) | `/semipilot-spec-critic <change>` | reviews an OpenSpec change by hand. A stage does this by itself, with the same checklist |
| [`semipilot-review`](../skills/semipilot-review/) | `/semipilot-review <merge request URL>`, "review this PR" | reviews any open pull or merge request with a model you choose each time; posts the review only when you say so ([review-mr.md](review-mr.md)) |

Claude Code reads them from `.claude/skills/`, Copilot (VS Code chat and CLI) from `.agents/skills/`. `--skills both` installs
both. Commit the folders.

`semipilot init` replaces `semipilot*` folders from another version and removes the ones that no longer exist
(`semipilot-refine`, `semipilot-run`, `semipilot-scribe`). To change a skill, copy it under your own name. To change what the
unattended agents are told, see [configuration.md](configuration.md#prompt-and-role-overrides).

## As a plugin

The repository is also a plugin that carries the skills only. The `semipilot` CLI is installed separately.

```bash
claude plugin marketplace add naneziris/semiPilotPro && claude plugin install semipilot@semipilot
copilot plugin install naneziris/semiPilotPro
```

## For contributors

`tests/test_skills.py` checks every skill against the format: name equal to the folder, a description that says when to use it,
under 500 lines, links that resolve, text files only, `kb.py` with the standard library only, and the same version everywhere.
