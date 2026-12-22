# Guide: your first change in an existing project

From a codebase with code, tests and perhaps a team to a merged change. Steps 1–5 are setup, once per project. Step 6 is how you
work from then on.

The example is a web shop with an orders module. **Time:** about an hour, plus half a day to two days if you map the existing
code (step 4). Already set up? Go to [pipeline.md](pipeline.md).

## 0. Is this codebase ready?

"Done" means your checks pass, so semiPilot is only as good as your tests.

- You need a test command that is green on `main` today, ideally one that can run **some test files** (pytest, Jest, Vitest,
  JUnit, RSpec can). Go and `make` projects work, but run the whole suite for every task.
- Choose a first change in a well-tested area, small, and not auth, payments or migrations.
- What you need installed is in the [other guide](guide-greenfield.md#0-what-you-need).

## 1. Install, on a branch

```bash
npm i -g @fission-ai/openspec
pipx install git+https://github.com/naneziris/semiPilotPro.git

cd your-project
git checkout main && git pull
git checkout -b chore/semipilot-setup
semipilot init --harness claude              # or --harness copilot
openspec init --tools claude,github-copilot --scope project   # /openspec-explore and /openspec-propose in your chat
```

| Flag | When |
|---|---|
| `--private` | a personal trial in a team repository: semiPilot's own files are never committed (OpenSpec's are; no knowledge layer; run `openspec init --tools none` first) |
| `--here` | the project is a subfolder of a monorepo: run it inside that folder |
| `--skills both` | the team uses Claude Code and Copilot |
| `--no-knowledge` | you do not want the knowledge layer |

`init` keeps your instructions file (`AGENTS.md`, `CLAUDE.md` or `.github/copilot-instructions.md`) and never overwrites your
own files. If the project already uses OpenSpec, see [openspec.md](openspec.md#a-project-that-already-uses-openspec).

## 2. The checks

In `.semipilot/config.yaml`, the commands your CI runs, fastest first:

```yaml
checks:
  - {name: lint, cmd: "npm run lint"}
  - {name: typecheck, cmd: "npx tsc --noEmit"}
  - {name: tests, cmd: "npx vitest run {task_tests}"}
tests:
  patterns: ["**/*.test.ts", "tests/**"]   # files that are locked once they are written
```

Keep `{task_tests}`. Run each command by hand: **all must pass today**, or every change will fail on them.

## 3. What agents must know, and must never do

**Your instructions file** is what every agent reads first. Make sure it has the commands, the conventions with an example
file to copy, the architecture in five lines, and the mistakes that have bitten you. On Claude Code with both `CLAUDE.md`
and `AGENTS.md`, `CLAUDE.md` needs a line `@AGENTS.md`.

**What must never happen** ([protect.md](protect.md)) and **what always needs your eyes on the plan** ([autonomy.md](autonomy.md)):

```yaml
protect:
  paths: [".env*", "config/production.yml"]
  commands: ["npm run deploy", "psql", "kubectl"]
autonomy:
  escalate:
    medium: ["src/auth/**", "src/billing/**", "migrations/**"]
    high: ["src/payments/**"]
```

## 4. Map the existing code (recommended)

In a large codebase, agents that search for context read the wrong files. The knowledge layer is already installed and grows with
every change. To start with a map of what exists, ask your agent's chat once:

```
/semipilot-knowledge bootstrap
```

It drafts the vocabulary and one card per module and stops for your approval at every step. Finish with
`semipilot kb validate && semipilot kb index`. No time now? Skip it: each change then writes the cards of the modules it
touches. [knowledge-layer.md](knowledge-layer.md) has the details.

You do not need to write specs for the existing system. `openspec/specs/` starts empty and grows with every change.

## 5. Check, commit, merge

```bash
semipilot doctor                         # fix every [!!] line
semipilot doctor --live                  # once: one small call, to see that the agent is logged in
git add -A && git commit -m "chore: set up semiPilot"
```

Review and merge it like any other change.

## 6. Build the first change

On an up-to-date `main`, in a terminal:

```
You: semipilot "shop admins can download the orders list they are looking at, with its filters, as CSV"
AI:  Reading the project…

     2 questions first (Enter = my suggestion):
       1. Is there a limit on the number of rows?  [10,000, like the existing PDF export]
       2. Who may export?  [admins only, as for the list]
You: ⏎  ⏎

AI:  Export orders as CSV
       1. Export orders as CSV   low risk   full build

       What will be true when it is done:
         • The file holds only the filtered orders
         • Values with commas and quotes survive
         • Only admins can export
         • More than 10,000 rows are refused with a message

     Approve?  y, or type what to change:
```

**Before you type `y`, check three things** an agent gets wrong in existing code:

- **Edge cases the existing code implies**: permissions, empty and very large lists. Are they there?
- **The right owner**: does `openspec/changes/<id>/proposal.md` name the modules that really own this?
- **An honest risk**: auth, money, migrations, deletion or a public API is never low.

```
You: y
AI:  Building. You can leave; I'll notify you when it is done or needs you.
     …
     Export orders as CSV: 1 of 1 change built, all checks pass.
       https://github.com/your-org/shop/pull/412
```

Your team reviews it and CI runs, as for any request. `semipilot "what to change"` adds a correction to it. After the merge,
`semipilot` again.

| Situation | Do |
|---|---|
| It starts from an issue | `semipilot "#123"` |
| It followed the wrong existing pattern | `semipilot "use OrderQuery, like the PDF export"`, and add the rule to your instructions file |
| Every change fails on the same check | that check fails on `main` too: fix it there |

This first change is small and clear, so it starts in words. A feature starts with `/openspec-explore` and `/openspec-propose`, and a big one
is split there first: **[pipeline.md](pipeline.md)**.

## 7. With a team

- Commit `.semipilot/`, the skills, `openspec/` and `docs/cards/`: everyone gets the same setup.
- One stage per person at a time, each on its own branch. Two people's stages are merged like any two branches.
- Not everything has to go through it. Cards that others made stale show up with `semipilot kb catchup`.
- `semipilot metrics` says how often a change passed the first time and what it cost.
