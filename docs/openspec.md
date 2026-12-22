# semiPilot and OpenSpec

semiPilot is an add-on to [OpenSpec](https://github.com/Fission-AI/OpenSpec). OpenSpec is the source of truth for *what* to
build: the proposal, the behaviour specs, the design, the tasks, and the lasting `openspec/specs/`. semiPilot writes changes in
that format, takes over how they are built and proven, and lets OpenSpec merge the specs once they are. Every file stays valid
OpenSpec, so you can stop using semiPilot at any time.

**OpenSpec decides what "done" means; semiPilot proves it was reached.**

You use a few of OpenSpec's commands: `/openspec-explore`, `/openspec-propose` and `openspec view`
([the whole pipeline](pipeline.md)). For small, clear things you need none of them. This page is for when you want to know what is
going on underneath.

**Command names.** OpenSpec 2 installs its chat commands as skills: `/openspec-explore`, `/openspec-propose`,
`/openspec-apply-change`. OpenSpec 1 and some messages call them `/opsx:explore`, `/opsx:propose` and `/opsx:apply`.

1. **Never fork OpenSpec.** semiPilot uses only what OpenSpec offers for extension: a custom schema, extra files in a change
   folder, and its CLI.
2. **If OpenSpec does it, semiPilot doesn't.** The format, validation, and merging deltas into the specs are OpenSpec's.
3. **Opt-in per change.** A change without the `semipilot` schema is plain OpenSpec and is left alone.
4. **Guarantees stay mechanical.** Everything semiPilot adds is checked by a script.

## The `semipilot` schema

`semipilot init` copies it to `openspec/schemas/semipilot/` and sets `schema: semipilot` in `openspec/config.yaml`. It is
OpenSpec's `spec-driven` schema with five additions:

**1. A check tag on every scenario.**

```markdown
### Requirement: CSV export
The system SHALL let an admin download the visible orders as CSV.

#### Scenario: Filtered export [check: export_csv_respects_filters]
- **GIVEN** an admin viewing orders filtered by status "paid"
- **WHEN** they choose "Export CSV"
- **THEN** the file contains only the paid orders, one row each
```

The test that proves the scenario carries that name. In a full build it must fail before the code exists.

**2. `## Risk` in proposal.md**: `low`, `medium` or `high`, then one sentence on what the tests would not catch
([autonomy.md](autonomy.md)). Optional lines: `Type:` (`feat`, `fix`, … for commit messages) and `Tags:` (overrides the
knowledge areas; `Tags: + billing` adds one).

**3. Sizing**: at most about 8 tasks of about 5 files.

**4. An `approval` artifact**, `semipilot/approval.json`, which OpenSpec's own apply requires too.

**5. `Delivery: interactive — <why>`** marks a light build. Without the line it is a full build. Allowed for low risk, for medium
only with a reason, never for high.

## The approval

Your `y` writes `openspec/changes/<id>/semipilot/approval.json` for every change of the stage: who, when, the risk, and a hash
of `proposal.md`, the spec deltas, `design.md` and `tasks.md`. A change whose files no longer match is not built. The boxes in
`tasks.md` are left out of the hash, so progress never breaks an approval.

Before that, scripts refuse what can be seen to be unprovable (an untagged scenario, a ref used twice, no risk,
`openspec validate` failing) and a fresh critic grades the change against nine checks: observable scenarios, coverage,
consistency with the code, a real Impact section, edge cases, no open design question, size, risk, delivery.

## During the build

- **The change is read-only for agents.** Touching anything under `openspec/` is undone and counts as a failed attempt.
- **Progress is real.** Every plan task names the `tasks.md` items it delivers. They are ticked in that task's commit, after your
  checks passed, so `openspec list` shows the truth. A plan that leaves an item out is sent back.
- **Evidence per scenario.** The report lists scenario → test → task → commit, and whether the test was red first.

## Archive

When a change is built, `openspec archive` runs **on the stage's branch**, before the request is opened: the deltas merge into
`openspec/specs/`, and the change moves to `openspec/changes/archive/<date>-<id>/` with its evidence in `semipilot/`. Your merge
brings code and specs together, and there is no step after it. A change that could not be built is not archived.

Each archived change also becomes a task in `harness-evals/` ([evals.md](evals.md)), without an agent call.

## Knowledge layer

Cards say how the code is built (modules, contracts, invariants); specs say what it does. A fact lives in one of them. Spec
domains (`openspec/specs/<domain>/`) are named like the tags of the [knowledge layer](knowledge-layer.md), so a change's tags are
simply the domains it touches.

## A project that already uses OpenSpec

Keep everything. `semipilot init --per-change` installs the schema but leaves your default alone; what `semipilot "…"` writes uses
the `semipilot` schema anyway. Changes your team has in progress stay plain OpenSpec, and `semipilot status` lists them as that.

Colleagues who use OpenSpec without semiPilot review semiPilot's changes like their own: the same files with the same names
(`proposal.md`, `specs/<capability>/spec.md`, `design.md`, `tasks.md`), written by following OpenSpec's propose workflow
(`openspec status` and `openspec instructions <artifact>` for each file). The `semipilot` schema adds to them only what it
checks mechanically: a `## Risk` section, a `[check: <test>]` tag on every scenario, and the approval. `tasks.md` is the plan
for everyone; semiPilot's extras live in the change's `semipilot/` folder. With `openspec init --tools claude,github-copilot
--scope project` the team also has `/openspec-explore` and `/openspec-propose`.

## A change you wrote yourself

The usual way: `/openspec-explore`, `/openspec-propose <name>`, then `/semipilot <name>` (or `semipilot <name>` in a terminal). That
makes it a stage of one change: critic, risky plan, your approval, build, review, request, as for a change semiPilot wrote.

Step by step instead, with OpenSpec's chat commands or by hand, using the `semipilot` schema:

```bash
openspec new change export-orders --schema semipilot     # then write the files
semipilot spec critique export-orders                    # the critic's verdict
semipilot spec approve export-orders                     # your approval
semipilot go export-orders                               # build it; again after every stop and after the merge
```

### Interactive delivery

A change that says `Delivery: interactive` can also be built in a chat, on a branch of its own, and proven afterwards:
`semipilot verify <id>` refuses unless the approval holds, the work is committed, the risk allows it (sensitive paths in the diff
raise it), every check ref is named by a test, nothing protected was touched and every check passes. Then it writes
`semipilot/verification.json`. Commit it with the work; after the merge `semipilot go <id>` archives the change. This is also how
a light build of a stage is proven.

Built in a chat although it said full build? `semipilot verify <id> --interactive` accepts it and records
`declared_after_build: true`.

## Guarding against plain apply

`/openspec-apply-change` on a semipilot change skips every guarantee. You need OpenSpec's chat commands for
explore and propose, so the project has apply too. What guards it:

1. OpenSpec reports the change as `blocked` until the approval exists. **Limit:** it only checks that the file exists.
2. `semipilot archive` refuses a change without a completed build or a verification. **Limit:** a plain `openspec archive` does not
   ask semiPilot.
3. `semipilot status` names changes with ticked tasks and no evidence, with the command that fixes it.
4. The schema tells the chat agent to stop and hand over to `/semipilot <change>`.

## Versions

Tested with OpenSpec 2.4; the supported range is >=2.0 <3.0, and `doctor` warns outside it. OpenSpec moves fast, and the adapter
reads its files. Settings: [configuration.md](configuration.md#openspec).
