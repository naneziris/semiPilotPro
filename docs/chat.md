# In the chat

All steps from an idea to merged code: **[the whole pipeline](pipeline.md)**. This page is about what happens in the chat.

`/semipilot` in Claude Code is the whole of semiPilot: you never need a terminal.

```
You: /semipilot invite-only sign-in, with a password reset
AI:  I'm reading the project. I'll ask if something is unclear.

     Question 1 of 2: someone asks to reset a password, but that address has no account. What should the page say?
       ▸ The same message as always (suggested)      Strangers can't find out who has an account.
         There is no account with this address       Clearer for your family, but it shows who is a member.

AI:  You'll get: a login page, invitations that you send, a password reset by email …
     Please check: signing out doesn't work while the database is down.
     What you need to do now: nothing.
     How big: 9 tasks, high risk because it guards every page.
       ▸ Build it      Change something      Show the tasks

     Claude Code: Allow `semipilot chat approve "Invite-only sign-in"`?      ← the real approval
       ▸ Yes
AI:  It's building. You can close this; your computer tells you when it's done or needs you.
     …
AI:  Sign-in is built, and all checks pass. Look at these first: …
```

You can ask anything meanwhile, also "how is it going?". `/semipilot` alone says where things stand, after a restart too.

## A new feature: OpenSpec first

```
You: /openspec-explore the user should be able to build their own workout plan
AI:  Your problem statement says the misses come from a session you don't want that day. Is your own plan about
     that? …   (OpenSpec's explore: one question at a time, it reads the code, saves nothing unless you ask)
You: /openspec-propose add-own-plans
AI:  Created proposal, specs, design and tasks in openspec/changes/add-own-plans/.   (you read and correct them)
You: /semipilot add-own-plans
AI:  Taking over the OpenSpec change add-own-plans… Checking it…
     You'll get: … The plan (tasks.md): 1.1 … 1.2 …
       ▸ Build it      Change something
```

- `/openspec-explore` and `/openspec-propose` are OpenSpec's own commands (`openspec init --tools claude,github-copilot --scope project`
  installs them; it keeps your `openspec/` folder and `schema: semipilot`). With that schema the change already has what
  semiPilot needs: a risk, and a test named for every scenario.
- `semipilot init` adds a `context:` to `openspec/config.yaml` that sends them to `docs/problem-statement.md` and
  `docs/product/journey.md`: every proposal names the need it serves and where the user comes from and goes next.
- `/semipilot <change>` takes the change over as a stage of one change: a fresh critic reads it (what it rejects, you or
  semiPilot fix), the plan of a risky change, your approval, the build, the review and the request. The change may still be
  uncommitted; nothing else may be.
- A big feature: let explore split it and save each part as a draft change ([how](pipeline.md#1-split-a-big-feature-once)).
- Do not build it with `/openspec-apply-change`: that skips the critic, your approval and the tests that must fail first.
- `/semipilot` asked for a new feature in words suggests these steps first. For small, clear things it can scope and write the
  change itself.

## What you approve, and what colleagues review

Whether OpenSpec's `/openspec-propose` wrote the change or semiPilot did (its drafter follows the same workflow), it has `proposal.md`, `specs/<capability>/spec.md`,
`design.md` when it earns its place, and `tasks.md`, each from `openspec instructions <artifact>`. **`tasks.md` is the plan**:
the proposal in the chat lists its items, a risky change's plan follows it item by item, and the build ticks each item when
its checks pass. Someone who uses OpenSpec without semiPilot reviews the change folder like any other. semiPilot's own files
(approval, critique, the per-item technical plan, the report) are in its `semipilot/` subfolder.

## What to know

- **Two confirmations.** *Build it* is your answer to the proposal. The permission prompt after it comes from Claude Code itself, so no agent can
  approve in your name ([protect.md](protect.md#approving-is-yours)). Pick *Yes*. There is no point in "don't ask again": it asks every time.
- **The build is a process of its own.** Closing the chat or the window does not stop it. Shutting the computer down does; `/semipilot` continues.
- **Leave the project folder alone while it builds.** It works in the same folder and on its own branch.
- **The chat costs usage too.** Every question is a turn. It does not watch the build: it sleeps until semiPilot has something to say.
  A new chat for every feature keeps that small.

## Only the look

For spacing, sizes, colours or the order of what is on a screen, say what you want as always. semiPilot sees that it is only the look and proposes
the short way, without specs: *Do it the short way* or *Write specs first*. When the change is there, the chat asks you to look at it in your app: *Keep it*, *Change something* or *Undo it*. More: [stages.md](stages.md#only-the-look).

## The findings of the reviewer

When the request is ready, the chat lists what the reviewer agent found, the serious ones first, each with a number. *Fix these first* asks
which ones and sends them back: a correction of the same request, which you approve like any other. Or merge, and leave them. In a terminal:
`semipilot "fix 1 3"` or `semipilot "fix all"`.

## A line that shows what it is doing

Claude Code in a terminal can show the running step at the bottom, at no cost. Put this into `.claude/settings.local.json`:

```json
{ "statusLine": { "type": "command", "command": "semipilot chat line", "refreshInterval": 5 } }
```

```
semiPilot: 3 of 9 tasks · writing the code · 40s · you 14:05–14:20
```

The times at the end are when you are needed: for your review, or for your approval while the specs are written. They come from how long this
project's last 25 builds took, so a new project has none for its first 8. A question can come earlier. "(longer than usual)" means that the
present step takes longer than it mostly does; the build goes on by itself. How good the estimates are: `semipilot metrics`.

It replaces a status line of your own. Without it: ask "how is it going?".

## Watching it in VS Code

[semiPilot Office](../vscode/README.md) shows the agents as small characters at their desks, with what each one is doing. Live, at no cost.

## How it works

`semipilot chat start` starts the process and returns. `semipilot chat wait` runs in the background and ends when there is a question or a
result, and that wakes the chat. Answers go back with `semipilot chat answer` and `semipilot chat approve`. Every command prints one JSON
object, so any agent that can run commands can do the same. The files are in `.semipilot/runs/chat/`; `worker.log` is everything the process
said.
