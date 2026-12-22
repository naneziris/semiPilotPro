# Commands

Every command finds the project from the current directory: the nearest folder with `.semipilot/config.yaml`, else the git root.
`--repo <path>` before the command points it elsewhere.

## The ones you use

| Command | What it does | Exit codes |
|---|---|---|
| `semipilot "what I want"` | Starts a stage. While a request is open: adds a correction to it. While a proposal waits: changes it. `semipilot "#12"` or an issue's URL starts from an issue. | 0 done · 3 waits for you · 2 paused or nothing could be built · 1 cannot start |
| `semipilot <change>` | Builds an OpenSpec change that `/openspec-propose` wrote ([pipeline.md](pipeline.md)) | same |
| `semipilot` | Continues: shows the waiting proposal, resumes a paused build, notices the merge, proposes the next stage | same |
| `semipilot --drop` | Throws away the open stage and its branch (during a correction: only the correction). Asks first | 0 · 3 kept |
| `semipilot status` | Where the stage stands, and other OpenSpec changes with their next command | 0 |
| `semipilot later [--drop "<title>"]` | What requests in words left over; `--drop` takes an entry off. Not your plan: that is `openspec view` ([why](pipeline.md#the-list-left-for-later)) | 0 · 1 not on the list |
| `semipilot init [--harness claude\|copilot] [--skills both] [--here] [--private] [--no-knowledge] [--no-hooks] [--per-change] [--force]` | Sets up the project, or brings it up to date ([what it writes](getting-started.md#what-init-writes)) | 0 |
| `semipilot doctor [--live]` | Checks the setup; `--live` makes one small model call to check the login | 0 · 1 something to fix |
| `semipilot chat start\|go\|answer\|approve\|wait\|look\|stop\|drop\|line` | The same flow for an agent's chat: one JSON object per command. `/semipilot` uses it ([chat.md](chat.md)) | 0 · 1 refused, with the right command |

A request is a sentence in quotes, several words, or an issue. One unknown word is taken for a typo. A request and its approval need
a terminal or the chat: without either, semiPilot stops with exit code 3 instead of guessing.

## Around the work

| Command | What it does |
|---|---|
| `semipilot kb init\|validate\|index\|resolve\|drift\|guard\|catchup` | the [knowledge layer](knowledge-layer.md); the same as `python3 scripts/kb/kb.py …` |
| `semipilot chore [name] [--list] [--dry-run] [--history] [--reset]` | one small unattended fix on its own branch ([chores.md](chores.md)) |
| `semipilot hooks [--check] [--remove]` | Claude Code hooks for the `protect` rules ([protect.md](protect.md)) |
| `semipilot metrics [--write] [--json]` | one line per change ([metrics.md](metrics.md)) |
| `semipilot eval [--list] [--task T] [--runs N] [--variant V] [--baseline FILE\|latest] [--gate] [--max-drop N] [--fail-below P] [--keep] [--label L]`, `--new NAME`, `--from-change ID` | past changes run again through the loop ([evals.md](evals.md)). Exit 2: a gate failed |
| `semipilot config` | the settings in force |
| `semipilot review-mr <url> [--model M] [--json]` | review an open GitHub pull request or GitLab merge request by its URL with semiPilot's reviewer, with the model you choose; without `--model` it asks ([review-mr.md](review-mr.md)) |
| `semipilot review-mr --post <url>` | post the saved review as a comment on the request (only when you say so) |
| `semipilot models [--json]` | the models you can choose from |

## Single steps

For one OpenSpec change outside a stage ([openspec.md](openspec.md#a-change-you-wrote-yourself)). You do not need them in the
[pipeline](pipeline.md). They do not look at `ready:` or `environment:` in the config. `semipilot --help-all` lists them.

| Command | What it does | Exit codes |
|---|---|---|
| `semipilot spec critique <id>` | A fresh, read-only critic grades the change; the verdict is saved to `semipilot/critique.md` | 0 approved · 1 rejected · 2 agent stopped |
| `semipilot spec approve <id> [--by WHO] [--note TEXT]` · `spec status <id>` | Records your approval with a hash of the files; says whether it still holds | 0 · 1 |
| `semipilot go <id>` | The next step of that change: build, resume, approve the plan after asking you, open the request, archive once merged (merge commit, squash or rebase) | 0 · 3 your turn · 2 stopped · 1 cannot |
| `semipilot preflight <id>` | All checks and the planner's questions, without building | 0 ready · 3 questions · 1 |
| `semipilot run <id> [--branch NAME] [--stack] [--no-questions]` | The full build on a new branch made from the current one | 0 · 3 · 2 · 1 |
| `semipilot resume [id]` | Continues a stopped build where it stopped; blocked tasks get new attempts | 0 · 3 · 2 · 1 |
| `semipilot approve [id] [--no-run]` · `semipilot replan <id> -m "…"` | Approves the plan, or sends it back with your words | as `resume` |
| `semipilot review [id] [--agent]` | Prints the report; `--agent` runs the reviewer agent again | 0 · 1 |
| `semipilot rollback <id> <task>` | Reverts a task and what depends on it; unticks their boxes | 0 · 1 |
| `semipilot mr [id] [--dry-run] [--force]` | Pushes the branch and opens a draft request | 0 · 1 |
| `semipilot verify <id> [--base REF] [--interactive] [--reason TEXT]` | Proves a change built in a chat | 0 · 1 |
| `semipilot archive <id> [--plain] [--no-eval] [--no-hidden-test]` | After the merge, on the base branch: `openspec archive` and an eval task | 0 · 1 |
| `semipilot intake <issue> [--slug NAME]` | Saves an issue as `issue.md` in a new change folder | 0 · 1 |

**`run` refuses** an archived change or one with another schema; a failing `openspec validate`; a scenario without its own check tag;
a missing approval or files changed since; a dirty tree; an existing branch of that name; starting from the branch of an earlier run
(`--stack` allows it); `checks` with a TODO; an unhealthy knowledge layer; a missing agent CLI.

**Commits.** semiPilot commits with `--no-verify`: a project hook must not stop a build halfway. Your CI still checks the branch, and
your own commits run the hooks as usual.

## Environment

| Variable | |
|---|---|
| `SEMIPILOT_TOKEN_EXPIRES_AT` | when the agent's token expires (ISO timestamp); a build that could outlive it is refused |
| `PYTHON` | the interpreter used by `bin/semipilot` |

Agent credentials are the agent CLI's own. semiPilot never reads or stores them.
