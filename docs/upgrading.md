# Upgrading

## From a downloaded zip (no network, no pip)

1. On GitHub: **Code → Download ZIP**. Bring the zip to the computer.
2. Unzip it and put the folder **next to your project**. Delete an older `semiPilotPro-main` there first.

   ```
   Projects/
     projectA/
     semiPilotPro-main/
   ```

3. In the project, on an up-to-date main branch and with no build running:

   ```bash
   cd Projects/projectA
   python3 ../semiPilotPro-main/update.py          # Windows: py ..\semiPilotPro-main\update.py
   ```

4. Start Claude Code or Copilot again.

The script says what it will do and asks first. The `semipilot` command then starts from that folder (a copy installed with pipx or pip is
removed), and the project's skills, hooks and OpenSpec schema get the same version, also when that is an older one. Your config,
`AGENTS.md` and code stay as they are. From 0.9.8 on, `.gitattributes` gets a marked block that collapses specs and lockfiles in a
request. It offers to commit its files.

- **Keep the folder**: `semipilot` starts from there. Moved it? Run `update.py` again.
- **Several projects**: run it in each. There is one `semipilot` command per computer, so all of them should use the same folder.
- **OpenSpec** is not in the GitHub zip. It comes with the [offline package](../offline/INSTALL-OFFLINE.md) and stays as it is.

A project that does not use semiPilot yet: `../semiPilotPro-main/bin/semipilot init --harness claude` once, then the script.

## To 0.12.0

With the steps above, or from a clone: `git pull` in semiPilot's folder, then `update.py` in each project. An open stage goes on.

- **A second request at the same time** needs nothing to set up where git and a lockfile are enough. Other things a fresh copy of your project needs go into
  `copies.setup` ([configuration.md](configuration.md#copies)). Started from a Claude Code session, it asks for nothing new: the same approvals.
- **Requests get smaller**: 500 lines of code instead of 1,000 (`size.max_lines`), split before anything is written down. So one wish can
  become several requests. Your own `size:` in the config counts, as before.
- **Shared test helpers** go to `tests/helpers/`. Your `tests.patterns` need no change. Tests that exist keep their own setup.
- **A change that was written down but not built** is no longer in the request. It waits in `.semipilot/runs/drafts/` on that computer, and
  its title stays on the list of what is left.
- **Own versions of the prompts**: `test-writer.md` has new `{helpers}` and `{helper_home}`, `stage-scope.md` a new `{per_task}`, `stage-draft.md` new
  `{max_text}` and `{max_text_small}`.
- **The VS Code office** is 0.2.0 and shows both requests: package and install it again ([vscode/README.md](../vscode/README.md)).

## To 0.11.0

With the steps above. Nothing to set up.

- **Changes of the look only**: semiPilot proposes the short way by itself ([stages.md](stages.md#only-the-look)). Your project keeps shared styles in a file that
  is not called `look.ts`, `styles.ts` or `theme.ts`? Add it to `look.files` ([configuration.md](configuration.md#look)); a list replaces the default.
- **An own version of the prompt `stage-scope.md`** does not know `look` yet: take it over from the new one, or start with `look:`.

## To 0.10.0

With the steps above, or from a clone: `git pull` in semiPilot's folder, then `update.py` in each project. An open stage goes on.

- **Nothing to set up** for the findings, the repair, the shorter specs, the time estimates and the costs.
- **Pictures of the screens** need a command of yours ([configuration.md](configuration.md#screens)). Without one everything is as before,
  except that agents open what is in `docs/product/look`, if that folder exists.
- **Own versions of the prompts** (`.semipilot/prompts/`): `test-writer.md` has a new `{scratch}`, `implementer.md` and `light-build.md` a new
  `{look}`, `stage-draft.md` a new `{max_scenarios}`, and `final-repair.md` is new. An old version keeps working without them.
- **Branches `kept/<change>`** are on your computer only. Delete one when you do not need it: `git branch -D kept/<change>`.
- **To turn things off**: `budget: {final_repairs: 0}`, `size: {max_scenarios: 0}`, `screens: {references: null}`.

## To 0.9.9

With a downloaded zip: the steps above. Finish or merge an open stage first if you can; one that is open goes on.

- **`tasks.md` has two more lines per item**, `Files:` and `Checks:`, and is the plan then. `/openspec-propose` and semiPilot write them. A
  change without them is planned as before. If you want the planner always: `openspec: {plan_from_tasks: false}`.
- **An archived change keeps `record.json`** instead of the checkpoint, plan and report, which move to `.semipilot/runs/`. Changes that are
  archived already stay as they are, and `metrics` and `eval` read both.
- **A wrong locked test can be corrected** by the test-fixer. The commit is called `correct a wrong locked test`, and the report asks you
  to read it.

## To 0.9.6

```bash
pipx uninstall semipilot; pipx install git+https://github.com/naneziris/semiPilotPro.git
cd your-project                      # on an up-to-date main
semipilot init --harness claude      # the skills and OpenSpec's semipilot schema
git add -A && git commit -m "chore: semiPilot 0.9.6"
```

Start Claude Code again. No network for that? [Update the offline package](../offline/INSTALL-OFFLINE.md#updating-later). A build that is
stuck because tests of several tasks share a file goes on with `semipilot`.

## From 0.8 to 0.9

```bash
pipx uninstall semipilot; pipx install git+https://github.com/naneziris/semiPilotPro.git
cd your-project
semipilot init --harness claude      # the new skills, and a context for OpenSpec in openspec/config.yaml
openspec init --tools claude,github-copilot --scope project   # /openspec-explore and /openspec-propose in your chat
git add -A && git commit -m "chore: semiPilot 0.9"
```

Start Claude Code again. A stage that is open continues. What is different:

- **[The whole pipeline](pipeline.md)** on one page, from an idea to merged code.
- **New features start in OpenSpec**: `/openspec-explore`, `/openspec-propose <name>`, then `/semipilot <name>`, which takes the change
  over ([chat.md](chat.md#a-new-feature-openspec-first)). `openspec init --tools claude,github-copilot --scope project` installs
  the commands; `semipilot init` points them at your problem statement and journey (`context:` in `openspec/config.yaml`).
- Put what the product is for in `docs/problem-statement.md` and how people move through it in `docs/product/journey.md`
  (other paths: `stage.problem_statement`, `stage.journey`). Every proposal then names the need it serves and where it fits.
- Changes are written the way `/openspec-propose` writes them (`openspec instructions` per file). Same file names as before.
- `tasks.md` is the plan: the proposal lists its items, and a risky change's plan follows it one item per task.
- The drafter may ask one question instead of guessing.

## From 0.7 to 0.8

```bash
pipx uninstall semipilot; pipx install git+https://github.com/naneziris/semiPilotPro.git
cd your-project
semipilot init --harness claude      # the new /semipilot skill, and the rule that asks you before an approval
git add -A && git commit -m "chore: semiPilot 0.8"
```

Start Claude Code again, then `/semipilot`. An open stage of 0.7 continues. `semipilot` in a terminal works as before, with these
differences:

- `semipilot` after a merge asks before it starts the next stage.
- Low and medium risk plans are read by one critic instead of two (`plan_critics` in the config puts the second one back).
- An answer that differs from the suggestion no longer makes it read the project again, unless it changes the split.
- The agents of a build may not run `semipilot`.

Worth adding to `.semipilot/config.yaml`: [`ready` and `environment`](stages.md#what-must-be-running).

## From 0.6 to 0.7.0, the locked version

0.7 has one way to use it: `semipilot "what I want"` and `semipilot`. You no longer choose between chat and terminal, change and
goal, loop and interactive, and you do not start, approve, review, open and archive one by one.

```bash
npm i -g @fission-ai/openspec
pipx install --force git+https://github.com/naneziris/semiPilotPro.git@v9
cd your-project
semipilot init            # refreshes the skills and the schema, removes retired skills, adds the knowledge layer
semipilot doctor
```

**Before you upgrade**, finish or merge what 0.6 has in progress: goals cannot be continued by 0.7, and `requirements.md` features
(the flow before OpenSpec) cannot be built or converted any more. A single OpenSpec change in progress can be finished:
`semipilot go <id>`.

| 0.6 | 0.7 |
|---|---|
| `/semipilot <what you want>` in the chat, reply `approve` | `semipilot "<what you want>"` in the terminal, answer `y` |
| `semipilot go`, again and again | it builds until it is done. `semipilot` after the merge |
| the planner's questions in a file | asked before you approve, in the terminal |
| goals, changes side by side in worktrees | stages, changes one after another on one branch, one request |
| one request per change | one request per stage |
| a stop for the plan, at high risk after every task | the plan is part of the approval; the request says what to read completely |
| a quota stop, then you resume | it waits for the reset |
| `semipilot archive` after the merge, then a commit | done on the branch before the request |
| `/semipilot-scribe` after the review | the cards are updated by the task that changes the module |
| `semipilot go` without an id | the same as `semipilot` |

**Removed:** `semipilot goal`, `semipilot migrate`, the `goals:` settings, `requirements.md` features and eval tasks, and the skills
`semipilot-refine`, `semipilot-run`, `semipilot-scribe`. `/semipilot` now explains and helps you review. The single commands for one
OpenSpec change (`run`, `resume`, `verify`, `mr`, …) still work; they left the main documentation.

**Changed defaults:** `autonomy.tiers.high.task_review` is `false`. `semipilot init` installs the knowledge layer (`--no-knowledge`) and
sets up OpenSpec by itself.

## From v8 (semipilot 0.5) to v9 (0.6)

0.6 makes semiPilot one entry point and one command, and adds goals. Every 0.5 change, run and checkpoint carries
over; a run interrupted on 0.5 resumes on 0.6.

```bash
pipx install --force git+https://github.com/naneziris/semiPilotPro.git@v9
cd your-repo
semipilot init            # installs the new /semipilot skill next to the others
semipilot doctor          # new lines: the effort flag, the models and effort in force
```

What behaves differently without you changing anything:

| Change | Effect | To get the 0.5 behaviour |
|---|---|---|
| **`model_preset: auto`** | On Claude Code, roles with no model set get `opus` (planner, critics, reviewer, `spec critique`) or `sonnet` (test-writer, implementer, test-fixer, chore). Copilot CLI: no change. | `model_preset: none` |
| **`effort: auto`** | Every call passes `--effort`: high for planning, critique and review (xhigh at high risk), medium for building (high at high risk). | `effort: {<role>: null, …}` or `harnesses.<name>.effort_flag: null` |
| **`escalate_on_retry`** | A task's last attempt, or the attempt after the same error came back twice, runs on the planner's model with one level more effort — once per task. Before, the same error twice stopped the task at once; now it gets that one escalated attempt first. | `escalate_on_retry: {enabled: false}` |

New: `/semipilot` (the one chat entry point), `semipilot go` (the one terminal command), `semipilot spec critique`
(Gate 1 in a fresh read-only process), goals (`semipilot goal …`, removed in 0.7), and
[shortcut.md](../shortcut.md). The 0.5 skills and commands all still work.

## From v7 (semipilot 0.4) to v8 (0.5)

0.5 makes semiPilot an add-on to [OpenSpec](openspec.md): features become OpenSpec changes, written with
`/openspec-propose` and the `semipilot` schema, approved with `/semipilot-spec-critic` (a hash-pinned
`approval.json`), built with `semipilot run <change-id>`, archived with `semipilot archive`. The loop's back end —
the orchestrator, every guarantee, risk tiers, protect, hooks, chores, harnesses — is unchanged.

```bash
npm i -g @fission-ai/openspec                                                  # OpenSpec is now a prerequisite
pipx install --force git+https://github.com/naneziris/semiPilotPro.git@v8     # or download the v8 ZIP
cd your-repo
openspec init             # if the project does not use OpenSpec yet
semipilot init            # 0.5 skills, the semipilot schema, `schema: semipilot` (--per-change keeps OpenSpec's default)
semipilot doctor          # new lines: OpenSpec CLI and version, the schema, v7 features left, changes that need attention
```

**One version of overlap.** 0.5 still runs v7 `requirements.md` features (with a deprecation note) and still installs
`/semipilot-refine`, marked deprecated. 0.6 removes them.

| You have | Do |
|---|---|
| A run in flight on 0.4 | Finish it as a v7 feature: `semipilot resume <slug>` works on 0.5 |
| A v7 draft or an approved feature not yet built | `semipilot migrate <slug>` → `openspec/changes/<slug>/` (a draft: rewrite the scenarios as real WHEN/THEN, then `/semipilot-spec-critic <slug>` → `approve`) |
| Built and merged v7 features | Nothing; their checkpoints still count in `semipilot metrics` |
| `harness-evals/` tasks with `requirements.md` | Unchanged; new tasks can be `change/` folders (`semipilot eval --from-change <id>`) |

What behaves differently:

| Change | Effect |
|---|---|
| `semipilot init` in an OpenSpec project | installs `openspec/schemas/semipilot/` and sets `schema: semipilot` in `openspec/config.yaml` (only that line) |
| `semipilot intake` in an OpenSpec project | creates `openspec/changes/<slug>/` (as `openspec new change` does) with `issue.md`, instead of a `.semipilot/features/` folder |
| `semipilot status` | lists OpenSpec changes and v7 features (marked `(v7)`) |
| `semipilot metrics` | also reads archived changes' checkpoints |
| eval results | record each variant's harness and models, and a cost normalised to dollars (premium requests × `cost.premium_request_usd`) |
| plan schema | tasks may carry `covers` (tasks.md item ids); required for OpenSpec changes |
| small changes | may say `Delivery: interactive` and be built in a chat, then proven with `semipilot verify` instead of a run ([openspec.md](openspec.md#interactive-delivery)) |

New config keys: `openspec:` (command, validate, strict, require_tasks_coverage, eval_on_archive) and
`evals.hidden_test` (model, harness) — [configuration.md](configuration.md#openspec).

## From v6 (semipilot 0.3) to v7 (0.4)

0.4 adds rules that hold and measurements; the loop builds as before. Config, requirements, plans and checkpoints
carry over; a run interrupted on 0.3 resumes on 0.4.

```bash
pipx install --force git+https://github.com/naneziris/semiPilotPro.git@v7     # or download the v7 ZIP
cd your-repo
semipilot init            # 0.4 skills; on Claude Code also the guard hooks (--no-hooks to skip)
semipilot doctor          # new lines: protect rules, Claude Code hooks
```

What behaves differently without you changing anything:

| Change | Effect | To get the 0.3 behaviour |
|---|---|---|
| **The loop's agents may not run** `gh`, `glab`, `vercel`, `netlify deploy`, `fly deploy`, `firebase deploy` or the remote Supabase commands (`db push`, `db reset`, `migration up`, `link`, `functions deploy`, `secrets`). | The deny-list refuses them; refused calls show up in the report's warnings. On the loop's deny-lists a rule's flags are not matched, so `supabase db reset` and `supabase migration up` are refused locally too. | `protect: {commands: []}` |
| **Claude Code agents may not read or edit** `.env*`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `id_rsa*`, `id_ed25519*`, `secrets/`. `.env.example` is included. | Refused by the deny rules. | `protect: {paths: [...]}` with your own list, or `[]` |
| **The change scan** after every agent call. | A changed protected file or an added line that looks like a key stops the run with `protected_change` (exit 2) before anything is committed. | `protect: {paths: [], diff_patterns: []}` |
| **Check output is kept** in the checkpoint and pasted into `semipilot mr` descriptions. | Longer descriptions, with the proof. Output matching `diff_patterns` is redacted. | `forge: {check_output_lines: 0}`, `check_output_keep_lines: 0` |

New, and off until you use them: `semipilot hooks` (on Copilot projects), `hooks.after_edit`,
`semipilot metrics`, `semipilot eval`. See [protect.md](protect.md), [metrics.md](metrics.md), [evals.md](evals.md).

## From v5 (semipilot 0.2) to v6 (0.3)

0.3 changes **where the human is**, not how the loop builds. Your config, requirements, plans, cards and skills
carry over; a run interrupted on 0.2 can be resumed on 0.3.

```bash
pipx install --force git+https://github.com/naneziris/semiPilotPro.git@v6     # or download the v6 ZIP
cd your-repo
semipilot init            # replaces the semipilot-* skill folders with the 0.3 ones; never touches your config
semipilot doctor          # new lines: risk tiers, forge, Copilot usage source
```

What behaves differently without you changing anything:

| Change | Effect | To get the 0.2 behaviour |
|---|---|---|
| **Paths raise the risk tier.** A plan touching `**/auth/**`, `**/billing/**`, `**/payments/**`, `**/migrations/**`, `**/*.sql`, `.github/workflows/**` or `.gitlab-ci.yml` runs at least at `medium`. | The run stops once with `plan_approval`; `semipilot approve <feature>` continues. | `autonomy: {escalate: {medium: []}}` |
| **A reviewer call after the last task.** | One more model call per run; the report opens with a review packet (section 0). Sections 1–11 are unchanged. | `review: {agent: false}` (the packet stays, without the reviewer's lines) |
| **Red check after the tests are locked.** | One scoped test run per task before implementation; a task whose tests already pass gets a warning. | `tests: {red_check: off}` |
| **Exit code 3** for `plan_approval` and `task_review` (it already meant "questions to answer"). | Scripts that treat every non-zero exit as failure see a 3 where a person is needed. | — |
| **Copilot usage** is read from `~/.copilot/session-state` after each call. | *Agent usage* lines in the report; nothing about the calls changes. | `harnesses: {copilot: {usage: {source: "off"}}}` |

Requirements written before 0.3 have no `risk:` line; they run at `autonomy.default_risk` (`low`) exactly as
before. New ones get a tier from `/semipilot-refine`. To require one everywhere: `autonomy: {require_risk: true}`.

New, and off until you use them: `semipilot approve` / `replan` (only for medium/high-risk features),
`semipilot intake`, `semipilot mr`, `semipilot chore`, `budget.max_cost_usd` / `max_premium_requests`,
`cost.premium_request_usd`. See [autonomy.md](autonomy.md), [forge.md](forge.md), [chores.md](chores.md).

**Overrode the loop's prompts?** `.semipilot/prompts/` and `.semipilot/roles/` overrides keep working. Two new
names can be overridden: `reviewer` (role = the rubric, and prompt) and `chore` (prompt).

## From v4 (semipilot 0.1) to v5 (0.2)

0.2 makes semiPilot harness-neutral: the loop runs on GitHub Copilot CLI **or** Claude Code, the interactive steps
are Agent Skills instead of Copilot prompt files and agents, and the knowledge layer's tooling is one Python file.
Your requirements, plans, reports and cards carry over unchanged.

## Steps

```bash
pipx install --force git+https://github.com/naneziris/semiPilotPro.git@v5     # or download the v5 ZIP
cd your-repo
semipilot init --harness copilot      # keeps your config (only adds `harness:`), installs the skill pack (or claude)
semipilot kb init --force             # only if you have the knowledge layer: adds kb.py, switches hook + CI
semipilot doctor
```

Then clean up what `doctor` lists as no longer used (it never deletes anything itself):

| v4 file | Replaced by |
|---|---|
| `.github/prompts/refine-requirements.prompt.md`, `.github/agents/refiner.agent.md` | `semipilot-refine` skill (`/semipilot-refine`) |
| `.github/prompts/spec-critic.prompt.md`, `.github/agents/spec-critic.agent.md` | `semipilot-spec-critic` skill |
| `.github/agents/pilotinloop-{planner,spec-critic,plan-critic}.agent.md` | inlined role prompts (`src/semipilot/roles/`) |
| `scripts/kb/kb-*.mjs`, `kb:*` scripts in `package.json` | `scripts/kb/kb.py` |

Commit the result. Progress files are unchanged, so a run interrupted on v4 can be resumed with v5.

**Customised the v4 loop agents?** If you edited `.github/agents/pilotinloop-*.agent.md`, those edits no longer take
effect. Port them to `.semipilot/roles/<planner|plan-fidelity-critic|plan-critic>.md` (start from `src/semipilot/roles/`).

**`runner.command` set in your config?** It overrides the harness's executable. Remove it when you switch harness (or
use `harnesses.<name>.command`); `init` warns when it does not match.

## What changed

**The loop no longer uses `--agent`.** The planner and critic definitions are inlined into every call, followed by
the task. Tool restrictions moved to permission profiles mapped to each harness's own rules (`read` for planner and
critics, `write` for test-writer, test-fixer and implementer). The orchestrator now also resolves the knowledge
layer's tags itself and hands every agent the reading list — in v4 the read-only roles were told to run `kb-resolve`
but were not allowed shell access to do it.

**Config.** New: `harness`, `roles`, `harnesses.<name>.{allow, deny, failure_patterns, …}`, `instructions_file`.
Gone: `runner.agents`, `runner.allow_tools`, `runner.deny_tools` (ignored; `doctor` lists them). The deny list grew:
`git commit`, `git switch`, `git stash`, `git rebase`, `git merge` are now denied too. `failure_patterns` at the top
level now means *extra* patterns for the active harness. `preflight.token_expiry_env` defaults to
`SEMIPILOT_TOKEN_EXPIRES_AT` (the old `COPILOT_TOKEN_EXPIRES_AT` is still read).

**Stop reason** `copilot_unavailable` is now `agent_unavailable`.

**Instructions.** `AGENTS.md` is the default instructions file (both harnesses read it). An existing
`.github/copilot-instructions.md` keeps working; with Claude Code, `init` adds a one-line `CLAUDE.md` importing it.

**Interactive steps.** `/refine-requirements` → `/semipilot-refine`, `/spec-critic` → `/semipilot-spec-critic`,
`@scribe` → `/semipilot-scribe`. New: `/semipilot-run` (operate the loop from chat) and `/semipilot-knowledge`
(the knowledge-layer workflows that used to be `/bootstrap-knowledge-layer`, `/impact`, `/new-card`, `/sync-cards`).
VS Code's newer Copilot agent harness does not load `.prompt.md` files; skills work everywhere.

**Knowledge layer.** `kb.py` has the same semantics and produces the same content as the Node scripts on the same
cards (the same resolved file lists, the same manifest apart from its `$generated` line). Differences: the output
labels read `kb validate:` / `# kb resolve` / `kb index:` instead of `kb-validate:` / `# kb-resolve` / `kb-index:`
(adjust anything that greps them); `kb.py index --check` accepts a Node-written manifest, but the Node check rejects a
Python-written one — switch the whole team at once; `code:` paths that escape the project root are now rejected; CRLF
card files are accepted. `drift` no longer needs the TypeScript package and also reads Python imports. The CI workflow
needs no install step.

**Safety.** New guard: an agent that switches branches halts the run. Permission-bypass flags are refused for both
harnesses.

See [CHANGELOG.md](../CHANGELOG.md) for the full list.
