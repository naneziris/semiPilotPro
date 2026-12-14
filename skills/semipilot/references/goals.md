# goal.yaml

`.semipilot/goals/<goal-id>/goal.yaml` — the split of one goal into OpenSpec changes. Next to it, `goal.md` holds
what the user wants in their words and what "done" means for the whole goal.

```yaml
goal: onboarding-programs          # = the folder name
title: New users pick a program and are told what to do today
parallel: 2                        # changes at once (default goals.parallel = 2; capped by goals.max_parallel = 3)
budget:                            # optional, for the whole goal; each new change gets a share of what is left
  max_premium_requests: 300        # Copilot CLI
  max_cost_usd: 40                 # Claude Code (or Copilot with cost.premium_request_usd set)
  wall_clock_hours: 10
changes:
  - id: add-exercise-catalogue
    touches: ["src/lib/catalogue/**", "supabase/migrations/**", "tests/catalogue/**"]
  - id: add-program-templates
    touches: ["src/lib/programs/**", "tests/programs/**"]
  - id: add-program-picker
    depends_on: [add-exercise-catalogue, add-program-templates]
    touches: ["src/app/onboarding/**", "src/components/program-picker/**", "tests/onboarding/**"]
```

Rules `semipilot goal check` enforces:

- every change exists in `openspec/changes/<id>/`, uses the `semipilot` schema, is not `Delivery: interactive`, and
  (except with `--draft`) is approved at Gate 1;
- every change has `touches`; dependencies name changes of the goal and contain no circle.

What the scheduler does with it (`semipilot go`):

- asks every change's planner questions first, in your checkout, so you answer them in one sitting;
- starts each change whose dependencies are finished, in its own git worktree under
  `~/.semipilot/worktrees/<repo>/<goal>/<change>`, as an ordinary `semipilot run` — up to `parallel` at once, never
  two whose `touches` overlap;
- a change with one dependency starts from that dependency's finished branch (its request targets that branch); with
  several, from the first, the others merged in (its request targets your base branch);
- rejects a plan that reaches outside the change's `touches` (the planner is told why and plans again);
- pauses everything on a quota, login or outage problem, and starts nothing new once the goal's budget is used.

`semipilot go` again picks up: it asks about plans waiting for approval and tasks waiting for review, resumes what
was paused, and starts what is ready. `semipilot goal status <id>` shows the board; `semipilot goal clean <id>`
removes the worktrees once everything is merged.
