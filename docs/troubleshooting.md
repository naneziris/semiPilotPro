# Troubleshooting

Start with `semipilot status` and `semipilot doctor`. Every agent call is logged in `.semipilot/runs/…/<label>.log` with the prompt,
the answer, the error output and the classification, and a stage's own log is `.semipilot/runs/stage-<stage>.log`. Those answer most
questions.

## Setup

**`doctor --live` fails, or a login error.** Run the agent once yourself and log in: `claude`, then `/login`, or `copilot login`.

**"Claude Code / GitHub Copilot CLI not found".** Install it, or set `harnesses.<name>.command` to its full path.

**"AGENTS.md filled in [!!]".** Replace the `{{TODO}}` lines. Nothing starts while they remain.

**Claude Code ignores AGENTS.md.** You have a `CLAUDE.md`, so it reads only that. Add a line `@AGENTS.md` to it.

**"OpenSpec is not set up".** `npm i -g @fission-ai/openspec`, then `semipilot init` again.

## The chat suggests other steps than the docs

It uses `semipilot spec critique`, `spec approve`, `approve` or `go <change>`, or offers to save `explored.md`. Usually the project's skills
are older than your semiPilot: `semipilot status`, `semipilot doctor` and the chat then say "Update needed". On an up-to-date
`main`, not on a stage's branch:

```bash
semipilot init --harness claude      # or copilot
git diff                             # what it changed
git add -A && git commit -m "chore: update the semiPilot skills"
```

Then start the agent again. The steps that are right: [pipeline.md](pipeline.md).

**`/opsx:explore` is unknown.** OpenSpec 2 calls it `/openspec-explore`. That is unknown too? `openspec init --tools
claude,github-copilot --scope project`, commit, start the agent again.

## It does not start

| Message | What to do |
|---|---|
| `you have uncommitted changes` | Commit or stash them. Files you want to keep uncommitted go under `git.local_paths` |
| `"…" is not finished` | One stage at a time: `semipilot` continues the open one, `semipilot --drop` throws it away |
| `Your checks fail before anything is built` | The branch is already red. Fix that first, commit, `semipilot`. Or say `y` if this stage is the fix |
| `your checks leave files behind that git does not ignore` | Add them to `.gitignore`, commit, `semipilot` |
| `could not work out a stage from that` | Say it differently, or smaller. The lines below say what was wrong with every attempt |
| `there is no command '…'` | A request is a sentence in quotes |
| `That needs an answer from you: run semipilot in a terminal` | It was started by a script or an agent. Run it in a terminal of your own, or use `/semipilot` |
| `A chat is working on this` | A chat started it and it still runs, or waits for an answer. Answer there, or `semipilot chat stop` |
| `Claude Code would not ask the person before this` | `semipilot hooks`, then start Claude Code again |

## A change was not built

What was built is on the branch `kept/<change>` on your computer (when its tests were written). The request and `semipilot status` give the reason; `.semipilot/runs/stage-<stage>-stuck/<change>.md` says what was tried (on the
computer that built it). Run `semipilot` again: with nothing changed it goes on from its tests and finished tasks; when you change the
specs, the tests whose scenarios stayed the same are kept.

| Reason | What it means, and what helps |
|---|---|
| `failing: <tests>` | Three attempts did not pass. Often the test expects something the spec never said: say it in the next request |
| `it turned out to be risky (<files>)` | Its plan touches a path under `autonomy.escalate`. The next stage shows you that plan. Do you trust the path? Take it out of the list |
| `BLOCKED: <test file> … is wrong` | Another agent looked at the locked test and found it right, or could not tell. Read the test and its scenario, and say which one counts |
| `it needs an answer: …` / `BLOCKED: …` | Put the answer in the next request |
| `it needs <another change>` | That one was not built |
| `it breaks an existing check` | Its own tests pass, but something else broke: usually a real conflict with what exists |
| `the critics rejected the plan` | Usually too big or ambiguous. Ask for a smaller piece |
| `protected: …` | It changed a protected file, or added what looks like a key ([protect.md](protect.md)). The value belongs in the environment |
| a package cannot be found | Agents cannot install. Name the package in the next request, or install and commit it |

`semipilot` after the merge proposes it again, with the reason.

## It paused

| Message | What to do |
|---|---|
| a login error | Log the agent in again, then `semipilot` |
| the limit's message, after a long wait | It waited `infra.max_quota_wait_hours`. `semipilot` later |
| `it has worked for 12 hours` | Look at `semipilot status`. `semipilot` gives it another twelve. The limit is `stage.max_hours` |
| the service kept failing | `semipilot` when it is back |
| nothing at all, it just ended | The terminal or the machine went away (a closed lid sleeps). `semipilot` continues |

**It seems to hang.** `semipilot status` in a second terminal, or the end of `.semipilot/runs/stage-<stage>.log`. Waiting for a usage
limit is announced on the screen with the time.

**It was started inside an agent's chat.** That agent's shell cuts long commands off and then retries on its own. Use a terminal of
your own.

**"… holds the tests of T1 and T2".** Every task is checked before the later ones exist, so each needs a test file of its own. The
test-writer mixed them twice. Run `semipilot` again; does it keep happening, add to `AGENTS.md`: "Acceptance tests: one new test file
per task, never in an existing test file."

## The request

**"Review the changes", but the editor shows none.** They are committed on the stage's branch. Read the draft request, or
`git diff main...HEAD` ([pipeline.md](pipeline.md#3-review-and-merge)).

**"No request was opened".** The reason is the forge CLI's own message. The branch is there: open the request yourself, merge it, then
`semipilot`. `gh auth status` or `glab auth status` shows a login problem. "Cannot tell where…": set `forge.provider`.

**It does not notice the merge.** It looks at the branch you started from, on the remote. Was the request merged into another branch? Check
out the branch you started from, pull, `semipilot`.

**The reviewer agent is wrong.** It can be. Verify in the code. If a kind of false alarm repeats, edit the rubric
(`.semipilot/roles/reviewer.md`).

## Cost

**Higher than expected.** Every call is a fresh session and pays the agent's start-up context. Each change's report shows the cost by
role; [harnesses.md](harnesses.md#cost-and-speed) says what to change, in order of effect. `budget.max_cost_usd` caps a change.

**Copilot: "reported no usage figures".** No session file was found under `harnesses.copilot.usage.session_state_dir`. Point it at the
right folder, or try `usage.silent: false`.

**Calls classified `unknown`.** A failure text no pattern recognised. Copy a distinctive fragment from the log into your config:

```yaml
failure_patterns:
  transient: ["the distinctive fragment"]     # or fatal / quota_exhausted
```

## A single change run by hand

`semipilot status` names the next command. A refusal names the file and the fix. The stop reasons are listed in
[stop-reasons.md](../skills/semipilot/references/stop-reasons.md).

## Knowledge layer

| Error | Fix |
|---|---|
| `tag "x" is not in _vocabulary.md` | Use an existing tag, or add one in a reviewed change |
| `code path does not exist` | The code moved; update the card, then `kb index` |
| `manifest.json is stale` | `semipilot kb index`, commit it |
| `DRIFT undeclared dependency X -> Y` | Add Y to X's `depends_on`, or remove the import |
| `no source files … under src` | Set `srcDirs` / `extensions` in `scripts/kb/kb.config.json` |
| The hook doesn't run | `git config core.hooksPath .githooks` (the path `kb init` printed, in a monorepo) |

## Getting help

Open an issue with the output of `semipilot --version`, `semipilot doctor`, the stop reason, and the relevant call
log (remove anything confidential first).
