# semiPilot shortcut

Two things to remember:

1. **In your agent's chat** (Claude Code or Copilot): `/semipilot <what you want>`. Reply `approve` when it shows
   you the summary.
2. **In a terminal tab of your own:** `semipilot go`. Run it again whenever it stops. It always does the next step.

semiPilot picks the size, the risk tier, the models, the effort and the retries. You never name an agent, a
skill or a phase.

---

## Once per machine

```bash
npm i -g @fission-ai/openspec
pipx install git+https://github.com/naneziris/semiPilotPro.git@v9
```

## Once per project

```bash
openspec init --scope project          # pick your chat: Claude Code and/or GitHub Copilot
semipilot init --harness claude        # or --harness copilot (that CLI then runs the loop)
semipilot doctor                       # fix every [!!] line
```

Fill in `AGENTS.md` (or `CLAUDE.md`) and the `checks:` in `.semipilot/config.yaml`: lint, typecheck, tests,
build. Your checks decide what "done" means.

---

## A new feature

```
chat:      /semipilot let users export their workout history as CSV
           → it says "Feature, low risk — one change, run by the loop", drafts it,
             has a fresh critic review it, shows you the scenarios
chat:      approve
terminal:  semipilot go          # answers? it lists the planner's questions: fill them in, then `semipilot go` again
           …the loop builds it…  # medium risk: `semipilot go` asks you to approve the plan once
terminal:  semipilot go          # finished → opens the draft merge request
           read it (`semipilot review <id>` shows what to read first), merge
terminal:  semipilot go <id>     # on the base branch after the merge → archives it
```

## A bug

```
chat:      /semipilot exporting with a date filter still includes older workouts
           → "Bug fix" — its first scenario reproduces the bug and must fail on today's code
chat:      approve
terminal:  semipilot go
```

The same steps as a feature. The loop proves that the bug's test fails before the fix and passes after it.

## A small change (one behaviour, low risk)

```
chat:      /semipilot show the total volume under each workout
           → "Small change, low risk — built here in the chat"
chat:      approve
           → it builds it in the chat: tests first, then the code, then `semipilot verify <id>`
           merge, then `semipilot go <id>` archives it
```

Want the loop anyway? Say "run it in the loop".

## A trivial edit (no behaviour changes)

```
chat:      /semipilot fix the typo "Excercise" on the home screen
           → it just does it and shows you the diff. No change, no ceremony.
```

## A big goal (several features)

```
chat:      /semipilot onboarding: new users pick a program, get a starter catalogue and see today's workout
           → "Goal — 3 changes; catalogue and programs run side by side, the picker waits for both"
             it drafts .semipilot/goals/<goal>/ and the three changes, has each one reviewed,
             and shows you the split
chat:      approve
terminal:  semipilot go          # answer every planner's questions in one sitting, then `semipilot go` again
           …up to 2 changes build at once, each in its own worktree…
terminal:  semipilot go          # after any stop: asks about plans and tasks that wait for you,
                                 # resumes what was paused, starts what is ready
terminal:  semipilot goal status <goal>   # the board: every change, its state, its request
           review and merge the requests in the order shown, `semipilot go <id>` archives each,
           `semipilot goal clean <goal>` removes the worktrees
```

Overnight on a Mac: `caffeinate -i semipilot go`.

---

## Where are we?

| You want to… | Do |
|---|---|
| see everything | `semipilot status` |
| continue whatever is next | `semipilot go` (or `semipilot go <id>`) |
| understand a stop or a result | `/semipilot <id>` in the chat |
| read what the loop built | `semipilot review <id>` |
| send a plan back | `semipilot replan <id> -m "<what to change>"` |
| undo one task | `semipilot rollback <id> T3`, then `semipilot go <id>` |

## What `semipilot go` does for you

| State | `semipilot go` … |
|---|---|
| change approved, not built | asks the planner's questions, then runs the loop |
| questions waiting | tells you which file to answer |
| plan waiting (medium/high risk) | shows where the plan is and asks *approve?* |
| task waiting (high risk) | shows the commit and asks *accept?* |
| quota, login or outage stop | resumes |
| blocked, budget, rejected plan | explains it and asks *resume now?* |
| finished | opens the draft merge request |
| merged (you are on the base branch) | archives the change |
| goal | all of the above for each change, up to `parallel` at once |

## Defaults semiPilot chooses for you

- **Models** (`model_preset: auto`): on Claude Code `opus` plans, critiques and reviews and `sonnet` builds. On
  Copilot CLI it uses the CLI's default unless you set `models:`.
- **Effort** (`effort: auto`): high for planning, critique and review (xhigh at high risk), medium for building
  (high at high risk).
- **Escalation**: a task's last attempt, or the attempt after the same error came back twice, runs on the
  planner's model with more effort. This happens once per task.
- **Parallel**: 2 changes at once in a goal (at most 3), never two that may touch the same files.

Change any of these in `.semipilot/config.yaml`. `semipilot doctor` shows what is in force.
