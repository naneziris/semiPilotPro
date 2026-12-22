# Guide: your first change in a new project

From an empty folder to a merged change. Steps 1–4 are setup, once per project. Step 5 is how you work from then on.

The example is a small Python program called **shelf** (a reading list). Only step 2 and the `checks` in step 4 depend on
your stack. Already set up? Go to [pipeline.md](pipeline.md).

## 0. What you need

- **git**, **Python 3.9+** and **Node.js 20+** (for OpenSpec).
- **One agent CLI, logged in**: Claude Code (`claude`, then `/login` once) or GitHub Copilot CLI (`copilot login`).
- **pipx** (`python3 -m pip install --user pipx`). Without pip: [getting-started.md](getting-started.md#install-without-pip).
- For the draft request: `gh` (GitHub) or `glab` (GitLab), logged in, and a remote called `origin`. Without them semiPilot
  tells you which branch to merge.

## 1. Install the two tools

```bash
npm i -g @fission-ai/openspec
pipx install git+https://github.com/naneziris/semiPilotPro.git

semipilot --version         # semipilot 0.8.0
```

## 2. Create the skeleton, with a test runner

"Done" means your checks pass, so a new project needs a working test command **before** the first change:

```bash
mkdir shelf && cd shelf
git init -b main
mkdir -p src/shelf tests
cat > pyproject.toml <<'TOML'
[project]
name = "shelf"
version = "0.1.0"
requires-python = ">=3.9"

[tool.pytest.ini_options]
testpaths = ["tests"]
pythonpath = ["src"]
TOML
echo '"""shelf: a reading list."""' > src/shelf/__init__.py
printf 'import shelf\n\ndef test_package_imports():\n    assert shelf.__doc__\n' > tests/test_smoke.py
printf '__pycache__/\n.pytest_cache/\n.venv/\n' > .gitignore

python3 -m pip install pytest
python3 -m pytest -q               # 1 passed
git add -A && git commit -m "chore: skeleton with a test runner"
```

For a web app: create it with its own generator (Vite, Next.js, …), add a test runner and one passing test, commit.

## 3. Set up semiPilot

```bash
semipilot init --harness claude      # or: --harness copilot
openspec init --tools claude,github-copilot --scope project   # /openspec-explore and /openspec-propose in your chat
```

`semipilot init` creates OpenSpec's folders too. What it writes is listed in [getting-started.md](getting-started.md#what-init-writes);
you only need to look at two files.

## 4. Finish the setup

**The checks**, in `.semipilot/config.yaml`. Every task must pass all of them, fastest first:

```yaml
checks:
  - name: tests
    cmd: "python3 -m pytest -q {task_tests}"
```

Keep `{task_tests}`: it becomes the current task's test files. Add lint and type checks when you have them. A web app
usually has `npx eslint .`, `npx tsc --noEmit`, `npx vitest run {task_tests}` and `npm run build`.

**AGENTS.md**: replace every `{{TODO}}`. One page: what this is, the commands, the conventions, what must never break. Every
agent reads it before anything else, so an hour here is the best hour of the setup. semiPilot does not start while a
`{{TODO}}` is left.

**What must never happen** (optional): `semipilot config` prints the `protect` rules: files no agent may read, commands none may
run. Add your own deploy and database commands ([protect.md](protect.md)).

```bash
git config core.hooksPath .githooks      # once: your own commits check the knowledge cards too
semipilot doctor                         # fix every [!!] line
semipilot doctor --live                  # once: one small call, to see that the agent is logged in
git add -A && git commit -m "chore: semiPilot setup"
git push -u origin main                  # if you have a remote
```

## 5. Build the first change

Make it small, and stay nearby: the first stage also tests your setup.

```
You: semipilot "add a book (title, author) and list the books in the order I added them; reject an empty title"
AI:  Reading the project…

     1 question first (Enter = my suggestion):
       1. Where are the books stored?  [a JSON file in the user's folder]
You: ⏎

AI:  Add and list books
       1. Add and list books   low risk   full build

       What will be true when it is done:
         • An added book shows up in the list
         • Books are listed in the order they were added
         • An empty title is rejected

       New knowledge areas: books

     Approve?  y, or type what to change:
```

**Read that list before you type `y`.** It is the cheapest moment to fix a misread idea. Is something missing? Is something
there that you did not ask for? Then type that instead of `y`.

```
You: y
AI:  Building. You can leave; I'll notify you when it is done or needs you.
     [1/1] Add and list books
           ✓ store a book
           ✓ list the books
     [1/1] Add and list books: done

     Add and list books: 1 of 1 change built, all checks pass.
     Review it, merge it, then run `semipilot`:
       https://github.com/you/shelf/pull/1
```

Read the request. Its first lines say what deserves your attention; below are the scenarios with the test and the commit that
prove each one. Something wrong? `semipilot "what to change"` adds to the same request. Otherwise merge it, then:

```
You: semipilot
AI:  Add and list books: merged.
     Nothing to continue. Say what you want:  semipilot "…"
```

`openspec/specs/books/spec.md` now says how shelf behaves, and `docs/cards/books.md` how it is built. The next change starts
from both.

## 6. The whole product

Now take the big thing to your chat, with everything you know about it, and split it:

```
You: /openspec-explore shelf should also track what I am reading, let me rate finished books, search by author, and export
     everything as CSV
     …
You: Save each part as its own OpenSpec change, proposal only, a few lines each.
```

Commit the drafts. Then, for each: `/openspec-propose <change>`, read it, `/semipilot <change>`, review, merge.
**[pipeline.md](pipeline.md) shows every step**, [stages.md](stages.md) explains what happens during the build,
[troubleshooting.md](troubleshooting.md) helps when it stops.
