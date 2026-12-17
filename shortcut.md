# semiPilot in five conversations

Two commands: **`/semipilot <what you want>`** in your agent's chat, **`semipilot go`** in a terminal tab of your own.
Each conversation below is one complete flow. Find yours and do the same.

`You` and `AI` are the chat (Claude Code or Copilot); the AI's wording will vary. Lines after `$` are the terminal;
its output is shortened.

- [Set up](#set-up-once)
- [A feature](#a-feature) · [A bug](#a-bug) · [A small change](#a-small-change) · [A typo](#a-typo) · [A big goal](#a-big-goal)
- [When it stops](#when-it-stops)

---

## Set up (once)

```
$ npm i -g @fission-ai/openspec
$ pipx install git+https://github.com/naneziris/semiPilotPro.git@v9

$ cd your-repo
$ openspec init --scope project          # pick your chat: Claude Code and/or GitHub Copilot
$ semipilot init --harness claude        # or --harness copilot
$ semipilot doctor                       # fix every [!!] line
```

Then fill in `AGENTS.md`, and check the `checks:` in `.semipilot/config.yaml`: they decide what "done" means. Commit.

---

## A feature

```
You: /semipilot let users export their workout history as CSV
AI:  Feature, low risk: one change, run by the loop.
     Drafted openspec/changes/export-history-csv/
     ✓ proposal.md, specs/, design.md, tasks.md
     ✓ reviewed by a fresh critic: APPROVED
     What will be true when it is done:
       • the file has one row per workout    → test_export_has_one_row_per_workout
       • a date filter is respected          → test_export_respects_date_filter
     Reply `approve` to approve, or tell me what to change.

You: approve
AI:  Approved. In a plain terminal tab of your own: semipilot go
```

```
$ semipilot go
The planner has 1 question(s) before it can start:
  openspec/changes/export-history-csv/semipilot/open-questions.md

  ← open the file, fill in each `Answer:` line, save

$ semipilot go
plan accepted by critics (round 1, 2 tasks)
red check: every task's locked tests fail before the implementation, as they should
T1 done → 2c699abd (tasks.md 1.1 ticked)
T2 done → 3722839b (tasks.md 1.2 ticked)
reviewer: ship — 0 finding(s), 0 blocker(s)
Stopped: finished, every task done  [completed]

$ semipilot review export-history-csv    # what to read first; then read the diff

$ semipilot go
Opened: https://github.com/you/app/pull/7
It is a draft: the review is still yours.

  ← merge it

$ git checkout main && git pull
$ semipilot go
export-history-csv: merged — archiving it
archived → openspec/changes/archive/2026-12-17-export-history-csv (openspec/specs/ updated)
Commit it:
  git add openspec/ harness-evals/ && git commit -m "chore(export-history-csv): archive the change"
```

**Medium risk?** It also stops once for you to approve the plan:

```
$ semipilot go
Your turn: the plan is ready and waits for your approval  [plan_approval]

  ← read openspec/changes/<id>/semipilot/implementation-plan.md

$ semipilot go
Approve it and continue? [y/N] y
```

**High risk?** The same, and it stops after every task: read the commit it names, then `semipilot go`.

---

## A bug

```
You: /semipilot exporting with a date filter still includes older workouts
AI:  Bug fix, low risk: one change, run by the loop.
     ✓ the first scenario reproduces the bug; its test must fail on today's code
     ✓ reviewed by a fresh critic: APPROVED
     Reply `approve` to approve, or tell me what to change.

You: approve
AI:  Approved. In a plain terminal tab of your own: semipilot go
```

From here it is the same as a feature.

---

## A small change

One behaviour, low risk. It is built in the chat, without the loop.

```
You: /semipilot show the total volume under each workout
AI:  Small change, low risk: built here in the chat, proven with `semipilot verify`.
     ✓ reviewed by a fresh critic: APPROVED
     Reply `approve` to approve, or tell me what to change.

You: approve
AI:  ✓ tests written, they fail
     ✓ code written, they pass
     ✓ committed on its own branch
     verified show-total-volume at 6629fd0e against main: 1 check ref(s) with tests, 3 check(s) passed

  ← read the diff, open the request yourself, merge it

$ git checkout main && git pull
$ semipilot go
```

Want the loop anyway? Say "run it in the loop" before you approve.

---

## A typo

```
You: /semipilot fix the typo "Excercise" on the home screen
AI:  Direct edit, no behaviour changes. Done, here is the diff.
```

---

## A big goal

Several features. semiPilot splits them into changes and builds up to two at once.

```
You: /semipilot onboarding: new users pick a program, get a starter catalogue and see today's workout
AI:  Goal, 3 changes:
       1. add-exercise-catalogue   ┐ side by side
       2. add-program-templates    ┘
       3. add-program-picker         after both
     ✓ each one reviewed by a fresh critic: APPROVED
     Reply `approve` to approve, or tell me what to change.

You: approve
AI:  Approved. In a plain terminal tab of your own: semipilot go
```

```
$ semipilot go
The planners have questions before these changes can start — answer them in one go:
  openspec/changes/add-exercise-catalogue/semipilot/open-questions.md
  openspec/changes/add-program-picker/semipilot/open-questions.md

  ← fill in each `Answer:` line, save

$ semipilot go
Goal onboarding: New users pick a program — 3/3 change(s) done
  add-exercise-catalogue             completed, 4/4 tasks, low risk, reviewer: ship
  add-program-templates              completed, 3/3 tasks, low risk, reviewer: ship
  add-program-picker                 completed, 5/5 tasks, low risk, reviewer: ship
```

Then, for each change, in the order shown:

```
$ semipilot review add-exercise-catalogue
$ semipilot go add-exercise-catalogue         # opens its draft request

  ← merge it

$ git checkout main && git pull
$ semipilot go add-exercise-catalogue         # archives it
```

When all are merged: `semipilot goal clean onboarding` removes the worktrees. More: [goals](docs/goals.md).

---

## When it stops

Run **`semipilot go`** again: it resumes, or tells you what it needs. Not sure why it stopped? Ask in the chat:

```
You: /semipilot export-history-csv
AI:  T2 is blocked: it needs to know which time zone a workout's date uses.
     I suggest the user's own time zone. Shall I write that down as the answer?
```

| You want to… | Do |
|---|---|
| see everything | `semipilot status` |
| change the plan | `semipilot replan <id> -m "<what to change>"` |
| undo one task | `semipilot rollback <id> T3`, then `semipilot go <id>` |
| change the spec after approving | edit it, then `/semipilot <id>` in the chat: it needs a new approval |
| keep a Mac awake for a long run | `caffeinate -i semipilot go` |

Good to know:

- With several changes open, `semipilot go` lists them: add the id.
- `semipilot go` opens requests with `gh` or `glab`. Without one, merge the run branch yourself, then `semipilot go <id>`.
- Models, effort and retries are chosen for you; [configuration](docs/configuration.md) changes them.
- Every step as a separate command: [getting started](docs/getting-started.md#the-same-flow-by-hand).
