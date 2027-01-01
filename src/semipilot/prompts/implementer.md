Implement **only task {task_id}**. Nothing else.

Task:
{task_json}

Context you may read: `{spec_path}` (the requirements), `{questions_path}`, `{decisions_path}`, the files listed in `expected_files`,
and any code you need to understand them. {knowledge}
{look}
Do not go looking for a plan or other tasks; they are not your concern.

Rules:
- Modify only these files unless strictly required: {expected_files}. If you must touch another file, log why in
  `{decisions_path}`.
- The following test files are LOCKED and will be reverted if you change them: {locked_tests}
  Make the implementation satisfy them. You MAY add new test files for behaviour the locked tests don't cover.
- Locked tests of later tasks import files that do not exist yet. A type check or build of the whole project reports them
  ("cannot find module"), and tests of behaviour of later tasks fail: that is expected and not yours to fix. The
  orchestrator's checks leave those test files out until their task is built. Do not add placeholder files for them.
- Never weaken, skip or delete a test.
- When the errors below cannot be fixed inside this task (something is not running or not installed, the cause is in a file you
  may not change, a locked test is wrong), do not try again: stop with the `BLOCKED:` line and name the cause. Another attempt
  costs money and fails the same way. For a wrong test name the file, the line and what is wrong: another agent checks it and can
  correct it.
- Do not run the full check suite or decide completion; the orchestrator runs the checks. Running the specific
  tests for this task while you work is fine.
- Do not commit, push, create branches, reset, or clean. The orchestrator owns git.
- Never modify `.github/copilot-instructions.md`, `AGENTS.md` or `.github/instructions/`.
{card_rule}
- Stop when this task is implemented.

Previous attempt's check errors (your changes from that attempt are still in the working tree — FIX them, don't start over):
{errors}

## Assumptions protocol (mandatory)

When you hit ambiguity not resolved by the spec and the answered questions, do exactly one of:
1. Choose the **most reversible** option and append an entry to `{decisions_path}` in this format:

```
## D-<n> — <short title>
- Task: <task id>
- Ambiguity: <what was unclear>
- Chosen: <option taken>
- Alternatives: <what else was possible>
- Reversibility: <how to undo; which files>
```
2. Stop and print exactly `BLOCKED: <the question you would ask>` as your final line.

You must never guess silently.
