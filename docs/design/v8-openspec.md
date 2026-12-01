# v8 (0.5) — semiPilot for OpenSpec: design, assessment and what was built

2026-12-01. Design record. Status: **built** (branch `v8`, semipilot 0.5.0). Supersedes the v7 front end (refine,
`requirements.md`); keeps the v7 back end.

## Intent (from the proposal)

Teams write their changes with **OpenSpec**: the front end and the source of truth for *what* to build. semiPilot
stops competing with it and becomes an add-on that makes the delivery of an OpenSpec change verifiable and safe to
leave unattended. It replaces exactly one OpenSpec step, apply, and adds gates around it.

**OpenSpec decides what "done" means; semiPilot proves it was reached.**

Principles: never fork OpenSpec (integrate only through a custom schema, project config, extra files in a change
folder and the CLI); if OpenSpec does it, semiPilot doesn't; opt-in per change; guarantees stay mechanical.

The proposal listed eleven changes: (1) a `semipilot` schema, (2) the spec critic + hash-pinned approval,
(3) `semipilot run <change-id>` through an adapter, (4) run artifacts in the change folder, (5) knowledge-layer tags
from spec domains, (6) packet and MR per scenario, (7) `semipilot archive`, (8) evals from archived changes,
(9) guards against plain apply, (10) init/doctor/version pinning/intake, (11) metrics by change id — plus a one-version
transition (`migrate`) and a Phase-0 spike to verify six assumptions first.

## Assessment

**Verdict: the direction is right and the design is mostly sound; build it.** The strongest decision is the
division of labour — OpenSpec owns intent and lasting behaviour specs, semiPilot owns verified delivery — because it
removes the part of semiPilot that was weakest (per-feature requirements nobody read after the merge) and keeps the
part that is its reason to exist (mechanical guarantees). Keeping the planner, with `tasks.md` as input, is correct:
scope enforcement needs a file-level plan, and the eval variant to test dropping it is the right way to decide later.

What the proposal got wrong or left open, found while building (each fixed in 0.5 unless marked *limit*):

1. **Ticking `tasks.md` would have invalidated the approval.** The approval hash covers `tasks.md`, and the loop ticks
   it. → The hash is computed over `tasks.md` with every checkbox emptied: progress is not an edit.
2. **"Rollback unticks the boxes it reverts" is not free.** Reverting a task commit reverts its tick, but ticks of
   neighbouring items sit within git's context lines, so reverting an earlier independent task conflicts. →
   Rollback resolves `tasks.md` conflicts to the current version, then re-renders `tasks.md` from the checkpoint
   (items ticked before the run + `covers` of tasks still done).
3. **Plan fidelity for `tasks.md` belonged in a script, not a critic** (principle 4). → `covers` is validated
   mechanically: every open item covered, no unknown ids; the critic stays for judgement.
4. **Nothing stopped an agent editing the approved change.** Scope tolerance would have let an implementer touch
   `proposal.md` or a spec delta and commit it. → Any change under `openspec/` is a hard scope violation, and plans
   may not list such files.
5. **The hash was checked only at preflight.** A change edited during a run (on the run branch) would have been
   resumed, approved and shipped. → `resume`, plan `approve` and `mr` re-check the approval as it is on the run
   branch.
6. **Intake into `openspec/changes/<slug>/` broke `/openspec-propose`.** `openspec new change` refuses an existing
   folder. → `intake` creates a real change folder (via `openspec new change --schema semipilot`, or the same
   `.openspec.yaml` when the CLI is missing); OpenSpec's propose skill then offers to continue it.
7. **Command names.** OpenSpec 2.x installs its chat commands as skills (`/openspec-propose`,
   `/openspec-apply-change`, `/openspec-archive-change`); `/opsx:*` is the older/expanded naming. Docs use the 2.x
   names.
8. **Check-tag syntax.** The spec-as-source schema's `[@test] <path>` names a test *file* per requirement, not a test
   per scenario, so it cannot drive the per-scenario red check. → Kept `[check: <ref>]` (also v7's syntax, so the
   test-writer and preflight were unchanged).
9. **Approving still happens in a chat** (*limit*). The hash makes the approval tamper-evident after the fact; the
   act of approving is the critic skill's protocol (run `semipilot spec approve` only after the human's `approve`),
   as `status: approved` was in v7. An agent could run the command itself. The schema's approval instruction now
   tells OpenSpec's propose flow to stop before it.
10. **OpenSpec's guard is file existence** (*limit*). `apply` requiring the approval artifact blocks plain
    `/openspec-apply-change` only until something writes `approval.json`; a plain `openspec archive` does not ask
    semiPilot at all (verified: it archived a change with 0/2 tasks done). `semipilot archive` and `doctor` are
    real guards only if the team uses them. Stated plainly in the docs.
11. **The hidden-test writer's independence is partial** (*limit*). Default is the reviewer's model, which may equal
    the implementer's; semiPilot warns and offers `evals.hidden_test.model` / `.harness`. The mechanical gate (pass on
    merged, fail on base) is what makes a kept test trustworthy, not the model choice.
12. **Smaller additions**: duplicate check refs are refused (evidence must name one scenario per test); a change
    with no scenarios (`skip_specs: true`) is refused with a pointer to plain apply or a chore; nested spec domains
    map to their last segment as a tag; private mode keeps the change's `semipilot/` folder local; the knowledge
    tag errors point at spec domains / `Tags:`.

Not done, and why:

- **Ship criterion (build step 7)** — "v8's pass rate not worse than v7's beyond noise, cost not higher" — needs live
  runs of the same eval tasks through both front ends. It cannot be shown in a sandbox; it is the first thing to run
  after merging. Until then 0.5 is unproven on real work.
- **Live run on Palaistra** — likewise needs the real project and a logged-in agent CLI.
- **Assumption 5 (Copilot vs Claude Code invocation)** was checked on the file level only: `openspec init` writes
  the same skills to `.agents/skills/` (Copilot) and symlinks them into `.claude/skills/` (Claude Code), next to
  semiPilot's skills. Schema instructions reach both through `openspec instructions`.
- **Assumption 6 (standalone binary on a locked-down machine)** — `openspec install` exists in 2.2; not tried on such
  a machine. `openspec.command` accepts its path.
- **OpenSpec `rules:` in `openspec/config.yaml`** — the rules live in the schema's instructions instead; `init`
  changes only the `schema:` line of a file the team owns.

## Phase-0 spike (OpenSpec 2.2.0, run while building)

| # | Assumption | Result |
|---|---|---|
| 1 | `validate` and `archive` keep unknown files (`semipilot/`) | **Confirmed.** Both keep them; archive moves the folder whole. Change 4's fallback location was not needed. |
| 2 | A check tag on a `#### Scenario:` heading survives `validate` and the archive merge | **Confirmed**, including `--strict`; the tag is part of the scenario name in `show --json` and in `openspec/specs/`. |
| 3 | A custom artifact can be required by apply and written by something else | **Confirmed.** `apply.requires: [tasks, approval]`; `openspec instructions apply --json` reports `state: blocked` until `semipilot/approval.json` exists, and OpenSpec's apply skill stops on `blocked`. A schema artifact needs a `template`. Completion is file existence only. |
| 4 | JSON output of `status`, `instructions`, `show` | **Available** (`changeName`, `artifacts[].status`, `applyRequires`, `tasks[]` with `done`, `deltas[].requirement.scenarios[]`). The adapter still parses the Markdown so it works without the CLI; the CLI is used for `validate`, `archive` and `new change`. |
| 5 | Invocation from Copilot and Claude Code | Skills `openspec-*` in `.agents/skills/` and `.claude/skills/` (see above). |
| 6 | Standalone binary | `openspec install` exists; not tried on a restricted machine. |

Also found: `openspec new change` refuses an existing folder (→ finding 6); plain `openspec archive` archives a change
with unticked tasks (→ finding 10).

## What was built

| Change | Where | Notes |
|---|---|---|
| 1 Schema | `src/semipilot/openspec_schema/semipilot/` | fork of `spec-driven` 2.2 (MIT, licence kept); validated with `openspec schema validate` |
| 2 Approval gate | `changes.approve`, `semipilot spec approve/status`, `skills/semipilot-spec-critic/` | per-file + content hash; checkboxes excluded |
| 3 Executor | `openspec.py` (adapter), `orchestrator.check_change`, `covers`, ticking in `commit_task`, rollback | the adapter renders the change as the in-memory v7 spec, so the loop is unchanged |
| 4 Artifacts | `Layout.feature_dir` → `openspec/changes/<id>/semipilot/` | archived with the change |
| 5 Knowledge tags | `Change.tags()` | domains (last segment), `Tags:` replaces, `Tags: + x` adds |
| 6 Packet and MR | `review.py` | evidence per scenario; *Spec changes*; the tick is bookkeeping, not "not in the plan" |
| 7 Archive | `changes.archive`, `semipilot archive` | refuses without a completed run / on the run branch; `--plain` |
| 8 Evals | `evals.from_change`, `gate_hidden_test`, `write_hidden_test`, `install_change`; variant harness/models and normalised cost in results | |
| 9 Apply guard | schema `approval` artifact + apply instruction, archive refusal, `doctor` | limits above |
| 10 Init/doctor/intake | `initcmd.install_schema`, `set_default_schema`, `--per-change`; doctor OpenSpec section; tested range >=2.0 <3.0; intake → change folder | `init` never runs `openspec init` |
| 11 Metrics | `metrics.collect` | active and archived changes, keyed by change id |
| Transition | `changes.migrate`, `semipilot migrate`; v7 features still run with a deprecation note | removed in 0.6 |

Tests: `tests/test_openspec.py` (adapter, approval, preflight refusals, the loop on a change for both harnesses,
coverage, scope, ticking, rollback incl. the neighbouring-tick conflict, resume after an edit, MR body, status,
archive, migrate, evals from changes with the real gate, init) and an integration test against the real OpenSpec CLI
(skipped when it is not installed; set `SEMIPILOT_OPENSPEC_CLI` to run it). The whole v7 suite still passes.

## Next

1. Run the ship criterion: the same eval tasks through v7 and v8. If v8 is worse, the scenario format is losing
   information the loop needs — find where before relying on it.
2. A live run on Palaistra with both harnesses.
3. The eval variant "plan straight from `tasks.md`" — drop the planner if the pass rate holds.
4. Candidates left for later, unchanged from the proposal: a bounded review → fix loop with a different-model
   reviewer, the scribe as a loop step, a squash commit, running the loop in CI without production credentials.
