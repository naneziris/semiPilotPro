# The whole pipeline

How to get from an idea to merged code, and how to pick it up again tomorrow. This page is the one to follow; the others explain
the parts.

**OpenSpec keeps the plan. semiPilot builds one change of it at a time.**

```
 a big feature
   /openspec-explore <idea>       agree on the pieces, save each as a draft change
        │
        ▼
 one piece at a time  ◀───────────────────────────────────────────┐
   /openspec-explore <change>     only if questions are open      │
   /openspec-propose <change>     specs, design, tasks.md         │
   you read and correct them                                      │
   /semipilot <change>            critic, your approval, build    │
   you review the request and merge it                            │
   /semipilot                     notices the merge               │
   openspec view                  the next piece  ────────────────┘

 a small, clear fix
   /semipilot <what you want>     then review and merge
```

Commands that start with `/` are typed in the chat (Claude Code). `openspec …` and `semipilot …` are typed in a terminal, in the
project's folder. In a terminal, `semipilot <change>` does what `/semipilot <change>` does.

## Which way in

| You have | Start with |
|---|---|
| a big feature, several parts | [Split it](#1-split-a-big-feature-once), then build the parts |
| one feature, still vague | `/openspec-explore <idea>`, then `/openspec-propose <change>` |
| one feature, clear | `/openspec-propose <change>` |
| a bug, a typo, a small clear thing | `/semipilot <what you want>`; no OpenSpec step |

A change's name is yours to choose: short, lowercase, with hyphens, saying what it does (`add-session-logging`). It becomes the
folder `openspec/changes/<name>/`, and you use the same name in every step.

## 1. Split a big feature (once)

```
You: /openspec-explore users can log a workout, give feedback after it, and see their progress
```

Agree on **what the pieces are**, not on the details. Explore saves nothing by itself, so before you leave the chat:

```
You: Save each part as its own OpenSpec change, proposal only. A few lines each: what it does, what is out of
     scope, the decisions we made, the open questions, and "Depends on: <change>" when it needs another one.
```

Commit the drafts to `main`. That is your plan:

```
$ openspec view
Draft Changes
  ○ add-progress
  ○ add-session-feedback
  ○ add-session-logging
```

- **Keep each piece reviewable**: at most 6 tasks and about 500 lines of code. You have to read it ([why](#how-big)).
- **Keep drafts short, and do not run propose on all of them now.** Building the first part changes what you want from the third.
- **The order is yours.** OpenSpec lists drafts by name. `Depends on:` is a note for you and the agents; nothing enforces it.

## 2. Build one piece

**Explore it**, only when the draft has open questions or something it depends on turned out differently:

```
You: /openspec-explore add-session-logging
```

**Propose it.** This completes the draft with the specs, `design.md` and `tasks.md`. If you are asked whether to continue the
existing change, say yes.

```
You: /openspec-propose add-session-logging
```

**Read the files and correct them.** This is the cheapest moment to fix a misread idea. semiPilot cannot build a change that is only
a draft: it needs the scenarios, the risk and the tasks that propose writes.

**Hand it over:**

```
You: /semipilot add-session-logging
```

A fresh critic reads it, the plan of a risky change is made, you approve, and it builds. Before this step, commit or stash everything
outside the change's own folder: that includes other drafts you have not committed yet.

## 3. Review and merge

The build ends with a **draft request**. Review it there: it has the whole diff, and its first lines say what to read closely.

The changes are commits on the stage's branch, so your editor shows no uncommitted files. To look at them locally, with that branch
checked out:

```bash
git diff --stat main...HEAD      # which files
git diff main...HEAD             # everything
```

Do not `git reset` to make them show up as uncommitted: semiPilot needs the commits.

Something wrong? `/semipilot <what to change>` while the request is open adds a correction to it. Otherwise merge it, then:

```
You: /semipilot
```

It notices the merge and goes back to `main`. The specs are merged and the change is archived already; both came with the request.
Then `openspec view`, and the next piece.

### How big

Nobody reviews 5,000 lines. semiPilot counts the lines of **code** for you; tests, specs and lockfiles are counted apart.

| When | What it does |
|---|---|
| `/openspec-propose` | aims at 6 tasks and 500 lines at most, and makes the rest a change of its own |
| before the specs are written | keeps the first part that fits into 500 lines of code and puts the rest under *Later* |
| before you approve | says what the whole request will come to: "about 1,900 changed lines: 400 of code to read, 1,000 of tests, 500 of specs and notes", going by what was built here before |
| during the build | leaves the next change of a stage for the next request when this one would pass 500 lines |
| the request | has only what was built, and starts with "To review: 380 lines of code to read, in 9 files. Not line by line: 700 of tests, …" |

Want it larger all the same? Answer the proposal with that: what you say counts more than the limit. A change you wrote yourself with
`/openspec-propose` is never cut; semiPilot only warns.

Once a build runs, its change is built whole, also when it turns out larger: half a change is no use. The request then says so and names the
largest files. Your own limits: `size` in `.semipilot/config.yaml` ([configuration](configuration.md#size)).

Reading a larger one: the parts named under *Read first*, then migrations, permissions and login line by line, then commit by commit
(one per task).

**Tests** are often most of a request. What several of them need (signing in, a page without a browser, test data) goes into
`tests/helpers/`: the test-writer looks there first and adds to it. A project that has none yet gets them with its next builds.

## Coming back tomorrow

| Question | Ask |
|---|---|
| What is semiPilot doing, or waiting for? | `/semipilot`, or `semipilot status` |
| What is planned, and what is next? | `openspec view` |
| What was this draft about? | `openspec/changes/<change>/proposal.md` |

| `openspec view` says | It means | Next |
|---|---|---|
| Draft | only a proposal | `/openspec-propose <change>`, after exploring it if questions are open |
| Active | it has tasks: ready to build, or being built | `/semipilot <change>`, or `/semipilot` when it is already started |
| not listed any more | built and archived, in `openspec/changes/archive/` | |

**Never close an explore chat with a decision that exists only there.** Save it as a draft first. If you forgot: `claude --resume`,
pick the chat, and save it then.

## The list "left for later"

When you ask `/semipilot` for something **in words** and it is too big for one stage, semiPilot builds the first part and notes the rest
on a list of its own (`semipilot later`). OpenSpec does not know that list. Building a change you proposed
adds nothing to it; if that change cannot be built, it stays open, and `/semipilot` lets you change it and try again.

Do not plan with it. Split big things with explore, as above, and the list stays empty. If yours already has entries:

1. Save those you still want as draft changes, and commit them.
2. Take every entry off: `semipilot later --drop "<title>"`.

Until it is empty, the chat asks whether a new change replaces something on it, and offers its entries after a merge.

## Signs that you are on another route

`semipilot spec critique`, `spec approve`, `approve` and `go <change>` build one change step by step, by hand
([cli.md](cli.md#single-steps)). You do not need them here.

| You see | Do |
|---|---|
| Claude offers to save `explored.md`, or uses `spec approve` and `go` | the project's skills are older than your semiPilot: [troubleshooting](troubleshooting.md#the-chat-suggests-other-steps-than-the-docs) |
| "Ready for implementation", or `/openspec-apply-change` | `/semipilot <change>` instead: apply skips the critic, your approval and the tests that must fail first |
