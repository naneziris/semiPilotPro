# Triage — choosing the path

You decide; the user can overrule in one word ("make it a goal", "run it in the loop"). Say the path and the reason
in one line, then go.

## Signals

| Signal | Points to |
|---|---|
| No observable behaviour changes (copy, typo, comment, a value the user dictated) | direct edit |
| "is broken", "should … but …", an error message, a failing case | bug fix |
| One user-visible behaviour, one module, a handful of files | small change |
| One capability with several behaviours, or a new table/API/screen | feature |
| Several capabilities, several areas (DB + API + UI + AI…), "and also…", or the user says big | goal |
| You would write more than ~8 tasks, or tasks of more than 5 files | split: feature → goal |

When two paths fit, take the smaller one and say what would make it bigger.

## Size

- **Task**: one coherent step a fresh agent can finish and your checks can verify, ≤ 5 files.
- **Change**: ≤ ~8 tasks. More → a first slice now, the rest as a second change (in a goal, both).
- **Goal**: 2–6 changes. More → a first goal that delivers something usable, then the next.

## Risk

The tier decides where the run stops for a person. Propose it with one sentence on what the tests would not catch.

| Tier | During the run | Choose it when |
|---|---|---|
| `low` | nothing — the checks are the gate, the review is at the end | a wrong result is caught by tests or is cheap to revert: UI copy, a pure function, an isolated new module, a refactor with good coverage |
| `medium` | approve the plan once | a design decision will outlive the change: a new table or API shape, a new dependency between modules, a documented contract |
| `high` | approve the plan and read every task | a mistake is expensive and tests would not catch it: auth and permissions, money, data migrations and deletion, public contracts, prompts and tools of an AI feature that acts on user data |

Do not use `high` to be safe: a person asked to read every commit of a harmless change stops reading. The project
can raise the tier by path (`autonomy.escalate`); you cannot lower that.

## Delivery

- `interactive` (built in the chat, proven by `semipilot verify`): `low` and small. `medium` only with a reason.
  Never `high`. Never for a change in a goal.
- `loop` (default): everything else. It writes the tests first and proves red before green, which a chat build
  cannot.

## Bugs

The first scenario reproduces the bug as the user described it and must fail on today's code — that is what proves
the fix. Add a scenario for the nearest case that must keep working. `Type: fix`.

## Goals — how to split

- By capability (something a user or another module can use and test on its own), not by layer: "exercise
  catalogue" + "program picker" + "today's workout", not "database" + "API" + "UI".
- Dependencies only where one change really builds on another's code. Independent changes run side by side.
- `touches`: the folders or globs the change may edit — generous enough that its plan fits, narrow enough that
  independent changes do not overlap. Shared files (a route table, a migration folder, a central types file) make
  two changes overlap: they then run one after the other, which is fine, or one depends on the other.
- Usually 2 at a time (`parallel: 2`). More only for many small, independent changes: every finished change is one
  more review for the person.
