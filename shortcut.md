# semiPilot as a conversation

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

The same command. semiPilot cuts the goal into **stages** of one to four changes. You approve a stage, it builds it for
hours, you merge, and `semipilot` proposes the next one.

```
You: semipilot "a training log: log workouts, see the history and the total volume, export as CSV"
AI:  2 questions first (Enter = my suggestion):
       1. Where are workouts stored?  [a JSON file in the user's folder]
       2. Which time zone does a workout's date use?  [the user's own]
You: ⏎  ⏎

AI:  Stage 1 of 2: Log and see workouts
       You can log a workout and find it again.

       1. Store workouts                       risky: new storage format   full build
       2. Show the history                     low risk                    full build
       3. Show the total volume of a workout   low risk                    light build

       What will be true when it is done:
         • A logged workout is still there after a restart
         • Newest workout first
         • An empty history says so
         • The volume is sets × reps × weight

       The plan for the risky part (Store workouts):
         1. the file format and its version
         2. save and load
         Read it: openspec/changes/store-workouts/semipilot/implementation-plan.md

       Later: Export as CSV

     Approve?  y, or type what to change:
You: y

AI:  Building. You can leave; I'll notify you when it is done or needs you.
     [1/3] Store workouts
           ✓ the file format and its version
           ✓ save and load
     [1/3] Store workouts: done
     …
     Log and see workouts: 3 of 3 changes built, all checks pass.
       https://github.com/you/app/pull/7

     ← you merge it

You: semipilot
AI:  Log and see workouts: merged.
     Next:
       • Export as CSV
     …
     Stage 2 of 2: Export as CSV
     Approve?  y, or type what to change:
```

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
| throw away what is open | `semipilot --drop` |
| start from an issue | `semipilot "#12"` |
| check the setup | `semipilot doctor` |

More: [what a stage does, exactly](docs/stages.md) · [new project](docs/guide-greenfield.md) ·
[existing project](docs/guide-brownfield.md) · [all settings](docs/configuration.md)
