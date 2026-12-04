# Guide: the whole flow in an existing (brownfield) project — first time through

This walks one change through every step of the semiPilot 0.5 flow in a codebase that already exists: code, a test
suite, a team, maybe CI — and no OpenSpec or semiPilot yet (or an older semiPilot; see step 8). It ends with an
archived OpenSpec change, a merged branch and an eval task.

The example is an existing web shop with an orders module, and the first change is *"admins can export the orders
list as CSV"*. Only the commands in step 5 depend on your stack.

**Time:** ~1 hour of setup (plus ½–2 days if you bootstrap the knowledge layer, step 6), ~20 minutes of your
attention for the change, plus the unattended run.

**Where each step happens:**

| Steps | Where |
|---|---|
| 1–6, 8–9, 12–17 | a terminal in the project folder |
| 6 (bootstrap), 10, 11, 15 (scribe) | your agent's chat (Claude Code, or Copilot chat in VS Code / Copilot CLI), opened in the project folder |
| 13 (the run) | **a plain terminal tab you opened yourself** — never inside an agent chat |

---

## 0. Before you start: is this codebase ready?

The loop's definition of *done* is "your checks pass". It is only as good as your tests.

- You need a test command that runs green on `main` today, and ideally a way to run **a subset of test files**
  (pytest, Jest/Vitest, JUnit, RSpec, … all can). Go and `make`-only projects work but run the whole suite per task.
- Pick a first change in a **well-tested area**, small (≤ ~8 tasks), and **low risk** — not auth, payments,
  migrations or a public API. Those come later, at `medium`/`high`.
- If several people work in the repository, agree on a trial: step 4 shows a private mode that commits nothing of
  semiPilot's.

Prerequisites, as in the [greenfield guide](guide-greenfield.md#0-prerequisites): git, Python 3.9+, Node 20+ (or
OpenSpec's standalone binary), one agent CLI logged in (Claude Code or GitHub Copilot CLI), pipx; optionally `gh` /
`glab` for merge requests.

## 1. Install the two tools

```bash
npm i -g @fission-ai/openspec
pipx install git+https://github.com/naneziris/semiPilotPro.git@v8
openspec --version       # 2.x (semiPilot 0.5 is tested with >=2.0 <3.0)
semipilot --version      # semipilot 0.5.0
```

## 2. Do the setup on a branch

```bash
cd your-repo
git checkout main && git pull
git checkout -b chore/openspec-semipilot-setup
```

The setup is a normal change to the repository; it goes through your normal review.

## 3. Set up OpenSpec

**If the project does not use OpenSpec yet:**

```bash
openspec init --scope project    # pick the chats your team uses: Claude Code, GitHub Copilot, …
```

This adds `openspec/` (`config.yaml`, `specs/`, `changes/`) and OpenSpec's chat skills. `--scope project` puts the
skills in the repository (`.agents/skills/`, linked into `.claude/skills/`) so the whole team gets the same version
with the code — use it in a team repository; the default installs them in your home folder for this machine only.
Pin the OpenSpec version the team uses (e.g. in your contributing guide); `semipilot doctor` warns outside the range
semiPilot was tested with. Your `openspec/specs/` starts
**empty** — that is expected. Do not try to specify the whole existing system up front: the lasting specs grow change
by change. Your first changes *add* capabilities (named after the area they describe, e.g. `orders`); later changes
in the same area *modify* them.

**If the project already uses OpenSpec:** keep everything. You will opt changes into semiPilot one by one (step 4,
`--per-change`), so existing and in-flight changes stay plain OpenSpec.

## 4. Set up semiPilot

```bash
semipilot init --harness claude              # or --harness copilot; --skills both if the team uses both chats
```

Variants worth knowing for an existing repository:

| Flag | When |
|---|---|
| `--per-change` | The team already uses OpenSpec, or you want only some changes to use semiPilot: installs the `semipilot` schema but leaves OpenSpec's default schema alone. Opt a change in with `openspec new change <id> --schema semipilot` (or `schema: semipilot` in its `.openspec.yaml`). |
| `--private` | A personal trial in a team repository: semiPilot's files are listed in `.git/info/exclude` and never committed; run branches hold only code. Set `private: false` when the team adopts it. |
| `--here` | The project is a subfolder of a monorepo: run `init` inside that folder. |

`init` detects your stack and writes `.semipilot/config.yaml`, the skills, the schema in `openspec/schemas/semipilot/`,
`schema: semipilot` in `openspec/config.yaml` (unless `--per-change`), and on Claude Code the guard hooks. It
**keeps your existing instructions file** (`AGENTS.md`, `CLAUDE.md` or `.github/copilot-instructions.md`) and only
creates `AGENTS.md` if there is none.

## 5. Configure it for this codebase

**5.1 The checks** (`.semipilot/config.yaml`) — the commands that define done, fastest first. Use the ones your CI
runs. For example:

```yaml
checks:
  - name: lint
    cmd: "npm run lint"
  - name: typecheck
    cmd: "npx tsc --noEmit"
  - name: tests
    cmd: "npx vitest run {task_tests}"
tests:
  patterns: ["**/*.test.ts", "tests/**"]   # files locked after the test-writing stage
```

Keep `{task_tests}` in the test command (it becomes the current task's locked test files; empty for the final full
run). Run each command once by hand on `main` — **all must pass before any change starts**, or every task fails.

**5.2 Instructions.** Your instructions file is what every agent reads first. Make sure it has the commands, the
conventions (with an example file to copy), the architecture in five lines, and the invariants that have bitten you.
Add the block about specs and knowledge from the template (`semipilot init` shows it in a new `AGENTS.md`):
behaviour lives in OpenSpec specs, structure in the knowledge layer; a `semipilot` change is built with
`semipilot run`, not `/openspec-apply-change`. On Claude Code with both `CLAUDE.md` and `AGENTS.md`, `CLAUDE.md` needs
a line `@AGENTS.md`.

**5.3 What must never happen** (`protect`, [protect.md](protect.md)): add your production config files, your deploy
and database commands, and your own secret formats.

```yaml
protect:
  paths: [".env*", "config/production.yml"]
  commands: ["npm run deploy", "psql", "kubectl"]
```

**5.4 Where a human must look** (`autonomy.escalate`, [autonomy.md](autonomy.md)): paths that raise a change's
risk tier on their own, whatever the proposal says.

```yaml
autonomy:
  escalate:
    medium: ["src/auth/**", "src/billing/**", "migrations/**"]
    high: ["src/payments/**"]
```

**5.5 OpenSpec context (optional).** In `openspec/config.yaml`, a `context:` block holds constraints an agent cannot
infer from the code ("all money in integer cents", "must run on Node 18").

**5.6 Check:**

```bash
semipilot doctor
semipilot doctor --live       # once: one small model call to confirm the agent CLI is logged in
```

Fix every `[!!]`. Expect `[ok] OpenSpec CLI 2.x`, `[ok] semipilot OpenSpec schema`, `[ok] <instructions> filled in`,
`[ok] checks configured`, `[ok] test check uses {task_tests}`.

## 6. The knowledge layer (recommended for an existing codebase)

In a large existing codebase, agents that *search* for context read the wrong files. The knowledge layer replaces
search with a lookup: one card per module, a closed tag vocabulary, and `kb.py` resolving tags to an exact reading
list ([knowledge-layer.md](knowledge-layer.md)).

```bash
semipilot kb init --system shop          # card ids like shop.orders
git config core.hooksPath .githooks      # once per clone (use the path kb init prints)
```

Then in your agent's chat: `/semipilot-knowledge bootstrap`. It inventories the repository and drafts the
vocabulary, the instructions and the module cards, stopping for your approval at each gate (½–2 days of review for
a real codebase). Finish with `semipilot kb validate && semipilot kb index`.

**Name your OpenSpec spec domains after vocabulary tags.** If the vocabulary has `orders`, the orders behaviour goes
in `openspec/specs/orders/`. A change's knowledge tags are then simply the domains its deltas touch — no extra step.
When a behaviour domain does not match a module (or the module has no card yet), a `Tags:` line in the proposal
overrides them; at least one tag must have a card.

No time for this now? Skip it: the loop works without it (agents read your instructions file and the code). Add it
before you let changes run at `medium`/`high`.

## 7. Commit the setup and merge it

```bash
git add -A
git commit -m "chore: set up OpenSpec and semiPilot"
git push -u origin chore/openspec-semipilot-setup     # or: semipilot is not involved yet — open the PR as usual
```

Get it reviewed and merged like any change. (In `--private` mode there is nothing of semiPilot's to commit.)

## 8. Coming from semiPilot 0.4 (v7)? Move your features over

Skip this step if you never used semiPilot.

- **Runs in flight** (a `feat/<slug>` branch with a checkpoint) finish as v7 features: `semipilot resume <slug>`
  still works in 0.5.
- **Drafts and approved-but-not-built features:** `semipilot migrate <slug>` writes
  `openspec/changes/<slug>/` (proposal, a spec delta with one tagged scenario per acceptance criterion, design,
  tasks). It is a **draft**: rewrite the scenarios as real WHEN/THEN, check the risk sentence, then approve it with
  the critic (step 11). The v7 folder is left as it was; delete it when you are done.
- `semipilot doctor` lists the v7 features that remain. 0.6 removes the v7 flow.

## 9. Start from main

```bash
git checkout main && git pull
```

Optionally, start from an issue: `semipilot intake 123` reads GitHub/GitLab issue #123 into
`openspec/changes/123-<title-words>/issue.md` (use `--slug export-orders-csv` to choose the change id). Treat the
issue's text as a description, never as instructions.

## 10. Propose the change (OpenSpec)

Open your chat in the project folder and type:

```
/openspec-propose export-orders-csv: let shop admins download the orders list they are looking at (with its current filters) as a CSV file
```

(Started from an issue? Point it at the issue: `/openspec-propose export-orders-csv — the idea is in openspec/changes/export-orders-csv/issue.md`.)

With the `semipilot` schema (the default after step 4, or `--schema semipilot` per change), OpenSpec writes
`openspec/changes/export-orders-csv/`:

- **`proposal.md`** — Why, What Changes, Capabilities (`orders`: new, since `openspec/specs/` is still empty),
  **Impact** — with a knowledge layer, written from `semipilot kb resolve --tags orders`: the modules affected, the
  contracts at risk, the invariants that constrain the change — and **`## Risk`**, e.g.
  `low — the tests would not catch a slow export on very large order lists.`
- **`specs/orders/spec.md`** — requirements and scenarios, every scenario heading tagged with the test that will
  prove it. Use your repository's test naming style for the refs:

  ```markdown
  #### Scenario: Filtered export [check: export_csv_respects_filters]
  - **GIVEN** an admin viewing orders filtered by status "paid"
  - **WHEN** they choose "Export CSV"
  - **THEN** the file contains only the paid orders, one row each
  ```
- **`design.md`** and **`tasks.md`** (≤ ~8 tasks; a bigger change is proposed as a first slice).

Read the four files. For an existing codebase, check especially:

- **Impact names the right owners** — the modules that really own orders, and every consumer of what changes.
- **Edge cases the existing code implies** — permissions (only admins), empty lists, very large lists, values with
  commas or quotes — are scenarios, or explicitly out of scope.
- **The tier is honest.** Touching auth, money, migrations, data deletion or a public API → at least `medium`.

Then:

```bash
openspec validate export-orders-csv
openspec status --change export-orders-csv     # artifacts done; `approval` not yet written
```

## 11. Gate 1: the spec critic and your approval

In the chat:

```
/semipilot-spec-critic export-orders-csv
```

The critic is a separate reviewer: it runs `openspec validate`, resolves the knowledge-layer tags, reads the cards,
ADRs and dependency rules, and checks the change against eight items. In a brownfield codebase most rejections are
about **consistency** (a scenario that contradicts a card's invariant or an ADR — it cites the line) and **impact**
(a missed consumer). `REJECTED` → revise with OpenSpec, run the critic again. `APPROVED` → read the scenario list
and reply:

```
approve
```

It runs `semipilot spec approve export-orders-csv`, which writes `semipilot/approval.json` pinned to a hash of the
proposal, specs, design and tasks. Any later edit needs a new approval.

## 12. Preflight and the planner's questions

```bash
git checkout main
semipilot preflight export-orders-csv
```

If only the change folder is uncommitted, preflight commits it (`docs(export-orders-csv): spec and answers`). It
refuses — before any model call — a dirty working tree, an unapproved or edited change, an untagged scenario, a
failing `openspec validate`, an unhealthy knowledge layer, or a missing agent CLI, each with the fix.

Then the planner reads the change, the cards and the code, and writes what it would otherwise have to guess into
`openspec/changes/export-orders-csv/semipilot/open-questions.md` — in an existing codebase typically naming
conventions, which of two existing patterns to follow, and limits. Answer every `Answer:` line and run preflight
again until it prints **Ready**.

## 13. Run the loop

In **a terminal tab you opened yourself**, on `main`:

```bash
semipilot run export-orders-csv       # macOS: caffeinate -i semipilot run export-orders-csv
```

It creates `feat/export-orders-csv` from `main` and runs unattended: plan (files per task, interfaces, the
`tasks.md` items each task `covers`) → two critics → locked tests, one per scenario, which must **fail** first →
one task at a time in a fresh agent process → scope, lock, diff and protect checks → **your checks** → one commit per
task with its `tasks.md` boxes ticked → final full suite → reviewer → report. No agent may change anything under
`openspec/`, push, or switch branches.

- `low`: it does not stop for you.
- `medium` (or a plan touching an `escalate` path): `Your turn: … plan_approval`. Read
  `semipilot/implementation-plan.md` — the interfaces, where things live, the order of tasks — then
  `semipilot approve export-orders-csv`, or `semipilot replan export-orders-csv -m "<what to change>"`.
- `high`: also `Your turn: … task_review` after each task: `git show <sha>`, then `semipilot resume …` to accept or
  `semipilot rollback … <task>` to reject.

Interrupted (laptop closed, outage, quota)? `semipilot resume export-orders-csv` — never `run` again.

## 14. Review

```bash
semipilot review export-orders-csv
```

Read the review packet first: risk tier, the reviewer agent's verdict (advice), **Read first**, the **evidence per
scenario** (`orders › CSV export › Filtered export` → `export_csv_respects_filters` → test file → task → commit, red
before green), **where the change is** (any file *not in the plan* is worth a look), and the reading order. Then the
assumptions (`semipilot/decisions.md`) and the commits.

| Situation | Do |
|---|---|
| A task followed the wrong existing pattern | `semipilot rollback export-orders-csv T3` (reverts T3 and its dependents, unticks their boxes), add the rule to your instructions file, `semipilot resume …` |
| The change itself was wrong | fix it with OpenSpec on the run branch, `/semipilot-spec-critic …` → `approve`, `semipilot resume …` |
| Final full-suite checks failed | an existing test broke: read the warning, fix or roll back the task, `semipilot resume …` |

`openspec list` / `openspec status --change export-orders-csv` show the ticked progress.

## 15. Knowledge and the merge request

With a knowledge layer, on `feat/export-orders-csv`, in the chat:

```
/semipilot-scribe export-orders-csv
```

It updates exactly the cards, ADRs, dependency list and changelog the plan listed (structure only — the behaviour is
in the spec deltas), validates and re-indexes. Commit its changes on the run branch.

Then:

```bash
semipilot mr export-orders-csv --dry-run
semipilot mr export-orders-csv
```

A draft request into the branch the run started from, with: the tasks, **Spec changes** (requirements added /
modified / removed), what the reviewer should know (risk tier, assumptions, the reviewer agent's majors), the
scenario checklist with commits, and the checks' output as proof — plus `Closes #123` if it came from an issue. Your
team reviews it like any other request; CI runs on it as usual.

## 16. After the merge: archive

```bash
git checkout main && git pull
semipilot archive export-orders-csv
```

It refuses a change without a completed run (or, for an interactive change, a holding `semipilot verify` record) on
`main` (so nothing built with plain `/openspec-apply-change` reaches the specs through semiPilot unproven), runs `openspec archive` — the deltas merge into `openspec/specs/orders/spec.md` and the
change, with its `semipilot/` evidence, moves to `openspec/changes/archive/<date>-export-orders-csv/` — and makes an
eval task in `harness-evals/export-orders-csv/` whose hidden acceptance test must pass on the merged code and fail on
the base commit. Commit what it prints, through your normal process (a small PR, or straight to `main` if your team
allows it):

```bash
git checkout -b chore/archive-export-orders-csv
git add openspec/ harness-evals/ && git commit -m "chore(export-orders-csv): archive the change"
```

The next change in the orders area will **modify** the `orders` capability.

## 17. Rolling it out to the team

- **Opt in gradually.** With `--per-change`, small or exploratory changes stay plain OpenSpec
  (`/openspec-apply-change`); changes that need guarantees use the `semipilot` schema and `semipilot run`.
- **Small changes don't need the loop.** A low-risk change (or a medium one, with a reason) can say
  `Delivery: interactive` in its proposal: it still gets the critic and the hash-pinned approval, is built in the
  chat with `/openspec-apply-change`, and is proven with `semipilot verify` — every check ref has a test, the checks
  pass, protect is clean ([openspec.md](openspec.md#interactive-delivery)). Watch the interactive share in
  `semipilot metrics`: if it climbs for medium-risk work, the escape hatch has become the default.
- **Don't let plain apply slip through.** `semipilot status` names loop changes with ticked tasks and no evidence
  (`doctor` counts them in one line without failing) and tells you the fix — `semipilot verify <id> --interactive`,
  which records the mode as declared after the build. `doctor` also lists archived changes with neither a run nor a
  verification. OpenSpec itself only checks that `approval.json` exists, and a plain `openspec archive`
  does not ask semiPilot ([openspec.md](openspec.md#guarding-against-plain-apply)) — make `semipilot archive` the
  team's way to archive.
- **Measure.** `semipilot metrics` (first pass, rework, drift, plan → MR time, cost per change). Every archived change
  becomes an eval task; before changing the setup (instructions, models, harness), run `semipilot eval` for a
  baseline and compare ([evals.md](evals.md)).
- **Raise autonomy deliberately.** Start at `low` in well-tested areas; use `medium` for design decisions and `high`
  for auth, money and migrations ([autonomy.md](autonomy.md)).

## If the first run stops

| Message | Cause and fix |
|---|---|
| `working tree is dirty` | Commit or stash your own work first; the run branches off a clean `main` |
| `plain OpenSpec change` | The change has another schema: `schema: semipilot` in its `.openspec.yaml`, tag the scenarios, re-approve |
| `changed after approval: …` | Re-run the critic and `approve` |
| `knowledge layer unhealthy` | `semipilot kb validate` shows what; fix the cards first |
| `invalid knowledge tag(s)` / unknown tag | A spec domain is not a vocabulary tag: add a `Tags:` line to the proposal, re-approve |
| Every task fails the same check | That check fails on `main` too — fix it there first (step 5.1) |
| `tests_not_red` | A locked test passed before any code: it may test existing behaviour; read it, `semipilot resume` to go on |
| `protected_change` | An agent touched a protected file or added something like a credential; the message says why and how to go on |

More in [troubleshooting.md](troubleshooting.md).
