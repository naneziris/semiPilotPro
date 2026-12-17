# Guide: your first change in an existing (brownfield) project

From a codebase with code, tests and a team, but no semiPilot yet, to a merged, archived change. Steps 0–8 are setup,
once per project. Step 9 is how you work from then on.

The example is an existing web shop with an orders module, and the first change is *"admins can export the orders
list as CSV"*. Only the commands in step 5 depend on your stack.

**Time:** ~1 hour of setup, plus ½–2 days if you bootstrap the knowledge layer (step 6).

Already set up? Go to [shortcut.md](../shortcut.md).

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
pipx install git+https://github.com/naneziris/semiPilotPro.git@v9
openspec --version       # 2.x (semiPilot 0.6 is tested with >=2.0 <3.0)
semipilot --version      # semipilot 0.6.1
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
  still works in 0.6.
- **Drafts and approved-but-not-built features:** `semipilot migrate <slug>` writes
  `openspec/changes/<slug>/` (proposal, a spec delta with one tagged scenario per acceptance criterion, design,
  tasks). It is a **draft**: rewrite the scenarios as real WHEN/THEN, check the risk sentence, then approve it with
  the critic (`/semipilot <slug>` in the chat, then `approve`). The v7 folder is left as it was; delete it when you are done.
- `semipilot doctor` lists the v7 features that remain. 0.7 removes the v7 flow.

## 9. Build the first change

In the chat:

```
You: /semipilot let shop admins download the orders list they are looking at, with its current filters, as a CSV file
AI:  Feature, low risk: one change, run by the loop.
     Drafted openspec/changes/export-orders-csv/
     ✓ proposal.md, specs/, design.md, tasks.md
     ✓ reviewed by a fresh critic: APPROVED
     What will be true when it is done:
       • the file holds only the filtered orders  → export_csv_respects_filters
       • values with commas and quotes survive    → export_csv_escapes_values
       • only admins can export                   → export_csv_requires_admin
     Reply `approve` to approve, or tell me what to change.
```

**Read that list, and the proposal, before you approve.** In an existing codebase, check three things:

- **Impact names the right owners**: the modules that really own orders, and everyone who uses what changes.
- **Edge cases the existing code implies** are in the list or explicitly out of scope: permissions, empty and very
  large lists.
- **The risk tier is honest.** Auth, money, migrations, data deletion or a public API: at least `medium`.

```
You: approve
AI:  Approved. In a plain terminal tab of your own: semipilot go
```

In a terminal tab you opened yourself (not inside the agent chat), on an up-to-date `main`:

```
$ git checkout main && git pull
$ semipilot go
The planner has 2 question(s) before it can start:
  openspec/changes/export-orders-csv/semipilot/open-questions.md

  ← open the file, fill in each `Answer:` line, save
    (typically: which of two existing patterns to follow, naming, limits)

$ semipilot go
plan accepted by critics (round 1, 3 tasks)
red check: every task's locked tests fail before the implementation, as they should
T1 done → 2c699abd (tasks.md 1.1 ticked)
T2 done → 3722839b (tasks.md 1.2 ticked)
T3 done → 69bf4dcb (tasks.md 1.3 ticked)
reviewer: ship — 0 finding(s), 0 blocker(s)
Stopped: finished, every task done  [completed]

$ semipilot review export-orders-csv        # what to read first; then read the diff
```

With a knowledge layer, update its cards now, on the run branch, and commit the result:

```
You: /semipilot-scribe export-orders-csv
```

Then ship it:

```
$ semipilot go
Opened: https://github.com/your-org/shop/pull/412

  ← your team reviews it and CI runs, like any other request; merge it

$ git checkout main && git pull
$ semipilot go
export-orders-csv: merged — archiving it
archived → openspec/changes/archive/2026-12-17-export-orders-csv (openspec/specs/ updated)
```

Commit what it lists, through your normal process. The next change to orders will modify `openspec/specs/orders/`.

| Situation | Do |
|---|---|
| It starts from an issue | `semipilot intake 123`, then in the chat `/semipilot <the id it prints>` |
| It stops for the plan (`medium`, or the plan touches an `escalate` path) | read `implementation-plan.md`, then `semipilot go` asks for your yes; `semipilot replan <id> -m "<what to change>"` sends it back |
| A task followed the wrong existing pattern | `semipilot rollback <id> T3`, add the rule to your instructions file, `semipilot go <id>` |
| The change itself was wrong | fix it on the run branch, `/semipilot <id>` in the chat, `approve`, then `semipilot go <id>` |
| An existing test broke at the end | read the warning, fix or roll back the task, `semipilot go <id>` |

## 10. Rolling it out to the team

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
| `changed after approval: …` | `/semipilot <id>` in the chat, then `approve` again |
| `knowledge layer unhealthy` | `semipilot kb validate` shows what; fix the cards first |
| `invalid knowledge tag(s)` / unknown tag | A spec domain is not a vocabulary tag: add a `Tags:` line to the proposal, re-approve |
| Every task fails the same check | That check fails on `main` too — fix it there first (step 5.1) |
| `tests_not_red` | A locked test passed before any code: it may test existing behaviour; read it, `semipilot go` to go on |
| `protected_change` | An agent touched a protected file or added something like a credential; the message says why and how to go on |

More in [troubleshooting.md](troubleshooting.md).
