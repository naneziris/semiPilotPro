# Guide: the whole flow in a new (greenfield) project — first time through

This walks one change from an empty folder to an archived OpenSpec change with an eval task, using every step of
the semiPilot 0.5 flow once. It assumes nothing has been set up before: no OpenSpec, no semiPilot, no knowledge
layer.

The example is a small Python CLI called **shelf** (a reading list), and the first change is *"add books and list
them"*. Swap in your own stack: only step 2 (the skeleton) and the `checks` in step 5 are stack-specific.

**Time:** ~30 minutes of setup, ~15 minutes of your attention for the change, plus however long the unattended run
takes (typically 15–60 minutes for a change this size).

**Where each step happens:**

| Steps | Where |
|---|---|
| 1–6, 9–10, 12–14 | a terminal in the project folder |
| 7, 8, 11 | your agent's chat (Claude Code, or Copilot chat in VS Code / Copilot CLI), opened in the project folder |
| 10 (the run) | **a plain terminal tab you opened yourself** — never inside an agent chat |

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
- Optional: `gh` (GitHub) or `glab` (GitLab), logged in, for `semipilot mr` in step 13.

## 1. Install the two tools

```bash
npm i -g @fission-ai/openspec
pipx install git+https://github.com/naneziris/semiPilotPro.git@v8

openspec --version          # 2.x — semiPilot 0.5 is tested with OpenSpec >=2.0 <3.0
semipilot --version         # semipilot 0.5.0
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
| `.claude/skills/semipilot-*/` or `.agents/skills/semipilot-*/` | the skills: `semipilot-spec-critic`, `-run`, `-scribe`, `-knowledge` (and the deprecated `-refine`) |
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

Type `/` and check that `openspec-propose` and `semipilot-spec-critic` are listed. Missing → restart the chat (skills
load at start) and re-run `semipilot doctor`.

## 7. Propose the change (OpenSpec)

In the chat:

```
/openspec-propose add-books: let me add a book (title, author) to my reading list and list the books in the order I added them. Reject an empty title.
```

OpenSpec writes `openspec/changes/add-books/` using the `semipilot` schema:

- `proposal.md` — Why, What Changes, Capabilities (a new capability, e.g. `books`), Impact, and **`## Risk`**:
  `low — the tests would not catch a confusing error message wording.` (an ordinary feature, revertible: `low`)
- `specs/books/spec.md` — `## Purpose`, then requirements, each with scenarios whose headings carry check tags:

  ```markdown
  ### Requirement: Add a book
  The system SHALL store a book's title and author when the user adds it.

  #### Scenario: Book is stored [check: test_add_book_stores_title_and_author]
  - **WHEN** the user runs `shelf add "Dune" "Frank Herbert"`
  - **THEN** `shelf list` shows "Dune — Frank Herbert"

  #### Scenario: Empty title is rejected [check: test_add_book_rejects_empty_title]
  - **WHEN** the user runs `shelf add "" "Anyone"`
  - **THEN** the command exits with a non-zero status and the message "title is required"
  ```
- `design.md` (how: e.g. a JSON file in the user's home directory) and `tasks.md` (a checklist, ≤ ~8 items).

**Read all four now.** This is the cheapest moment to fix a misread idea. In particular:

- every scenario is something you can *observe*, and names a test (`[check: …]`);
- the risk tier fits (auth, money, migrations, data deletion, public contracts → at least `medium`);
- nothing is in scope that you did not ask for.

Ask the chat to change anything you disagree with, or edit the files yourself. Then confirm OpenSpec is happy:

```bash
openspec validate add-books          # Change 'add-books' is valid
openspec status --change add-books   # proposal, specs, design, tasks: done — approval: ready (not written yet)
```

## 8. Gate 1: the spec critic and your approval

In the chat:

```
/semipilot-spec-critic add-books
```

The critic — a separate reviewer, not the author — checks the change against eight items (observable tagged
scenarios, coverage, consistency, impact, edge cases, open design questions, size, risk tier) and answers:

- `### SPEC-CRITIC: REJECTED` with a *Required fix* → revise the change (ask `/openspec-propose` or edit the file),
  then run the critic again; or
- `### SPEC-CRITIC: APPROVED` with the risk tier and the list *scenario → check*.

On APPROVED, read the scenario list once more and reply:

```
approve
```

The critic runs `semipilot spec approve add-books`, which refuses an untagged or invalid change and otherwise writes
`openspec/changes/add-books/semipilot/approval.json` — who approved, when, the risk tier and a **hash** of the
proposal, specs, design and tasks. From now on, any edit to those files needs a new approval (preflight compares the
hash and names the file that changed). You can check it any time:

```bash
semipilot spec status add-books      # add-books: approved by You <you@…> at … (risk low, hash 3f2a…)
```

## 9. Preflight and the planner's questions

In a terminal, on `main`:

```bash
git checkout main
semipilot preflight add-books
```

Preflight commits the change folder for you if it is the only thing uncommitted, then checks — before any model call
— that the change validates, every scenario has a unique tag, the approval hash matches, the tree is clean and the
agent CLI is installed. Then the planner reads the change and the repository and writes what it would otherwise have
to guess into `openspec/changes/add-books/semipilot/open-questions.md`:

```markdown
## Q1 — Where is the list stored?
- Question: …
- Recommended default: ~/.shelf.json
- Answer:
```

Fill in every `Answer:` line (copying the recommended default is fine), save, and run `semipilot preflight add-books`
again until it prints **Ready**. Five minutes here is the best-leveraged time of the whole run.

## 10. Run the loop

In **a terminal tab you opened yourself** (not in the agent chat), on `main`:

```bash
semipilot run add-books              # macOS: caffeinate -i semipilot run add-books   (keeps the machine awake)
```

It creates `feat/add-books` from `main` and works unattended:

1. **Plan** from the specs, `design.md` and `tasks.md`: files per task, interfaces, and which `tasks.md` items each
   task `covers`. A plan that leaves an item uncovered, or plans to touch `openspec/`, is rejected and redone.
2. **Two critics** (plan fidelity, plan quality) must accept it.
3. **Locked tests first**: one test per scenario, named after its check ref — and they must **fail** before any code
   exists (the red check).
4. **One task at a time**, each in a fresh agent process: scope, lock and diff checks, then your `checks`. A pass →
   one commit, with that task's `tasks.md` boxes ticked in the same commit.
5. **Final full-suite run**, then a read-only **reviewer** grades the diff, then the **report**.

At `low` risk it does not stop for you. (At `medium` it stops once — `Your turn: … plan_approval` — read
`semipilot/implementation-plan.md`, then `semipilot approve add-books`. At `high` it also stops after every task:
read the commit it names, then `semipilot resume add-books`.)

Every stop prints `Stopped: <what>` or `Your turn: <what>` and a `Next:` command. **If anything interrupts the run**
(closed laptop, outage, quota), nothing is lost: `semipilot resume add-books`. Never `run` again.

While it runs, OpenSpec sees the progress:

```bash
openspec list                         # add-books  1/3 tasks …
```

## 11. Review

```bash
semipilot review add-books
```

The report (`openspec/changes/add-books/semipilot/report.md`) opens with the **review packet**:

- the risk tier and the reviewer agent's verdict (advice, not a decision);
- **Read first** — assumptions the loop made, the reviewer's blockers/majors, anything mechanical that stands out;
- **Evidence per scenario** — `books › Add a book › Book is stored` → `test_add_book_stores_title_and_author` →
  test file → task → commit, and whether that test was red before the code;
- where the change is (files, each with the task that planned it) and a reading order, one commit at a time.

Then read the commits (`git log --oneline main..feat/add-books`, `git show <sha>`). If something is wrong:

| Situation | Do |
|---|---|
| A task built on a wrong assumption | `semipilot rollback add-books T2` — reverts T2 and everything depending on it and unticks their boxes; fix the cause, `semipilot resume add-books` |
| The *change* itself was wrong | fix it with OpenSpec on the run branch, `/semipilot-spec-critic add-books` → `approve` again, `semipilot resume add-books` |
| A task is blocked with a question | answer it (in `semipilot/decisions.md`, or by fixing the change and re-approving), `semipilot resume add-books` |

The `semipilot-run` skill walks you through the report in chat: `/semipilot-run review add-books`.

(With a knowledge layer you would now run `/semipilot-scribe add-books` on `feat/add-books` to update the cards.)

## 12. Check what OpenSpec sees

```bash
openspec status --change add-books   # every artifact done, tasks ticked
cat openspec/changes/add-books/tasks.md
```

Every `- [x]` was ticked in the commit of the task that delivered it, after your checks passed.

## 13. Ship: the merge request

With a GitHub/GitLab remote and `gh`/`glab` logged in:

```bash
semipilot mr add-books --dry-run     # shows the push and the description; pushes nothing
semipilot mr add-books               # pushes feat/add-books, opens a draft request
```

The description has the tasks, **Spec changes** (requirements added/modified/removed, from the deltas), what the
reviewer should know, the scenario checklist with commits, and the checks' output as proof. No remote yet? Merge
locally after your review:

```bash
git checkout main && git merge --no-ff feat/add-books
```

## 14. After the merge: archive

On `main`, with the merge in it:

```bash
git checkout main && git pull        # if you merged on the forge
semipilot archive add-books
```

1. It refuses unless the change has a **completed** semiPilot run on this branch — or, for a change built with
   `Delivery: interactive`, a holding `semipilot verify` record (unverified work never becomes part of the specs this
   way; `--plain` overrides).
2. It runs `openspec archive add-books`: the deltas merge into `openspec/specs/books/spec.md` (check tags included),
   and the change moves to `openspec/changes/archive/<date>-add-books/` — with its `semipilot/` folder, so the
   decisions and the evidence stay next to the specs they delivered.
3. It makes an **eval task** in `harness-evals/add-books/`: the change is the input, the run's base commit is the
   starting code, and an independent agent writes a hidden acceptance test that is kept only if it passes on the
   merged code and fails on the base commit. (One model call; `--no-hidden-test` skips it and saves a draft.)
4. It prints what to commit:

```bash
git add openspec/ harness-evals/ && git commit -m "chore(add-books): archive the change"
```

`openspec/specs/books/spec.md` now describes how shelf behaves — the next change that touches books will **modify**
that capability instead of adding it.

## You are done — what next

- `semipilot status` — every change and where it stands.
- `semipilot metrics` — first pass, rework, drift, plan → MR time, cost per change.
- `semipilot eval --list` — the eval tasks; when you change your setup (AGENTS.md, models, harness), `semipilot eval`
  tells you whether the loop got better or worse ([evals.md](evals.md)).
- After 3–5 modules: add the knowledge layer (box under step 5).

## If the first run stops

| Message | Cause and fix |
|---|---|
| `not approved: …/approval.json is missing` | Step 8 was skipped or answered without `approve` — run the critic, reply `approve` |
| `changed after approval: design.md` | A file changed after approval — `/semipilot-spec-critic add-books` → `approve` again |
| `scenarios without a machine-checkable [check: ...] tag` | Add `[check: <test name>]` to that scenario heading, re-approve |
| `` `openspec validate add-books` failed `` | Fix what OpenSpec reports (e.g. a scenario with 3 `#`), re-approve |
| `the OpenSpec CLI (openspec) is not installed` | Install it, or set `openspec.command` / `openspec.validate: false` in `.semipilot/config.yaml` |
| `AGENTS.md … {{TODO}}` / every plan rejected | Fill in AGENTS.md (step 5.2) |
| `tests_not_red` | A locked test passed before any code existed — read it: it probably proves nothing; `semipilot resume` to go on anyway |
| `auth_failure` / `quota_exhausted` | Log the agent CLI in again / wait for the quota; `semipilot resume add-books` |

More in [troubleshooting.md](troubleshooting.md).
