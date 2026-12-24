# Concepts

## The principle

> Keep the human at the **front** and the **back**. Remove the human from the **middle**.

Requirements mistakes are expensive: a misread idea becomes a large, coherent, wrong diff. Implementation mistakes
are cheap: a failing check is information, and a loop can act on it. So human time goes to intent (what, why, and
how we will know it works) and to review; machines do the middle under rules they cannot negotiate.

Three things follow.

- **One approval, before anything is built.** Questions, specs and the plan of the risky part are all in front of you at
  once. After that nothing waits for you for hours.
- **What cannot be finished is left out, not waited for.** A stuck or suddenly risky change is undone and listed; the rest is
  delivered.
- **The back is prepared.** Reading the result is the one step that does not scale, so the request says where to read first.

OpenSpec decides what "done" means (proposal, behaviour specs, design, tasks, the lasting specs), and semiPilot proves it was
reached. semiPilot writes the changes in OpenSpec's format, takes over how they are built and proven, and lets OpenSpec merge
the specs once they are. Everything it adds is checked mechanically ([openspec.md](openspec.md)).

## The flow

| Step | Who | Output |
|---|---|---|
| 1. Explore | **you** and Claude: `/openspec-explore` | the story, where it fits, decisions; for a big feature the split, saved as draft changes when you ask for it |
| 2. Propose | **you** and Claude: `/openspec-propose <name>` | the OpenSpec change: proposal with `## Risk`, spec deltas whose every scenario is tagged `[check: <test>]`, design, `tasks.md` |
| 3. Hand over | **you**: `/semipilot <name>` | a stage of that one change |
| 1–3 instead, for small clear things | **you**: `/semipilot …`; then the scoper (an edit, only the look, or 1–4 changes), at most three questions, and the drafter (OpenSpec's propose workflow) | the same files |
| 5. Critique | gate critic, a fresh process | APPROVED, or what has to change |
| 6. Plan | a script | `tasks.md` is the plan: every item says its files, interfaces and checks. Only when that is incomplete a planner and a critic do it |
| 7. Approve | **you**: `y` | one approval per change, pinned to a hash of its files |
| 8. Build, full | test-writer → implementer per task → reviewer | one commit per task, a report |
| 8. Build, light | builder, then `verify` | one commit, a proof |
| 9. Archive | OpenSpec, on the branch | the deltas in `openspec/specs/`, an eval task |
| 10. Request | the program | one draft request, pushed |
| 11. Review and merge | **you** | |
| 12. Next | **you**: `semipilot`, then `openspec view` | the merge is noticed; the next draft change |

How to run it: [pipeline.md](pipeline.md). [stages.md](stages.md) describes the same from the outside.

The plan has one home: OpenSpec. A draft change (only `proposal.md`) is planned, a change with `tasks.md` is ready or being built, an
archived one is done. semiPilot's own list of what a request in words left over is not a plan
([why](pipeline.md#the-list-left-for-later)).

## Tagged scenarios

Every scenario heading ends with `[check: <ref>]`, naming the test (or `lint` / `typecheck` / `build`) that proves it. This is
the contract that lets the middle run unattended:

- a change with an untagged scenario is not built;
- the plan may only use tagged refs, and coverage is checked **both ways** (every ref covered by a task, every task's refs
  real);
- the test-writer names one test after each ref;
- each task's test run is scoped to the test files containing its refs (`{task_tests}`).

## The roles

| Role | May | Sees | Produces |
|---|---|---|---|
| scoper | read | your words, the project | an edit, only the look, or the stage: changes, risk, questions, packages, later |
| drafter | write, kept only in the change folders | the scope, your answers, objections | the OpenSpec changes |
| gate critic | read | one change, the checklist | APPROVED or REJECTED |
| planner | read | the change, the code, resolved knowledge | the plan, when `tasks.md` is not enough for one |
| plan-fidelity critic, plan critic | read | with a planner only: the plan and the change; conventions, sizing, contracts | accept, or issues |
| test-writer | write | scenarios, interfaces, test conventions | locked tests, one file per task, and shared helpers |
| implementer | write | **one task only**, the names of the locked tests | code and the module's card |
| test-fixer | write | an import or signature error in a locked test, or the implementer's claim that a test is wrong | a minimal, logged fix; or "the test is right" |
| builder | write | one small change, an edit, or a change of the look | tests and code of a light build |
| reviewer | read | the whole diff of a change | advice: a rubric, findings, what to read first |
| chore | write | one finding (`semipilot chore` only) | one small fix |

Each role is a prompt the program composes for every call, in a fresh process. Nothing depends on agent files of one tool, so
the same roles run on Claude Code and Copilot CLI. The author of anything never grades it.

## What the program enforces

After every agent call, whatever the agent says it did:

| Rule | On violation |
|---|---|
| Locked tests unchanged (SHA-256 per file) | reverted, attempt counted, the agent told why |
| Only the task's files (+ a small tolerance), never another task's, never the approved change | reverted; twice → stuck |
| Diff ≤ per-task and per-change cap | stuck |
| The branch is still checked out | the build halts and switches back |
| All configured checks pass | retry with the failed diff in place and the errors in the prompt |
| The same error twice | one attempt with a stronger model, then stuck |
| Locked tests fail before any implementation (full build) | a test that already passes is flagged in the request |
| Protected files untouched, no keys in the diff | nothing is committed |
| A module's card is valid, and exists by the last task | retry with the errors |
| Read-only roles changed nothing | whatever they touched is reset |
| Spend and time under the caps | stops between tasks |

**Done means your checks pass.** The agent is never asked whether it is finished.

## Assumptions, not guesses

What would change the specs is asked before you approve. When something small turns out to be open during the build, an agent
chooses the **most reversible** option and logs it in `decisions.md` (what was unclear, what it chose, the alternatives), or
stops with `BLOCKED: <question>`, and the change is left out with that question as the reason. The request points at the
assumptions first, because a wrong one is what you most need to catch.

## Failures that are not the work's fault

Every call is classified: ok · task failure · transient · fatal · quota · unknown.

- **Transient** (5xx, overloaded, network): backoff, the tree reset, the same call again; the attempt does not count. After a
  long outage the stage pauses.
- **Quota** (a Claude limit, premium requests): a stage waits for the reset and goes on.
- **Fatal** (not logged in): the stage pauses and notifies you.
- **Unknown**: retried once, then counted as a failure; the raw output is in the call log.

## When not to use it

- No meaningful tests in the area you are changing. Fix that first; semiPilot can do it: `semipilot "cover the pricing module
  with tests for what it does today"`.
- Exploratory work where you do not yet know what "done" looks like.
- Changes that are mostly taste: polish, naming, architecture direction.
- Faster than you can read. Your review is the bottleneck, which is why there is one open stage at a time.
