# semiPilot

**An add-on to [OpenSpec](https://github.com/Fission-AI/OpenSpec) that makes the delivery of a change verifiable and
safe to leave unattended — on GitHub Copilot CLI or Claude Code.**

OpenSpec decides what "done" means; semiPilot proves it was reached.

You write the change with OpenSpec — proposal, behaviour specs, design, tasks. semiPilot adds a check tag to every
scenario and a risk tier, has a separate critic grade the change, and records your approval pinned to a hash of the
files. Then, instead of `/openspec-apply-change`, `semipilot run <change>` plans the work, writes locked tests first
(one per scenario, and they must fail before the code exists), implements one small task at a time in a fresh agent
process, runs *your* checks after every attempt, ticks the change's `tasks.md` as each task is verified, has a
read-only reviewer grade the result, and leaves you a branch, a review packet with evidence per scenario, and a list
of every assumption it made. After the merge, `semipilot archive` lets OpenSpec merge the deltas into the lasting
specs — and turns the change into a harness eval.

```
 OpenSpec (chat)              semiPilot                                                   OpenSpec
┌──────────────────┐ approve ┌───────────────────────────────────────────────────────┐   ┌──────────────────┐
│ /openspec-propose│────────▶│ semipilot run <id>                                     │──▶│ semipilot archive│
│ /semipilot-spec- │ (hash-  │ plan → 2 critics ─●─ locked tests (red first)          │   │ → openspec       │
│      critic <id> │ pinned) │ → T1 ─○─ T2 ─○─ … → full suite → reviewer → report     │   │   archive        │
└──────────────────┘         │ each task: fresh agent → scope/lock/diff → your checks │   │ → eval task      │
  proposal (## Risk)         │ → commit + tasks.md ticked                              │   └──────────────────┘
  specs: #### Scenario:      └───────────────────────────────────────────────────────┘     review · scribe · mr
     … [check: <test>]         ● medium + high risk: you approve the plan    ○ high risk: you read each task
```

**The easy way (0.6):** you never have to remember the steps above. In your agent's chat, `/semipilot <what you
want>` decides the path — a direct edit, a small change built in the chat, a bug fix, a feature, or a **goal** of
several changes that run side by side — drafts it, has a fresh critic review it, and asks for your `approve`. In a
terminal, `semipilot go` does whatever is next, and you run it again whenever it stops. Models, effort and retries
are chosen for you. On one page: **[shortcut.md](shortcut.md)**.

Separately, `semipilot chore` makes **one small fix per run** (a lint finding, an anti-pattern) with nobody
watching, and keeps it only if a purely mechanical gate passes.

| | |
|---|---|
| **Front end** | OpenSpec (`/openspec-propose`, the `semipilot` schema) — the source of truth for *what* to build |
| **Runs on** | GitHub Copilot CLI or Claude Code (headless), chosen per project |
| **Opt-in** | Per change: a change without the `semipilot` schema is plain OpenSpec |
| **Entry points** | `/semipilot` in the chat, `semipilot go` in the terminal — [shortcut.md](shortcut.md) |
| **Goals** | Several changes of one outcome, side by side in worktrees (default 2 at once), one shared budget — [goals](docs/goals.md) |
| **Models & effort** | Per role, `auto` from the role and the risk tier; the last attempt of a task escalates to a stronger model |
| **Autonomy** | Per change: `## Risk` low / medium / high decides where the run stops for a human; the plan's paths can raise it |
| **Knowledge layer** | Optional: module cards + a closed vocabulary + `kb.py`; tags are the spec domains a change touches |
| **Install** | `pipx`, or a plain download with no pip at all; OpenSpec via npm or its standalone binary |
| **License** | MIT |

## Why

Better models don't fix missing information. Wrong assumptions at the requirements level compound into a large,
coherent, wrong diff; implementation mistakes are cheap and self-correct in a loop. So the human stays at the
**front** (intent, scenarios, approval) and the **back** (review), and leaves the middle to a loop with hard
guardrails.

OpenSpec is now how teams write the front: a standard the team already knows, with specs that outlive the change.
semiPilot stopped competing with it. It replaces exactly one OpenSpec step — apply — and adds gates around it, and
everything it adds is checked by the orchestrator or a script, not requested in a prompt. Stop using semiPilot and
every OpenSpec artifact stays as it is.

## Quick start

```bash
npm i -g @fission-ai/openspec                        # or the standalone binary: openspec install
pipx install git+https://github.com/naneziris/semiPilotPro.git@v9
cd your-repo
openspec init --scope project                        # pick your chats (Claude Code, GitHub Copilot, ...)
semipilot init --harness claude                      # or --harness copilot; installs the semipilot schema + skills
semipilot doctor                                     # tells you what is still missing
```

Then, for anything you want built:

```
chat:      /semipilot <what you want, in your words>     → it drafts, gets it reviewed, shows you one summary
chat:      approve
terminal:  semipilot go                                  → run it again whenever it stops
```

What that does underneath, per change (you can still run every step by hand):

1. **Propose** — in your agent's chat: `/openspec-propose let admins export orders as CSV`. With the `semipilot`
   schema it writes `proposal.md` (with `## Risk`), spec deltas whose every scenario names its test
   (`#### Scenario: Filtered export [check: export_csv_respects_filters]`), `design.md` and `tasks.md`.
2. **Gate 1** — `/semipilot-spec-critic <id>`; on APPROVED reply `approve`. It runs `semipilot spec approve <id>`,
   which pins your approval to a hash of the change. Any later edit needs a new approval.
3. **Run** — in a terminal tab of your own, on your base branch: `semipilot run <id>`. It validates the change with
   OpenSpec, asks the planner's questions (answer inline, run again), then builds on `feat/<id>`. At `medium` or
   `high` risk it stops for you (`semipilot approve <id>`; at `high` also `semipilot resume <id>` after each task).
   Interrupted? `semipilot resume <id>` — never `run` again.
4. **Review** — `semipilot review <id>`: what to read first, evidence per scenario (scenario → test → task →
   commit, red before green), the reviewer's rubric. Wrong assumption → `semipilot rollback <id> T3` (its tasks.md
   boxes are unticked too), then `semipilot resume <id>`.
5. **Ship** — `/semipilot-scribe <id>` if you keep a knowledge layer, then `semipilot mr <id>`: a draft request with
   the spec changes, the packet and the checks' output as proof.
6. **Archive** — after the merge, on the base branch: `semipilot archive <id>`.

Small, low-risk change? Add `Delivery: interactive` to the proposal's Risk section: steps 1–2 stay, you build it in
the chat with `/openspec-apply-change <id>`, prove it with `semipilot verify <id>` (every check ref has a test, the
checks pass, protect is clean), merge and archive. Never for high risk; medium needs a reason
([details](docs/openspec.md#interactive-delivery)).

Step-by-step, first time through: **[greenfield project](docs/guide-greenfield.md)** ·
**[existing (brownfield) project](docs/guide-brownfield.md)**. How the integration works:
**[docs/openspec.md](docs/openspec.md)**.

| Step | Where |
|---|---|
| `/openspec-propose`, `/semipilot-spec-critic`, `/semipilot-scribe` | your agent's chat |
| `spec`, `preflight`, `status`, `review`, `rollback`, `intake`, `mr`, `verify`, `archive`, `metrics`, `hooks` | chat or terminal |
| `run`, `resume`, `approve`, `replan`, `chore`, `eval` | **a plain terminal tab** — they run for a long time and start their own agents |

No pip on the machine? Download the branch as a ZIP, unzip, and run `bin/semipilot` (or `bin\semipilot.cmd`) —
details in [getting started](docs/getting-started.md#install-without-pip).

## What it guarantees

Verified by the orchestrator after every agent call, or built into the command line — not requested in a prompt:

- **Fresh session per call.** Resume/session flags are refused; so are flags that bypass permission rules.
- **Least privilege per role.** Planner and critics get read-only tools; test-writer and implementer can edit and run
  commands. A deny list in each harness's own permission rules blocks `git push`, `commit`, `reset`, branch
  switching, package installs and web tools. It matches command prefixes — a seatbelt, not a sandbox
  ([details](docs/harnesses.md#permissions), [SECURITY.md](SECURITY.md)) — so the checks below verify the effect.
- **The run branch stays checked out.** An agent that switches branches halts the run; no reset ever touches another
  branch.
- **Every scenario is provable, and the approval is real.** A change with an untagged scenario, a failing
  `openspec validate`, no approval, or files edited since the approval (the hash no longer matches) is refused
  before any model call.
- **OpenSpec shows real progress.** A `tasks.md` box is ticked only in the commit of the task that delivered it,
  after your checks passed; a rollback unticks it. No agent may change anything under `openspec/`.
- **Tests are locked before code exists — and must fail first.** A changed locked test is reverted and the attempt
  counted; a test that passes before the implementation exists is flagged for you (or halts the run).
- **A person looks where the tier says so.** `medium` and `high` features cannot get past the plan without
  `semipilot approve`; `high` cannot start the next task without `semipilot resume`. A plan touching a sensitive
  path raises the tier by itself.
- **Scope and size.** Files outside the task, files owned by another task, and oversized diffs are reverted or block
  the task.
- **Done means your checks pass** — lint, typecheck, tests, build, as configured — never the agent's opinion. The
  merge request carries their output.
- **Secrets and production stay out of reach.** `protect:` names files no agent may read or change, commands no
  agent may run (deploys, remote databases, forge CLIs) and text that must never be committed (keys). The deny
  rules carry them into every call, and a scan of every change stops the run before such a change is committed
  ([protect.md](docs/protect.md)). In your own Claude Code sessions, `semipilot hooks` holds the same rules.
- **No silent guesses.** Ambiguity becomes a logged, reversible decision (`decisions.md`) or a `BLOCKED:` question.
- **Outages are not failures.** Transient errors back off and retry without blaming the task; auth and quota halt
  immediately; a circuit breaker stops a long outage; `resume` continues where it stopped.
- **Agents never push.** `git push` is denied to every role. A branch leaves the machine only through
  `semipilot mr` (or the two settings that ask for it), and then the program pushes, not an agent.
- **The reviewer cannot change anything and cannot approve anything.** Read-only, checked after the call; its
  verdict opens the report as advice.

## Documentation

| | |
|---|---|
| [Shortcut](shortcut.md) | Every flow on one page: feature, bug, small change, trivial edit, goal |
| [Goals](docs/goals.md) | Big outcomes as several changes side by side: the split, the scheduler, its guarantees |
| [Greenfield guide](docs/guide-greenfield.md) | The whole flow, step by step, in a new project — first time through |
| [Brownfield guide](docs/guide-brownfield.md) | The whole flow, step by step, in an existing project — first time through |
| [OpenSpec integration](docs/openspec.md) | The schema, check tags, the approval hash, tasks.md ticking, archive, guarding against plain apply |
| [Getting started](docs/getting-started.md) | Install, set up a project, build the first change |
| [Concepts](docs/concepts.md) | The flow, the gates, the artifacts, the guarantees, and when not to use it |
| [Autonomy](docs/autonomy.md) | Risk tiers, plan approval and per-task review, the red check, the reviewer agent, the review packet |
| [Chores](docs/chores.md) | One small unattended fix per run: setup, the gate, scheduling |
| [Issues and merge requests](docs/forge.md) | `semipilot intake` and `semipilot mr` with `gh` / `glab` |
| [Harnesses](docs/harnesses.md) | Copilot CLI vs Claude Code: setup, permissions, errors, cost, switching |
| [Skills](docs/skills.md) | The five skills, how each harness loads them, plugin install |
| [Knowledge layer](docs/knowledge-layer.md) | Cards, vocabulary, `kb.py`, bootstrap, enforcement |
| [Configuration](docs/configuration.md) | Every key in `.semipilot/config.yaml` |
| [CLI reference](docs/cli.md) | Every command, flag and exit code |
| [Architecture](docs/architecture.md) | How the engine works, and how to add a harness |
| [Troubleshooting](docs/troubleshooting.md) | Common failures and what to do |
| [Protect](docs/protect.md) | The rules that must hold: secrets, deploy commands, credentials in diffs — deny rules, change scan, Claude Code hooks |
| [Harness evals](docs/evals.md) | `semipilot eval`: does a change to the setup make the loop better or worse? |
| [Metrics](docs/metrics.md) | `semipilot metrics`: first pass, rework, drift, plan → MR time per feature |
| [Upgrading](docs/upgrading.md) | What changed in 0.6 (v9), 0.5 (v8), 0.4 (v7), 0.3 (v6) and 0.2 (v5), and how to migrate |
| [Changelog](CHANGELOG.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md) | |

## Honest limits

- **Your tests are the ceiling.** The definition of done is "your checks pass". Weak tests produce confidently
  wrong code. Use the loop for well-specified features in areas with a real test suite.
- **Error strings drift.** Failure classification matches each CLI's error text by regex. Claude Code's patterns
  come from its documented messages; Copilot CLI's are seeded and not verified against every version. Calls
  classified `unknown` are logged — add their signature to `failure_patterns` ([how](docs/troubleshooting.md)).
- **A reviewer agent is not a review.** It shares the blind spots of the agents whose work it grades. It makes
  your reading faster; it does not replace it. If nobody reads what the loop builds, nobody understands the system
  a few months on — with the tests green the whole way.
- **Cost is real.** Every loop call starts a full agent session. The report shows calls and minutes per role, plus
  what the CLI reports: dollars on Claude Code; premium requests and tokens on Copilot CLI, read from its session
  files — that reading has not been verified against a live Copilot CLI yet ([configuration](docs/configuration.md#cost)).
  Budgets cap iterations, wall-clock time and, optionally, spend.
- **`intake` and `mr` are tested against a fake `gh`/`glab`**, not a live forge. Use `--dry-run` first.
- **`protect` is a speed bump, not a vault.** Deny rules, the change scan and the hooks stop the common accidents
  (an agent reading `.env`, deploying, pasting a key). The real protection is a loop machine without production
  credentials ([protect.md](docs/protect.md)). Copilot CLI cannot deny reads by path.
- **Evals cost what runs cost**, and with few tasks most differences are noise; the report says how much
  ([evals.md](docs/evals.md)).
- **The OpenSpec adapter parses OpenSpec's files.** It was verified against OpenSpec 2.2 (`doctor` warns outside
  the tested range). OpenSpec's `apply`-requires-approval is a file-existence check: plain `/openspec-apply-change`
  or a plain `openspec archive` can still go around semiPilot — `semipilot archive` refuses unverified changes and
  `semipilot status` names them, but only if people use them. Changes meant to be built in a chat say
  `Delivery: interactive` and are proven with `semipilot verify` instead: lighter evidence than a run (no
  red-before-green, no per-task scope), stated as such in the record ([openspec.md](docs/openspec.md#guarding-against-plain-apply)).
- **Go and `make`-based projects** run the whole test set for every task (no per-file scoping) — slower, still works.

## Repository layout

```
src/semipilot/          the CLI and the orchestrator (harness.py = the adapters; roles/ = the loop's role prompts;
                        risk.py, review.py, usage.py, forge.py, chore.py = the 0.3 additions; guard.py, hooks.py,
                        metrics.py, evals.py = the 0.4 additions; openspec.py (the adapter), changes.py and
                        openspec_schema/ (the `semipilot` OpenSpec schema) = the 0.5 additions)
skills/                 the Agent Skills pack (single source of truth; packaged into the wheel)
.claude-plugin/         plugin manifests, so the skills can be installed as a plugin (Claude Code and Copilot CLI)
bin/                    launchers for running from a download (no pip)
tests/                  the orchestrator suite runs once per harness against a fake agent CLI; forge tests use a
                        fake gh/glab and a local bare remote
docs/                   documentation; docs/design/ holds the design records
```

The previous, step-by-step manual pipeline is on the `v3` branch; `v4` is the first CLI-only version; `v5` made it
harness-neutral; `v6` (0.3) added risk tiers, the review gate, cost reporting, chores and the forge commands
([why](docs/design/v6-loops-and-factories.md)); `v7` (0.4) added `protect`, the Claude Code hooks, check output in
merge requests, metrics and harness evals ([why](docs/design/v7-playbook-assessment.md)); `v8` (0.5)
made semiPilot an add-on to OpenSpec ([design and assessment](docs/design/v8-openspec.md)); `v9` (this branch, 0.6) adds
`/semipilot`, `semipilot go`, goals with changes side by side, effort per role and escalation on retry.
