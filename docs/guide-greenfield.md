# Guide: your first change in a new (greenfield) project

From an empty folder to a merged, archived change. It assumes nothing has been set up before: no OpenSpec, no
semiPilot, no knowledge layer. Steps 1–6 are setup, once per project. Step 7 is how you work from then on.

The example is a small Python CLI called **shelf** (a reading list), and the first change is *"add books and list
them"*. Swap in your own stack: only step 2 (the skeleton) and the `checks` in step 5 are stack-specific.

Already set up? Go to [shortcut.md](../shortcut.md).

---

## 0. Prerequisites

- **git** and **Python 3.9+** (`python3 --version`).
- **Node.js 20+** for OpenSpec (`node --version`). No Node and no pip on the machine? OpenSpec has a standalone
  binary: install it with `openspec install` on a machine that has OpenSpec, copy it over, and set
  `openspec.command` to its path in step 5.
- **One agent CLI for the unattended loop, logged in:**
  - Claude Code: install it, run `claude`, then `/login` once; or
  - GitHub Copilot CLI: install it, run `copilot`, then `copilot login`.
- **pipx** (`python3 -m pip install --user pipx`), or use the no-pip download ([getting-started.md](getting-started.md#install-without-pip)).
- Optional: `gh` (GitHub) or `glab` (GitLab), logged in, so `semipilot go` can open the draft request.

## 1. Install the two tools

```bash
npm i -g @fission-ai/openspec
pipx install git+https://github.com/naneziris/semiPilotPro.git@v9

openspec --version          # 2.x — semiPilot 0.6 is tested with OpenSpec >=2.0 <3.0
semipilot --version         # semipilot 0.6.1
```

## 2. Create the project skeleton — with a test runner

The loop's definition of *done* is "your checks pass", so a greenfield project needs a working test command
**before** the first change. Make the smallest skeleton that has one:

```bash
mkdir shelf && cd shelf
git init -b main

mkdir -p src/shelf tests
cat > pyproject.toml <<'EOF'
[project]
name = "shelf"
version = "0.1.0"
requires-python = ">=3.9"

[tool.pytest.ini_options]
testpaths = ["tests"]
pythonpath = ["src"]
EOF
echo '"""shelf — a reading list."""' > src/shelf/__init__.py
cat > tests/test_smoke.py <<'EOF'
import shelf

def test_package_imports():
    assert shelf.__doc__
EOF
printf '__pycache__/\n.pytest_cache/\n.venv/\n' > .gitignore

python3 -m pip install pytest      # or in a virtualenv: python3 -m venv .venv && . .venv/bin/activate && pip install pytest
python3 -m pytest -q               # 1 passed
git add -A && git commit -m "chore: skeleton with a test runner"
```

## 3. Set up OpenSpec

```bash
openspec init --scope project
```

It asks which chats to set up: pick **Claude Code** and/or **GitHub Copilot**. Non-interactive:
`openspec init --tools claude --scope project` (or `github-copilot`, or `claude,github-copilot`).

It creates `openspec/` (`config.yaml`, `specs/`, `changes/`) and installs OpenSpec's chat skills
(`/openspec-propose`, `/openspec-apply-change`, …). `--scope project` puts them in the project (`.agents/skills/`,
linked into `.claude/skills/`), so they are committed and everyone on the project gets the same version; without it
they go to your home folder (`~/.claude/skills/`, `~/.agents/skills/`) for every project on this machine.

## 4. Set up semiPilot

```bash
semipilot init --harness claude      # or: --harness copilot   (add --skills both if your team uses both chats)
```

`--harness` is the agent CLI that runs the unattended loop. `init` writes (and never overwrites your edits):

| Written | What it is |
|---|---|
| `.semipilot/config.yaml` | the one file you edit: harness, checks, test patterns (detected: python + pytest) |
| `.claude/skills/semipilot*/` or `.agents/skills/semipilot*/` | the skills: `semipilot` (the one you use), `semipilot-spec-critic`, `-run`, `-scribe`, `-knowledge` (and the deprecated `-refine`) |
| `openspec/schemas/semipilot/` | the `semipilot` OpenSpec schema (check tags, `## Risk`, sizing, the approval artifact) |
| `openspec/config.yaml` | its `schema:` line set to `semipilot`, so every new change uses it |
| `AGENTS.md` | one page every agent reads — created because the project has no instructions file yet |
| `.claude/hooks/…`, `.claude/settings.json` | Claude Code only: hooks that keep your own sessions away from secrets and deploy commands |

It ends with a *Next:* list. If it says *"OpenSpec is not set up"*, step 3 did not run in this folder.

## 5. Finish the setup

**5.1 The checks.** Open `.semipilot/config.yaml`. The `checks` are what "done" means — every task must pass all of
them. For shelf:

```yaml
checks:
  - name: tests
    cmd: "python3 -m pytest -q {task_tests}"
```

Keep `{task_tests}`: it expands to the current task's locked test files (and to nothing for the final full-suite
run). Add lint/typecheck when you have them, fastest first.

**5.2 AGENTS.md.** Replace every `{{TODO}}` — two lines are enough for a new project: what shelf is, the commands
(`python3 -m pytest -q`), the conventions you want (e.g. "standard library only; tests named `test_<behaviour>`").
The plan critic rejects every plan while `{{TODO}}` markers remain. On Claude Code with a `CLAUDE.md`, make sure it
contains a line `@AGENTS.md`.

**5.3 OpenSpec project context (optional).** In `openspec/config.yaml`, under the `schema:` line, you can add a
`context:` block with constraints an agent cannot infer (e.g. "CLI only, no web UI; Python 3.9 compatible"). Leave
OpenSpec's `rules:` for later.

**5.4 Protect.** `semipilot config` prints the `protect` rules: files no agent may read or change, commands no agent
may run, key formats that must never be committed. The defaults cover `.env*`, keys and common deploy commands; add
your own when you have them ([protect.md](protect.md)).

**5.5 Check everything:**

```bash
semipilot doctor          # every line [ok] or [--]; fix any [!!]
semipilot doctor --live   # once: one small model call to confirm the agent CLI is logged in
```

Expect `[ok] OpenSpec CLI 2.x`, `[ok] semipilot OpenSpec schema`, `[--] OpenSpec default schema: semipilot`,
`[ok] AGENTS.md filled in`, `[ok] checks configured (1)`, `[ok] test check uses {task_tests}`.

**5.6 Commit the setup:**

```bash
git add -A && git commit -m "chore: OpenSpec and semiPilot setup"
```

> **Knowledge layer — not yet.** A knowledge layer (module cards + `kb.py`) pays off once there are modules to
> describe. In a brand-new project, skip it for the first few changes and add it with
> `semipilot kb init` + `/semipilot-knowledge bootstrap` once you have 3–5 modules. When you do, name the
> vocabulary tags after your OpenSpec spec domains (here: `books`), so each change's tags are simply the domains it
> touches ([openspec.md](openspec.md#knowledge-layer)).

## 6. Start your chat in the project

```bash
claude                    # Claude Code, in the shelf folder
# or open the folder in VS Code and use Copilot chat (agent mode), or run `copilot` in the folder
```

Type `/` and check that `semipilot` is listed. Missing → restart the chat (skills
load at start) and re-run `semipilot doctor`.

## 7. Build the first change

In the chat:

```
You: /semipilot let me add a book (title, author) to my reading list and list the books in the order I added them. Reject an empty title.
AI:  Feature, low risk: one change, run by the loop.
     Drafted openspec/changes/add-books/
     ✓ proposal.md, specs/, design.md, tasks.md
     ✓ reviewed by a fresh critic: APPROVED
     What will be true when it is done:
       • an added book shows up in the list   → test_add_book_stores_title_and_author
       • books are listed in the order added  → test_list_keeps_insertion_order
       • an empty title is rejected           → test_add_book_rejects_empty_title
     Reply `approve` to approve, or tell me what to change.
```

**Read that list before you approve.** It is the cheapest moment to fix a misread idea. Is anything missing? Is
anything there that you did not ask for?

```
You: approve
AI:  Approved. In a plain terminal tab of your own: semipilot go
```

In a terminal tab you opened yourself (not inside the agent chat), on `main`:

```
$ semipilot go
The planner has 1 question(s) before it can start:
  openspec/changes/add-books/semipilot/open-questions.md

  ← open the file, fill in each `Answer:` line (copying the recommended default is fine), save

$ semipilot go
plan accepted by critics (round 1, 2 tasks)
red check: every task's locked tests fail before the implementation, as they should
T1 done → 2c699abd (tasks.md 1.1 ticked)
T2 done → 3722839b (tasks.md 1.2 ticked)
reviewer: ship — 0 finding(s), 0 blocker(s)
Stopped: finished, every task done  [completed]

$ semipilot review add-books        # what to read first; then read the diff

$ semipilot go
Opened: https://github.com/you/shelf/pull/1

  ← merge it

$ git checkout main && git pull
$ semipilot go
add-books: merged — archiving it
archived → openspec/changes/archive/2026-12-17-add-books (openspec/specs/ updated)
$ git add openspec/ harness-evals/ && git commit -m "chore(add-books): archive the change"
```

**No remote yet?** Skip the `semipilot go` that opens the request and merge the run branch yourself:
`git checkout main && git merge --no-ff feat/add-books`, then `semipilot go add-books` archives it.

**Something wrong in the result?** `semipilot rollback add-books T2` undoes that task and what depends on it. Fix the
cause, then `semipilot go add-books`.

`openspec/specs/books/spec.md` now describes how shelf behaves. The next change that touches books will modify it.

## What next

- The next feature, bug or goal: [shortcut.md](../shortcut.md).
- `semipilot status` — every change and where it stands.
- `semipilot metrics` — first pass, rework, drift, plan → MR time, cost per change.
- `semipilot eval --list` — the eval tasks; when you change your setup (AGENTS.md, models, harness), `semipilot eval`
  tells you whether the loop got better or worse ([evals.md](evals.md)).
- After 3–5 modules: add the knowledge layer (box under step 5).

## If the first run stops

| Message | Cause and fix |
|---|---|
| `not approved: …/approval.json is missing` | The change was never approved: `/semipilot add-books` in the chat, then `approve` |
| `changed after approval: design.md` | A file changed after approval: `/semipilot add-books` in the chat, then `approve` again |
| `scenarios without a machine-checkable [check: ...] tag` | Add `[check: <test name>]` to that scenario heading, re-approve |
| `` `openspec validate add-books` failed `` | Fix what OpenSpec reports (e.g. a scenario with 3 `#`), re-approve |
| `the OpenSpec CLI (openspec) is not installed` | Install it, or set `openspec.command` / `openspec.validate: false` in `.semipilot/config.yaml` |
| `AGENTS.md … {{TODO}}` / every plan rejected | Fill in AGENTS.md (step 5.2) |
| `tests_not_red` | A locked test passed before any code existed — read it: it probably proves nothing; `semipilot go` to go on anyway |
| `auth_failure` / `quota_exhausted` | Log the agent CLI in again / wait for the quota; `semipilot go add-books` |

More in [troubleshooting.md](troubleshooting.md).
