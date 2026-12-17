# Getting started

The reference page: install options, what `init` writes, and every step as a separate command.

Just want to build something? **[shortcut.md](../shortcut.md)** shows each flow as a short conversation. First time
through, setup included: **[greenfield](guide-greenfield.md)** (a new project) or **[brownfield](guide-brownfield.md)**
(an existing one).

## Prerequisites

- **git** and **Python 3.9+**
- **OpenSpec** — `npm i -g @fission-ai/openspec` (Node 20+), or on a machine without Node or pip the standalone
  binary (`openspec install`, from a machine that has it, or the release download); then point
  `openspec.command` at it ([openspec.md](openspec.md))
- **One agent CLI for the loop**, logged in:
  - GitHub Copilot CLI — `copilot`, then `copilot login` ([install](https://docs.github.com/copilot/how-tos/use-copilot-agents/use-copilot-cli)), or
  - Claude Code — `claude`, then `/login` once ([install](https://code.claude.com/docs))
- **A chat for the interactive steps** (propose, Gate 1, scribe): VS Code Copilot chat, Copilot CLI, or Claude Code — any of them can use
  the skill pack.
- A project with an automated test suite. The loop is only as good as your checks.

## Install

```bash
pipx install git+https://github.com/naneziris/semiPilotPro.git@v9
semipilot --version
```

### Install without pip

The tool is pure Python and bundles its one runtime dependency, so a plain copy of the files runs as-is:

1. Download the `v9` branch as a ZIP (GitHub → Code → Download ZIP, or
   `https://github.com/naneziris/semiPilotPro/archive/refs/heads/v9.zip`) and unzip it anywhere. Keep the folder
   whole: `bin/`, `src/` and `skills/` belong together.
2. Run `bin/semipilot` (macOS/Linux) or `bin\semipilot.cmd` (Windows). Put `bin/` on your PATH if you can. If you
   cannot change PATH, call the launcher by its full path (`~/tools/semiPilotPro-v9/bin/semipilot doctor`) or add a
   shell alias (`alias semipilot=~/tools/semiPilotPro-v9/bin/semipilot`).

Nothing is installed and nothing is written outside the folder; deleting the folder uninstalls it. Without the
`jsonschema` package the plan is validated by shape only; pip/pipx installs get the full JSON-schema check.

## Set up a project

```bash
cd your-repo
openspec init --scope project          # once: OpenSpec's folders and its chat skills, in the project (pick Claude Code / GitHub Copilot)
semipilot init --harness claude        # or --harness copilot
```

OpenSpec is a prerequisite: `semipilot init` does not run `openspec init` for you. Without OpenSpec it sets up the
deprecated requirements.md flow and tells you so.

`--harness` picks the agent CLI that runs the unattended loop. Without it, `init` keeps the harness already in
`.semipilot/config.yaml`, else picks the only agent CLI on your PATH, else `copilot`.

`init` writes, and never overwrites:

| File | What it is |
|---|---|
| `.semipilot/config.yaml` | The one file you edit: `harness`, the `checks` that define done (detected from your stack), test patterns |
| `.semipilot/.gitignore` | Keeps per-call logs out of git |
| `.claude/skills/semipilot-*/` or `.agents/skills/semipilot-*/` | The [skill pack](skills.md), where your chat finds it |
| `AGENTS.md` | One page of instructions every agent reads first — only created if you have no instructions file yet |
| `openspec/schemas/semipilot/` | The `semipilot` OpenSpec schema: check tags on scenarios, `## Risk`, sizing, the approval artifact ([openspec.md](openspec.md)) |
| `openspec/config.yaml` | Only its `schema:` line, set to `semipilot` (keep OpenSpec's default with `--per-change` and opt changes in one by one) |
| `.claude/hooks/semipilot_guard.py`, `.claude/settings.json` | Claude Code only: hooks that keep your own sessions away from secrets files, deploy commands and pushes to `main` ([protect.md](protect.md); `--no-hooks` skips them) |

Use `--skills both` when your team uses both chats (Copilot users and Claude Code users on one repository).

**Project in a subfolder of a monorepo?** `cd` into it and run `semipilot init --here`. Every later command finds the
project from anywhere inside it; branches and commits still go to the repository. The skills land in the subfolder's
`.agents/skills/` / `.claude/skills/`: open your chat in that folder (or copy the skills to the repository root's
skill folder, or to your personal one) so it finds them.

**Trialling it in a team repository first?** `semipilot init --private`: nothing semipilot writes is ever
committed, and `.github/` (your local agent and instruction changes) stays local too. Add other uncommitted files
you want to keep, such as your own package.json tweaks, under `git.local_paths`. See [configuration.md](configuration.md#private-and-gitlocal_paths--keep-files-out-of-git).

### Finish the setup

1. **Confirm the checks** in `.semipilot/config.yaml`. They define "done": a task is accepted only when every check
   passes. Keep `{task_tests}` in the test command — it expands to the current task's locked test files.
2. **Fill in `AGENTS.md`** (or your existing `.github/copilot-instructions.md` / `CLAUDE.md`): commands,
   conventions, architecture, invariants — one page. The plan critic rejects every plan while it still holds
   `{{TODO}}` placeholders. When an agent makes the same mistake twice, add a line.
3. **Check:** `semipilot doctor` (add `--live` once to confirm the agent CLI is logged in; that costs one small
   call). It verifies the config, that the harness is installed, the skill pack, the
   instructions file, the checks, the `protect` rules and hooks, and the knowledge layer if you have one.
4. **Look at `protect`** (`semipilot config` shows it): the files no agent may read or change, the commands no
   agent may run, and the key formats that must never be committed. Add what your project has: a production config
   file, your deploy command, a pattern for your own service key. See [protect.md](protect.md).

### Optional: the knowledge layer

```bash
semipilot kb init --system <prefix>      # e.g. shop → card ids like shop.billing
git config core.hooksPath .githooks      # once per clone — use the exact path kb init prints (subfolder projects differ)
```

Then, in your agent's chat, `/semipilot-knowledge bootstrap` — it inventories the repository and drafts the tag
vocabulary, the instructions and the module cards, stopping for your approval at every gate (½–2 days of review for
a real codebase). With a knowledge layer, every agent retrieves exactly the cards for a feature's tags instead of
searching the code. See [knowledge-layer.md](knowledge-layer.md).

## Build a change

In the chat, `/semipilot <what you want>`, then `approve`. In a terminal tab of your own, `semipilot go`, again after
each stop and after the merge. [shortcut.md](../shortcut.md) shows the whole exchange.

## The same flow by hand

`/semipilot` and `semipilot go` run these steps for you. Use them one at a time when you want control over a single
step.

| # | Step | Command | Where |
|---|---|---|---|
| 1 | Propose | `/openspec-propose let shop admins export the orders list as CSV` | agent chat |
| 2 | Gate 1 | `/semipilot-spec-critic export-orders-csv` → reply `approve` | agent chat |
| 3 | Preflight + questions | `git checkout main && semipilot preflight export-orders-csv`; answer `open-questions.md` | chat or terminal |
| 4 | Run | `semipilot run export-orders-csv` (stops for you at `medium`/`high`) | **your own terminal tab** |
| 5 | Review | `semipilot review export-orders-csv`, read the diff | terminal |
| 6 | Knowledge | `/semipilot-scribe export-orders-csv` (with a knowledge layer) | agent chat |
| 7 | Ship | `semipilot mr export-orders-csv` | terminal |
| 8 | Archive | after the merge, on `main`: `semipilot archive export-orders-csv` | terminal |

**1. Propose.** With the `semipilot` schema, OpenSpec writes `openspec/changes/export-orders-csv/`: `proposal.md`
(Why, What Changes, Capabilities, Impact, `## Risk`), spec deltas whose every scenario ends in
`[check: <test name>]`, `design.md` and `tasks.md`. Read them: this is where a misread idea is cheapest to fix.

**2. Gate 1.** `REJECTED` → revise the change with OpenSpec and run the critic again. `APPROVED` → reply `approve`;
the critic runs `semipilot spec approve export-orders-csv`, which writes `semipilot/approval.json` pinned to a hash
of the change. Any later edit needs a new approval.

**3. Preflight.** It checks the change (`openspec validate`, a tag on every scenario, the approval hash, the risk
tier), the working tree, the knowledge layer and the agent CLI. Then the planner lists what it would otherwise have
to guess in `semipilot/open-questions.md`. Fill in every `Answer:` line and run preflight again until it says
**Ready**. (`semipilot run` does the same preflight first.)

**4. Run.** The loop creates `feat/export-orders-csv` from the branch you are on and works unattended: plan → two
critics → locked tests (one per scenario, red first) → one task at a time → your checks → a commit per task, with its
`tasks.md` boxes ticked → a final full-suite run → the reviewer → the report. **Run it in a plain terminal tab you
opened yourself**, not from inside an agent chat. Interrupted? `semipilot resume export-orders-csv` — never `run`
again.

**5. Review.** The report opens with the review packet: risk tier, the reviewer agent's verdict, *Read first*, the
evidence per scenario (scenario → test → task → commit, red before green), where the change is, a reading order.

| Situation | Do |
|---|---|
| A wrong assumption in T3 | `semipilot rollback export-orders-csv T3` (reverts T3 and what depends on it, unticks their boxes), `semipilot resume …` — an edit to the change itself needs a new approval first |
| A task is blocked with a question | Answer it in `semipilot/decisions.md` (or fix the change and re-approve), `semipilot resume …` |
| `plan_approval` (medium/high) | Read `semipilot/implementation-plan.md`; `semipilot approve …` or `semipilot replan … -m "<what to change>"` |
| `task_review` (high) | `git show <sha>`; `semipilot resume …` to accept, `semipilot rollback … <task>` to reject |
| Happy | `/semipilot-scribe …` if you have a knowledge layer, then `semipilot mr …` |

**8. Archive.** After the merge, on the base branch: `semipilot archive export-orders-csv` — refused without a
completed run; runs `openspec archive` (the deltas merge into `openspec/specs/`); makes an eval task. Commit what it
lists.

`semipilot status` shows where every change stands; the `semipilot-run` skill walks you through any step in chat.

## Files semiPilot keeps in your repository

```
.semipilot/config.yaml
.semipilot/runs/<run-id>/          one log per agent call (git-ignored)
openspec/schemas/semipilot/        the schema (semipilot owns this folder; `semipilot init --force` refreshes it)
openspec/changes/<id>/             OpenSpec's change folder — proposal.md, specs/, design.md, tasks.md (ticked by the loop)
    issue.md                       only after `semipilot intake`
    semipilot/
        approval.json              the hash-pinned approval
        open-questions.md          the planner's questions and your answers
        implementation-plan.md     the accepted plan: tasks, files, covers, interfaces, Knowledge Updates Required
        plan.json                  the same, machine-readable (kept outside the repo during the run)
        decisions.md               every assumption the loop made — read first
        rejection-log.md           what the critics rejected
        report.md                  the report, opening with the review packet
        implementation-progress.json   checkpoint for resume / rollback / metrics
openspec/changes/archive/<date>-<id>/   the same, after `semipilot archive` (semipilot/ included)
harness-evals/<id>/                the eval task made from an archived change
```

The deprecated v7 layout (`.semipilot/features/<slug>/requirements.md` and friends) still works in 0.6;
`semipilot migrate <slug>` converts a feature.

Next: [concepts.md](concepts.md) for how and why it works this way, [autonomy.md](autonomy.md) for risk tiers and
the review gate, [chores.md](chores.md) for small unattended fixes, [forge.md](forge.md) for issues and merge requests.
