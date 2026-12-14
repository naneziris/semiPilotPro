# Goals — big outcomes, changes side by side

A **goal** is one outcome that is too big for one change: several capabilities, several areas, more than about eight
tasks. semiPilot splits it into OpenSpec changes, you approve the split once, and `semipilot go` runs the changes —
up to `parallel` at once, each in its own git worktree and process, each an ordinary `semipilot run` with every
guarantee of a single run.

```
/semipilot <the goal, in your words>          (chat)  → goal.md, goal.yaml, one change per capability,
                                                         each reviewed by `semipilot spec critique`
approve                                        (chat)  → semipilot spec approve <each>, semipilot goal approve <goal>
semipilot go                                   (terminal) → every planner's questions first, in your checkout
semipilot go                                   (terminal) → the changes build; run it again after any stop
semipilot goal status <goal>                   (terminal) → the board
```

## Where parallelism is allowed — and where not

| | Parallel? | Why |
|---|---|---|
| Tasks inside a change | **never** | they share files and build on each other; scope checks and locked tests assume one agent at a time |
| Changes of one goal | yes, up to `parallel` (default 2, at most `goals.max_parallel` = 3) | each has its own worktree, branch, checkpoint and process |
| Two changes whose `touches` may overlap | **never at the same time** | they run one after the other, dependency or not |
| A change and its dependency | after it | the dependent change starts from the dependency's finished branch |

Parallel runs make the goal finish sooner; they do not make your review faster. Every finished change is one more
draft request to read. That is why the default is 2 and the tiers matter: low-risk changes need only a quick look.

## The files

`.semipilot/goals/<goal>/` (committed):

- `goal.md` — what you want, in your words, and what "done" means for the whole goal.
- `goal.yaml` — the split ([format](../skills/semipilot/references/goals.md)): the changes, `depends_on`, `touches`,
  `parallel`, `budget`.
- `approval.json` — written by `semipilot goal approve`, pinned to a hash of goal.md, goal.yaml and every change. An
  edit to any of them needs a new approval.

Untracked: the scheduler's state in `~/.semipilot/state/<repo>/goal-<goal>/` (`state.json`, one log per change) and
the worktrees in `~/.semipilot/worktrees/<repo>/<goal>/<change>`.

## What the scheduler guarantees

- **Questions first, in one sitting.** Before anything runs, every change's planner asks its questions in your
  checkout. You answer them all, then `semipilot go` again.
- **Every change is a normal run.** Same gates, same tiers, same checks, same review packet. A change at `medium`
  still stops for its plan, at `high` after every task; the other changes go on meanwhile.
- **The split holds.** A change's plan may only list files inside its `touches` (and test files); otherwise the plan
  is rejected and the planner told why — it plans inside, or asks you with `BLOCKED:` to widen `touches`.
- **Stacked branches.** One dependency: the change starts from that dependency's run branch and its request targets
  it. Several: it starts from the first, the others merged in (a conflict stops that change and says so), and its
  request targets your base branch.
- **One budget.** `max_premium_requests`, `max_cost_usd` and `wall_clock_hours` count every change. Each new change
  gets an equal share of what is left among the changes that can still run; nothing new starts once a cap is reached.
- **Infrastructure stops the goal.** A quota, login or outage stop in any change means nothing new starts; the
  running ones finish their current step. `semipilot go` again resumes them.
- **Ctrl-C is safe.** The running changes get the signal, finish their step and can be resumed.

## `semipilot go` on a goal, step by step

1. Checks the approval and that your working tree is clean, records your branch as the base.
2. Asks every planner's questions (first time only). Unanswered → lists the files, exits 3.
3. With a terminal to ask on: for each change waiting for you, asks *approve the plan?* / *accept the task?* /
   *resume now?*; paused ones resume without asking.
4. Starts ready changes — dependencies done, no overlap with a running one, budget left — up to `parallel`.
5. Polls until nothing is running, then prints the board and the next step. Exit 0 when every change is done, 3 when
   something waits for you.

Commands for a single change of a goal (`semipilot approve/resume/review/rollback/replan/mr <id>`) act in that
change's worktree by themselves.

## After the goal

Review the requests in the order the board shows (dependencies first), merge, and on the base branch
`semipilot go <id>` archives each change. `semipilot goal clean <goal>` removes the worktrees and launch branches;
the run branches and commits stay.

## Not in 0.6 (next)

- An integration check after all changes are done (merge every branch in order in a scratch worktree and run the
  checks once more). Until then: the dependent changes already build on their dependencies' code, and your CI runs on
  each request.
- Re-planning the split mid-goal. Edit goal.yaml, approve again; finished changes stay finished.
