# Agent instructions

This file is the single source of instructions for every coding agent (Claude Code, GitHub Copilot CLI, VS Code agent mode). `CLAUDE.md` only points here. Edit this file, not the other one.

## Project
<!-- Fill in per client: one paragraph on what this is and who it's for. -->
- Client:
- Problem statement: `docs/problem-statement.md`
- Stack:

## How we work
1. Discovery first. Use the `discovery-interview` and `problem-statement` skills. Don't write code before the problem statement (`docs/problem-statement.md`) is confirmed by the client.
2. Write how people will move through the product in `docs/product/journey.md`. Every feature must serve a need of the problem statement and fit the journey.
3. Per feature: `/openspec-explore <idea>` to think it through, then `/openspec-propose <name>` to write the OpenSpec change. The user reads and corrects it; `tasks.md` is the plan.
4. Features are built by semiPilot: `/semipilot <change-name>`. A critic reads the change, the user approves, semiPilot builds it test-first and opens one draft pull or merge request. Never build a change with `/openspec-apply-change`, and don't build features by hand unless the user says so. Small, clear fixes: `/semipilot <what to fix>`.
5. Only the user approves a proposal. Never approve, merge or deploy for them.
6. The user reviews and merges the request (`/semipilot-review <url>` prepares the review). Then `/semipilot` for what is next.
7. Never edit files under `openspec/` unless that is the task you were given.

## Commands
<!-- Fill in per project -->
- Install:
- Test:
- Lint:
- Run locally:

## Rules
- Never read, print or commit secrets: `.env*`, keys, tokens, credentials.
- Never use admin or service credentials at runtime unless the spec explicitly requires it.
- Ask before adding a dependency, changing the database schema, or touching auth or security code.
- Don't invent client facts or requirements. If something is unclear, ask.
- Keep changes focused on the current story. Note other problems instead of fixing them.
