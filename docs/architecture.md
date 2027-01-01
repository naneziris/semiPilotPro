# Architecture

```
src/semipilot/
  cli.py            commands; finds the project; init/doctor/status/review output
  stage.py          the flow of `semipilot "…"`: scope, questions, drafts, critics, the approval, changes one after another on
                    one branch, undo, archive, the request; light builds and edits; waiting, notifying, keeping awake
  orchestrator.py   the full build of one change: preflight, plan + critique, the tier's gates, locked tests + red check, per-task
                    implement/verify, reviewer stage, report, rollback
  forecast.py       when the person is needed: parts of past builds from calls.jsonl, a range of clock times, the backtest
  looks.py          changes of the look only: is it only that, and did a test or spec that follows it keep its rules
  screens.py        pictures of the finished screens next to their references (`screens.command`)
  risk.py           risk tiers: declared tier, escalation by the plan's paths, which gates a tier adds
  review.py         the reviewer call, its verdict normalised, the report's review packet, the MR description
  usage.py          what a call cost: parsers for each CLI's usage output, the per-role ledger
  forge.py          issues in, requests out: provider detection, gh/glab command lines, push + open request
  openspec.py       the OpenSpec adapter: find a change (active or archived), read proposal / deltas / tasks, render
                    it as the loop's in-memory spec, tick tasks.md, the content hash and approval, the CLI wrapper
  changes.py        `critique`, `approve`, `verify`, `archive` — the life of a change around its build
  openspec_schema/  the `semipilot` OpenSpec schema installed by `init` (fork of spec-driven)
  evals.py          `eval`: trials, variants, the comparison; `--from-change` with the hidden-test gate
  chore.py          `chore`: pick a finding, one agent call, the mechanical gate, memory outside the repo
  runner.py         one call = one process: timeout, logging, classification, backoff, circuit breaker, usage ledger
  harness.py        adapters: role + permission profile + prompt → argv/stdin; output → answer + metadata + usage
  roles/            role definitions inlined before the task prompt (planner, plan-fidelity-critic, plan-critic,
                    reviewer — the rubric)
  prompts/          task prompts with {placeholders} (stage-scope, stage-draft, light-build, direct-edit, planner-questions, planner-plan, critics, test-writer,
                    reviewer, chore, …)
  config.py         defaults + project config; layout; knowledge-layer and instructions-file detection
  defaults.yaml     every default, including each harness's allow/deny rules and failure patterns
  initcmd.py        `init`: detect stack, write config, install skills, AGENTS.md
  kbcmd.py          `kb init` and the passthrough to kb.py
  skills_pack.py    locate the skill pack (wheel or checkout) and copy it into a project
  detect.py         stack detection → checks and test patterns
  plan.schema.json  the plan contract
  _vendor/yaml      bundled PyYAML (used only when PyYAML is not installed)
skills/             the Agent Skills pack — also the source of kb.py and the knowledge templates
```

## One call, end to end

1. The orchestrator renders the prompt: `roles/<role>.md` (if the step has a role) + `---` + `# Your task` +
   `prompts/<name>.md`, both filled with the same variables (requirements path, criteria, plan, task, knowledge
   context, instructions files). Project overrides in `.semipilot/roles/` and `.semipilot/prompts/` win.
2. `Runner.run(role, prompt, label)` asks the adapter for an `Invocation(argv, stdin)` using the role's permission
   profile (`roles:` in the config). The adapter refuses forbidden flags.
3. The process runs with a timeout in the project directory. The adapter extracts the answer and metadata (Claude
   Code: the JSON `result`, `is_error`, `total_cost_usd`, `permission_denials`).
4. The call is classified (`ok`, `task_failure`, `transient`, `fatal`, `quota_exhausted`, `unknown`) by exit code,
   `is_error` and the harness's failure patterns, and logged to `.semipilot/runs/<run-id>/<label>.log`.
5. Transient/unknown-once → reset the tree, back off, retry the same call. Fatal/quota → `HaltRun`. A sustained
   outage trips the breaker → `HaltRun("agent_unavailable")`.
6. The orchestrator verifies the effect (branch, test lock, scope, diff size, checks) and decides: commit, retry with
   the errors, test-fixer, or block. A `BLOCKED:` that names a locked test of this change goes to the test-fixer first
   (`repair_test`): it judges the claim, and its correction is a commit of its own, with a line in the report.

## The plan

`taskplan.py` turns `tasks.md` into the plan when its open items have `Files:` and `Checks:`, and `validate_plan` accepts the result.
Then there is no planner call and no plan critic: the spec critic and the person read that list. Otherwise the planner makes the plan
as before, and `implementation-plan.md` shows it.

## State

- **While a change is built** its `semipilot/` folder has the working files below. **When it is archived**, `record.py` moves them to
  `.semipilot/runs/<run>/` (not in git) and leaves `record.json`: the same keys, only what `metrics` and `eval` read. Everything that
  reads them goes through `record.read`, which also understands changes archived before 0.9.9.
- `implementation-progress.json` (in the change's `semipilot/` folder) is the checkpoint: tasks with status, attempts, commit,
  blocked reason, diff stats; budget used; infra summary; the test lock's checksums; critique history.
- `plan.json` lives in `state_dir` during the run (outside the repository) and is copied into that folder at
  the end, so `resume` and `rollback` work after the state dir is gone.
- Orchestrator-managed paths (that folder, `runs/`) are preserved across tree resets, excluded from task
  commits, and committed separately as `chore(<id>): run state (…)`.
- A stage's state is `.semipilot/stages/<id>/stage.json` (committed on its branch, so finding it in the base proves the merge) and
  `.semipilot/runs/stage-<id>.json` (live).
- Every task commit contains only that task's code: `feat(<id>): <title> (T<n>)`. The loop commits with
  `--no-verify` (reverts too), so project hooks cannot crash a run.
- `resume` continues at the stage that stopped: no plan yet → plan; tests not locked yet → write them; then the
  tasks, with blocked tasks given a fresh set of attempts.
- A tree reset never runs on another branch: if an agent switched branches, the orchestrator switches back and halts.

## Why inline roles instead of harness agent files

v0.1 loaded the planner and critics as Copilot custom agents (`--agent`). That tied the loop to one harness's agent
format. Inlining the role in the prompt gives the identical instructions on every harness; the one thing custom
agents added — restricted tools — moved to permission profiles that each adapter maps to its CLI's own rules, and
which the orchestrator backs up by verifying effects after every call. The knowledge context moved too: the
orchestrator resolves the tags itself and puts the reading list in the prompt, so read-only roles need no shell.

## Adding a harness

1. **Adapter** in `harness.py`:

   ```python
   class CodexHarness(Harness):
       name = "codex"
       label = "OpenAI Codex CLI"
       default_command = "codex"
       install_hint = "install the Codex CLI and log in"
       login_hint = "codex login"
       hard_forbidden = ("resume", "--last")           # anything that resumes a session or bypasses rules

       def _command(self, role, profile, prompt, log_dir):
           sandbox = {"read": "read-only", "write": "workspace-write", "none": "read-only"}[profile]
           return Invocation(self.executable + ["exec", "--json", "--sandbox", sandbox, "-"], stdin=prompt)

       def response(self, stdout):
           ...                                         # last agent message from the JSONL events; cost if reported

   HARNESSES = {h.name: h for h in (CopilotHarness, ClaudeCodeHarness, CodexHarness)}
   ```

2. **Defaults** in `defaults.yaml` under `harnesses.codex`: `command`, `allow`/`deny` (or nothing, if the CLI only
   has sandbox levels — then the orchestrator's after-the-fact checks are the guardrail), `failure_patterns`.
3. **Skills folder** in `skills_pack.SKILL_DIRS` (Codex reads `.agents/skills/`, which Copilot already uses).
4. **Tests:** add the dialect to `tests/fake_agent.py`, the name to `HARNESSES` and its real error strings to
   `ERRORS` in `tests/conftest.py`. The whole orchestrator suite then runs against it.
5. **Verify for real**: flags against `--help`, one `doctor --live` call, one write-profile call that must be denied
   `git push`, one read-profile call that must be denied a write. Record the result in
   [harnesses.md](harnesses.md#what-has-been-verified).

## Design records

- [design/pilotinloop-handoff-v2.md](design/pilotinloop-handoff-v2.md) — the loop's design of record: every rule
  and the bug it fixes.
- [design/copilot-cli-findings.md](design/copilot-cli-findings.md) — what Copilot CLI verifiably supports headless.
- [design/v7-playbook-assessment.md](design/v7-playbook-assessment.md) — why 0.4 added `protect`, the hooks, check
  output in merge requests, metrics and harness evals, and which of the AI-native SDLC playbook's suggestions it
  did not adopt
- [design/v6-loops-and-factories.md](design/v6-loops-and-factories.md) — why 0.3 added risk tiers, the review gate,
  cost reporting, chores and the forge commands, and what it deliberately left out.
