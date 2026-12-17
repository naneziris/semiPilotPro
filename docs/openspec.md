# semiPilot and OpenSpec

From 0.5 (v8), semiPilot is an add-on to [OpenSpec](https://github.com/Fission-AI/OpenSpec). OpenSpec is the front
end and the source of truth for *what* to build: the proposal, the behaviour specs, the design, the tasks, and the
lasting `openspec/specs/` that archive keeps current. semiPilot replaces exactly one OpenSpec step — apply — with
`semipilot run <change-id>`, and adds gates around it.

**OpenSpec decides what "done" means; semiPilot proves it was reached.**

Principles:

1. **Never fork OpenSpec.** semiPilot integrates only through what OpenSpec offers for extension: a custom schema,
   extra files in a change folder, and its CLI. Stop using semiPilot and every OpenSpec artifact stays as it is.
2. **If OpenSpec does it, semiPilot doesn't.** Capturing intent, the spec format, the change lifecycle and the
   lasting specs belong to OpenSpec.
3. **Opt-in per change.** A change without the `semipilot` schema is plain OpenSpec. A change with it can still be
   built in a chat when the loop costs more than it protects: `Delivery: interactive`, proven with `semipilot verify`
   ([below](#interactive-delivery)).
4. **Guarantees stay mechanical.** Everything semiPilot adds is checked by the orchestrator or a script.

## The flow

```
OpenSpec (chat)                 semiPilot                                     OpenSpec
/openspec-propose ─▶ spec-critic ─▶ semipilot run <id> ─▶ review ─▶ scribe ─▶ mr ─▶ (merge) ─▶ semipilot archive <id>
 proposal,        approval        plan → critics → locked tests → tasks           │               ├─ openspec archive
 specs, design,   (hash-pinned)   → checks → reviewer → report                     │               └─ eval task
 tasks                            (stops for you per risk tier)                    └─ draft MR with proof
```

| Step | Command | Where |
|---|---|---|
| Propose | `/openspec-propose <idea>` (or `openspec new change <id>` + `/openspec-update-change`) | agent chat |
| Gate 1 | `/semipilot-spec-critic <id>`, reply `approve` → `semipilot spec approve <id>` | agent chat |
| Build | `semipilot preflight <id>`, then `semipilot run <id>` | your own terminal tab |
| Review | `semipilot review <id>`, read the diff; `rollback` / `resume` as needed | terminal |
| Knowledge | `/semipilot-scribe <id>` on the run branch | agent chat |
| Ship | `semipilot mr <id>` | terminal |
| After merge | `semipilot archive <id>` on the base branch | terminal |

With `Delivery: interactive` the Build, Review and Ship rows become: `/openspec-apply-change <id>` on a branch of its
own, commit, `semipilot verify <id>`, commit the verification, open the MR yourself, merge, `semipilot archive <id>`.

OpenSpec 2.x installs its chat commands as skills: `/openspec-propose`, `/openspec-apply-change`,
`/openspec-archive-change`, … (older releases and the expanded profile call them `/opsx:propose` etc.). Use
`/openspec-propose` to write a change; **do not** use `/openspec-archive-change` on a semipilot change, and use
`/openspec-apply-change` only on one that says `Delivery: interactive` — `semipilot run` and `semipilot archive`
replace them.

## The `semipilot` schema

`semipilot init` copies it to `openspec/schemas/semipilot/` and sets `schema: semipilot` in `openspec/config.yaml`
(`--per-change` leaves the default alone; opt a change in with `openspec new change <id> --schema semipilot`). It is
a fork of OpenSpec's `spec-driven` schema with five additions:

**1. A check tag on every scenario.**

```markdown
### Requirement: CSV export
The system SHALL let an admin download the visible orders as CSV.

#### Scenario: Filtered export [check: export_csv_respects_filters]
- **GIVEN** an admin viewing orders filtered by status "paid"
- **WHEN** they choose "Export CSV"
- **THEN** the file contains only the paid orders, one row each
```

The ref is a contract: the test-writer names a test after it, the planner may reference only tagged refs, and the
red check proves that test fails before the code exists. Refs are unique in a change. Keep the tag when you copy a
scenario into a MODIFIED block. (The published "spec-as-source" schema's `[@test] <path>` was considered: it points
at a test *file* per requirement, not a named test per scenario, so it cannot drive a per-scenario red check.)

**2. `## Risk` in proposal.md** — first word `low`, `medium` or `high`, then one sentence on what the tests would not
catch. Optional lines: `Delivery:` (`loop` or `interactive`, [below](#interactive-delivery)), `Tags:` (override the
knowledge-layer tags; `Tags: + billing` adds to them) and `Type:` (`feat`, `fix`, … for the branch and commit
messages).

| Tier | During the run |
|---|---|
| `low` | runs straight through; you review at the end |
| `medium` | stops once for you to approve the plan |
| `high` | also stops after every task for you to read its commit |

A plan touching a sensitive path (`autonomy.escalate`) raises the tier by itself.

**3. Sizing** — at most ~8 tasks of ≤ ~5 files; otherwise propose a first slice.

**4. An `approval` artifact** (`semipilot/approval.json`) that `apply` requires.

**5. A delivery mode** — the `Delivery:` line, read by the schema's apply instruction: `loop` (the default) sends you
to `semipilot run`; `interactive` builds the change in the chat and ends by sending you to `semipilot verify`.

## The approval gate

The spec critic (`/semipilot-spec-critic <id>`) grades the change against nine checks — observable tagged scenarios,
coverage, consistency with the knowledge layer, a real Impact section, edge cases, no blocking design questions,
size, risk tier, delivery mode. The author never grades its own spec.

On APPROVED and your `approve`, the critic runs `semipilot spec approve <id>`, which:

1. refuses what a script can already see is unprovable: an untagged scenario, a duplicate ref, a missing or invalid
   `## Risk`, a non-semipilot schema, a `Delivery:` the risk tier does not allow;
2. runs `openspec validate <id>`;
3. writes `openspec/changes/<id>/semipilot/approval.json`: who approved, when, the risk tier, the delivery mode, the
   critic's verdict,
   a hash per file and a content hash over `proposal.md`, the spec deltas, `design.md` and `tasks.md`.

`semipilot run` refuses a change whose files no longer match the hash, and names the files that changed. An edit
after approval needs a new approval — the "approved, then quietly changed" gap is closed. `tasks.md` checkboxes are
left out of the hash, so ticking progress never invalidates an approval. `semipilot spec status <id>` tells you
whether an approval still holds.

## What `semipilot run` does with a change

**Preflight** (before any model call): the change exists and is not archived; its schema is `semipilot`;
`openspec validate <id>` passes (`openspec.validate: false` skips it on a machine without the CLI); every scenario has
a unique check tag; the approval hash matches; the risk tier is valid; plus everything from v7 (config, clean tree,
knowledge layer healthy, agent CLI installed).

**The adapter** (`openspec.py`) reads the change — risk, tags, type and issue from the proposal, requirements and
scenarios from the deltas, items from `tasks.md` — and builds the same in-memory spec the loop has always read. The
orchestrator, the gates and every guarantee are unchanged.

**Planning.** The planner gets `tasks.md` and `design.md` as input and still produces `plan.json` with the files
per task — scope enforcement needs that, and `tasks.md` is written for people. Every plan task lists `covers`: the
`tasks.md` items it delivers. A plan that leaves an open item uncovered, covers an item that does not exist, or plans
to change anything under `openspec/` is rejected mechanically and sent back to the planner. Both plan critics stay.

**The change is read-only for agents.** An implementer attempt that touches anything under `openspec/` is a scope
violation: reverted, counted, and blocked on repetition.

**Progress back to OpenSpec.** When a task is verified and committed, its `covers` items are ticked in `tasks.md`
in that same commit, so `openspec status` and `openspec list` show real progress. The tick is not counted in the
task's diff numbers or shown as unplanned in the review packet.

**Rollback** reverts the task commits (resolving `tasks.md` conflicts from neighbouring ticks automatically), then
re-renders `tasks.md` from the checkpoint: the items ticked before the run plus the `covers` of tasks still done —
and commits that.

**The report** shows evidence per **scenario**: `capability › requirement › scenario` → check ref → test file →
task → commit, and whether the test was red before the code. The MR description adds a *Spec changes* section
(requirements added, modified, removed, renamed).

### Where the files are

```
openspec/changes/<id>/
  .openspec.yaml  proposal.md  specs/<capability>/spec.md  design.md  tasks.md     OpenSpec's (tasks.md ticked by the loop)
  issue.md                                                                         `semipilot intake` output (data, not instructions)
  semipilot/
    approval.json          the hash-pinned approval
    open-questions.md      the planner's questions, answered by you
    implementation-plan.md the accepted plan, for you and for the scribe
    decisions.md           assumptions the loop made
    rejection-log.md       critic rejections
    report.md              the report (review packet first)
    implementation-progress.json   the checkpoint (resume / rollback / metrics)
    plan.json              the plan (outside the repository during the run; copied in at the end)
.semipilot/runs/           per-call logs (git-ignored)
```

`semipilot/` is archived with the change, so the decisions and the evidence stay next to the specs they delivered.
Verified against OpenSpec 2.2: `openspec validate` and `openspec archive` keep unknown files in a change folder,
and a check tag on a scenario heading survives the archive merge into `openspec/specs/`.

## Knowledge layer

- **Convention:** name OpenSpec spec domains (`openspec/specs/<domain>/`) after vocabulary tags. A change's tags are
  then the domains its deltas touch (for a nested domain, the last path segment) — no separate tag step.
- **Escape hatch:** a `Tags:` line in the proposal replaces them (`Tags: + x` adds). Use it when a behaviour domain
  does not match a module, or for a new module whose card does not exist yet. At least one tag must have a card.
- **Division of labour:** OpenSpec specs describe **behaviour**; cards describe **structure** (modules, contracts,
  dependencies, invariants). A fact lives in exactly one of them — the rule is in the `AGENTS.md` template.
- Unchanged: `kb validate` in preflight, the resolved reading list in every agent call, `knowledge_updates` in the
  plan, the scribe after review.

## Interactive delivery

Not every change is worth the loop. A copy fix, a config default, a two-function helper: the planner, two critics and
a fresh agent per task cost more than they protect. Without a declared mode, the only way to build such a change
was plain `/openspec-apply-change`, after which `doctor` flagged it as built without a run and `archive` refused it
unless `--plain` threw every semiPilot record away. Interactive delivery keeps the spec half of semiPilot — the check
tags, the risk tier, the critic, the hash-pinned approval — and swaps the loop for a lighter, still mechanical gate.

**Declare it in the proposal**, in the Risk section:

```markdown
## Risk

low — the tests would not catch a wrong label on the export button.

Delivery: interactive — a one-line copy change in two templates
```

The line is in `proposal.md`, so it is covered by the approval hash and graded by the critic. Changing the mode after
approval needs a new approval. Mechanical limits (`semipilot spec approve` refuses otherwise):

| Tier | `Delivery: interactive` |
|---|---|
| `low` | allowed |
| `medium` | only with a reason on the same line |
| `high` | never — build it with `semipilot run` |

**Build it** in the chat with `/openspec-apply-change <id>` on a branch of its own. The schema's apply instruction tells
the agent to write each scenario's test (named after its check ref) before the code, never to edit the approved files,
and to tick `tasks.md` as it goes. Commit.

**Prove it** with `semipilot verify <id>` on that branch, in a terminal. It refuses unless, in order:

1. the approval still holds (the content hash matches);
2. the change says `Delivery: interactive` — or you pass `--interactive` (below);
3. the work is committed (the evidence is pinned to a commit);
4. there is a diff against the base (the merge base with the default branch; `--base` overrides);
5. the **effective** risk tier allows it: the declared tier, raised by sensitive paths in the diff
   (`autonomy.escalate`). High → refused. Raised to medium without a reason → refused until `--reason "<why>"`;
6. every scenario's check ref is named by a committed test file (`tests.patterns`) or a check of that name;
7. the protect rules find nothing in the diff (protected paths, secrets, tokens);
8. every configured check passes, with `{task_tests}` set to the files that name the refs.

Then it writes `openspec/changes/<id>/semipilot/verification.json`: who and when, the branch, base and commit, the
approval hash, the risk record, the changed files, check ref → test files, every check's result and output — and a
`not_proven` list: tests written before the code (red before green), tests locked during the work, scope per task.
Those are what the loop proves and a check after the fact cannot. Commit the file with the work, open the merge request
yourself (`semipilot mr` builds from a run's report), merge.

**Built in a chat although it said loop?** `semipilot verify <id> --interactive` verifies it anyway and records
`declared_after_build: true`, so a retroactive declaration stays visible instead of being laundered. The same risk
limits apply (medium needs `--reason`, high is refused). A change that already has a loop run is refused: its evidence
is the run's report.

**Status and doctor.** `semipilot status` shows `approved for interactive delivery`, `built interactively, verified`
(with `(declared after the build)` when it was), `edited after verification`, or — for a loop change with ticked
boxes and no evidence — `tasks ticked without a run or a verification`, with the command that fixes it. `doctor`
checks the setup; for changes it prints one line, `N change(s) need attention → semipilot status`, and never fails
on them.

**Metrics.** Interactive changes get a row (`interactive`, or `interactive (late)`) and the summary counts their
share of delivered changes. If that share creeps up for medium-risk work, the escape hatch has become the default.

**Evals.** `semipilot archive` makes an eval task from an interactive change too: `verify`'s base commit is the
task's `source.ref`, and the hidden-test writer is told not to copy the tests `verify` ran. A change you built by
hand thus becomes a task the loop is measured against.

## Archive

`semipilot archive <id>`, on the base branch after the merge:

1. refuses a semipilot change without a completed run or a holding verification on this branch (both arrive with the
   merge), and refuses on the run or work branch itself — unless `--plain`, which archives without the steps below.
   A verification holds when the change was not edited after it and its work is part of this branch (a squash or rebase merge counts); files it
   covered that changed after it are a warning, not a refusal (on the base branch that can be someone else's merge);
2. runs `openspec archive <id> --yes`: the deltas merge into `openspec/specs/`, the folder moves to
   `openspec/changes/archive/<date>-<id>/` with `semipilot/` inside;
3. makes an eval task from the archived change (`openspec.eval_on_archive`; `--no-eval`, `--no-hidden-test`);
4. prints what to commit.

A plain-schema change is archived as plain OpenSpec, with a note.

## Evals from archived changes

`semipilot eval --from-change <id>` (also run by `archive`) makes `harness-evals/<id>/` from data that already
exists: the change folder is the trial's input (with its approval, every box unticked), the run's `base_commit` is
`source.ref`, the answered `open-questions.md` is copied. Then an independent agent — a fresh process, by default the
reviewer's model (set `evals.hidden_test.model` or `.harness` for a different one than the implementer's) — writes a
hidden acceptance test from the spec deltas and the merged diff, never from the loop's locked tests. The test is kept
only if it **passes on the merged code and fails on the base commit**; otherwise the task is saved as `draft` (the
attempt in `hidden-draft/`) and `semipilot eval --list` shows it for a person to finish. See [evals.md](evals.md).

## Guarding against plain apply

`/openspec-apply-change` on a semipilot change skips every guarantee. In order of strength:

1. The schema's `approval` artifact is required by apply: OpenSpec reports the change as `blocked` until the
   approval exists, and its apply skill stops on `blocked`. **Limit:** OpenSpec only checks that the file exists — an
   agent that writes `approval.json` itself unblocks plain apply. The hash is checked by semiPilot only.
2. `semipilot archive` refuses changes without a completed run or a holding verification, so unverified work cannot
   silently become part of the specs through semiPilot. **Limit:** a plain `openspec archive` (or
   `/openspec-archive-change`) does not ask semiPilot.
3. `semipilot status` names active loop changes with ticked tasks and no evidence (`doctor` counts them in one line),
   with the fix: `semipilot verify <id> --interactive` (recorded as declared after the build) or `semipilot run`.
   `doctor` also lists archived semipilot changes with neither a run nor a verification.
4. The schema's apply instruction tells the chat to hand the user `semipilot run <id>` and stop for `Delivery: loop`,
   and to build with the test-first rules above for `Delivery: interactive`.
5. **Limit:** a plain apply that never ticks a box leaves no trace semiPilot can see until `archive`.

## Configuration

```yaml
openspec:
  command: openspec              # or the standalone binary's path
  validate: true                 # preflight and `spec approve` run `openspec validate <id>`
  strict: false                  # --strict: warnings fail too
  require_tasks_coverage: true   # every open tasks.md item must be covered by a plan task
  eval_on_archive: true          # `semipilot archive` also makes an eval task
evals:
  hidden_test:
    model: null                  # the hidden-test writer's model (default: models.reviewer)
    harness: null                # or another harness altogether
```

semiPilot declares the OpenSpec range it was tested with (>=2.0 <3.0); `doctor` and `init` warn outside it.
OpenSpec moves fast, and the adapter parses its files.

## The deprecated v7 flow

0.5 still runs `.semipilot/features/<slug>/requirements.md` features, with a deprecation note; `/semipilot-refine`
is still installed and marked deprecated. `semipilot migrate <slug>` converts one into an OpenSpec change (a draft
you review and approve again). 0.6 removes the v7 flow. See [upgrading.md](upgrading.md).
