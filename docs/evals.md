# Harness evals: `semipilot eval`

When you change the coding setup (the instructions file, a skill, a role prompt, a hook, a model per role, or the
knowledge layer), the question is whether the loop got better or worse at real work. Harness evals answer it with
past tasks that have a known good outcome. They test the setup, not your product's own AI evals.

```bash
semipilot eval --new login-redirect      # a task skeleton in harness-evals/login-redirect/
semipilot eval --list                    # every task, and what keeps any of them from running
semipilot eval                           # every task × 3 runs; results in harness-evals/results/
semipilot eval --baseline latest --gate  # compare with the last results; exit 2 on a drop beyond noise
semipilot eval --variant base --variant knowledge-layer   # compare two setups on the same tasks
```

## A task

```
harness-evals/
  evals.yaml                 runs: 3                (optional; also `variants: [base, …]`)
  login-redirect/
    task.yaml
    change/                  an OpenSpec change (semipilot schema): exactly what the loop gets. Or `change: <path>` in task.yaml: an archived change in the project
    open-questions.md        optional: the planner's questions, answered (else the run logs assumptions)
    repo/                    the code before the work
    hidden/                  optional: copied in only after the run (acceptance tests no agent sees)
```

```yaml
# task.yaml
description: "redirect to the page the user came from after login"
source: repo                         # or {git: "../..", ref: "<commit before the work>"}
setup: ["npm ci"]                    # in the copy, before the loop (not timed)
config: {}                           # merged over the project's .semipilot/config.yaml for this task
accept:                              # after the run, with hidden/ copied in: all must exit 0
  - "npx vitest run hidden/login-redirect.test.ts"
timeout_minutes: 60
```

A good task is one change the loop should finish in one run, taken from real past work: the commit before the work
is `source.ref`, the ask is `change/`, and the proof is a test written from the merged result and put in
`hidden/`, so the loop's own test-writer cannot see it. The acceptance commands decide; the loop's own checks
passing is not enough.

## A task from an archived OpenSpec change

Writing tasks by hand is the expensive part of evals. Every change semiPilot builds is prepared as one, without an agent call. It
stays a `draft` until it has a hidden test. Let an independent agent write that test when you want to use it:

```bash
semipilot eval --from-change export-orders-csv      --force   # writes the hidden test (one agent call)
```

```
harness-evals/export-orders-csv/
  task.yaml            source: {git: <repo>, ref: <the run's base commit>}; accept: the hidden test's command;
                       config: {openspec: {validate: false}}; from_change: {id, merged, base, hidden_test_model}
  change: openspec/changes/archive/…   in task.yaml: the archived change is the trial's input (every tasks.md box unticked). `--from-change` copies it into change/ instead
  open-questions.md    the answers the run had
  hidden/              the hidden acceptance test — only if it passed the gate
  hidden-draft/        the rejected attempt, when it did not
```

- **The input** is data that already exists: the change folder, the base commit of the original run, its answered
  questions.
- **The hidden acceptance test** is written by an independent agent — a fresh process, by default the reviewer's
  model (`evals.hidden_test.model`, or `.harness` for another harness; it warns when that is the implementer's model).
  It reads the spec deltas, the proposal and the merged diff, and is told never to copy the loop's locked tests
  (files identical to a locked test are dropped mechanically — that would be circular).
- **The mechanical gate:** the test is kept only if it **passes on the merged code and fails on the base commit**,
  each checked in a fresh clone. A test that passes on both proves nothing; one that fails on both is broken.
  Otherwise the task is saved with `status: draft` and the reason; `semipilot eval --list` shows it, and a trial
  refuses to run it until a person finishes `hidden/` and `accept` and removes `status: draft`.
- `--no-hidden-test` makes the skeleton only (a draft); `--force` replaces an existing task folder.

## A trial

Each trial copies the code into a temporary folder, makes it a fresh repository, writes the trial's config (yours,
then the task's `config`, then the variant's), runs `semipilot run <task> --no-questions` there as a separate
process, copies `hidden/` in and runs `accept`. A trial **passes** when the run stopped `completed` and every
acceptance command passed. Your project is never touched; `--keep` leaves each copy for a look and puts its path
in the results.

Every trial is a full loop run with the configured harness: it costs what a run costs. Five tasks × 3 runs × 2
variants is 30 runs. Run the evals on demand (before merging a change to the setup, before a release), not on every
commit.

## Variants: comparing two setups

A variant is a folder under `harness-evals/variants/<name>/` with any of:

- `config.yaml`: merged over the config (a model per role, `knowledge_layer: {mode: off}`, other checks …)
- `files/`: copied over the code before the run (a knowledge layer's `docs/cards/` and `scripts/kb/`, an old
  wiki, another `CLAUDE.md`)

`base` is the setup as it is. `--variant base --variant with-cards` runs both on the same tasks; the first named is
the reference.

**The knowledge-layer question.** To settle whether the knowledge layer earns its keep, make
`variants/knowledge-layer/files/` hold the cards and `scripts/kb/` of the project the tasks come from, keep
`base` with only `CLAUDE.md` / `AGENTS.md`, and run both. Compare pass rate *and* cost per trial: a layer that does
not raise the pass rate but adds tokens to every call is a cost.

**Comparing harnesses or models.** A variant's `config.yaml` can set `harness:` or `models:`. The results file
records each variant's effective harness and models (`variants`), and every trial's cost normalised to dollars
(`cost_usd_normalized`: dollars when the harness reports them, Claude Code; premium requests ×
`cost.premium_request_usd` on Copilot CLI) so the two can stand side by side. Set `cost.premium_request_usd`
before comparing across harnesses.

**Was it right to drop the planner?** Since 0.9.9 `tasks.md` is the plan when it is complete. In one project the planner and its critic had
been 23% of the cost. To check it on yours: a variant with `openspec: {plan_from_tasks: false}` against `base`, on archived changes.

## Reading the result

```
| task            | base | knowledge-layer |
|---|---|---|
| login-redirect  | 3/3  | 3/3 |
| csv-export      | 1/3  | 2/3 |
| **pass rate**   | **67%** (4/6) | **83%** (5/6) |
| cost per trial  | $1.84 | $2.31 |
| minutes per trial | 11.2 | 12.0 |

- knowledge-layer vs base: +17 points — within noise (±49 points at these run counts): no evidence of a
  difference; add runs or tasks to tell.
```

Agents are not deterministic. With few trials, large differences are chance. The noise margin is the 95% range
for two pass rates measured on that many trials. A difference inside it says nothing yet: add tasks (better) or runs.

## Gates

| Flag | Exit 2 when |
|---|---|
| `--gate` (with `--baseline`) | a variant's pass rate is lower than the baseline's by more than noise |
| `--max-drop N` (with `--baseline`) | a pass rate drops more than N points, noise or not |
| `--fail-below P` | a pass rate is below P % |

"A change that lowers the pass rate doesn't merge" is `semipilot eval --baseline latest --gate` before merging a
setup change. Commit `harness-evals/results/`: they are the history the next comparison needs.
