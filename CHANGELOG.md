# Changelog

All notable changes to semiPilot. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow
[Semantic Versioning](https://semver.org/) (0.x: minor versions may change behaviour, and say how in
[docs/upgrading.md](docs/upgrading.md)). Branches: `main` = 0.8.x and later, `v9` = 0.6.x and 0.7.x, `v8` = 0.5.x, `v7` = 0.4.x, `v6` = 0.3.x, `v5` = 0.2.x, `v4` = 0.1.x, `v3` = the manual pipeline.

## [0.12.0] — 2027-01-01

Two requests at once, and smaller ones. The typical request of one project had 428 lines of code and 1,941 of tests; 60% of its test lines came before the first
test, because every file brought its own setup.

### Added
- **A second request beside the one that is open**: `semipilot new "…"`, or just say it in the chat. It gets a second copy of the project (`<project>-2`, a
  git worktree, with your `.env` files and installed packages), so you can work it out and approve it while the first one is built. Builds take turns, because they
  share the test database. A request that changes the same files as one that is not merged waits for that merge; then the new code is brought in
  and its specs are read once more. `semipilot status`, the chat and the VS Code office show both. `semipilot copies` lists and removes them; `copies` in the config.
- **Shared test helpers.** The test-writer could only create files that are named like tests. It now creates and reuses helpers (`tests.helpers`), and is told which there are.
- **The expected size of the whole request, before you approve**: code, tests, and specs, going by what was built in the project before.

### Changed
- **500 lines of code per request** instead of 1,000. A split that is larger goes back before anything is written down; a change that has too
  many tasks once it is written down is cut to its first useful part, and the rest goes under *Later*. Your answer counts more than the limit.
- **Shorter text**: proposal, design and tasks have a limit (`size.max_text`), a fix a lower one.
- **Small corrections are light builds** more often.
- Lines per task are compared with changes of the same kind: a task of a fix is a fraction of one of a feature.

### Fixed
- **A request has only what was built.** The specs of a change that was left out or got stuck are not in it any more; they wait on your
  computer and are used when the change comes up again.

## [0.11.0] — 2027-01-01

One small correction of a screen took 78 minutes and $18 for 14 lines of code: specs, a critic, locked tests and a reviewer, for something
only a person can judge.

### Added
- **A path for changes of the look only.** Spacing, sizes, colours, the order of what is there: say what you want as always. semiPilot sees that it is
  nothing else and proposes the short way; *Write specs first* is one click away. One agent changes it, your existing checks run, and you
  look at it in your app: *Keep it*, *Change something* or *Undo it*. No specs, no critic, no reviewer. (`look: …` in front skips the
  proposal.)
- **Scripts see when it is more than that**: other files than screens and styles, more than 150 lines, a path your project calls risky, or a change
  in handlers, state, links, conditions or shown values. The agent may try to do less; otherwise it is built the normal way, with your
  approval. Settings: `look` in the config, `look.max_lines: 0` = off.
- **Tests and specs that say the old look may follow it**, and you see each of those changes before you keep it. A test may only change when its
  old version fails with the new look. None may be removed, renamed, skipped or check less, and a spec keeps its scenarios.

### Fixed
- A small edit starts what your checks need (`ready:`), like a build does.

## [0.10.0] — 2027-01-01

From the lessons of a whole project, 143 changes. Smaller findings of the reviewer were never shown, finished work was thrown away
over a leftover file, screens passed every test and did not look like the design, and nobody knew when to come back.

### Added
- **Every finding of the reviewer is shown**, numbered, with its file and line. *Fix these first* (or `semipilot "fix 1 3"`, `"fix all"`) sends the
  ones you pick back as a correction of the same request. Nothing is fixed without your choice, and it is proposed first as always.
- **One repair before a finished build is undone.** All tasks are done and only the full run at the end fails: one agent call may put it
  right, in the code of this change or in a test written for it, never in an older test. It is a commit of its own and the report says so
  (`budget.final_repairs`, 0 = off).
- **What was built stays on a branch**, `kept/<change>`, when a change is undone after all. The message and the request name it.
- **Pictures of the screens before you merge** (`screens.command`): your project's command takes them, semiPilot puts each next to the picture of
  how it should look (`screens.references`, `docs/product/look`). It never stops a request.
- **The agents that write specs and code are told to open those pictures**, also without a command.
- **When you are needed**, as a range of clock times: in the status line, the live line, `semipilot status`, "how is it going?", at the start of a
  build and after every task, with the steps that are still to come. Worked out from this project's own past builds, without a model;
  from 8 finished builds on. It says so when a step takes longer than usual.
- **`semipilot metrics` shows what everything cost**: also specs, their reviews, light builds and what was undone. Before, only finished full
  builds were counted. It also says how often its time estimates would have been right.

### Changed
- **A low risk change has at most 12 new scenarios** (`size.max_scenarios`). With more, the drafter is asked once to shorten them or to say why; the
  reason is in the proposal.
- The test-writer has a folder to try things out, outside the project's tests. New test files that prove no scenario are removed before the
  tests are locked, and the report lists them.

## [0.9.9] — 2026-12-24

Less in the request, and less to pay. In one project two thirds of the cost was planning, and 2,000 of a request's 4,700 lines were
semiPilot's own files.

### Changed
- **`tasks.md` is the plan.** Its items say which files they change (`Files:`) and which scenarios they make true (`Checks:`), and where it
  helps `Creates:` and `Needs:`. A script turns that into the plan, so no planner reads all the code a second time to retell it, and no
  critic reads the retelling. The spec critic checks the new lines. A list without them, or one the scripts refuse, goes to the planner as
  before (`openspec.plan_from_tasks: false`: always).
- **A finished change leaves about 30 lines** (`record.json`) instead of its checkpoint, plan, report and what was tried. Those are on the
  branch while it builds and on your computer afterwards. `stage.json` is a third as long. `metrics` and `eval` give the same numbers, also
  for changes archived earlier.

### Fixed
- **A wrong locked test no longer ends a build.** When the implementer stops because of one, the test-fixer looks at it without the code
  in the tree. It corrects the test, or says why it is right; then the question goes to you as before. No test can be removed that way,
  the correction is a commit of its own, and the report asks you to read it.
- **Changing the specs of a stuck change no longer throws all its tests away.** They come back, and the test-writer changes only those whose
  scenario changed, with the reason why the build got stuck.

## [0.9.8] — 2026-12-24

### Added
- **A request says how much there is to read**: "640 lines of code to read, in 11 files. Not line by line: 900 of tests, 300 of specs and
  notes, 7,000 of generated files." Per change too, in the request, the chat and the terminal.
- **A warning before you approve** when a change has more than 8 tasks, or when what was built in this project before says it will pass
  1,000 lines, and how to split it. The chat offers *Make it smaller*.
- **One limit for the whole request** (`size.max_lines`, 1,000 lines of code): a stage leaves its next changes for the next request
  instead of passing it. Until now four changes of 3,000 lines each were allowed. A single change is still built whole.
- `semipilot init` marks specs and lockfiles in `.gitattributes`, so GitHub and GitLab show them collapsed (`size.collapse: false` to not).

### Changed
- `/openspec-propose` and the scoper aim at 6 tasks per change, 500 lines per change and 1,000 per request.

## [0.9.7] — 2026-12-23

### Added
- **`update.py`**: put a downloaded `semiPilotPro-main` next to a project, run the script in the project, and the `semipilot` command and the
  project are on that version. No network, pip or pipx ([how](docs/upgrading.md#from-a-downloaded-zip-no-network-no-pip)).

### Fixed
- After `semipilot init` git could miss updated skill files, because they came with an old file date and the same size: they were
  updated on disk but not committed. If `git status` shows skill files you did not touch, commit them.

## [0.9.6] — 2026-12-23

### Fixed
- **A task was checked with tests of later tasks when they shared a file.** All tests are written first, and those of later tasks are
  left out of a task's checks, but only as whole, new files. A new `App.test.tsx` with the tests of two tasks, or a new test
  added to one that existed, made the first task fail until it was stuck, though its code was right. Now:
  - A script looks after the test-writer: tests of several tasks in one file go back to it once, with the names. Still
    mixed: it stops before any code is written (`tests_shared`).
  - A test file that existed is checked as it was until the last task with tests in it is built. The old tests keep counting.
  - A file belongs to a task by the names of its tests. `test_add_twice` is no longer taken for `test_add`, and a word in a comment
    no longer counts. Builds that got stuck on this go on with `semipilot`.
- `ready:` and `environment:` also count outside a stage: `go`, `run`, `resume`, `approve` and `verify` look at them first. A key that was
  only set there was missing in the tests.
- After `/openspec-propose`, and in `semipilot status`, the next step is `/semipilot <change>`, not `semipilot spec critique`, whose
  verdict was not reused. A change that is only a proposal is shown as planned.
- The skill, the messages and the FDE kit use OpenSpec 2's command names (`/openspec-explore`, `/openspec-propose`).
- `tasks.md` no longer gets steps for `kb.py index` or the manifest: semiPilot does that itself.

### Changed
- `semipilot`, `semipilot status`, `doctor` and the chat say when the project's skills are from another version than semiPilot.
- A single change that is built says on which branch it is committed and which `git diff` shows it.
- The offline package and the FDE kit of 0.9.3 are part of `main` now, so every release has the zip. It works with Python 3.14 and 3.15 too.

### Added
- **semiPilot Office** ([vscode/](vscode/README.md)), a VS Code extension: every agent is a small character at a desk, and a bubble says what
  it is doing now. Live, it only reads files semiPilot writes anyway, and it uses no tokens. Installed by hand from a `.vsix`.

### Docs
- **[The whole pipeline](docs/pipeline.md)** on one page: split a big feature with explore, keep the parts as OpenSpec draft changes,
  propose and build one at a time, review, and pick it up again another day. The other pages point there.
- The plan is what `openspec view` shows. semiPilot's own list of what was left for later is described as leftovers, not as a plan.
- OpenSpec 2's command names: `/openspec-explore`, `/openspec-propose`, `/openspec-apply-change` instead of `/opsx:*`.
- Troubleshooting: skills older than the CLI, where to see the changes of a finished build, `environment:` in single steps.

## [0.9.5] — 2026-12-22

### Fixed
- **The list of what is left for later kept what was already built, and the same thing several times.** Entries were only compared
  by exact title, and only left the list when the next stage was started from "what is next". Now an entry leaves it when a
  later stage builds the same change, or says that it takes the entry on. A change that got stuck and was built in a later round is no
  longer "left over".
- The scoper did not know the list, so every new request added its own version. It now gets the list, answers with what the
  stage settles (`covers`, shown before you approve), and may add at most `stage.max_later` (5) entries.
- A change taken over from OpenSpec settles entries too: `Takes off the list: <title>; <title>` in its `proposal.md`.
- What you drop from the list was only dropped on your computer. The next stage now records it, so it is gone for everybody once that is merged.

### Changed
- `/semipilot` says that there is nothing to exit before `/opsx:explore`, and when `/opsx:propose` has to wait.

## [0.9.4] — 2026-12-21

### Fixed
- A plan whose tasks carry a `category` (the kind of work, which the planner has been asked for since 0.8.5) was refused by
  semiPilot's own plan format check, so risky changes could not be planned at all. The format now allows it.

## [0.9.3] — 2026-12-21

### Added
- **The FDE kit lives here now** (`fde-kit/`): `AGENTS.md`, the discovery-interview and problem-statement skills, and the
  quickstart, updated for the OpenSpec-first flow (`/opsx:explore`, `/opsx:propose`, `/semipilot <change>`). No third-party
  skills are included.
- **An offline package with every release.** A `v*` tag builds `fde-offline-<version>.zip` (GitHub Actions,
  `.github/workflows/offline-release.yml`) and attaches it to the release: semiPilot with the Python packages it needs for
  macOS, Windows and Linux (Python 3.10-3.13), OpenSpec with its packages and an `openspec` command, the FDE kit, and
  `INSTALL-OFFLINE.md`. For computers that cannot reach GitHub, PyPI or npm. `scripts/build-offline.sh` builds the same zip
  locally. Nothing of it is committed: the repository holds no third-party code.

## [0.9.2] — 2026-12-21

### Changed
- **New features start in OpenSpec.** `/opsx:explore` and `/opsx:propose <name>` (OpenSpec's own commands), then
  `/semipilot <name>` (or `semipilot <name>` in a terminal): semiPilot takes the written change over as a stage of one change.
  A fresh critic reads it, what it rejects is corrected in the change's files, the risky plan follows `tasks.md`, and the
  approval, build, review and request are as for any stage. The change may still be uncommitted. `/semipilot` asked for a new
  feature in words suggests these steps first; for small, clear things it still scopes and writes the change itself.
- `semipilot init` adds a `context:` to `openspec/config.yaml` (never over one of yours) that points explore and propose at the
  problem statement and the journey, and tells you when OpenSpec's chat commands are missing.
- The schema's apply instruction hands a `semipilot` change to `/semipilot <change>` instead of building it in the chat.

### Removed
- 0.9.0's own explore step in `/semipilot` (`explored.md`): OpenSpec's `/opsx:explore` does it.

## [0.9.1] — 2026-12-21

### Added
- **Review any open merge request by its URL**: `/semipilot-review <url>` in Claude Code (a new skill), or
  `semipilot review-mr <url> --model <model>`. GitHub and GitLab, read with `gh` / `glab`. The reviewer semiPilot runs after
  a build (rubric, findings with file and line, where to read first), with the code around the change when the request is in
  this repository. Saved under `.semipilot/runs/mr-review/`; `semipilot review-mr --post <url>` puts it on the request as a
  comment, only when the person says so (Claude Code asks every time).
- **The person always chooses the model.** `semipilot models` lists what the agent CLI offers (Claude Code's names, or Copilot
  CLI's `--model` choices) plus the models in the config (`review.models`). The skill asks every time; the command asks in a
  terminal and refuses without `--model` elsewhere.

## [0.9.0] — 2026-12-21

### Added
- **Explore first.** In the chat, a new feature or anything vague starts with a choice: explore it with Claude first, or go
  straight to a proposal. Exploring follows OpenSpec's own explore skill when the project has it (`openspec init --tools
  claude,github-copilot --scope project`), starts from the problem statement and the user journey, asks one question at a
  time, and ends by saving what was agreed (the story, where it fits, decisions, out of scope, open questions). The next
  request takes it along: the scoper asks nothing it settles, the drafter builds on it, and it is kept with the stage as
  `explore.md`.
- **What the product is for.** `stage.problem_statement` (default `docs/problem-statement.md`) and `stage.journey` (default
  `docs/product/journey.md`). When they exist, the scoper and the drafter read them, and every proposal names the need it
  serves and where the user reaches it from and goes next.
- The drafter can ask one question instead of guessing when something would change what gets built (chat: asked; at most two
  per stage).

### Changed
- **The drafter follows OpenSpec's propose workflow**: `openspec status` for the order, `openspec instructions <artifact>`
  for each file's template and rules, and a look at the code before it writes, as `/opsx:propose` does. The files keep
  OpenSpec's names, so colleagues who use OpenSpec without semiPilot review them like any other change.
- **`tasks.md` is the plan.** The proposal in the chat lists its items. A risky change's plan follows it one item per task, in
  its order, and plans no work it does not have; `implementation-plan.md` now only adds the files, interfaces and checks per
  item. Before, the planner made a second plan of its own next to `tasks.md`.

## [0.8.6] — 2026-12-18

### Added
- The list: everything earlier requests left for later, newest request first, with where each came from. `semipilot later` or
  "what's next?" in the chat, free. `semipilot later --drop "<title>"` (or "drop X" in the chat) takes something off it, on this
  computer. A finished stage says how many more are on the list, and the offer after a merge says how many it does not show.
  Before, it showed only what the last request left, and nothing until a build had finished.

## [0.8.5] — 2026-12-18

### Added
- Kinds of work (`task_categories`: ui, data, api, logic, setup by default). The planner labels every task; a task without a
  label gets the kind that owns most of its files, which also labels plans from before. The overview shows per kind how often the
  first try passed, how often the stronger model was needed, and what it cost: the evidence for trying a cheaper model on one kind.
  New kinds are never made up: the overview suggests one once the planner has called three tasks `other: <the same name>`.

## [0.8.4] — 2026-12-18

### Added
- `semipilot eval` (and "which parts are worth it?" in the chat) starts with what each feature cost and how long it built. Since
  0.8 that is recorded; for older features it is added up from the logs and marked.

## [0.8.3] — 2026-12-18

### Changed
- Cheaper critics by default: the spec critic on Sonnet up to medium risk (Opus at high), one plan critic and only from medium
  risk (`plan-fidelity-critic`, on Sonnet), both at medium effort. `plan_critics.high: [plan-fidelity-critic, plan-critic]`,
  `spec_critic.medium: null` and `effort` put the stronger ones back.

## [0.8.2] — 2026-12-18

### Changed
- Critic rounds are limited and cheaper. The specs get at most 2 rounds (`max_spec_critique_rounds`, it was 3); after that the
  objection goes to you. In a second round a critic only checks whether its own objections are fixed, and a plan critic that
  accepted is not asked again. On the first real project, critics re-reading everything made two thirds of a stage's cost.

## [0.8.1] — 2026-12-18

What the first real feature with the chat showed.

### Fixed
- The chat did not show a question, and summarised a proposal into one line. semiPilot now writes what the chat shows (`show`,
  with `choices` and `tell_the_person` in every result of `semipilot chat`), and `wait` prints nothing but its result.
- The result names its cost and time in its first sentence.
- After a merge it went back to the branch the stage was started from, even when that branch had been merged into `main` too.
  It now goes to the default branch when the stage reached it, and asks before it starts a stage anywhere but there.
- `semipilot eval` alone (or "which parts are worth it?" in the chat) says what each part of semiPilot cost here, what the
  logs already show (what the spec critic rejected, what the reviewer found), and which experiments can run with the finished
  features there are, with a cost estimate and the smallest difference each could show. `semipilot eval <experiment>`
  (planner-sonnet, no-plan-critics, no-knowledge-layer, implementer-opus) writes the missing hidden tests, asks, and says
  what to do. The suite as before: `semipilot eval --all`.
- `spec_critic`: who reads the specs before you approve, per risk tier. Low risk now gets Sonnet; `off` leaves only
  `openspec validate`, and the proposal says that nobody else read it. On the first real project the strong critic cost 28 %
  of everything and found real flaws only at medium and high risk.
- Every finished stage copied its change into `harness-evals/` a second time. The eval task now names the archived change
  (`change:` in `task.yaml`) instead.

## [0.8.0] — 2026-12-17

One place to work: the chat. The first real project showed that switching between a terminal and Claude Code, and reading proposals
written for engineers, was the hard part.

### Added
- **`/semipilot` does the whole flow in Claude Code's chat** ([docs/chat.md](docs/chat.md)): one question at a time with its choices, the
  proposal in plain words, your approval, the build in the background, the review. `semipilot chat …` is what it uses: a process of its
  own does the work, so closing the chat does not stop it.
- **Only you approve.** An `ask` rule makes Claude Code ask you before a build starts or work is thrown away, in every permission mode
  ([docs/protect.md](docs/protect.md#approving-is-yours)).
- **`ready:` and `environment:`**: what has to be running, looked at before your approval and whenever a check fails. A stopped database or a
  missing key no longer costs attempts ([docs/stages.md](docs/stages.md#what-must-be-running)).
- The proposal shows what the spec critic wants you to know. Until now that was only in a file.
- In the chat, an agent that stops with a question during the build gets your answer instead of leaving the change out.
- The end of every stage says how long it worked and what it cost at list prices, light builds included.

### Changed
- `semipilot` after a merge asks before it starts the next stage. It used to start, and spend, at once.
- An answer that differs from the suggestion goes straight to the specs. The project is read a second time only when the answer changes
  how the work is split.
- One critic reads a low or medium risk plan, two a high risk one (`plan_critics`).
- A coding agent that sees that another attempt cannot help stops and says why.
- The questions of a conversation that was cut off are kept: the same request asks them again without reading the project again.
- The agents of a build may not run `semipilot`.

## [0.7.4] — 2026-12-17

### Fixed
- A change of several tasks could not be built in a project whose checks read the whole project (`tsc`, `next build`, `mypy`): the
  tests of all tasks are written first, and those of later tasks import code that does not exist yet, so the first task failed every
  time. The checks after a task now leave out the tests of tasks that are not built yet. The final checks still run everything.
- A build that gets stuck keeps its plan, its tests and its finished tasks. `semipilot` offers to go on from there, under the same
  approval, instead of planning and writing the tests again.

## [0.7.3] — 2026-12-17

### Fixed
- Claude Code's "You've hit your 5-hour limit" (and the Opus, Sonnet and spend limits) is a usage limit again. It was taken for a short
  outage: semiPilot retried blindly and gave up after 90 minutes, instead of waiting for the reset the message names.
- A limit that resets this very minute is looked at again after two minutes, not tomorrow.

## [0.7.2] — 2026-12-17

An exception to the lock: a long silence made people stop a run that was fine, and stopping it threw away work they had paid for.

### Added
- **A live line** while an agent works: what it does, its role, the model, how long it has been at it, when it would be stopped, and the
  cost so far (as reported by the CLI). Each finished call leaves one line with its time and cost. Your checks and the wait for a busy
  service show a line too. Only in a terminal: pipes, log files and an agent's shell get what they got before.

### Fixed
- Stopping `semipilot` while the specs are reviewed or the risky change is planned no longer writes the specs again: `semipilot` goes
  on with the review, and a review that was passed is kept. A rewrite that was interrupted starts again with the reviewer's objections.

## [0.7.1] — 2026-12-17

### Fixed
- After `semipilot init` in a project without cards, the commit hook refused the first commit (`manifest.json is stale`). `init`
  and `kb init` now write the empty index too.

### Changed
- Installed from the branch `v9`, not from a tag.

## [0.7.0] — 2026-12-17

One way to use it, with two things to type: `semipilot "what I want"` and `semipilot`. This version is locked: until it has carried a
real project to production only blocking bugs are fixed; everything else goes into [IDEAS.md](IDEAS.md). How to move:
[docs/upgrading.md](docs/upgrading.md).

### Added
- **Stages** ([docs/stages.md](docs/stages.md)). `semipilot "…"` reads the project, asks at most three questions in the terminal, writes one
  to four OpenSpec changes, has each graded by a fresh critic, plans the risky one, and shows everything in one proposal. `y` builds
  them one after another on one branch, for hours if it takes hours, and opens one draft request. `semipilot` after the merge
  proposes the next stage of the same goal.
- **It decides how to build.** A full build (locked tests first, critics, a fresh agent per task) or, for one small low-risk behaviour,
  a light one (one agent, proven by `verify`). A typo is an edit: you see the diff and say yes.
- **It does not wait for you while it builds.** A stuck change is undone and listed, what needs it is skipped, the rest is built. A
  change that turns out to be risky is left out and proposed again with its plan. It waits for the reset of a usage limit, keeps a
  Mac awake, pauses after twelve hours of work, and notifies you (`stage:`, `notify:`).
- **Corrections.** `semipilot "what to change"` while the request is open builds on the same branch and updates the request.
- `semipilot --drop`; `semipilot "#12"` starts from an issue; new packages are named in the proposal and installed when you approve.
- **Knowledge cards are written with the code.** The task that changes a module updates its card in the same commit; a script checks
  it, no extra agent call. A new area gets its tag when you approve the proposal.
- `semipilot init` sets up OpenSpec (`openspec init --tools none`) and the knowledge layer by itself, and keeps `kb.py` current.

### Changed
- Built changes are archived on the branch, before the request is opened. The merge brings code, specs and cards together.
- High risk no longer stops after every task (`autonomy.tiers.high.task_review: false`); the request says *Read every commit*.
- `--help` shows the two things to type; `--help-all` the rest. `status`, `doctor` and every message point to them.
- A failure is told by the names of the failing tests or the first error, not by the first lines of the output.
- `/semipilot` in the chat explains and helps you review. It no longer drafts or records approvals.
- Eval tasks are OpenSpec changes only.

### Removed
- `requirements.md` features and everything for them: `semipilot migrate`, `/semipilot-refine`, the `.github/requirements` layout.
- Goals and their scheduler: `semipilot goal`, `goals:`, `docs/goals.md`, worktrees. Stages replace them.
- The skills `semipilot-run` (merged into `semipilot`) and `semipilot-scribe` (the implementer updates the cards).

### Not verified
- The whole flow is tested against the real OpenSpec CLI (2.4) and real git, with a fake agent and a fake `gh`/`glab`. It has not yet
  run for hours with a live agent.

## [0.6.1] — 2026-12-17

`semipilot go` now really finishes every flow. Run `semipilot init` after upgrading: it refreshes the skills and the
schema.

### Fixed
- `semipilot go <id>` crashed on a change built in the chat and verified (`'bool' object is not callable`). It now says
  to merge it, and archives it after the merge.
- `semipilot go` did not notice a squash or rebase merge and kept asking you to merge. It now recognises the merge by
  the run's checkpoint (or the verification) in the base branch, also when the work branch is deleted.
- `semipilot archive` refused a change built in the chat after a squash or rebase merge. It now accepts it when the
  verification is committed there and every file it covers has landed.
- `semipilot go <id>` never archived a change built by a goal: it looked in the goal's worktree, not in your checkout.
- `semipilot go` from the base branch refused to continue a stopped run (`already has a run on branch …`).

### Changed
- `semipilot init`, `status`, every stop and every refusal name `/semipilot` and `semipilot go` as the next step. The
  single commands (`run`, `resume`, `approve`, `mr`, `archive`, `/semipilot-spec-critic`) all still work.
- `semipilot status` shows `merged, not archived yet`.
- `/semipilot <id>` drafts a change that `semipilot intake` made from an issue.

### Documentation
- `shortcut.md`, the README quick start and both guides show each flow as a conversation (what you type, what you get
  back) around `/semipilot` and `semipilot go`. The steps by hand are in [getting-started.md](docs/getting-started.md).
- Install commands point to `v9`; some still installed `v8`, which has neither `/semipilot` nor `semipilot go`.

## [0.6.0] — 2026-12-14

One entry point, one command, and goals that run changes side by side. 0.5 made the specs a standard; 0.6 makes the
flow something nobody has to remember: say what you want with `/semipilot`, reply `approve`, run `semipilot go`.

### Added
- **`/semipilot` — the one chat entry point** (new skill). It triages any request — direct edit, small change built
  in the chat, bug fix, feature, or goal — drafts the OpenSpec change(s), has them reviewed in a fresh process, shows
  one summary, and after your `approve` records the approvals and names the one next command. Called with an id it
  picks up where a change or goal stands.
- **`semipilot go [goal|change]` — the one terminal command.** Does the next step: preflight and run, resume after
  an infrastructure stop, ask you to approve a waiting plan or accept a waiting task, open the draft request when a
  run is done, archive once merged; for a goal, all of that for every change.
- **Goals** (`semipilot goal list|check|approve|run|status|clean`, removed in 0.7):
  `.semipilot/goals/<id>/goal.md` + `goal.yaml` split an outcome into OpenSpec changes with `depends_on` and
  `touches`. The scheduler asks every planner's questions first, then runs up to `parallel` changes at once (default
  2, at most `goals.max_parallel` 3), each in its own git worktree and process; never two whose `touches` overlap;
  never tasks inside a change. A plan reaching outside its change's `touches` is rejected. Dependent changes stack on
  their dependency's branch. One shared budget (premium requests, dollars, wall clock) split among the changes; quota,
  login and outage stops pause the whole goal. `semipilot approve/resume/review/rollback/replan/mr <id>` act in the
  change's worktree by themselves.
- **`semipilot spec critique <id>`** — Gate 1 in a fresh, read-only agent process (role `gate-critic`) with the
  spec-critic checklist and the `openspec validate` output; saves `semipilot/critique.md`. The chat that wrote a
  change never grades it, on Copilot CLI as on Claude Code.
- **Reasoning effort per role** (`effort:`): a level, or `auto` from the role and the risk tier (planning, critique
  and review high/xhigh; building medium/high), passed as `--effort` (`harnesses.<name>.effort_flag`).
- **`model_preset: auto`**: on Claude Code, `opus` for the deciding roles and `sonnet` for the building roles when
  no model is set. Copilot CLI keeps the CLI's default.
- **Escalation on retry** (`escalate_on_retry`): a task's last attempt — and the attempt after the same error came
  back twice — runs on the planner's model with one level more effort, once per task; listed in the report.
- `doctor`: whether the CLI understands the effort flag; the models, effort and escalation in force.
- `shortcut.md`: every flow (feature, bug, small change, trivial edit, goal) on one page.

### Changed
- The same error twice no longer stops a task at once when escalation is on: it gets one escalated attempt first.
- `semipilot status` starts with the goals' board lines.
- The doctor's closing line and the skills' next steps point to `/semipilot` and `semipilot go`.

### Deprecated
- v7 `requirements.md` features and `/semipilot-refine` stay deprecated; their removal moves to 0.7.

## [0.5.0] — 2026-12-01

semiPilot becomes an add-on to [OpenSpec](https://github.com/Fission-AI/OpenSpec). OpenSpec decides what "done"
means — proposal, behaviour specs, design, tasks, the lasting specs; semiPilot proves it was reached. It replaces one
OpenSpec step (apply) with `semipilot run <change-id>` and adds gates around it; the v7 back end is unchanged.
Background, assessment and the Phase-0 spike: [docs/design/v8-openspec.md](docs/design/v8-openspec.md).

### Added
- **OpenSpec changes as features** — `openspec/changes/<id>/` is read by a new adapter (`openspec.py`) into the same
  in-memory spec the loop has always used; every gate and guarantee applies unchanged. semiPilot's files for a change
  live in its `semipilot/` subfolder and are archived with it ([docs/openspec.md](docs/openspec.md)).
- **The `semipilot` OpenSpec schema** (`src/semipilot/openspec_schema/`, a fork of OpenSpec 2.2's `spec-driven`,
  MIT): a `[check: <test>]` tag on every scenario heading, `## Risk` in the proposal (plus optional `Tags:` and
  `Type:` lines), sizing rules, and an `approval` artifact that OpenSpec's apply requires. `semipilot init` installs
  it and sets it as the default (`--per-change` keeps OpenSpec's default).
- **`semipilot spec approve <id>` / `spec status <id>`** — the approval gate: refuses untagged scenarios, duplicate
  refs, a missing risk tier or a failing `openspec validate`, then writes `semipilot/approval.json` pinned to a
  content hash of the proposal, deltas, design and tasks (checkboxes excluded). Run by `/semipilot-spec-critic` on
  your `approve`.
- **Preflight for changes**: the schema, `openspec validate`, a unique check tag on every scenario, the approval hash
  (naming the files that changed), the risk tier. `resume`, plan `approve` and `mr` re-check the approval on the run
  branch, so a change edited during a run needs a new approval.
- **`tasks.md` progress**: plan tasks carry `covers` (tasks.md item ids). A plan leaving an open item uncovered,
  covering an unknown item, or planning to change anything under `openspec/` is rejected mechanically. A verified
  task ticks its items in its own commit; `rollback` unticks them (and resolves `tasks.md` revert conflicts).
- **Agents cannot change the change**: any edit under `openspec/` by an implementer is a scope violation.
- **Evidence per scenario** in the review packet; a **Spec changes** section in the MR description.
- **Interactive delivery** — a `Delivery: loop | interactive` line in the proposal (default `loop`), covered by the
  approval hash. `interactive` is allowed at `low`, at `medium` only with a reason, never at `high` (refused by
  `semipilot spec approve`); the critic grades it and the schema's apply instruction builds such a change in the chat,
  tests named after the check refs first. **`semipilot verify <id>`** then proves it: the approval holds, the work is
  committed, the effective risk tier (raised by sensitive paths in the diff) is not high (medium needs a reason),
  every check ref is named by a test, protect finds nothing, every check passes. It writes
  `semipilot/verification.json` pinned to the commit and the approval hash, with what it could not prove (red before
  green, locked tests, scope per task). `--interactive` verifies a change declared `loop` but built in a chat,
  recorded as `declared_after_build`. ([docs/openspec.md](docs/openspec.md#interactive-delivery))
- **`semipilot archive <id>`** — after the merge: refuses a semipilot change without a completed run or a holding
  verification (or on the run / work branch) unless `--plain`, runs `openspec archive`, makes an eval task from the
  archived change (for an interactive change from `verify`'s base commit).
- **`semipilot eval --from-change <id>`** — an eval task from an archived change: the change as input, the run's base
  commit as `source.ref`, the answered questions, and a hidden acceptance test written by an independent agent
  (`evals.hidden_test.model` / `.harness`) and kept only if it passes on the merged code and fails on the base commit
  (otherwise `status: draft`, listed by `eval --list`).
- **`semipilot migrate <feature>`** — a v7 `requirements.md` feature → an OpenSpec change (a draft to approve again).
- `doctor`: OpenSpec CLI and version (warns outside the tested range >=2.0 <3.0), the schema, the default schema,
  one line counting active changes that need attention (it never fails on a change's state — the detail is in
  `semipilot status`), archived semipilot changes with neither a run nor a verification, v7 features left.
- Config: `openspec:` (command, validate, strict, require_tasks_coverage, eval_on_archive), `evals.hidden_test`.
- Docs: step-by-step guides for the first run in a [greenfield](docs/guide-greenfield.md) and a
  [brownfield](docs/guide-brownfield.md) project; [docs/openspec.md](docs/openspec.md).

### Changed
- `semipilot intake` in an OpenSpec project creates `openspec/changes/<slug>/` (a real change folder, so
  `/openspec-propose` can continue it) with `issue.md`.
- `/semipilot-spec-critic` reviews change folders and records approval through `semipilot spec approve`; it never
  edits the change. `/semipilot-run` and `/semipilot-scribe` take change ids. The `AGENTS.md` template and the
  knowledge skill state the division of labour: specs describe behaviour, cards describe structure.
- Knowledge-layer tags for a change are its spec domains (last path segment), overridden or extended by `Tags:`.
- `semipilot status` and `metrics` include OpenSpec changes (metrics also archived ones). `status` names interactive
  states (`approved for interactive delivery`, `built interactively, verified`, `edited after verification`) and loop
  changes with ticked tasks but no evidence, with the fix; `metrics` gives interactive changes a row and reports their
  share of delivered changes.
- Eval results record each variant's harness and models and a cost normalised to dollars.
- Private mode also keeps `openspec/changes/*/semipilot/` and `openspec/schemas/semipilot/` local.

### Deprecated
- The v7 front end: `/semipilot-refine`, `.semipilot/features/<slug>/requirements.md`. Still run by 0.5 (with a
  note); removed in 0.6.

## [0.4.0] — 2026-11-25

Rules that hold, proof that it is done, and a way to measure the setup itself. 0.3 decided where the human looks;
0.4 makes the few rules that must never break into mechanisms instead of instructions, puts the check output into
every merge request, and adds harness evals so a change to the setup can be shown to help before it merges.
Background: [docs/design/v7-playbook-assessment.md](docs/design/v7-playbook-assessment.md).

### Added
- **`protect:`** — one place for the rules that must hold whichever agent works ([docs/protect.md](docs/protect.md)):
  `paths` no agent may read or change (default: `.env*`, keys, `secrets/`), `commands` no agent may run (default:
  forge CLIs, deploy CLIs, remote Supabase commands) and `diff_patterns` that must never be added (default:
  private keys and common API-key formats; each pattern may be limited with `paths` / `exclude`).
  - **Deny rules on every loop call**, generated from it: Claude Code `Read`/`Edit`/`Bash` rules, Copilot CLI
    `shell(...)` rules.
  - **The change scan** after every agent call of the loop (test-writer, implementer, test-fixer) and of
    `semipilot chore`: a changed protected file or a matching added line stops the run with the new stop reason
    **`protected_change`** before anything is committed (a chore fails). The attempt is discarded and does not count;
    `resume` continues.
  - **Every block says why and the way forward**, and never shows the matched value (only where it is and its first
    four characters).
- **`semipilot hooks`** — Claude Code hooks for your own sessions: `.claude/hooks/semipilot_guard.py` (standard
  library only, a copy of `guard.py`), its rules, and entries merged into `.claude/settings.json`
  (`settings.local.json` in private mode): a `PreToolUse` block for protected paths and commands (also behind
  `npx`, `sudo`, `&&` …), for reading them through the shell and for `git push` to `guardrails.protected_branches`;
  a `PostToolUse` hook running `hooks.after_edit` (formatter / linter, `{file}`); and matching `permissions.deny`
  rules. `--check`, `--remove`. `semipilot init --harness claude` installs them (`--no-hooks` skips).
- **Check output in the merge request** — every check's command and the end of its output (passed or failed) is
  kept in the checkpoint, redacted by `protect.diff_patterns`, and `semipilot mr` pastes it into the description
  from the final full suite (`forge.check_output_lines`, default 25). A branch with no recorded output says it is
  not verified.
- **`semipilot metrics`** — one line per feature from the checkpoints: first pass, rework, drift from the plan,
  plan → MR time, rejections by critics / by you / blocked tasks, reviewer verdict, cost. `--write` regenerates
  `.semipilot/metrics.md`; `--json`. ([docs/metrics.md](docs/metrics.md))
- **`semipilot eval`** — harness evals ([docs/evals.md](docs/evals.md)): past tasks in `harness-evals/<task>/`
  (code before the work, approved requirements, acceptance commands, hidden tests) run N times per variant, each in
  a fresh copy with `semipilot run --no-questions`. Pass rate per task and overall, cost and minutes per trial, a
  noise margin for every comparison; variants (`harness-evals/variants/<name>/`: config overlay and files) compare
  setups, e.g. with and without the knowledge layer. `--baseline latest --gate`, `--max-drop`, `--fail-below` exit 2;
  `--new`, `--list`, `--keep`.
- Refused tool calls (Claude Code's `permission_denials`) are counted per role in the checkpoint (`denials`) and the
  report's warnings.
- `doctor` shows the `protect` rule counts (and refuses an invalid regex) and whether the hooks are current.

### Changed
- Every loop call's deny-list now also carries the `protect` rules. Inside the loop, the agents can no longer run
  `gh`, `glab`, `vercel`, `netlify deploy`, `fly deploy`, `firebase deploy` or the remote Supabase commands; nor
  read or edit `.env*`, key files or `secrets/` on Claude Code.
- Check results in `implementation-progress.json` carry `cmd`, `at` and `output` (the end of the output).
- The checkpoint has four more fields (`plan_accepted_at`, `replans`, `denials`, `protect`); older checkpoints load.
- Skills 0.4.0: `semipilot-run` knows the `protected_change` stop and the check output in the request.

### Deliberately not changed
- **No new artifact names, no committed `plan.md`, no "git state is the pipeline state".** The playbook's
  `intent.md`/`spec.md`/`plan.md`/`review.md` map onto `requirements.md`, `implementation-plan.md` and `report.md`;
  `plan.json` stays outside the repository so the implementer cannot read it; the checkpoint keeps what git cannot
  (budgets, cost, the approved plan's hash).
- **No `verifier` agent.** The orchestrator runs the checks itself after every task and again as a full suite;
  an agent saying it ran them would be weaker evidence, not stronger.
- **Refiner and spec-critic stay two skills**, and plan approval stays tied to the risk tier.
- **No parallel runs or worktrees.** Unchanged from 0.3: review bandwidth is the limit.

## [0.3.0] — 2026-11-12

Where the human is. 0.2 had one level of autonomy for every feature and handed over a whole branch to review at
the end. 0.3 makes autonomy a property of the feature, prepares the review, measures what a run costs, and adds a
second, much smaller loop for work that can be verified without a person. Background:
[docs/design/v6-loops-and-factories.md](docs/design/v6-loops-and-factories.md).

### Added
- **Risk tiers** — `risk: low | medium | high` in the requirements' frontmatter (`semipilot-refine` proposes it,
  Gate 1 checks it). `medium` stops the run once after the critics accept the plan (`plan_approval`); `high` also
  stops after every finished task (`task_review`). The plan's paths raise the tier (`autonomy.escalate`; by default
  auth, billing, payments, migrations, SQL and CI workflows mean at least `medium`) and never lower it.
  `autonomy.tiers` sets what each tier adds; `autonomy.require_risk` refuses requirements without a tier.
- **`semipilot approve [feature]`** — records your approval of the plan (with the plan's hash; a changed plan needs
  approval again) and continues. **`semipilot replan <feature> -m "<text>"`** — sends the plan back with your words,
  which the planner gets above the critics'; the new plan stops for approval again.
- **Red check** — right after the tests are locked, each task's tests run with no implementation and must fail. A
  task whose tests already pass is flagged in the report (`tests.red_check: warn | halt | off`). The same step flags
  an acceptance ref that no locked test names.
- **Reviewer agent** — one read-only call after the last task grades the diff against a rubric (spec fidelity, test
  honesty, boundaries, simplicity, failure handling, security and data, readability, assumptions), lists findings
  by severity and names what to read first. Advice, never a gate: it cannot edit, cannot fail a run, and a blocker
  or failed rubric item forces its verdict to *needs changes*. Override the rubric with
  `.semipilot/roles/reviewer.md`; `semipilot review <feature> --agent` runs it again; `review.agent: false` turns
  it off.
- **Review packet** — `report.md` opens with section 0: risk tier, reviewer verdict, *needs attention*, *read
  first*, evidence per acceptance criterion (criterion → test file → task → commit → red first?), where the change
  is (files by size, each with the task that planned it), and a reading order commit by commit.
- **Usage and cost on both harnesses** — calls and minutes per role always; dollars and tokens on Claude Code;
  premium requests and tokens on Copilot CLI, read from the `session.shutdown` event in its session files (or, with
  `harnesses.copilot.usage.silent: false`, from the stats block it prints). `cost.premium_request_usd` turns
  requests into dollars. Totals in `implementation-progress.json` (`budget.usage`), one line per call in
  `.semipilot/runs/<run-id>/calls.jsonl`.
- **Spend caps** — `budget.max_cost_usd`, `budget.max_premium_requests`: the run stops between tasks.
- **`semipilot chore [name]`** — one small unattended fix per run (`chores.items`: a `find` command and/or an
  `instruction`). Kept only if: the checks pass on the base and after the fix, no existing test or instructions file
  changed, the change is within `max_files` / `max_diff_lines`, and the finding is gone with fewer findings than
  before. Remembers failures, never fixes a finding twice while its branch waits for review, and stops at
  `max_open` unmerged chore branches. `--list`, `--dry-run`, `--history`, `--reset`.
- **`semipilot intake <issue>`** — reads a GitHub or GitLab issue (`gh` / `glab`) into
  `.semipilot/features/<slug>/issue.md`; `/semipilot-refine <slug>` uses it as the idea and treats its text as
  data, not instructions.
- **`semipilot mr [feature]`** (alias `pr`) — pushes the run branch and opens a draft request into the branch the
  run started from, with a description built from the review packet and `Closes #n` when the feature came from an
  issue. `forge.open_mr: auto` does it after a completed run; `chores.open_mr: true` for chores. `--dry-run`.
- `status` shows *waiting for you* stages and the reviewer's verdict; `doctor` shows risk-tier settings, the forge
  it detected and where Copilot usage is read from.
- Docs: [autonomy.md](docs/autonomy.md), [chores.md](docs/chores.md), [forge.md](docs/forge.md).

### Changed
- Exit code **3** now also means a risk tier's gate (`plan_approval`, `task_review`), not only unanswered questions.
- The loop makes one more call per run (the reviewer) and one scoped test run per task before implementing.
- Skills 0.3.0: `semipilot-refine` proposes a risk tier and accepts an `issue.md` as the idea;
  `semipilot-spec-critic` checks the tier (checklist item 8) and states it in its APPROVED block; `semipilot-run`
  walks through plan approval, task review and the review packet, and may run `semipilot mr` when asked.
- `resume` clears the previous stop detail; a checkpoint written by a newer semipilot no longer crashes an older
  field set on load.
- Agents still cannot push. `semipilot mr` (and the two `open_mr` settings) are the only paths by which a branch
  leaves the machine, and the program pushes, not an agent.

### Not verified against the real services
- The Copilot usage readers (session files, stats block) follow the formats documented in the CLI's issue tracker;
  they are tested against a fake CLI only. `doctor` says which source it will use; the report says when nothing was
  reported.
- `intake` and `mr` are tested against a fake `gh`/`glab` and a local bare remote. Use `semipilot mr --dry-run`
  first; `forge.commands` replaces a command line that your CLI version does not accept.

### Deliberately not added
- **Parallel runs / worktrees.** The bottleneck is a person reading the result; running more loops deepens the
  pile in front of them. One reviewed feature at a time.
- **Production signals feeding the queue.** Out of scope until the loop itself has proven its worth.
- **Cross-harness critics** (plan on one CLI, critique on the other). Left for later by decision.


## [0.2.2] — 2026-11-04

Fixes from the first real runs with the Copilot harness, and less guessing about what to run where.

### Added
- **`private: true`** (`semipilot init --private`) — trial semipilot in a team repository without the team seeing
  it. semipilot's own files (`.semipilot/`, the skill pack, the knowledge-layer tooling, an untracked `AGENTS.md` /
  `CLAUDE.md`) are listed in `.git/info/exclude` (git's local-only ignore list) and never committed: no
  auto-commit of the spec onto the base branch, no run-state commits. A run branch holds only the feature's code
  commits, so its PR is clean. Checkpoints and reports stay as local files; `resume` uses them.
- **`git.local_paths`** — your own uncommitted changes that must stay uncommitted (files, folders ending in `/`,
  globs; `init --private` adds `.github/`). The clean-tree check ignores them, no commit includes them, every reset
  keeps them, and agents may not change them: a plan whose `expected_files` include one is rejected, an edit to one
  is reverted and the attempt retried (blocked after a second time), and the prompts list them with "answer
  `BLOCKED:` if the feature needs one changed".
- `doctor` shows the local set, the uncommitted local changes, and semipilot files committed before private mode.

### Fixed
- **"argument list too long" with the Copilot harness.** The prompt went onto the command line (`copilot -p
  <prompt>`); large prompts exceeded the OS limit and the CLI never started. Prompts above
  `harnesses.copilot.prompt_file_threshold` (96 KiB) now go to a file in the run folder that the agent is told to
  read (it is given the `read` tool for that). A CLI that cannot be started at all now stops the run cleanly with
  `agent_start_failed` and a saved checkpoint, instead of a traceback.
- **Failing check output is capped by size**, not only by lines: `check_output_max_bytes` (16 000), colour codes
  stripped, lines over 2 000 characters cut, the end kept.
- **`resume` said "nothing to resume" from the base branch.** The checkpoint is committed on the run branch;
  `resume` now finds it on any local branch and switches there itself.
- **`run` after an interruption said "branch already exists".** It now recognises an earlier run of the feature
  and says `semipilot resume <feature>` (or how to start over), before any other check — and no longer
  auto-commits that run's state onto the base branch.
- **"not approved"** now names the branch it checked and, when the spec is approved on another local branch, says
  which one.

### Changed
- Every stop prints `Stopped: <what happened>  [reason]`, the last line of the detail, the report path, and
  `Next: <command>`.
- `run` / `resume` print a note when they look started from inside an agent session (no TTY, or Claude Code's
  `CLAUDECODE`): run them in a plain terminal tab.
- `semipilot-run` skill: the agent never starts `run`/`resume` (no detached or "separate" terminals; foreground only
  when the user insists), always says `resume` after an interruption, and never checks connectivity or logins
  itself. README and getting-started gain a "where each step happens" table; troubleshooting covers the new
  messages.

## [0.2.1] — 2026-10-21

### Changed
- The loop's `spec-critic` role is now **`plan-fidelity-critic`**. It always reviewed the *plan* against the approved
  requirements, never the requirements themselves (that is Gate 1, the `semipilot-spec-critic` skill), and the
  shared name made the two look like one check run twice. Renamed in prompts, logs, the report's cost by role,
  `models:` and `roles:`. The old config keys and `.semipilot/{roles,prompts}/spec-critic.md` overrides still
  work; `doctor` asks you to rename them. Gates in the loop are now numbered 2a (fidelity) and 2b (plan).
- Skills and plugin manifests carry version 0.2.1 (one version for the whole package; skill content unchanged).

### Fixed
- An acceptance criterion wrapped over several indented lines keeps its `[check: …]` tag (preflight used to read
  only a criterion's first line and reject it as untagged).

## [0.2.0] — 2026-10-20

### Added
- **Claude Code as a loop harness**, next to GitHub Copilot CLI: `harness: claude | copilot` per project,
  `semipilot init --harness`. Headless calls use `--output-format json`, `--no-session-persistence` and
  `--permission-mode dontAsk`; cost per call is read from the JSON and summed in the report.
- **Harness adapters** (`harness.py`) with per-role **permission profiles** (`read`, `write`, `none`) mapped to each
  CLI's allow/deny rules, and per-harness failure patterns (Claude Code's from its documented error messages).
- **Agent Skills pack** (`skills/`): `semipilot-refine`, `semipilot-spec-critic`, `semipilot-run`,
  `semipilot-scribe`, `semipilot-knowledge` — each with references, examples and a README; installed by `init` into
  `.agents/skills/` (Copilot) and/or `.claude/skills/` (Claude Code).
- **Plugin manifests** (`.claude-plugin/`), read by Claude Code and Copilot CLI, so the skills install as a plugin.
- **Skill pack checks** (`tests/test_skills.py`): every skill is validated against the Agent Skills format.
- **Knowledge layer bundled and ported to Python**: `scripts/kb/kb.py` (validate, index, resolve, drift, guard,
  catchup) — standard library only; `semipilot kb init` installs the layer (templates, hook, CI);
  `semipilot kb <command>` runs it. `drift` reads Python imports as well as TypeScript/JavaScript, without the
  TypeScript package.
- The orchestrator **resolves knowledge tags itself** and puts the reading list into every agent's prompt; unknown
  tags fail preflight before any agent call.
- **Branch guard**: an agent that switches branches halts the run (`guardrail_violation`) and is switched back.
- Project overrides for role definitions: `.semipilot/roles/<role>.md`.
- **A model per role** (`models:`), and the report's cost broken down by role.
- Claude Code `bare` option (`--bare`: less startup context per call; API key only).
- `doctor` checks the harness, the skill pack, the instructions file (AGENTS.md / CLAUDE.md interplay) and lists
  v0.1 leftovers.
- Documentation set: getting started, concepts, harnesses, skills, knowledge layer, configuration, CLI, architecture,
  troubleshooting, upgrading; SECURITY.md and CONTRIBUTING.md; CI on Linux and macOS, Python 3.9 and 3.12.

### Changed
- **No model call for health checks.** Preflight only checks that the agent CLI is installed; the planner's questions
  call is the first real call and catches a login problem before any branch exists. `doctor` makes a model call only
  with `--live` (`--offline` is now the default and still accepted).
- Loop roles are **inlined** into each call instead of loaded with `--agent`; the same prompts run on every harness.
- `AGENTS.md` is the default instructions file; `init` creates it only when no instructions file exists.
- The deny list now also covers `git commit`, `git switch`, `git stash`, `git rebase`, `git merge`.
- Stop reason `copilot_unavailable` → `agent_unavailable`.
- `preflight.token_expiry_env` → `SEMIPILOT_TOKEN_EXPIRES_AT` (the old variable is still read).
- Top-level `failure_patterns` now adds to the active harness's patterns.
- The whole orchestrator test suite runs once per harness against a fake agent CLI that speaks both dialects.

### Removed
- `.github/prompts/*.prompt.md` and `.github/agents/*.agent.md` installation (replaced by the skills).
- Config keys `runner.agents`, `runner.allow_tools`, `runner.deny_tools` (ignored; `doctor` lists them).

### Fixed
- Read-only loop roles were instructed to run the knowledge-layer resolver but had no permission to run it; the
  orchestrator now resolves the tags for them.
- `BLOCKED: <question>` is now acted on: from the planner or test-writer it halts the run (`blocked`) with the
  question; from the implementer it blocks the task with the question and reverts its changes.
- `resume` continues at the stage that stopped (planning, locked tests or tasks) and gives blocked tasks a fresh set
  of attempts; before, a halt during planning or test-writing could not be resumed and blocked tasks never retried.
- A run whose tasks end blocked reports `completed_with_blocked` (exit 2) instead of `completed`.
- YAML comments in `requirements.md` frontmatter no longer break approval and branch names.
- The loop's commits and reverts skip git hooks (`--no-verify`), so a project hook cannot crash a run.
- A tree reset never touches another branch: if an agent switched branches, the loop switches back and halts.
- Knowledge tags are validated and shell-quoted before reaching the resolver.
- Automatic resume after `infra.retry_window` no longer counts the sleep against the wall-clock budget.
- Claude Code: failures are classified from `subtype` / `api_error_status`; `error_max_turns` and
  `error_max_budget_usd` are task failures, not outages; patterns never match telemetry numbers in the JSON.
  Settings files are not loaded for loop calls (`--setting-sources ""`) and the state dir is denied to file tools.
- Cost in the report includes the preflight calls.
- `kb drift` ignores imports in comments and template literals; `kb init` writes one CI workflow per monorepo
  project and warns instead of replacing another hook manager's `core.hooksPath`.
- `init` never downgrades newer skills and never overwrites `.semipilot/config.yaml` or `.semipilot/.gitignore`.
- `runner.command` paths with backslashes work on Windows.

## [0.1.0] — 2026-09-28 (branch `v4`)

### Added
- The `semipilot` CLI: requirements → Gate 1 → PilotInLoop on GitHub Copilot CLI, installable with pipx or from a
  download; subfolder projects (`init --here`); configurable branch and commit names; knowledge-layer aware.
