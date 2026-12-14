# semipilot — the one entry point

Tell it what you want, in your words: `/semipilot the export button should respect the filters`.

It decides the path (direct edit, small change built in the chat, bug fix, feature, or a goal of several changes
that run side by side), drafts the OpenSpec change(s), has a fresh read-only critic review them
(`semipilot spec critique`), and shows you one summary. Reply `approve`; it records the approvals. Then one command
in a terminal of your own: `semipilot go` — run it again whenever it stops, it always does the next step.

Call it with an id (`/semipilot add-csv-export`) to pick up where a change or goal stands: questions to answer, a
plan waiting, a stopped run, a finished run to review.

- [references/triage.md](references/triage.md) — how it chooses the path, the size, the risk tier and the delivery
- [references/goals.md](references/goals.md) — the goal.yaml format and what the scheduler guarantees
