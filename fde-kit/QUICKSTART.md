# Quickstart: from zero to ready for a client

This guide takes a Mac with nothing installed to a repo where you can run a client engagement from start to finish: discovery, problem statement, stories, agents implementing them, review.

It takes about half a day. Do the steps in order. Each step tells you:

- **Why**: what the step gives you, so you can judge it instead of following blindly
- **Where**: whether the install is **global** (once per Mac, run from any folder) or **per project** (once per repo, run from that repo's root folder)
- **Check**: how you know it worked. Don't move on until the check passes.

## What goes where

| What | Scope | Installed into | Run from |
|---|---|---|---|
| Claude Code | Global (your user) | Your home folder (`~/.local/bin`) | Anywhere |
| pipx | Global | Homebrew | Anywhere |
| OpenSpec CLI | Global | npm's global folder | Anywhere |
| semiPilot CLI | Global (your user) | pipx's own environment (`~/.local/pipx`), command in `~/.local/bin` | Anywhere |
| Kit skills (discovery, problem statement) | Per project | `<repo>/.claude/skills/` | Already inside `fde-kit`; copied with it |
| OpenSpec setup | Per project | `<repo>/openspec/` (set up by `semipilot init`), and its chat commands `/openspec-*` (`openspec init --scope project`) | Repo root |
| semiPilot setup | Per project | `<repo>/.semipilot/` plus its schema and skills | Repo root |
| Secret protection settings | Per project | `<repo>/.claude/settings.json` and `<repo>/.semipilot/config.yaml` | Repo root |

The pattern: **tools are global, configuration is per project.** You install the tools once. Every repo, whether Palaistra or a client, gets its own configuration, so each project can have its own rules, specs and history.

---

## 1. Install Claude Code (10 min) · global

**Why:** Claude Code is the agent you'll work with all day. It reads `AGENTS.md`/`CLAUDE.md`, runs your skills, and is the "harness" semiPilot uses to start its agents. It works with your existing Claude subscription, so you don't need to buy anything else.

**Where:** global. Run this from any folder:

```bash
curl -fsSL https://claude.ai/install.sh | bash
```

This installs Claude Code for your user and keeps it updated in the background. Then **open a new terminal window**, because the current one doesn't know about the new command yet:

```bash
claude --version
```

The first time you run `claude`, it opens your browser to log in. Choose your Claude subscription. The login is stored for your user, so every project uses it.

**Check:** `claude --version` prints a version number.

> If it says `command not found`, the install folder isn't on your PATH. Open another new terminal window. If that doesn't help, see code.claude.com/docs, "Troubleshoot installation".

## 2. Install OpenSpec and semiPilot (10 min) · global

**Why:** these two tools are your SDLC pipeline.

- **OpenSpec** holds *what* gets built. Each change has a proposal, behaviour scenarios and tasks, and the specs stay in the repo after the change ships.
- **semiPilot** builds those changes and proves they were delivered. It has a critic grade the specs, waits for your one approval, builds without you (tests first), runs your checks and opens one draft request with the evidence.

You need both, because semiPilot is built on OpenSpec.

**Where:** global. Run from any folder:

```bash
brew install pipx && pipx ensurepath        # skip if you already have pipx
```

`pipx` installs Python command-line tools, each in its own isolated environment, so semiPilot's Python packages never clash with anything else on your Mac. `ensurepath` makes sure the commands it installs can be found. **Open a new terminal window afterwards.**

```bash
npm i -g @fission-ai/openspec
```

`-g` means global: the `openspec` command is available in every folder. This needs Node.js 22.20 or newer.

```bash
pipx install --force git+https://github.com/naneziris/semiPilotPro.git@main
```

This installs semiPilot from GitHub. Run the same line again to update it.

**No GitHub, npm or PyPI on this computer?** Download `fde-offline-<version>.zip` from the semiPilotPro
[Releases](https://github.com/naneziris/semiPilotPro/releases) page on a computer that has access, copy it over, and follow its
`INSTALL-OFFLINE.md` instead of this step. It holds semiPilot, OpenSpec and this kit.

**Check:** in a new terminal window, `openspec --version` works and `semipilot --version` says 0.9.3 or newer.

## 3. Check the kit (2 min) · the `fde-kit` folder of semiPilotPro

**Why:** `fde-kit` is your **template**, kept in the semiPilotPro repo next to the tool it works with. Every new project starts as a copy of it, so a mistake here ends up in every client repo. Improve it here first, then copy.

**Where:** the `fde-kit` folder of your semiPilotPro clone (or of the offline zip):

```bash
cd ~/Documents/Claude/Projects/semiPilot/semiPilotPro/fde-kit
git status
ls .claude/skills
```

**Check:** `git status` shows nothing uncommitted, and `ls` shows `discovery-interview` and `problem-statement`. The skills must be in `.claude/skills`, where both Claude Code and Copilot CLI read them.

## 4. Create a project repo from the kit (5 min) · per project: the new repo

**Why:** each project gets its own repo, with its own specs, decisions and history. For the bootcamp it's `palaistra-rebuild`. For a client, you repeat this step with the client's name.

**Where:** the copy can run from anywhere, but the rest **must run inside the new repo**:

```bash
mkdir ~/Documents/Claude/Projects/palaistra-rebuild
cp -R ~/Documents/Claude/Projects/semiPilot/semiPilotPro/fde-kit/. ~/Documents/Claude/Projects/palaistra-rebuild/
cd ~/Documents/Claude/Projects/palaistra-rebuild
git init
```

`cp -R …/fde-kit/.` copies hidden folders too, including `.claude` with your skills.

**Why:** a new project starts with its own clean history. That matters more for a client: their repo must never contain commits from your template or another engagement.

```bash
semipilot init --harness claude
git config core.hooksPath .githooks
```

**Why:** `semipilot init` sets up everything in this repo: the `openspec/` folder with semiPilot's schema, its config, its skills, the Claude Code guard hooks and the knowledge cards. It keeps your `AGENTS.md` and adds a section about the cards at the end. `--harness claude` tells semiPilot to start its agents with Claude Code. For a client on Copilot, you'd run it with `--harness copilot` instead. The second line makes git check the knowledge cards on your own commits, and is needed once per clone.

```bash
openspec init --tools claude,github-copilot --scope project
```

**Why:** this adds OpenSpec's chat commands to the repo: `/openspec-explore` to think a feature through and `/openspec-propose` to write it as an OpenSpec change. It keeps the `openspec/` folder and `schema: semipilot`. It also adds `/openspec-apply-change`: don't use it on these changes, because it builds without semiPilot's critic, your approval and the tests that must fail first. `/semipilot <change>` builds them.

```bash
semipilot doctor
```

**Why:** this checks everything semiPilot needs (tools, config, harness, git) and tells you what's missing. It's faster than finding out halfway through a run.

**Check:** `semipilot doctor` reports nothing missing **except** `checks configured`. In an empty repo that warning is expected: `doctor` only reports and doesn't block anything, and you fix it in step 7. `git status` shows the new `openspec/` and semiPilot files. Commit them:

```bash
git add -A && git commit -m "Project setup: OpenSpec + semiPilot"
```

## 5. Make the repo safe and tell agents about it (20 min) · per project

**Why:** agents read files and run commands. Before they touch real code, make sure they can't read secrets, deploy, or reach the production database, and give them the project facts they would otherwise guess. Doing this before any feature work means every later agent run is covered.

**Where:** inside the project repo. Start Claude Code there:

```bash
cd ~/Documents/Claude/Projects/palaistra-rebuild
claude
```

`semipilot init` already created `.claude/settings.json` for you. Open it and read it: it denies agents access to `.env*`, keys and `secrets/` folders, blocks deploy and remote-database commands (`vercel`, `supabase db push`, `gh` and so on), and adds a guard hook that semiPilot runs before every tool call. You don't need to write it yourself; just make sure it covers what this project needs. This file is **per project**: it protects this repo and is committed with it, so anyone else who uses the repo gets the same protection.

Next, check semiPilot's protection:

- Look at the `protect:` rules with `semipilot config`: files no agent may read (`.env*`, keys), commands no agent may run (deploys, remote database commands) and text that must never be committed (API keys). The defaults cover the common cases. To add a rule, set it under `protect:` in `.semipilot/config.yaml`. **A list you set replaces the default list**, so copy the defaults first. The format is in `docs/protect.md` in the semiPilot repo.

  **Why both?** `.claude/settings.json` protects *your* interactive Claude sessions. `protect:` protects the agents semiPilot starts, and also scans every change before it's committed.

- Then, still in the repo root, run:
  ```bash
  semipilot hooks
  ```
  This applies the same protect rules to your own Claude Code sessions, so there's a single list of rules.

Finally, fill in the **Project** and **Commands** sections of `AGENTS.md`.

**Why:** every agent reads this file first, both Claude Code and Copilot. Whatever isn't written there, agents guess. For Palaistra: Next.js, React, Tailwind, Supabase and Vercel; the Supabase service key is never used at runtime; and the install, test, lint and run commands once they exist.

**Check:** in `claude`, ask "read .env". It must be refused. Then commit:

```bash
git add -A && git commit -m "Safety rules and agent instructions"
```

## 6. Discovery and problem statement (bootcamp sessions 1 and 1b, 1–2 h) · inside the project repo

**Why:** this is the FDE skill clients pay for. Teams that build quickly on a wrong understanding end up with a large, consistent, wrong system. Practising discovery on Palaistra, where you know the answer, teaches you to spot your own blind spots before a real client exposes them.

**Where:** in `claude`, started from the repo root, so the problem statement is saved into this repo (`docs/problem-statement.md`).

1. Run `discovery-interview` in **prep** mode. Treat Palaistra as if a client had sent you the request. It gives you hypotheses and a ranked list of questions.
2. Answer the questions as the "client", then run **debrief**. It sorts your answers into facts, assumptions, gaps and contradictions.
3. Run `problem-statement`. It stops and asks questions instead of guessing if something essential is missing.
4. Compare the result with `fde-bootcamp-palaistra/palaistra-product-definition.md`, the reference answer, and write down what you missed. That list is your learning.

Session 1b, the unfamiliar problem, is the walking role-play you already did. One more round with a new domain is enough.

**Check:** `docs/problem-statement.md` exists, and you can explain the problem in two sentences without reading it.

## 7. Skeleton and checks (30 min) · inside the project repo

**Why:** semiPilot only counts work as done when your **checks** pass: the commands in `checks` in `.semipilot/config.yaml`. An empty repo has nothing to check, so first you build a **skeleton**: the application with no features, just the framework and working `typecheck`, `lint`, `test` and `build` commands that all pass. Build it **interactively in Claude Code, not with semiPilot**: semiPilot can't verify anything until the checks exist, and scaffolding is exploratory setup work, which semiPilot's own docs say belongs in an interactive session.

**Where:** repo root.

```bash
cd ~/Documents/Claude/Projects/palaistra-rebuild
claude
```

Ask Claude:

> Scaffold a Next.js app with TypeScript, Tailwind and ESLint in this repo (keep AGENTS.md, CLAUDE.md, QUICKSTART.md, .claude, .semipilot and openspec). Add Vitest with tests in `tests/`, and npm scripts: `typecheck` (tsc --noEmit), `lint`, `test` (vitest run), `build`. Make all four pass, then commit.

Then replace the TODO in `.semipilot/config.yaml` with the real commands, fastest first:

```yaml
checks:
  - name: typecheck
    cmd: npm run typecheck
  - name: lint
    cmd: npm run lint
  - name: tests
    cmd: npm test -- {task_tests}
  - name: build
    cmd: npm run build
```

Keep `{task_tests}`: semiPilot replaces it with the current task's locked tests (and with nothing for the final full run). The existing `tests: patterns: tests/**` already matches the Vitest folder. Add the commands to the **Commands** section of `AGENTS.md` too, so interactive agents use the same ones.

**Check:** `semipilot doctor` is fully clean, and all four commands pass on the main branch. Commit:

```bash
git add -A && git commit -m "Skeleton and semiPilot checks"
```

## 8. First change through the whole loop (bootcamp session 2, 1–2 h) · inside the project repo

**Why:** this proves that the whole pipeline works on your Mac (Claude Code, OpenSpec and semiPilot together) while nothing is at stake. It's also your semiPilot smoke test. Keep the change **tiny and low-risk** so that any problem is in the setup and not in the feature: a `/health` page that returns ok.

**Where:** Claude Code, in the repo root, on `main` with everything committed.

1. Once, in a terminal, check that semiPilot can start its agent:
   ```bash
   semipilot doctor --live
   ```
2. Think it through and write it down with OpenSpec, in Claude Code:
   ```
   /openspec-explore a /health page that returns ok
   /openspec-propose add-health-page
   ```
   **Why:** explore asks what you mean and reads the code; propose writes the change in `openspec/changes/add-health-page/`: proposal, specs (each scenario names the test that proves it), design and `tasks.md`, the plan. Read them and correct what is wrong.
3. Hand it to semiPilot:
   ```
   /semipilot add-health-page
   ```
   **Why:** a separate critic grades the change, and semiPilot shows you what will be true when it's done and the plan. Choose **Build it**, or say what to change. This is the first of your two decisions, and mistakes are cheapest to fix here. Your approval is pinned to a hash of the change, so an edit afterwards needs a new approval.
4. Leave it alone while it builds. If it was interrupted, `/semipilot` continues it.
   **Why:** a full build writes tests that must fail first, then implements task by task and runs your checks. A small change like this one may get a light build: one agent, proven by the checks.
5. Review the draft request and merge it yourself.
   **Why:** this is your second decision. The request shows, for every scenario, the test that proves it, plus the assumptions and anything that wasn't built. Without a remote or the GitHub/GitLab CLI, semiPilot tells you which branch to merge. `/semipilot-review <url>` prepares the review with a model you choose. To correct something while it's open: `/semipilot what to change`.
6. Type `/semipilot` once more. It notices the merge. There's nothing to archive: the specs were merged on the branch.

**Check:** the request is merged and `semipilot` says so. If anything breaks, fix it now, before a client is watching.

---

## You're ready for a client when

- [ ] Claude Code, OpenSpec and semiPilot are installed globally
- [ ] The skeleton's checks pass and `semipilot doctor` is fully clean in the project
- [ ] All the kit's skills show when you type `/` in `claude` inside the project
- [ ] Reading `.env` is refused
- [ ] You've written one problem statement with the skills
- [ ] One change has gone from `/openspec-propose` through `/semipilot` and your approval to a merged request

## For a real client

The global tools from steps 1–2 are already installed, and the kit fix from step 3 is already in the template. What you repeat depends on whether the client has code.

**New project (no code yet):** repeat steps 4, 5 and 7 with the client's repo name and **their** stack. Scaffold interactively, fill in `checks` with that stack's commands, and get `semipilot doctor` clean. Then features go through semiPilot.

**Existing repo (the usual FDE case):** no skeleton, because the code already exists.
1. Don't copy the kit over their repo. Copy only `.claude/`, `AGENTS.md`, `CLAUDE.md` and `QUICKSTART.md` into their repo root, then run step 4 from `semipilot init` onwards (including `openspec init`), and step 5.
2. Find their real commands for typecheck, lint, tests and build: look in their CI config (for example `.github/workflows/` or `.gitlab-ci.yml`), `package.json`, Makefile or README. Put them in `checks`.
3. **Run the checks on their main branch before anything else.** If tests are missing, slow or already failing, semiPilot can't build anything either. Treat that as your first finding to raise with the client; often the first story is "make the checks runnable and green".
4. Read semiPilot's brownfield guide (`docs/guide-brownfield.md` in the semiPilot repo) before the first run.

## The flow for every story after that

discovery-interview → problem-statement → client confirms → journey (`docs/product/journey.md`) → story map → split stories to ≤ 1 day → per story: `/openspec-explore` → `/openspec-propose <name>` → read and correct → `/semipilot <name>` → approve → review the draft request → merge → demo

Small, clear fixes skip OpenSpec: `/semipilot <what to fix>` scopes and writes the change itself. semiPilot works on one stage at a time: merge or drop it before you start the next.

**Why one day per story:** a story that fits one day can be specified completely, built overnight, reviewed in one sitting and shown to the client the next day. Bigger stories hide assumptions, and assumptions are what make agent runs go wrong.

Day rhythm: describe the story and approve it in the afternoon, let it build overnight (keep the laptop lid open), review in the morning, demo in the afternoon. Full map: the "Client Engagement Workflow" page in `fde-bootcamp-palaistra`.

## Later, if the client uses Copilot CLI

- Skills and `AGENTS.md`/`CLAUDE.md` work unchanged, because Copilot CLI reads `.claude/skills`, `AGENTS.md` and `CLAUDE.md`.
- In the repo root, run `semipilot init --harness copilot` so semiPilot starts its agents with Copilot.
- `.claude/settings.json` is Claude-only. Recreate those rules in Copilot's own settings. semiPilot's `protect:` covers both tools.
