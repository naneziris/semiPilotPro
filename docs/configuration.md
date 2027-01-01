# Configuration

semiPilot reads its built-in defaults (`src/semipilot/defaults.yaml`) and deep-merges your
`.semipilot/config.yaml` over them. Maps merge key by key; **lists replace** the default list. `semipilot config`
prints the effective result.

`semipilot init` writes a short file with only what most projects touch:

```yaml
harness: claude

checks:
  - name: lint
    cmd: ruff check .
  - name: tests
    cmd: python -m pytest -q {task_tests}

tests:
  patterns:
    - tests/**/*.py
```

## `size`

How much one request may ask you to read. Only code counts for `max_lines`.

| Key | Default | |
|---|---|---|
| `max_lines` | 500 | changed lines of code. A stage that would pass it is split before anything is written down, and during the build its next changes wait for the next request. `0` = no limit |
| `max_tasks` | 6 | more tasks in one change: it is split too |
| `max_text` | 200 | lines of proposal, design and tasks of one change; 120 for a fix or a light build. A draft far above it is shortened once. `0` = no limit |
| `max_scenarios` | 12 | new scenarios of a low risk change. With more, the drafter is asked once to shorten them or to give a reason, which you see in the proposal. 0 = no limit |
| `collapse` | true | `semipilot init` keeps a block in `.gitattributes` that shows specs and lockfiles collapsed in GitHub and GitLab |
| `generated` | lockfiles, snapshots, `**/generated/**`, … | not counted as code. Files your `.gitattributes` marks `linguist-generated` are not either. Setting it replaces the list |

## `copies`

A second copy of the project, for a request beside the one that is open ([stages.md](stages.md#two-requests-at-the-same-time)).

| Key | Default | |
|---|---|---|
| `max` | 2 | copies, with the project itself. `1` = no second copy |
| `files` | `.env`, `.env.*`, `.claude/settings.local.json` | copied from the project, when git ignores them (`.bak` and `.example` are left out) |
| `setup` | `null` | the command that makes a fresh copy ready. `null` = the packages of the lockfile. It runs again only when the lockfile changed |

## Keys

### `harness`
`copilot` (GitHub Copilot CLI) or `claude` (Claude Code). The agent CLI that runs every loop call. Aliases
`copilot-cli`, `claude-code` are accepted. See [harnesses.md](harnesses.md).

### `checks`
The definition of done: a list of `{name, cmd}` run in order after every implementer attempt, stopping at the first
failure, and once more (without `{task_tests}`) as the final full suite. `{task_tests}` expands to the current
task's locked test files plus the files of tasks already done. A `cmd` starting with `#` is a TODO and blocks the run.
`check_output_tail_lines` (200) and `check_output_max_bytes` (16000) cap how much failing output goes back to the agent (the end is kept, colour codes are stripped, very long lines are cut). Quiet reporters (no colour, no coverage table) make the most of it.
`check_output_keep_lines` (40) is how much of every check's output the checkpoint keeps, passed or failed, with
anything matching `protect.diff_patterns` redacted: the request shows it into the description as the proof.

### `tests`
| Key | Default | |
|---|---|---|
| `patterns` | Python, TS/JS, Go globs | files the test-writer may create and that get locked |
| `helpers` | `tests/helpers/**`, `tests/support/**`, `**/test-helpers/**`, `**/conftest.py`, … | what test files share. The test-writer creates and reuses these; they are locked and count as tests |
| `contract_error_patterns` | import/name/signature errors (Python, TS, Go) | failures that trigger the one test-fixer pass |
| `red_check` | `warn` | after the tests are locked, each task's tests must fail before any implementation exists: `warn` flags a task whose tests already pass, `halt` stops the run (`tests_not_red`), `off` skips it. Needs a check using `{task_tests}`. See [autonomy.md](autonomy.md#red-before-green) |

### `runner`
| Key | Default | |
|---|---|---|
| `command` | `null` | override the executable, e.g. `/opt/bin/claude` (null = the harness default) |
| `model` | `null` | pin a model for every loop call (`--model`) |
| `call_timeout_seconds` | `1200` | per call; a timeout is a task failure and resets the tree |
| `forbidden_flags` | `[]` | extra flags to refuse (session and permission-bypass flags are always refused) |
| `extra_flags` | `[]` | appended to every call |

### `models`
A model per loop role (`planner`, `plan-fidelity-critic`, `plan-critic`, `test-writer`, `test-fixer`, `implementer`,
`reviewer`, `chore`, and for a stage `scoper`, `drafter`, `gate-critic`, `builder`); `null` falls back to `runner.model`, then to
`model_preset`, then to the CLI's default. Typical use: keep the strongest model on planner and
critics, try a cheaper one on the implementer, compare the report's cost by role and its retries before and after.

### `model_preset`
`auto` (default): a role whose model is not set (and no `runner.model`) gets one from the preset — on Claude Code
`opus` for scoper, drafter, planner, critics, reviewer and `gate-critic`, `sonnet` for test-writer, test-fixer, implementer,
builder and chore, `haiku` for health (Claude Code's aliases follow the newest model of each family). On Copilot CLI the model
list depends on your seat and its policies, so `auto` leaves every role on the CLI's default; set `models:` there,
for example a strong reasoning model on planner, critics and reviewer and a cheaper one on the implementer, and put
the reviewer on a different family from the implementer. `none`: the CLI's default everywhere.

### `effort`
Reasoning effort per role: `low`, `medium`, `high`, `xhigh`, `max`, `auto` or `null` (no flag, the CLI's default).
`auto` (default for every loop role) decides from the role and the change's risk tier:

| Role | low | medium | high |
|---|---|---|---|
| scoper, drafter, planner, plan-fidelity-critic, plan-critic, reviewer, gate-critic | high | high | xhigh |
| test-writer, test-fixer, implementer, builder | medium | medium | high |
| chore | low | low | low |

The level is passed as `harnesses.<name>.effort_flag` (`--effort` on both CLIs). A CLI version without the flag:
set `effort_flag: null` (`semipilot doctor` checks it).

### `escalate_on_retry`
| Key | Default | |
|---|---|---|
| `enabled` | `true` | a task's last attempt — and the attempt after the same error came back twice — runs escalated, once per task |
| `roles` | `[implementer]` | the roles that escalate |
| `model` | `{}` | role → model for the escalated attempt; unset = the planner's model (with `model_preset: auto` on Claude Code: `opus`); if that is the role's own model, only the effort goes up |
| `effort` | `null` | the escalated effort; null = one level above the role's, at least `high` |

Every escalation is listed in the report (section 7) and in the checkpoint (`escalations`).

### `stage`
What `semipilot "…"` builds after one approval ([stages.md](stages.md)).

| Key | Default | |
|---|---|---|
| `max_changes` | 4 | changes per stage. One more makes the request longer to review |
| `max_hours` | 12 | working time; waiting for a usage limit does not count. Then the stage pauses |
| `wait_for_quota` | `true` | wait for the reset of the agent's usage limit and go on |
| `light_attempts` | 3 | attempts of a light build before it is undone |
| `branch` | `stage/{id}` | |
| `keep_awake` | `true` | macOS: `caffeinate` while it builds |

The caps under `budget` apply to each change of a stage.

### `ready` and `environment`
What has to be running before anything is built ([stages.md](stages.md#what-must-be-running)). Both empty by default.

| Key | |
|---|---|
| `ready` | a list, checked in order: `name` (what you read), `cmd` (works = it is there), `fix` (what you do when it is not), `start` (optional: semiPilot runs it itself first) |
| `environment.from` | a command that prints `NAME="value"` lines, such as `npx supabase status -o env` |
| `environment.names` | `{WHAT_YOUR_CHECKS_READ: WHAT_THE_COMMAND_CALLS_IT}`. Only these are passed on, to your checks and to the agents: name nothing that is a real secret |

### `spec_critic`
Who reads the specs before you approve them, per risk tier: a model name, `null` (= `models.gate-critic`), or `off` (only
`openspec validate`; the proposal then says that nobody else read them). Default: `sonnet` at low, the configured model at medium and
high.

### `plan_critics`
Who reads a plan before it is built, per risk tier. Scripts check every plan first. Default: `plan-fidelity-critic` at low and medium,
both at high. Up to 0.7 both read every plan.

### `look`
Changes of the look only ([stages.md](stages.md#only-the-look)).

| Key | Default | |
|---|---|---|
| `max_lines` | 150 | changed lines of screens and styles; tests and specs are not counted. 0 = no short way |
| `attempts` | 3 | versions the agent may make before it is undone, or built the normal way |
| `files` | screens and styles | what such a change may touch, besides tests and specs. A list replaces the default |
| `behaviour` | for React, Vue, Svelte and HTML | regular expressions for what makes a screen do something. Each must match as often, and the same, before and after |

Paths under `autonomy.escalate` are never changed this way.

### `screens`
Tests do not see whether a screen looks right. So you do, before you merge, without starting the app.

| Key | Default | |
|---|---|---|
| `command` | `null` | takes the pictures: it writes `<name>.png` into the folder in `SEMIPILOT_SCREENS` |
| `references` | `docs/product/look` | how the screens should look: pictures or pages with the same names (`today.png`, `today.html`) |
| `when` | web files and styles | only when the request changes one of these |
| `timeout_seconds` | 300 | then it is ended |

It runs once when a request is ready. The result is one page, `.semipilot/runs/stage-<stage>-screens/compare.html`, with every screen next to its
reference. When the command fails you read why, and the request opens all the same. It has to start and stop what it needs (the app, a
browser, a test user) itself. A small script with Playwright does it:

```js
// scripts/screens.mjs  →  screens: {command: "node scripts/screens.mjs"}
import { chromium } from "playwright";
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
for (const name of ["today", "goals"]) {
  await page.goto(`http://localhost:3000/${name}`);
  await page.screenshot({ path: `${process.env.SEMIPILOT_SCREENS}/${name}.png`, fullPage: true });
}
await browser.close();
```

Use made-up data, never a real person's: agents and everyone with the folder can read the pictures.

### `notify`
| Key | Default | |
|---|---|---|
| `desktop` | `true` | a macOS or Linux notification when a stage is done or pauses |
| `command` | `null` | a shell command of your own, run with `SEMIPILOT_TITLE` and `SEMIPILOT_MESSAGE` set |

### `roles`
The permission profile for each loop role: `read`, `write` or `none`. Defaults: scoper/planner/critics/reviewer
`read`, drafter/test-writer/test-fixer/implementer/builder/chore `write`, health (`doctor --live`) `none`.

### `autonomy` — risk tiers
How much a change may do without a person. Explained in [autonomy.md](autonomy.md).

| Key | Default | |
|---|---|---|
| `default_risk` | `low` | the risk of a change without `## Risk` |
| `require_risk` | `false` | `true`: a change without `## Risk` is refused |
| `tiers.<tier>.plan_approval` | low `false`, medium/high `true` | a person approves the plan. In a stage: with everything else, before anything is built |
| `tiers.<tier>.task_review` | `false` | only for a change run by hand: stop after every finished task but the last |
| `escalate.medium` / `escalate.high` | medium: auth, billing, payments, migrations, `*.sql`, CI workflows · high: none | globs on the plan's files; a match means at least that tier. `**/x/**` also matches a top-level `x/`. Your list replaces the default |

### `review`
| Key | Default | |
|---|---|---|
| `agent` | `true` | one read-only `reviewer` call after the last task; its verdict opens the report. Never blocks a run |
| `max_findings` | 20 | findings kept from the reviewer's answer. When it had more, the request says how many |

Override the rubric with `.semipilot/roles/reviewer.md`.

### `private` and `git.local_paths` — keep files out of git

For trialling semipilot in a team repository before proposing it (`semipilot init --private` sets both up):

```yaml
private: true            # semipilot's own files are never committed
git:
  local_paths:           # your uncommitted changes that must stay uncommitted
    - ".github/"         # a folder (trailing /)
    - "package.json"     # a file — see the caveat below
```

| | `private: true` | `git.local_paths` |
|---|---|---|
| What | `.semipilot/`, the skill pack, `scripts/kb/`, `.githooks/`, `docs/cards/`, the knowledge-layer workflow, and `AGENTS.md` / `CLAUDE.md` / the `docs/*.md` skeletons when git does not track them | whatever you list: files, folders ending in `/`, globs, relative to the project |
| Committed | never — listed in `.git/info/exclude`, so `git status` does not show them | never — left out of every commit |
| Clean-tree check | ignored | ignored (plain `git status` still shows modified tracked files: that is git, not semipilot) |
| Resets after a failed attempt | kept | kept |
| Agents | read them as usual | read them; may not create, change or delete them — a plan needing one is rejected, an edit is reverted |

The result: the branch contains only the code (and OpenSpec's files), so the request shows nothing of the workflow.
Specs, answers, decisions, the report and the checkpoint stay as local files next to it.

**Caveat — local files the feature needs.** A file in `local_paths` cannot be part of a change. If a change
needs it (a new dependency in `package.json`, a CI change under `.github/`), the planner answers `BLOCKED:` and you
decide: commit your local change first, or take the path out of `local_paths` for that run. So keep workflow-only
scripts out of `package.json`: the `checks` can call the tools directly (`npx vitest run {task_tests}`,
`npx tsc --noEmit`).

**Ending the trial.** Set `private: false` and empty `local_paths`; the next command removes semipilot's block from
`.git/info/exclude`, and you commit what the team adopts. Files committed *before* you turned private mode on stay
tracked — `doctor` lists them; `git rm --cached -r <path>` stops tracking them.

### `harnesses.<name>`
Everything harness-specific. `semipilot config` shows the full defaults.

| Key | | |
|---|---|---|
| `command` | both | the executable |
| `allow.read` / `allow.write` / `allow.none` | both | tool rules per profile, in the harness's own syntax |
| `deny` | both | rules denied on every call (they win over allow) |
| `failure_patterns.fatal` / `.quota_exhausted` / `.transient` | both | regexes classifying a failed call |
| `extra_flags` | both | appended to every call for this harness |
| `prompt_file_threshold` | copilot | default 98304 bytes; a longer prompt is written to a file the agent reads instead of going onto the command line (OS argument limits) |
| `usage.source` | copilot | `auto` (default) · `session` · `stats` · `off` — where premium requests and tokens are read from; see [Cost](#cost) |
| `usage.session_state_dir` | copilot | default `~/.copilot/session-state` |
| `usage.silent` | copilot | default `true` (the CLI runs with `-s`); `false` drops `-s` so the CLI prints its stats block, which is parsed and cut from the answer |
| `permission_mode.<profile>` | claude | default `dontAsk`; `bypassPermissions` is refused |
| `max_turns.<profile>` | claude | `--max-turns` per profile (empty = CLI default) |
| `max_budget_usd_per_call` | claude | `--max-budget-usd` on every call |
| `bare` | claude | default `false`; `true` passes `--bare` — less startup context per call, but needs `ANTHROPIC_API_KEY` (no subscription login) |
| `setting_sources` | claude | default `""`: `--setting-sources ""` loads no user/project/local settings file, so an `allow` rule there cannot widen a profile; `null` = Claude Code's default |

### `failure_patterns`
Extra regexes for the active harness, added to its own list:

```yaml
failure_patterns:
  transient: ["upstream connect error"]
```

### `budget`
| Key | Default | |
|---|---|---|
| `max_retries_per_task` | 3 | implementer attempts per task |
| `max_iterations` | 30 | implementer calls per run |
| `wall_clock_seconds` | 21600 | 6 h |
| `max_critique_rounds` | 2 | rejected plan rounds before `plan_rejected` |
| `max_contract_fixes_per_task` | 1 | test-fixer passes per task: for wrong names, and for a test the implementer says is wrong |
| `final_repairs` | 1 | every task is done and the full run at the end fails: one try to repair it before the change is undone. 0 = none |
| `max_cost_usd` | `null` | stop (`budget_exhausted`) once the run's reported cost reaches this; checked before every task |
| `max_premium_requests` | `null` | the same for Copilot premium requests |

### Cost
`cost.premium_request_usd` (default `null`): what one Copilot premium request costs you. When set, the report shows
premium requests as dollars too and `budget.max_cost_usd` applies on Copilot.

Every call is measured the same way (role, wall-clock time). On top of that the report's *Agent usage* lines show
what the agent CLI itself reports:

| Harness | Reported | Where from |
|---|---|---|
| Claude Code | dollars, tokens (input / output / cached), API time | the JSON result of every call |
| Copilot CLI | premium requests, tokens per model, API time | `usage.source: session` — the `session.shutdown` event the CLI writes to `<session_state_dir>/<session>/events.jsonl`, read after each call; or `usage.silent: false` — the stats block the CLI prints at exit |

On Copilot the session file of a call is the newest one written since the call started whose recorded working
directory is the project (calls run one at a time). If the CLI writes no session file, or the folder is elsewhere,
the report says "the agent CLI reported no usage figures" and shows calls and time only — `semipilot doctor` tells
you which case you are in. **Neither Copilot source has been verified against a live Copilot CLI from this
repository**; the formats follow what the CLI's own issue tracker documents. If `session` finds nothing, try
`usage.silent: false`; if that changes what the loop sees as the agent's answer (extra lines in
`open-questions.md`), set it back and keep `source: off`.

`.semipilot/runs/<run-id>/calls.jsonl` has one line per call — role, classification, duration, model, usage — for
anyone measuring the loop. `implementation-progress.json` carries the totals under `budget.usage`.

### `guardrails`
| Key | Default | |
|---|---|---|
| `max_expected_files_per_task` | 5 | plan validation |
| `scope_tolerance_extra_files` | 2 | files outside the task tolerated (logged) |
| `diff_cap_lines_per_task` | 400 | above → task blocked |
| `diff_cap_lines_per_run` | 3000 | above → run stops: a guard against a run gone wrong. What you have to review is limited by `size` |
| `allow_new_test_files` | true | implementer may add (never modify locked) tests |
| `stuck_detection` | true | same error signature twice → blocked |
| `protected_branches` | `[main, master, develop]` | branches that change only through a merge request: the Claude Code hooks block `git push` to them (the loop's agents cannot push at all) |

### `protect` — the rules that must hold
Files no agent may read or change, commands no agent may run, and text that must never be added. Enforced by the
deny rules of every loop call, by the change scan after every loop call (a match stops the run with
`protected_change` before anything is committed) and by the Claude Code hooks. Lists replace the defaults; each
entry is a string or `{<field>, why}`. See [protect.md](protect.md).

| Key | Default | |
|---|---|---|
| `paths` | `.env`, `.env.*`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `id_rsa*`, `id_ed25519*`, `secrets/`, `.secrets/` | gitignore-like globs (`{glob, why}`) |
| `commands` | forge CLIs (`gh`, `glab`), deploy CLIs (`vercel`, `netlify deploy`, `fly deploy`, `firebase deploy`), remote Supabase commands | words, then flags (`{cmd, why}`) |
| `diff_patterns` | private keys; AWS, GitHub, GitLab, Anthropic, OpenAI, Slack, Stripe live and Google keys | `{name, regex, why, paths, exclude}` |

### `hooks`
| Key | Default | |
|---|---|---|
| `after_edit` | `[]` | commands the Claude Code hook runs after every edit, `{file}` = the edited file (formatter, linter); a failure is reported to Claude |

`semipilot hooks` writes the hooks; rerun it after changing `protect` or `hooks`. It also installs the
rule that makes Claude Code ask you before a build is approved ([protect.md](protect.md#approving-is-yours)).

### `infra`
| Key | Default | |
|---|---|---|
| `backoff_start_seconds` / `backoff_cap_seconds` | 60 / 900 | exponential backoff with ±20 % jitter |
| `max_outage_seconds` | 5400 | continuous outage before the breaker trips |
| `max_total_outage_seconds` | 9000 | total outage per run |
| `unknown_as_transient_once` | true | an unclassified failure is retried once |
| `wait_for_quota` | `false` | the same as `stage.wait_for_quota`, for changes run by hand |
| `quota_poll_minutes` | 30 | how often to look again when the limit's message names no reset time |
| `max_quota_wait_hours` | 12 | a longer wait pauses |
| `retry_window` | null | `"HH:MM"`: after a breaker trip before that time, sleep and resume once |

### `knowledge_layer`
| Key | Default | |
|---|---|---|
| `mode` | `auto` | `auto` (use when present), `on`, `off` |
| `validate_cmd` | `auto` | `kb.py validate`, or the Node script for older installs |
| `resolve_cmd` | `auto` | must contain `{tags}` |

### `openspec`
See [openspec.md](openspec.md).

| Key | Default | |
|---|---|---|
| `command` | `openspec` | the CLI, or the standalone binary's path |
| `validate` | `true` | preflight and `semipilot spec approve` run `openspec validate <id>`; `false` only where the CLI cannot be installed |
| `strict` | `false` | `openspec validate --strict` (warnings fail too) |
| `require_tasks_coverage` | `true` | every open `tasks.md` item must be covered by a plan task's `covers` |
| `plan_from_tasks` | `true` | `tasks.md` with `Files:` and `Checks:` per item is the plan. `false`: the planner and its critics always run, for example to compare |
| `tidy_on_archive` | `true` | an archived change keeps `record.json`; checkpoint, plan and report move to `.semipilot/runs/`. `false` keeps them in git |
| `eval_on_archive` | `true` | every archived change becomes an eval task |

### `evals`
| Key | Default | |
|---|---|---|
| `hidden_test.model` | null | the model of the agent that writes a hidden acceptance test for `eval --from-change` (null: `models.reviewer`) — prefer one other than the implementer's |
| `hidden_test.harness` | null | another harness for that agent (null: the project's) |

### `instructions_file`
`auto`: `AGENTS.md`, else `.github/copilot-instructions.md`, else `CLAUDE.md`. Named in every loop prompt and checked
by `doctor` and the plan critic.

### `preflight`
| Key | Default | |
|---|---|---|
| `health_prompt` | "Reply with exactly the word OK…" | the one call `doctor --live` makes (preflight makes none) |
| `auth_check_cmd` | null | e.g. `gh auth status` |
| `token_expiry_env` | `SEMIPILOT_TOKEN_EXPIRES_AT` | ISO timestamp; preflight refuses when it expires before the wall-clock budget ends (`COPILOT_TOKEN_EXPIRES_AT` still read) |
| `criterion_tag_regex` | `\[check:\s*(?P<ref>[^\]]+)\]` | the check tag on a scenario heading |

### `git`
| Key | Default | Placeholders |
|---|---|---|
| `branch` | `{type}/{feature}` | `{type}` (from the proposal's `Type:`, default `feat`), `{feature}` (the change id), `{date}`. For a change run by hand; a stage uses `stage.branch` |
| `commit` | `{type}({feature}): {subject}` | `{type}`, `{feature}`, `{subject}` |

### `forge`
Where issues and merge requests live; see [forge.md](forge.md).

| Key | Default | |
|---|---|---|
| `provider` | `auto` | `auto` (from the remote's URL) · `github` · `gitlab` · `none` |
| `remote` | `origin` | the remote the branch is pushed to |
| `base` | `null` | the request's target branch; `null` = the branch you started from |
| `draft` | `true` | open requests as drafts |
| `open_mr` | `manual` | for a change run by hand; a stage always opens its request |
| `commands.issue_view` / `.mr_create` / `.mr_update` | — | replace the command line (a list; `{ref}`, `{title}`, `{body}`, `{body_file}`, `{base}`, `{branch}`, `{url}`, `{number}`) |
| `check_output_lines` | 25 | lines of each check's output pasted into the description (0 = names and pass/fail only) |

### `chores`
One small unattended fix per run; see [chores.md](chores.md).

| Key | Default | |
|---|---|---|
| `items` | `[]` | the chores: `{name, find, match, instruction, checks}` — `find` and/or `instruction` required |
| `max_files` / `max_diff_lines` | 3 / 80 | size of one fix |
| `max_attempts` | 2 | agent calls per run (the second gets the first's errors) |
| `skip_after_failures` | 2 | a finding that failed this often is skipped until `semipilot chore --reset` |
| `max_open` | 3 | unmerged chore branches waiting for review; at this many, nothing new is attempted |
| `branch` | `chore/{chore}-{date}-{id}` | branch name |
| `open_mr` | `false` | push the branch and open a request for every successful chore |
| `return_to_base` | `true` | check out the starting branch again after a successful chore |

### `state_dir`
`~/.semipilot/state` — where `plan.json` lives during a run, outside the repository so the implementer is never
pointed at it. On Claude Code the adapter also denies `Read`/`Edit` on this folder.

## Prompt and role overrides

- `.semipilot/roles/<role>.md` replaces a role definition (`planner`, `plan-fidelity-critic`, `plan-critic`).
- `.semipilot/prompts/<name>.md` replaces a task prompt (`planner-questions`, `planner-plan`,
  `plan-fidelity-critic`, `plan-critic`, `test-writer`, `implementer`, `test-fixer`, `reviewer`, `chore`; for a stage `stage-scope`, `stage-draft`, `light-build`, `direct-edit`, `look-edit`).

Start from the packaged files in `src/semipilot/roles/` and `src/semipilot/prompts/`; keep their `{placeholders}`
and their output formats — the orchestrator parses them. These files are Python format strings: write a literal brace
as `{{` / `}}` (as the JSON examples in them do), or the call fails.

