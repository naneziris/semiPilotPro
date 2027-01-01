# semiPilot

**Say what you want, approve it once, come back hours later to a request to review.**

An add-on to [OpenSpec](https://github.com/Fission-AI/OpenSpec) that builds software unattended on Claude Code or GitHub
Copilot CLI, and proves what it built. OpenSpec decides what "done" means; semiPilot proves it was reached.

In Claude Code everything happens in the chat ([how](docs/chat.md)):

```
/semipilot what I want      start something, or correct what is open
/semipilot                  where are we, and what is next
```

Or in a terminal, with two things to type:

```
semipilot "what I want"     start something, or correct what is open
semipilot                   continue: whatever is next
```

```
You: semipilot "let users export their workout history as CSV"
AI:  1 question first (Enter = my suggestion):
       1. Which date format should the file use?  [ISO, 2026-05-31]
You: ⏎
AI:  Export the history
       1. Export the history as CSV   low risk   full build
       What will be true when it is done:
         • The file has one row per workout
         • A date filter is respected
     Approve?  y, or type what to change:
You: y
AI:  Building. You can leave; I'll notify you when it is done or needs you.
     …
     Export the history: 1 of 1 change built, all checks pass.
     Review it, merge it, then run `semipilot`:
       https://github.com/you/app/pull/7
```

Bugs, typos and other small, clear things go this way. A feature starts in OpenSpec, and a big one is split there first:
**[the whole pipeline](docs/pipeline.md)**, from an idea to merged code.

## Quick start

```bash
npm i -g @fission-ai/openspec
pipx install git+https://github.com/naneziris/semiPilotPro.git
cd your-project
semipilot init --harness claude      # or --harness copilot
openspec init --tools claude,github-copilot --scope project   # OpenSpec's /openspec-explore and /openspec-propose
```

Confirm the `checks` in `.semipilot/config.yaml`, fill in `AGENTS.md`, write what the product is for in
`docs/problem-statement.md` and how people move through it in `docs/product/journey.md`, commit, and run `semipilot doctor`.

Then, in Claude Code:

```
/openspec-explore the user builds their own workout plan     think it through: the story, where it fits, what is out
/openspec-propose add-own-plans                              OpenSpec writes proposal, specs, design and tasks.md: read them
/semipilot add-own-plans                                     a critic reads it, you approve, semiPilot builds it and opens the request
```

A big feature? Let explore split it, and save each part as a draft change: `openspec view` is then your plan
([how](docs/pipeline.md#1-split-a-big-feature-once)).

For a small, clear fix you can skip OpenSpec: `/semipilot fix the typo on the login page` (or `semipilot "…"` in a terminal).
First time through: **[a new project](docs/guide-greenfield.md)** · **[an existing one](docs/guide-brownfield.md)**.

**Updating from a downloaded zip?** Put it next to your project and run [`update.py`](docs/upgrading.md#from-a-downloaded-zip-no-network-no-pip).
**No GitHub, PyPI or npm on that computer?** Every release has `fde-offline-<version>.zip` on the
[Releases](https://github.com/naneziris/semiPilotPro/releases) page: semiPilot, OpenSpec and the FDE kit, with
`INSTALL-OFFLINE.md`. **Starting with a client?** The [FDE kit](fde-kit/) (discovery and problem-statement skills, `AGENTS.md`,
a quickstart) is the template for the project repo.

## How it works

```
 you                    semiPilot                                                                 you
┌───────────────────┐  ┌──────────────────────┐   ┌───────────────────────────────────────────┐  ┌───────┐
│ OpenSpec          │─▶│ a fresh critic       │─y▶│ plan → critics → locked tests (must fail) │─▶│ read  │
│ /openspec-explore │  │ reads it,            │   │   → tasks → your checks → review          │  │ merge │
│ /openspec-propose │  │ plans the risky part │   │ specs + cards updated → one draft request │  └───┬───┘
└───────────────────┘  └──────────────────────┘   └───────────────────────────────────────────┘      │
    ▲                                              hours, without you                                │
    └─────────────────────────  openspec view: the next draft change  ◀──────────────────────────────┘
```

**OpenSpec decides what to build, semiPilot builds it and proves it.** A new feature starts with OpenSpec's own commands:
`/openspec-explore` thinks it through with you, from what the product is for and how people move through it;
`/openspec-propose` writes the change (`proposal.md`, specs, `design.md`, `tasks.md`), which you read and correct.
`/semipilot <change>` takes it from there, as a **stage**: one approval, one request. The plan for what comes later is kept in
OpenSpec too, as draft changes. For small, clear things semiPilot can also scope and write the change itself. All steps:
[docs/pipeline.md](docs/pipeline.md); what happens inside a stage: [docs/stages.md](docs/stages.md).

| | |
|---|---|
| **Source of truth** | OpenSpec changes and specs, with OpenSpec's file names. Colleagues who use OpenSpec without semiPilot review them as any other change; `tasks.md` is the plan everyone reads. You can stop using semiPilot at any time |
| **Runs on** | Claude Code or GitHub Copilot CLI, chosen per project |
| **Stops for you** | twice: to approve a stage, and to review its request |
| **Only the look** | spacing, sizes, colours: one agent, your checks, and you look at it. Minutes, without specs |
| **Left out, not waited for** | a change that gets stuck is undone and listed; the rest is delivered |
| **Knowledge layer** | one short card per module, written with the code, checked by a script, no extra agent calls |
| **License** | MIT |

## Why

Better models don't fix missing information. Wrong assumptions at the requirements level compound into a large,
coherent, wrong diff; implementation mistakes are cheap and self-correct in a loop. So the human stays at the
**front** (intent, scenarios, approval) and the **back** (review), and leaves the middle to a loop with hard
guardrails. Every guarantee is checked by the program or a script, not requested in a prompt.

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
  `openspec validate`, no approval, or files edited since the approval (the hash no longer matches) is not built.
- **OpenSpec shows real progress.** A `tasks.md` box is ticked only in the commit of the task that delivered it,
  after your checks passed; a rollback unticks it. Once you approved, no agent may change anything under `openspec/`.
- **Tests are locked before code exists — and must fail first.** A changed locked test is reverted and the attempt
  counted; a test that passes before the implementation exists is flagged for you (or halts the run).
- **Nothing risky is built without its plan in front of you.** A medium or high risk change is approved together with its
  plan. One that only turns out to be risky is left out, not waited for. A plan touching a sensitive path raises the
  risk by itself.
- **A stuck change leaves nothing behind in the request.** The branch goes back to where the change started, the request lists it, and what was
  built stays on a branch of its own on your computer.
- **Scope and size.** Files outside the task, files owned by another task, and oversized diffs are reverted or block
  the task.
- **Done means your checks pass** — lint, typecheck, tests, build, as configured — never the agent's opinion. The
  merge request carries their output.
- **Secrets and production stay out of reach.** `protect:` names files no agent may read or change, commands no
  agent may run (deploys, remote databases, forge CLIs) and text that must never be committed (keys). The deny
  rules carry them into every call, and a scan of every change stops the run before such a change is committed
  ([protect.md](docs/protect.md)). In your own Claude Code sessions, `semipilot hooks` holds the same rules.
- **No silent guesses.** Ambiguity becomes a question before you approve, or a logged, reversible decision (`decisions.md`).
- **Outages are not failures.** Transient errors back off and retry without blaming the task. A used-up limit is waited
  for. A lost login pauses, and `semipilot` continues where it stopped.
- **Agents never push.** `git push` is denied to every role. The program pushes the stage's branch after your
  approval and a finished build, never an agent. Nothing is ever merged for you.
- **The reviewer cannot change anything and cannot approve anything.** Read-only, checked after the call; its
  verdict opens the report as advice.

## Documentation

| | |
|---|---|
| [**Start here: the whole pipeline**](docs/pipeline.md) | From an idea to merged code, and how to pick it up again tomorrow |
| [Conversations](shortcut.md) | What semiPilot asks and answers, shown in a terminal |
| [New project](docs/guide-greenfield.md) · [Existing project](docs/guide-brownfield.md) | From nothing to the first merged change, setup included |
| [Stages](docs/stages.md) | What happens between your `y` and the request |
| [Concepts](docs/concepts.md) | Why it works this way, what is enforced, and when not to use it |
| [FDE kit](fde-kit/README.md) · [its quickstart](fde-kit/QUICKSTART.md) | The template for a client repo: discovery to the first merged change |
| [Troubleshooting](docs/troubleshooting.md) · [Upgrading](docs/upgrading.md) · [Changelog](CHANGELOG.md) | |

Reference, when you need it: [configuration](docs/configuration.md) · [commands](docs/cli.md) ·
[install options and files](docs/getting-started.md) · [OpenSpec integration](docs/openspec.md) · [risk and review](docs/autonomy.md) ·
[knowledge layer](docs/knowledge-layer.md) · [protect](docs/protect.md) · [Claude Code and Copilot CLI](docs/harnesses.md) ·
[issues and requests](docs/forge.md) · [reviewing any merge request](docs/review-mr.md) · [skills](docs/skills.md) · [architecture](docs/architecture.md)

Around the work, for later: [chores](docs/chores.md) (one small unattended fix at a time) · [metrics](docs/metrics.md) ·
[evals](docs/evals.md) (does a change to the setup make it better or worse?)

[Security](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [Ideas for later](IDEAS.md)

## Honest limits

- **Not yet proven on long real runs.** The stage flow of 0.7 is tested end to end against the real OpenSpec CLI, real git
  and a *fake* agent and forge. Make your first stage one small change, and stay nearby. Copilot CLI has had less real use
  than Claude Code.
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
- **Opening requests is tested against a fake `gh`/`glab`.** If it fails, semiPilot names the branch and you open it.
- **`protect` is a speed bump, not a vault.** Deny rules, the change scan and the hooks stop the common accidents
  (an agent reading `.env`, deploying, pasting a key). The real protection is a loop machine without production
  credentials ([protect.md](docs/protect.md)). Copilot CLI cannot deny reads by path.
- **Evals cost what runs cost**, and with few tasks most differences are noise; the report says how much
  ([evals.md](docs/evals.md)).
- **The OpenSpec adapter parses OpenSpec's files.** It was verified against OpenSpec 2.4 (`doctor` warns outside the tested
  range). A plain `/openspec-apply-change` or `openspec archive` can still go around semiPilot
  ([openspec.md](docs/openspec.md#guarding-against-plain-apply)).
- **Go and `make`-based projects** run the whole test set for every task (no per-file scoping) — slower, still works.

## Repository layout

```
src/semipilot/          the CLI. stage.py = the flow of a stage; orchestrator.py = the full build of one change;
                        harness.py = Claude Code and Copilot CLI; openspec.py, changes.py = the OpenSpec side;
                        roles/ and prompts/ = what the agents are told
skills/                 three Agent Skills (packaged into the wheel)
bin/                    launchers for running from a download (no pip)
tests/                  everything runs against a fake agent CLI, once per harness
docs/                   documentation; docs/design/ holds the design records
```

What waits for later is in [IDEAS.md](IDEAS.md). What changed over the versions: [upgrading](docs/upgrading.md).
