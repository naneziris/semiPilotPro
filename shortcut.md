# semiPilot as a conversation

**Building a feature? Follow [the whole pipeline](docs/pipeline.md).** This page shows what semiPilot says along the way.

In Claude Code: `/semipilot what I want`, and `/semipilot` to go on. The conversation is the same, with buttons instead of `y`
([docs/chat.md](docs/chat.md)). Below it is shown in a terminal, where there are two things to type in your project:

```
semipilot "what I want"     start something, or correct what is open
semipilot                   continue: whatever is next
```

Each conversation below is one complete flow. `You` is what you type, `AI` is what semiPilot answers (shortened).

[Set up](#set-up-once) · [A feature](#a-feature) · [A big goal](#a-big-goal) · [A bug](#a-bug) · [A typo](#a-typo) ·
[Change the plan](#change-the-plan) · [Correct the result](#correct-the-result) · [When something goes wrong](#when-something-goes-wrong)

---

## Set up (once)

```
You: npm i -g @fission-ai/openspec
You: pipx install git+https://github.com/naneziris/semiPilotPro.git

You: cd your-project
You: semipilot init --harness claude        (or --harness copilot)
AI:  installed  .semipilot/config.yaml, AGENTS.md, docs/cards/, …
     Next:
       1. Open .semipilot/config.yaml and confirm the `checks` commands are right for this project.
       2. Fill in AGENTS.md (one page): every agent reads it.
       3. Commit, run `semipilot doctor`, then say what you want.
```

The `checks` decide what "done" means. `semipilot doctor` tells you what is still missing.

---

## A feature

Small and clear enough to say in one sentence. For anything vaguer, explore and propose it first
([pipeline](docs/pipeline.md#which-way-in)).

```
You: semipilot "let users export their workout history as CSV"
AI:  Reading the project…

     1 question first (Enter = my suggestion):
       1. Which date format should the file use?  [ISO, 2026-05-31]
You: ⏎

AI:  Writing it down: Export the history as CSV…
     Reviewing: Export the history as CSV…

     Export the history
       1. Export the history as CSV   low risk   full build

       What will be true when it is done:
         • The file has one row per workout
         • A date filter is respected

     Approve?  y, or type what to change:
You: y

AI:  Building. You can leave; I'll notify you when it is done or needs you.
```

When it is done:

```
AI:  Export the history: 1 of 1 change built, all checks pass.
     Review it, merge it, then run `semipilot`:
       https://github.com/you/app/pull/7

     ← you read the request and merge it on GitHub

You: semipilot
AI:  Export the history: merged.
     Nothing to continue. Say what you want:  semipilot "…"
```

That is all. The specs, the knowledge cards and the tests came in with the merge.

---

## A big goal

Split it in OpenSpec first, then build one part at a time ([the whole pipeline](docs/pipeline.md)). In the chat:

```
You: /openspec-explore a training log: log workouts, see the history and the total volume, export as CSV
AI:  …   (you agree on the parts)
You: Save each part as its own OpenSpec change, proposal only, a few lines each.
AI:  Created add-workout-log, add-history and add-csv-export.
     ← you commit them

You: /openspec-propose add-workout-log
AI:  Completed specs, design and tasks.          ← you read and correct them
```

Then hand it over, in the chat (`/semipilot add-workout-log`) or in a terminal:

```
You: semipilot add-workout-log
AI:  Taking over the OpenSpec change add-workout-log…
     Checking it…

     Log workouts
       1. Log workouts   risky: new storage format   full build

       What will be true when it is done:
         • A logged workout is still there after a restart

       The plan for the risky part (Log workouts):
         1. the file format and its version
         2. save and load
         Read it: openspec/changes/add-workout-log/semipilot/implementation-plan.md

     Approve?  y, or type what to change:
You: y
     …
     ← you review and merge the request

You: semipilot
AI:  Log workouts: merged.

You: openspec view
     Draft Changes
       ○ add-csv-export
       ○ add-history                             ← the next one: propose it, hand it over
```

Said in words instead (`semipilot "a training log: …"`), semiPilot cuts the goal into stages itself and notes the rest on a list of its
own. That works, but OpenSpec does not know that list
([why not to plan with it](docs/pipeline.md#the-list-left-for-later)).

**Risky** means: a mistake there is expensive and tests would not show it. A stage has at most one such change. It goes
first, and its plan is part of what you approve. Read that plan.

---

## A bug

```
You: semipilot "the May filter still shows older workouts"
```

The same conversation as a feature. The first thing it writes is a test that shows the bug and fails on today's code.

---

## A typo

No specs, no plan, no critic. You see the diff and say yes.

```
You: semipilot "fix the typo Excercise on the home screen"
AI:  A small edit. Doing it…
       -TITLE = "Excercise"
       +TITLE = "Exercise"
     Keep it? [Y/n]
You: ⏎
AI:  Fix a typo on the home screen: done, all checks pass.
       https://github.com/you/app/pull/8
```

---

## Change the plan

Type it instead of `y`:

```
AI:  Approve?  y, or type what to change:
You: leave the total volume for later, and an empty history should suggest logging a workout
AI:  Changing it…
     …the new version of the stage
     Approve?  y, or type what to change:
```

Not now? `n` leaves it as it is, and `semipilot` shows it again. `semipilot --drop` throws it away.

---

## Correct the result

While the request is open, say what is wrong. It goes into the same request.

```
You: semipilot "the history must show the day of the week too"
AI:  Add this to the open request "Log and see workouts"? [Y/n]
You: ⏎
AI:  …
     Approve?  y, or type what to change:
```

---

## When something goes wrong

**A change could not be built.** It is undone, listed in the request, and the rest is delivered:

```
AI:  Log and see workouts: 2 of 3 changes built, all checks pass.
       Not built: Show the history (failing: test_history_is_newest_first)
```

Merge what is there. The next `semipilot` proposes what was left out again, knowing what went wrong.

**It paused.** The agent lost its login, your laptop was shut down, or the twelve hours are over. Nothing is lost:

```
You: semipilot
AI:  Building…
```

A used-up Claude limit is not a pause: semiPilot waits for the reset and goes on by itself.

| You want to… | Type |
|---|---|
| see where things stand | `semipilot status` |
| see what is planned | `openspec view` |
| throw away what is open | `semipilot --drop` |
| start from an issue | `semipilot "#12"` |
| check the setup | `semipilot doctor` |

More: [what a stage does, exactly](docs/stages.md) · [new project](docs/guide-greenfield.md) ·
[existing project](docs/guide-brownfield.md) · [all settings](docs/configuration.md)
