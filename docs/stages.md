# Stages: what happens between `y` and the request

A **stage** is one to four OpenSpec changes that you approve together, that are built one after another on one branch,
and that you review as one draft request. `semipilot "…"` proposes one, `y` builds it. [shortcut.md](../shortcut.md)
shows the conversation, [pipeline.md](pipeline.md) all steps before and after it; this page says what happens behind it.

```
 /openspec-explore, /openspec-propose <name>      OpenSpec, with you: the change, written and read by you
   │
 /semipilot <name>     takes that change over (critic, risky plan, approval, build) — or, for small clear things:
 semipilot "what I want"
   │  scope        one agent reads the project: an edit, only the look, or 1–4 changes (the rest goes on the "later" list)
   │  questions    at most three, each with a suggestion; usually none after exploring
   │  drafts       one agent writes the OpenSpec changes the way /openspec-propose does; scripts check them
   │  critic       a fresh, read-only agent grades every change; what it rejects is fixed or shown to you
   │  risky plan   the one risky change is planned and its plan reviewed
   ▼
 your y            the only stop. Approvals are pinned to a hash of every file
   │  your checks  run once, before hours are spent on a project that is already red
   │  build        change by change: full or light. A stuck one is undone and listed
   │  archive      OpenSpec merges the specs, on the branch
   ▼
 one draft request ──▶ you merge it ──▶ semipilot ──▶ the next change (openspec view)
```

## What decides "full" or "light"

semiPilot decides and says so in the proposal.

| | Full build | Light build |
|---|---|---|
| For | everything else | one small behaviour in one place, low risk |
| How | the plan from `tasks.md` (or a planner, when the list is incomplete) → locked tests that must fail first → a fresh agent per task → your checks after every attempt → reviewer agent | one agent writes tests and code; then scripts prove it |
| Proven | tests came first and failed; each task stayed in its files | every scenario has a test, all checks pass, nothing protected was touched |

A light build does not prove that its tests were written before the code. The request says so.

## Risk

`low`, `medium` or `high`, with the reason in the proposal. Medium and high are shown as **risky**: auth, money,
permissions, migrating or deleting data, public contracts, prompts and tools of an AI feature that acts on user data.
Paths under `autonomy.escalate` (migrations, `*.sql`, auth, CI files) make a change risky whatever it says.

- A stage has **at most one** risky change. It goes first, so nothing is built on top of a surprise.
- Its plan is made before you approve and is part of what you approve.
- A later change that turns out to be risky while it is planned is **left out** and listed. It comes back in the next
  stage with its plan. A project whose every change needs a migration therefore gets short stages. If you trust that
  path, take it out of `autonomy.escalate.medium`.
- For a **high** risk change the request starts with *Read every commit of …*. Please do.

## Only the look

Spacing, sizes, colours, letters, the order of parts that are there already: no test can say whether that looks right, and specs about it cost
more than the change. So it takes a short way:

```
/semipilot more space between the cards on Today
```

1. The scoper sees that it is only the look, and semiPilot proposes the short way. You can have specs written instead.
2. One agent opens the picture of the screen, if there is one (`docs/product/look`), and changes it.
3. Scripts look at what it did, and your existing checks run.
4. You look at it. It is in your project folder already, so a running app shows it. *Keep it*, *Undo it*, or say what to change.
5. It becomes a request like any other, or a part of the one that is open.

`look:` in front of your words skips the first step and its question. You never need it.

| Short way | Normal way |
|---|---|
| spacing, sizes, colours, letters | a button, link or field that does something new |
| another order of what is there | other data or numbers on the screen |
| closer to a picture | something that shows only in some cases |

When a script or the agent sees that it is more than the look, it says so and goes the normal way, where you approve first.

**Tests and specs that say the old look** may be changed with it, and you see every one of those lines before you keep it. A script makes sure
that a test only changes when its old version fails with the new look, and that none is removed, renamed, skipped or checks less.

**Your eyes are the check here.** There is no critic and no reviewer. The scripts catch a new button or another condition, not a text that is hard to
read or a part that slips behind another. So do look, also on a phone, before you press *Keep it*. Leave the folder alone meanwhile, apart
from running the app.

## While it builds

| What happens | What semiPilot does |
|---|---|
| An attempt fails | tries again with the errors, at most three times, the last time with a stronger model |
| Every task is done, and the full run at the end fails | one try to repair it, never in an older test. The report says what was changed |
| A change is stuck | undoes it, skips what needs it, builds the rest. What was built stays on the branch `kept/<change>` on your computer |
| The agent's usage limit is reached | waits for the reset and goes on (`stage.wait_for_quota`) |
| The service is down | waits and retries; pauses after a long outage |
| Something your checks need is not running | starts it if it can, else asks (chat) or pauses (terminal). No attempt is used up |
| An agent stops with a question | chat: asks you, and goes on with your answer. Terminal: leaves the change out |
| Login lost, or twelve hours of work are over | pauses and notifies you. `semipilot` continues |
| The terminal or the machine goes away | `semipilot` continues where it stopped |
| Your Mac would go to sleep | it is kept awake while it builds (`caffeinate`). A closed lid still sleeps |

In a terminal it never waits for an answer during the build. You are notified at the end, at a pause, and in the chat when it asks something: a desktop notification,
and your own command if you set one, for example to your phone:

```yaml
notify:
  command: 'curl -s -d "$SEMIPILOT_MESSAGE" ntfy.sh/my-secret-topic'
```

**What you see meanwhile.** One line says which agent is working, and leaves a trace when it is done:

```
  ✓ writing the specs · drafter · opus · 4m 06s · $1.81
  reviewing the specs · critic · opus · 1m 40s (stopped at 20m) · $2.62 so far
```

The costs are what the agent CLI reports: list prices, also when a subscription pays. The line appears only in a terminal. Once
*writing the specs* has begun you can stop with Ctrl-C: `semipilot` continues, and only the call that was running is lost. The exception
is the plan of a risky change, which is made again from its first call. Before that, while it reads the project and asks its questions,
nothing is saved yet: say what you want again.

## What must be running

A stopped database or a missing key looks like broken code to an agent, and every attempt to repair that costs usage. Say once what your
checks need, and semiPilot looks before it asks for your approval, again before it builds, and whenever a check fails:

```yaml
ready:
  - {name: Docker is running, cmd: docker info, fix: Open Docker Desktop and wait until it says it is running.}
  - {name: Supabase is running, cmd: npx supabase status, start: npx supabase start}
environment:
  from: npx supabase status -o env
  names: {LOCAL_ANON_KEY: ANON_KEY}      # what your tests read: what the command calls it
```

## New packages

Agents cannot install anything. If a stage needs a package, the proposal names it (*New packages, installed when you
approve*) and your `y` installs it with your project's own package manager. A package that turns out to be missing during
the build leaves that change stuck.

## The knowledge layer

`semipilot init` installs it ([knowledge-layer.md](knowledge-layer.md)). It costs no extra agent call: the task that
changes a module updates its card in the same commit, and a script checks it. A new area of the product appears in the
proposal as *New knowledge areas*; your `y` adds it to the vocabulary.

## The request

One draft request for the stage, with a section per change: what was built, which scenario is proven by which test and
commit, the reviewer agent's notes, the assumptions, the output of your checks. First the things to know: what to read
completely, what was not built and why.

The specs are already merged into `openspec/specs/` on the branch, so your merge brings code, specs and cards together.
Nothing is left to do afterwards. Merge commit, squash and rebase all work.

semiPilot's own files stay out of it: while it builds, the checkpoint, plan and report are committed on the branch, so that a build can
go on after an interruption. The last commit replaces them by one short `record.json` per change (what was built, attempts, cost,
the reviewer's verdict); the report itself stays on your computer (`semipilot review <change>` prints it).

**Correcting it.** `semipilot "what to change"` while the request is open proposes a correction, builds it on the same
branch and updates the request. `--drop` during a correction throws away only the correction.

**No GitHub or GitLab CLI, or no remote?** semiPilot says which branch to merge. Merge it, then `semipilot`.

## One at a time

In one working copy there is one open stage, because your review is the slowest part: a second finished stage would only wait behind the
first. When something else cannot wait, it gets a copy of its own:

## Two requests at the same time

Something else comes up while a request is open or being built:

```bash
semipilot new "show the total on the cart page"        # in the chat: just say it
```

1. semiPilot makes a **second copy** of the project next to it (`shop-2`, a git worktree) with your `.env` files and packages, and starts the request there. The
   copy stays and is used again; the next time it is ready at once.
2. You answer its questions and approve it while the first one goes on.
3. **Builds take turns.** They usually share one test database that every build resets. The second waits and starts by itself.
4. **Same files?** semiPilot compares the tasks and specs of both. When they change the same file, the proposal says so, and the second one is
   built after the first is merged. Then it brings that code in and a critic reads its specs once more; when they no longer fit, it asks you.

`semipilot status` shows both. In a terminal, continue the second one in its folder. In the chat you can lead both from one place. Two is the
default limit (`copies.max`); more rarely helps, because each of them needs your review.

`semipilot copies` lists the copies, `semipilot copies --remove 2` takes one away when it is free. What its builds took and cost is kept.

Not possible in private mode. Do not check out a stage's branch in the other copy: git allows each branch in one place only. And when you try the app
out on the shared local database, a build that runs at that moment resets it.

## Where it is written down

```
.semipilot/stages/<stage>/stage.json     what was asked, answered, approved, built and left out (committed)
.semipilot/runs/drafts/<change>/         written down but not built: used again when the change comes up (not committed)
.semipilot/runs/                         every agent call, the reports, stage-<stage>.log, and in stage-<stage>-stuck/ what was
                                         tried for a change that could not be built (not committed)
openspec/changes/<id>/                   each change, until it is archived
```

## Settings

`stage:` and `notify:` in [configuration.md](configuration.md#stage). The defaults are meant to stay.
