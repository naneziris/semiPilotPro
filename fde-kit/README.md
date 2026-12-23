# FDE starter kit

Works in Claude Code now, and in GitHub Copilot CLI and VS Code agent mode with few or no changes. Part of
[semiPilotPro](../README.md): the kit decides what to build with the client, semiPilot builds it.

## What's inside
- `AGENTS.md`: the instructions every agent reads. Fill in the project section per client.
- `CLAUDE.md`: one line (`@AGENTS.md`) so Claude Code reads the same file.
- `.claude/skills/discovery-interview/`: prep, live follow-ups and debrief for client discovery.
- `.claude/skills/problem-statement/`: a one-page problem statement the client can confirm, plus a proposed first slice.
- `QUICKSTART.md`: from a Mac with nothing installed to a repo ready for a client.

## Setup (about 10 minutes)
1. Install the tools once per computer. With GitHub access: `npm i -g @fission-ai/openspec` and
   `pipx install git+https://github.com/naneziris/semiPilotPro.git@main`. Without it: download `fde-offline-<version>.zip` from the
   [Releases](https://github.com/naneziris/semiPilotPro/releases) page and follow its `INSTALL-OFFLINE.md`.
2. Copy everything in this folder into the root of the client repo, including the hidden `.claude` folder.
3. In the repo: `semipilot init --harness claude`, then `openspec init --tools claude,github-copilot --scope project`, then
   `semipilot doctor`. Commit.
4. Start Claude Code in the repo and type `/` to check that the skills, `/openspec-*` and `/semipilot` are listed.

## Flow
discovery-interview → problem-statement → client confirms → journey (`docs/product/journey.md`) → per feature:
`/openspec-explore` → `/openspec-propose <name>` → read and correct it → `/semipilot <name>` → approve → review the draft request
(`/semipilot-review <url>`) → merge → next feature

## Moving to Copilot CLI later
- Skills: no change. Copilot CLI reads `.claude/skills`.
- Instructions: no change. Copilot CLI reads `AGENTS.md` and `CLAUDE.md`.
- `semipilot init --harness copilot` and `openspec init --tools github-copilot` set up the rest.
- Hooks and permissions: not portable. Redo them in Copilot's settings.
