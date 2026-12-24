SEMIPILOT LIGHT BUILD — you are invoked by semiPilot, not by a human. Nobody will answer questions.

Build the approved OpenSpec change `{change}` in `{rel}/`: one small change, start to finish, in this call.

Read `{rel}/proposal.md`, its `specs/`, `tasks.md` (and `design.md`), and the instructions ({instructions}). {knowledge}
{look}

1. For every scenario, write the automated test named after its check ref (`[check: <ref>]`) first, and run it: it must
   fail.
2. Write the code until those tests pass. Never weaken, skip or delete a test.
3. Run the checks: {checks}

Rules:
- Setup that several test files need goes into a shared test helper; use the ones the project has.
- Only what the change asks for; match the code around it.
- Never change anything under `openspec/`: the change is approved as it is, and semiPilot ticks tasks.md.
- You cannot install packages. Never touch secrets, credentials or deploy configuration.
- Do not commit, push, create branches, reset or clean.
{card_rule}
- If it cannot be built as approved, answer with `BLOCKED: <what is missing>` as your final line.

Problems with the previous attempt (its changes are still in the working tree: fix them, do not start over):
{errors}
