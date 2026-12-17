# CLI reference

Every command finds the project from the current directory: the nearest folder with `.semipilot/config.yaml`, else
the git root. `--repo <path>` (before the command) points it elsewhere.

| Command | What it does | Exit codes |
|---|---|---|
| `semipilot init [--harness copilot\|claude] [--skills copilot,claude\|both] [--here] [--force] [--no-hooks] [--per-change] [--private]` | Config, the skill pack, `AGENTS.md` if you have no instructions file; in an OpenSpec project the `semipilot` schema and `schema: semipilot` as the default (`--per-change`: keep OpenSpec's default); for Claude Code also the guard hooks | 0 |
| `semipilot go [goal\|change]` | **The one command (0.6).** Does the next step: of a goal (asks every planner's questions first, then runs its changes side by side; asks about plans and tasks that wait for you; resumes what was paused), of a change (run, resume, approve the plan or accept a task after asking you, open the request, archive once merged, by merge commit, squash or rebase), or — with no id — of the one goal or change that has a next step | 0 done · 3 your turn · 2 stopped · 1 cannot |
| `semipilot goal list\|check\|approve\|run\|status\|clean <goal> [--draft] [--parallel N]` | Goals ([goals.md](goals.md)): `check` the split (`--draft`: changes need not be approved yet), `approve` it (pins goal.md, goal.yaml and every change; commits the goal folder), `run` it (what `go` does), `status` (the board), `clean` (remove the worktrees) | 0 · 3 your turn · 1 refused |
| `semipilot spec critique <id>` | Gate 1 in a fresh, read-only agent process (`gate-critic` role, the planner's strength): the spec-critic checklist over the change, `openspec validate` run for it; prints the SPEC-CRITIC block and saves it to `semipilot/critique.md`. Used by `/semipilot`, so the chat that wrote a change never grades it | 0 approved · 1 rejected · 2 agent stopped |
| `semipilot spec approve <id> [--by WHO] [--note TEXT]` | The approval gate of an OpenSpec change (run by `/semipilot-spec-critic` after its APPROVED and your `approve`): refuses untagged scenarios, duplicate refs, a missing `## Risk`, a `Delivery:` the tier does not allow or a failing `openspec validate`, then writes `semipilot/approval.json` pinned to a content hash | 0 · 1 not approvable |
| `semipilot spec status <id>` | Whether the approval still holds (and what changed since) | 0 holds · 1 missing / stale |
| `semipilot doctor [--live]` | Checks config, harness installed, OpenSpec CLI and version, the schema, one line counting changes that need attention (never a failure), skills, instructions, checks, knowledge layer; `--live` adds one small model call to check the login | 0 ok · 1 something to fix |
| `semipilot preflight <id>` | All run checks + the planner's questions; no branch is created | 0 ready · 3 questions to answer · 1 cannot start |
| `semipilot run <id> [--branch NAME] [--stack] [--no-questions]` | The loop for an approved OpenSpec change (or a deprecated v7 feature), on a new branch from the current one — instead of `/openspec-apply-change` (alias `pilotinloop`) | 0 completed · 3 your turn (questions, `plan_approval`, `task_review`) · 2 stopped otherwise (incl. `completed_with_blocked`, `protected_change`) · 1 cannot start |
| `semipilot status` | Every change's (and v7 feature's) stage and the next command | 0 |
| `semipilot review [feature] [--agent]` | Prints `report.md`, the review packet first (default: the last run); `--agent` runs the reviewer agent again first | 0 · 1 no report / cannot run |
| `semipilot resume [feature]` | Continues on the run's branch at the stage that stopped (planning, tests or tasks); blocked tasks get fresh attempts; after a `task_review` stop it accepts that task | 0 completed · 3 your turn · 2 stopped · 1 cannot resume |
| `semipilot approve [feature] [--no-run]` | Records your approval of the plan (a `plan_approval` stop) and continues like `resume`; `--no-run` only records it | as `resume` · 1 nothing to approve |
| `semipilot replan <feature> -m "<text>" [--no-run]` | Drops the plan, gives the planner your words (above the critics'), plans again; the new plan stops for approval | as `resume` · 1 refused |
| `semipilot rollback <id> <task>` | Reverts a task and every task depending on it; marks them pending; unticks their `tasks.md` boxes | 0 · 1 refused |
| `semipilot intake <issue> [--slug NAME]` | Reads a GitHub/GitLab issue (number or URL) into a new change folder, `openspec/changes/<slug>/issue.md`, for `/openspec-propose` (v7 projects: `.semipilot/features/<slug>/`) | 0 · 1 could not read it |
| `semipilot mr [id] [--dry-run] [--force]` | Pushes the run branch and opens a draft merge / pull request from the review packet, with a *Spec changes* section for a change (alias `pr`) | 0 · 1 refused or failed |
| `semipilot verify <id> [--base REF] [--interactive] [--reason TEXT]` | Proves a change built interactively (`Delivery: interactive`, or `--interactive` for one declared loop and built in a chat — recorded as declared after the build): approval holds, work committed, effective risk not high (medium needs a reason), every check ref has a test, protect clean, checks pass; writes `semipilot/verification.json` | 0 verified · 1 refused |
| `semipilot archive <id> [--plain] [--no-eval] [--no-hidden-test]` | After the merge, on the base branch: refuses a semipilot change without a completed run or a holding verification, runs `openspec archive <id>`, makes an eval task from the archived change | 0 · 1 refused or failed |
| `semipilot migrate <feature> [--force]` | Turns a v7 `requirements.md` feature into an OpenSpec change (a draft to approve again) | 0 · 1 refused |
| `semipilot chore [name] [--list] [--dry-run] [--history] [--reset]` | One small unattended fix on its own branch | 0 fixed / nothing to do / waiting for review · 2 did not pass · 1 cannot start |
| `semipilot hooks [--check] [--remove]` | Claude Code hooks that hold `protect:` in your own sessions ([protect.md](protect.md)) | 0 · 1 not installed / out of date (`--check`) |
| `semipilot metrics [--write] [--json]` | One line per feature from the checkpoints ([metrics.md](metrics.md)) | 0 |
| `semipilot eval [--task T] [--runs N] [--variant V] [--baseline FILE\|latest] [--gate] [--max-drop N] [--fail-below P] [--keep] [--label L]` | The harness evals: past tasks through the loop in fresh copies ([evals.md](evals.md)); `--list`, `--new NAME`, `--from-change ID [--no-hidden-test] [--force]` | 0 · 2 a gate failed · 1 cannot run |
| `semipilot kb init [--system PREFIX] [--force]` | Installs the knowledge layer | 0 |
| `semipilot kb <validate\|index\|resolve\|drift\|guard\|catchup> …` | Runs `scripts/kb/kb.py` (or the bundled copy) | as `kb.py` |
| `semipilot config` | Prints the effective configuration | 0 |
| `semipilot --version` | | 0 |

## Notes

**`init`.** `--here` makes the current directory the project even inside a bigger repository (monorepo). Re-running
`init` after an upgrade replaces `semipilot-*` skill folders from an older version; `--force` reinstalls them even when
current. Your `.semipilot/config.yaml` and instructions file are never overwritten; on an existing config,
`--harness` changes only the `harness:` line.

**`run`.** Start on the branch the change should be built on (usually `main`). For an OpenSpec change it is refused
when: the change is archived or uses another schema; `openspec validate` fails (`openspec.validate: false` skips it);
a scenario has no `[check: …]` tag or two share one; there is no approval, or the files changed since it was given
(the hash; the message names the files). For a v7 feature: the spec is missing, unapproved or has untagged criteria.
Both: the tree is dirty (uncommitted spec and answers in the feature folder are
committed for you); the run branch exists (`--branch` names another); you are on the branch of an earlier run
(`--stack` builds on top of it on purpose); `checks` contain a TODO; the knowledge layer is unhealthy or a tag is
unknown; the agent CLI is not installed. (A login problem shows up on the first real call — the planner's questions —
and stops cleanly before any branch exists.) `--no-questions` skips the planner's questions; it logs assumptions instead.

**`approve`, `replan`.** Only for a run stopped with `plan_approval` (`replan` also after `plan_rejected`). Both switch
to the run branch themselves. See [autonomy.md](autonomy.md).

**`mr`, `intake`.** Use `gh` or `glab`, detected from the `origin` remote or set in `forge.provider`. `mr` is the only
command that pushes. The description ends with each check's command and the end of its output from the final full
suite; a branch with no recorded output says it is not verified. See [forge.md](forge.md).

**`eval`.** Every trial is a full loop run with your harness, in a temporary copy: it costs what a run costs. See
[evals.md](evals.md).

**`chore`.** One run = at most one commit on a new `chore/…` branch, then back to the branch you started from. See
[chores.md](chores.md).

**`rollback`.** Adds `git revert` commits for the task and its dependents (in reverse order) and resets their state.
It refuses on a dirty tree. A conflicting revert stops with a message; resolve it by hand. For an OpenSpec change,
conflicts in `tasks.md` are resolved automatically and `tasks.md` is then re-rendered from the checkpoint (one more
commit).

**`resume`, `approve`, `mr` on an OpenSpec change** first check that the approval still holds on the run branch: a
change edited during the run needs a new approval (`/semipilot-spec-critic` → `approve`) before the run goes on.

**`verify`.** Run it on the work branch with the work committed, before the merge; commit the verification file
with the work. It is pinned to the commit and to the approval hash, so an edit to the change afterwards needs a new
approval and a new verification. See [openspec.md](openspec.md#interactive-delivery).

**`archive`.** Run it on the base branch after the merge (the run's checkpoint or the verification arrives with the
merge). `--plain`
archives without the semipilot checks and without an eval task; a plain-schema change is archived that way anyway.
See [openspec.md](openspec.md#archive).

**Commits and hooks.** The loop's own commits (tasks, locked tests, run state, reverts) are made with `--no-verify`:
a project hook must not be able to crash an unattended run halfway through a task. Your CI still checks the branch,
and your own commits on it run the hooks as usual.

**`kb`.** `semipilot kb resolve --tags a,b` equals `python3 scripts/kb/kb.py --root <project> resolve --tags a,b`.
`semipilot kb --help-tool` shows the tool's own help.

## Running without pip

`bin/semipilot` (macOS/Linux) and `bin\semipilot.cmd` (Windows) run `python -m semipilot` with `src/` on the path.
`PYTHON=/path/to/python3 bin/semipilot …` picks the interpreter. Windows is supported by the launcher and the code
paths, but CI covers Linux and macOS only.

## Environment

| Variable | |
|---|---|
| `SEMIPILOT_TOKEN_EXPIRES_AT` | ISO timestamp of the agent token's expiry; preflight refuses when the run could outlive it |
| `PYTHON` | interpreter used by `bin/semipilot` |

Agent credentials are the harness's own: `copilot login` / `COPILOT_GITHUB_TOKEN`, or Claude Code's login /
`ANTHROPIC_API_KEY`. semiPilot never reads or stores them.
