# Reference: installing, what `init` writes, single steps

To build something: **[pipeline.md](pipeline.md)**. For the first time, setup included: **[new project](guide-greenfield.md)** or
**[existing project](guide-brownfield.md)**.

## Install

```bash
npm i -g @fission-ai/openspec          # Node 20+
pipx install git+https://github.com/naneziris/semiPilotPro.git
semipilot --version                    # semipilot 0.8.0
```

Plus one agent CLI, logged in: [Claude Code](https://code.claude.com/docs) (`claude`, then `/login`) or
[GitHub Copilot CLI](https://docs.github.com/copilot/how-tos/use-copilot-agents/use-copilot-cli) (`copilot login`).

### Install without pip

The tool is pure Python and bundles its one runtime dependency:

1. Download `https://github.com/naneziris/semiPilotPro/archive/refs/heads/main.zip` and unzip it anywhere. Keep the folder
   whole: `bin/`, `src/` and `skills/` belong together.
2. Run `bin/semipilot` (macOS/Linux) or `bin\semipilot.cmd` (Windows), by its full path, from your PATH or through an alias.

Nothing is written outside the folder; deleting it uninstalls it. Without the `jsonschema` package a plan is validated by
shape only. `PYTHON=/path/to/python3 bin/semipilot …` picks the interpreter. CI covers Linux and macOS, not Windows.

### OpenSpec without Node

OpenSpec has a standalone binary (`openspec install` on a machine that has OpenSpec, or the release download). Point
`openspec.command` in `.semipilot/config.yaml` at it, and run `<that binary> init --tools none` in the project before
`semipilot init`.

## What `init` writes

`semipilot init [--harness claude|copilot]`. Your own files are never overwritten. Run it again after an upgrade: it refreshes
what belongs to semiPilot.

| File | What it is | Yours to edit |
|---|---|---|
| `.semipilot/config.yaml` | harness, the `checks` that define done (detected from your stack), test patterns | **yes** |
| `AGENTS.md` | one page every agent reads first; only created when there is no instructions file | **yes** |
| `openspec/` | OpenSpec's folders (`openspec init --tools none`), the `semipilot` schema and the line `schema: semipilot` | |
| `docs/cards/`, `docs/*.md`, `scripts/kb/`, `.githooks/`, `.github/workflows/knowledge-layer.yml` | the [knowledge layer](knowledge-layer.md) (`--no-knowledge` skips it) | the cards |
| `.claude/skills/semipilot*/` or `.agents/skills/semipilot*/` | the [skills](skills.md) | |
| `.claude/hooks/`, `.claude/settings.json` | Claude Code only: your own sessions follow the [protect](protect.md) rules too (`--no-hooks` skips them) | |

Without `--harness` it keeps what the config says, else takes the only agent CLI it finds, else Copilot.

**A subfolder of a monorepo**: `cd` into it and run `semipilot init --here`. Later commands find the project from anywhere inside;
branches and commits belong to the whole repository.

**A trial nobody sees**: `semipilot init --private`. semiPilot's own files are never committed
([configuration.md](configuration.md#private-and-gitlocal_paths--keep-files-out-of-git)).

## Files of a change

```
openspec/changes/<id>/
    proposal.md, specs/, design.md, tasks.md      OpenSpec's, written the way /openspec-propose writes them. tasks.md is the plan
                                                  you read; its boxes are ticked as tasks are proven
    semipilot/
        approval.json              your approval, with a hash of every file above
        critique.md                what the critic said
        implementation-plan.md     per item of tasks.md: the files, interfaces and checks the agents use
        decisions.md               every assumption that was made. Read it first
        report.md                  what was built, with the evidence
        verification.json          the proof of a light build
        rejection-log.md, plan.json, implementation-progress.json
openspec/changes/archive/<date>-<id>/             the same, once it is built
harness-evals/<id>/                               the change as a task for `semipilot eval`
```

The files of a stage are in [stages.md](stages.md#where-it-is-written-down).

## Single steps

`semipilot` does all of this for you. The single commands remain for one OpenSpec change that you wrote yourself, outside a
stage. Run them in a terminal of your own. They do not look at `ready:` or `environment:` in `.semipilot/config.yaml`: tests that need a
value from there fail unless you set it in your shell. A stage (`/semipilot <change>`) does both.

| Step | Command |
|---|---|
| Write the change | by hand or with OpenSpec's `/openspec-propose`, with the `semipilot` schema |
| Have it reviewed | `semipilot spec critique <id>` |
| Approve it | `semipilot spec approve <id>` |
| Build it, and every next step | `semipilot go <id>`: questions, build, resume, plan approval, draft request, archive after the merge |

`semipilot status` lists such changes and the next command for each. `go` is made of `preflight`, `run`, `resume`, `approve`,
`replan`, `review`, `rollback`, `mr` and `archive` ([cli.md](cli.md)).
